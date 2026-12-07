# SPDX-License-Identifier: GPL-3.0-or-later
"""Putting the plugin into an agent, and checking that it is there, with no
agent started.

* ``orbit install <agent>``: the agent's own install commands
  (``adapter.install_commands``) against the marketplace folder shipped with
  this program (``marketplace_dir``), then what the user must do before it
  works (``install.next_step``).
* ``orbit status``: whether ``orbit`` on the login shell's path is this one, the
  agents list (``core/agent_list.py``: per agent found, what Orbit does
  with it, whether Orbit is installed and enabled in it, what the user must
  still do, such as trusting the hooks), how many projects there are,
  whether the search index exists, and whether Orbit's background process
  (``host.py``) runs and on this build (it asks it; it never starts one).
  It reads files and runs one shell; it starts no agent and calls no model
  (``orbit doctor`` does).

Everything that differs per agent is in the adapters; nothing here names
one.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

from orbital_plugin.core import agents, hostos

# Overrides the marketplace folder (tests, a scratch try-out).
MARKETPLACE_ENV = "ORBITAL_PLUGIN_MARKETPLACE"
# Where the package carries the marketplace (the wheel's copy of plugin/).
PACKAGED_MARKETPLACE = "marketplace"
INSTALL_TIMEOUT_S = 120.0
SHELL_TIMEOUT_S = 8.0


def version() -> str:
    from orbital_plugin import __version__
    return __version__


def _has_marketplace(folder: str) -> bool:
    from orbital_plugin.core.agents.package import marketplace_files
    return os.path.isdir(folder) and all(os.path.isfile(os.path.join(folder, rel))
                                         for rel in marketplace_files())


def marketplace_dir() -> str | None:
    """The marketplace folder the agents install the plugin from: the
    override, else the copy inside the installed package (a release), else
    this checkout's ``plugin/`` (a development install). None when none is
    complete. Claude Code reads the plugin from this folder in place, so it
    must stay where it is: a release keeps it inside its own install."""
    import orbital_plugin
    here = os.path.dirname(os.path.abspath(orbital_plugin.__file__))
    for cand in (os.environ.get(MARKETPLACE_ENV),
                 os.path.join(here, PACKAGED_MARKETPLACE),
                 os.path.normpath(os.path.join(here, "..", "..", "plugin"))):
        if cand and _has_marketplace(cand):
            return os.path.abspath(cand)
    return None


def installed() -> str:
    """Where the installer puts the command, with ``~`` (on macOS
    ``~/.local/bin/orbit``, ``core/hostos``); every command printed for an
    agent names it by this path, as the hooks do (``program_ref``): another
    program called ``orbit`` may come first on the path."""
    return hostos.current().installed_program()


def program() -> str:
    """How to name this program in a command printed for an agent to run:
    ``installed()`` where the installer puts it, else ``orbit``."""
    where = installed()
    if os.path.isfile(os.path.expanduser(where)):
        return where
    return "orbit"


def _tail(text: str, n: int = 4) -> str:
    lines = [ln.rstrip() for ln in (text or "").splitlines() if ln.strip()]
    return "\n".join(lines[-n:])


def command_env(argv) -> dict | None:
    """The environment an agent's own command runs in: this one, with the
    command's folder at the end of the PATH when the command was found
    off it (``find_command``: where the agent's manifest says, such as
    ``/opt/homebrew/bin/codex``). Such a command is often an ``env node``
    script whose ``node`` is beside it. None: this environment as it is."""
    first = str(argv[0]) if argv else ""
    if not os.path.isabs(first):
        return None
    folder = os.path.dirname(first)
    path = os.environ.get("PATH", "")
    if folder in path.split(os.pathsep):
        return None
    return {**os.environ, "PATH": path + os.pathsep + folder if path else folder}


def install_into(adapter, *, marketplace: str | None = None) -> dict:
    """Run the agent's own install commands (``command_env``). ``{"agent",
    "name", "ok", "steps": [{"argv", "code"}], "error", "output",
    "next_step", "state"}``. Stops at the first command that fails."""
    out = {"agent": adapter.slug, "name": adapter.name, "ok": False, "steps": [],
           "error": None, "output": "", "next_step": adapter.install.next_step
           if adapter.install else None, "state": None}
    folder = marketplace or marketplace_dir()
    if folder is None:
        out["error"] = "no_marketplace"
        return out
    launches = adapter.install_commands(folder)
    if not launches:
        out["error"] = "not_installable"
        return out
    for launch in launches:
        try:
            done = subprocess.run(list(launch.argv), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace",
                                  stdin=subprocess.DEVNULL, timeout=INSTALL_TIMEOUT_S,
                                  env=command_env(launch.argv))
        except FileNotFoundError:
            out["error"] = "not_found"
            return out
        except (OSError, subprocess.SubprocessError) as e:
            out["error"] = type(e).__name__
            return out
        out["steps"].append({"argv": list(launch.argv), "code": done.returncode})
        if done.returncode != 0:
            out["error"] = "failed"
            out["output"] = _tail(done.stderr or done.stdout)
            return out
    out["ok"] = True
    try:
        out["state"] = adapter.plugin_state()
    except Exception:
        out["state"] = None
    return out


def install_text(result: dict, *, prog: str = "orbit", retry: str | None = None) -> str:
    """What ``orbit install`` (and ``first-run``) prints. On a failure it
    also says what the user can do to unblock it (the owner's rule: "if it
    failed, the receiving agent should provide instruction to tell user how
    to unblock it"); ``retry`` is the command to run again (default
    ``<prog> install <agent>``)."""
    name = result["name"]
    if result["ok"]:
        lines = [f"Orbit is installed in {name}."]
        if result.get("next_step"):
            lines.append(f"For the user: {result['next_step']}")
        return "\n".join(lines)
    retry = retry or f"{prog} install {result['agent']}"
    why = {"no_marketplace": "this install of orbit has no plugin folder",
           "not_installable": f"{name} cannot be installed into from a shell",
           "not_found": f"the {name} command was not found"}.get(result["error"])
    lines = [f"Could not install Orbit into {name}" + (f": {why}." if why else ".")]
    if result.get("output"):
        lines.append(result["output"])
    steps = []
    if result["error"] == "failed":
        lines.append("If a sandbox blocked it (\"Operation not permitted\"), run "
                     f"`{retry}` again outside the sandbox.")
        steps = [f"Approve running `{retry}` outside the sandbox when asked.",
                 f"Or run `{retry}` in a terminal of your own (the Terminal app). If it fails "
                 "there too, the lines above say what is in the way, such as a folder that "
                 "cannot be written."]
    elif result["error"] == "not_found":
        adapter = agents.get(result["agent"])
        cmd = adapter.command if adapter is not None else None
        steps = [f"Install {name}" + (f" (its command is `{cmd}`)" if cmd else "")
                 + f", or check that it opens in a terminal, then run `{retry}` again."]
    elif result["error"] == "no_marketplace":
        steps = [f"Run the Orbit installer again (the same install command), then `{retry}`."]
    else:
        steps = [f"Run `{retry}` in a terminal of your own (the Terminal app) and tell the "
                 "agent what it prints."]
    lines += ["", "For the user to do (tell them in their own language):"]
    lines += [f"- {s}" for s in steps]
    return "\n".join(lines)


def run_install_cli(slug: str, *, as_json: bool = False, out=None) -> int:
    out = out or sys.stdout
    adapter = agents.get(slug)
    if adapter is None or not adapter.plugs:
        known = ", ".join(agents.pluggable_slugs())
        what = "Orbit cannot be installed in" if adapter is not None else "Unknown agent:"
        print(f"{what} {slug} (one of: {known})", file=out)
        return 2
    result = install_into(adapter)
    if as_json:
        json.dump(result, out, ensure_ascii=False, indent=1)
        out.write("\n")
    else:
        print(install_text(result, prog=program()), file=out)
    return 0 if result["ok"] else 1


# --------------------------------------------------------------------------
# The check
# --------------------------------------------------------------------------


def on_login_path() -> tuple[bool, str | None]:
    """Whether the user's login shell, as a terminal opens it, finds
    ``orbit``: ``(found, where)``. The shell starts from a bare
    environment (home, user, shell) so this process's own path does not
    leak in (``core/hostos`` ``program_on_login_path``)."""
    return hostos.current().program_on_login_path("orbit", SHELL_TIMEOUT_S)


def status() -> dict:
    """The check, as one JSON-ready object (module docstring)."""
    from orbital_plugin import host
    from orbital_plugin.core import agent_list, route, search
    from orbital_plugin.setup import has_marker
    found, where = on_login_path()
    ours = os.path.expanduser(installed())
    return {
        "version": version(),
        "program": ours if os.path.isfile(ours) else None,
        "on_login_path": found,
        "login_path_finds": where,
        # Whether a terminal's ``orbit`` is this one (another ``orbit``, an
        # npm package or a Homebrew cask, may come first; the hooks never use
        # the path).
        "login_path_is_ours": bool(where) and os.path.realpath(where) == os.path.realpath(ours),
        "marketplace": marketplace_dir(),
        "agents": agent_list.listing(),
        "projects": len(route.projects()),
        "setup_done": has_marker(),
        "search_index": os.path.isfile(search.index_path()),
        # Orbit's background process (``host.py``): running, and on this build.
        "host": host.describe(),
    }


def run_status_cli(*, as_json: bool = False, out=None) -> int:
    out = out or sys.stdout
    result = status()
    if as_json:
        json.dump(result, out, ensure_ascii=False, indent=1)
        out.write("\n")
        return 0
    yes = lambda v: "yes" if v else "no"   # noqa: E731
    from orbital_plugin.core import agent_list
    lines = [f"orbit {result['version']}",
             f"On the login shell's path: {yes(result['on_login_path'])}",
             agent_list.text(result["agents"])]
    lines.append(f"Projects: {result['projects']}")
    lines.append(f"Search index: {yes(result['search_index'])}")
    from orbital_plugin import host
    lines.append(host.describe_text(result["host"]))
    print("\n".join(lines), file=out)
    return 0
