# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the dashboard for page work, on scratch state only
(docs/build/pages-dev.md).

    uv run python tools/pages_dev.py NAME            # the invented home
    uv run python tools/pages_dev.py NAME --real     # the owner's real sessions, look only

Builds the web app into ``.scratch/pages/NAME/static`` (never into the
package's ``static/``, which the owner's open window serves), points every
override at ``.scratch/pages/NAME/`` (the plugin's state, the app's data and
PID folders, the user file, the static folder), and serves in ``--browser``
mode, printing the address (also written to ``.scratch/pages/NAME/url``).
Ctrl-C stops it.

The invented home (``tools/make_front_fixture.py --pages``) is made afresh
on every run, its projects imported into the scratch setup, with the clock
set to the fixture's (``ORBITAL_PLUGIN_NOW``). Writes, starts (only with
``dry_run``) and saves are fine there.

``--real`` reads the owner's real agent stores and a read-only copy of the
real app's project list (``projects.json``, ``settings.json``) and of the
user file, into the scratch folder. The project folders themselves are the
real ones: on this run, look only. Never add, edit, remove, save, undo or
start anything.

Options: ``--no-build`` (serve the last build), ``--check`` (type-check
first), ``--keep`` (keep the scratch state and fixture from the last run),
``--pi`` (the invented home with pi's sessions too: a third agent),
``--print-env`` (print the overrides as shell lines and exit, for running
other commands, such as ``uv run pytest``, against the same scratch).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
SCRATCH = os.path.join(ROOT, ".scratch", "pages")
PACKAGE_STATIC = os.path.join(ROOT, "src", "orbital_plugin", "static")
FIXTURE_NOW = "2026-11-17T14:30:00+08:00"

# Variables that would point the readers at real stores, or mark this
# process as one the Orbital app started (tests/conftest.py drops the same).
LEAKY = ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "ORBITAL_CODEX_HOME", "ORBITAL_HISTORY_HOME",
         "AGENT_OS_DATA_DIR", "AGENT_OS_PORT", "AGENT_OS_SPA_DIR", "__CFBundleIdentifier",
         "CLAUDE_CODE_ENTRYPOINT", "ORBITAL_PROJECT_ID", "ORBITAL_SESSION_ID", "ORBITAL_PLUGIN_DISPATCHED",
         "ORBITAL_PLUGIN_SCAN_HOME", "ORBITAL_PLUGIN_NOW", "ORBITAL_PLUGIN_USER_MEMORY")


def scratch_env(name: str, real: bool, root: str = SCRATCH) -> tuple[dict, str]:
    base = os.path.join(root, name)
    env = {k: v for k, v in os.environ.items() if k not in LEAKY}
    env.update({
        "ORBITAL_PLUGIN_HOME": os.path.join(base, "plugin"),
        "ORBITAL_PLUGIN_APP_DATA": os.path.join(base, "app"),
        "ORBITAL_PLUGIN_APP_PID_DIR": os.path.join(base, "pid"),
        "ORBITAL_PLUGIN_STATIC": os.path.join(base, "static"),
        "ORBITAL_PLUGIN_USER_MEMORY": os.path.join(base, "user_memory.md"),
    })
    if not real:
        env["ORBITAL_PLUGIN_SCAN_HOME"] = os.path.join(base, "fixture", "home")
        env["ORBITAL_PLUGIN_NOW"] = FIXTURE_NOW
    return env, base


def build(out: str, check: bool, root: str = SCRATCH) -> None:
    out = os.path.abspath(out)
    if os.path.commonpath([out, os.path.abspath(PACKAGE_STATIC)]) == os.path.abspath(PACKAGE_STATIC) \
            or not out.startswith(os.path.abspath(root) + os.sep):
        raise SystemExit(f"refusing to build into {out}")
    if check:
        subprocess.run([os.path.join(WEB, "node_modules", ".bin", "tsc"), "--noEmit", "-p", "tsconfig.json"],
                       cwd=WEB, check=True)
    subprocess.run([os.path.join(WEB, "node_modules", ".bin", "vite"), "build", "--outDir", out, "--emptyOutDir",
                    "--logLevel", "warn"], cwd=WEB, check=True)


def invented(base: str, env: dict, pi: bool = False) -> None:
    fx = os.path.join(base, "fixture")
    subprocess.run([sys.executable, os.path.join(ROOT, "tools", "make_front_fixture.py"), fx, "--pages"]
                   + (["--pi"] if pi else []), check=True, stdout=subprocess.DEVNULL, env=env)
    shutil.copyfile(os.path.join(fx, "home", "orbital", "user_memory.md"), env["ORBITAL_PLUGIN_USER_MEMORY"])
    work = os.path.join(fx, "home", "work")
    folders = sorted(os.path.join(work, d) for d in os.listdir(work))
    _import(folders, env)


def _import(folders: list[str], env: dict) -> None:
    code = ("import json, sys\n"
            "from orbital_plugin.core import paths\n"
            "from orbital_plugin.setup import write_marker\n"
            "from orbital_plugin.setup.store import FileRoute\n"
            "r = FileRoute(paths.app_data_dir())\n"
            "out = r.import_folders(json.loads(sys.argv[1]))\n"
            "write_marker('file')\n"
            "print(len(out['created']), 'projects imported')\n")
    subprocess.run([sys.executable, "-c", code, json.dumps(folders)], check=True, env=env)


def real(base: str, env: dict) -> None:
    """Read-only copies of the real setup and user file into the scratch folder."""
    sys.path.insert(0, os.path.join(ROOT, "src"))
    from orbital_plugin.core import paths
    src = paths.default_app_data_dir()
    for name in ("projects.json", "settings.json"):
        p = os.path.join(src, name)
        if os.path.isfile(p):
            shutil.copyfile(p, os.path.join(env["ORBITAL_PLUGIN_APP_DATA"], name))
    user = paths.default_user_memory_path()
    try:
        with open(os.path.join(src, "settings.json"), encoding="utf-8") as fh:
            user = json.load(fh).get("user_memory_path") or user
    except (OSError, ValueError):
        pass
    if os.path.isfile(user):
        shutil.copyfile(user, env["ORBITAL_PLUGIN_USER_MEMORY"])
    os.makedirs(env["ORBITAL_PLUGIN_HOME"], exist_ok=True)
    with open(os.path.join(env["ORBITAL_PLUGIN_HOME"], "setup.json"), "w", encoding="utf-8") as fh:
        json.dump({"done_at": "scratch", "route": "file"}, fh)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("name", help="a folder under .scratch/pages/ (letters, digits, - and _)")
    ap.add_argument("--real", action="store_true", help="the owner's real sessions, look only")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--check", action="store_true", help="tsc --noEmit before the build")
    ap.add_argument("--keep", action="store_true", help="keep the last run's scratch state")
    ap.add_argument("--pi", action="store_true", help="the invented home with pi's sessions too (a third agent)")
    ap.add_argument("--print-env", action="store_true")
    ap.add_argument("--scratch", default=SCRATCH,
                    help="the folder that holds NAME (default .scratch/pages); one outside any .claude/ folder keeps "
                         "the invented home's artifacts visible, as that folder's files are left out")
    args = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.name):
        raise SystemExit("the name is one folder name")
    env, base = scratch_env(args.name, args.real, os.path.abspath(args.scratch))
    if args.print_env:
        for k in ("ORBITAL_PLUGIN_HOME", "ORBITAL_PLUGIN_APP_DATA", "ORBITAL_PLUGIN_APP_PID_DIR",
                  "ORBITAL_PLUGIN_STATIC", "ORBITAL_PLUGIN_USER_MEMORY", "ORBITAL_PLUGIN_SCAN_HOME", "ORBITAL_PLUGIN_NOW"):
            if k in env:
                print(f"export {k}={env[k]!r}")
        return 0
    if not args.keep:
        for d in ("plugin", "app", "pid", "fixture"):
            shutil.rmtree(os.path.join(base, d), ignore_errors=True)
    for d in ("plugin", "app", "pid"):
        os.makedirs(os.path.join(base, d), exist_ok=True)
    if not args.no_build or not os.path.isfile(os.path.join(base, "static", "index.html")):
        build(os.path.join(base, "static"), args.check, os.path.abspath(args.scratch))
    if not args.keep or not os.listdir(os.path.join(base, "app")):
        real(base, env) if args.real else invented(base, env, pi=args.pi)
    print(f"scratch: {base}" + ("   (real sessions: look only)" if args.real else ""), flush=True)
    proc = subprocess.Popen([sys.executable, "-m", "orbital_plugin.cli", "view", "--browser"], env=env,
                            stdout=subprocess.PIPE, text=True)
    try:
        for line in proc.stdout:   # the address, then whatever the server prints
            line = line.rstrip("\n")
            if line.startswith("http://"):
                with open(os.path.join(base, "url"), "w", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            print(line, flush=True)
        return proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        return proc.wait()


if __name__ == "__main__":
    raise SystemExit(main())
