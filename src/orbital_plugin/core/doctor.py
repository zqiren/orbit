# SPDX-License-Identifier: GPL-3.0-or-later
"""``orbit doctor``: run each agent headless once in a scratch folder and
report whether its start hook fired and its tool server answered
(architecture §5). This is how an install Codex has not approved yet is
caught: Codex skips unreviewed hooks without a word.

Safe by construction:

* it only ever reads the agents' configuration; it installs, approves and
  changes nothing (no agent config, no plugin, no trust record);
* the agent runs in a fresh folder under the plugin's state folder, which
  is in no project, so the plugin loads and records nothing there; the hook
  and the tool server only drop a marker file in a second fresh folder
  (``ORBITAL_PLUGIN_DOCTOR``), names and shapes only;
* the prompt is one small question; both folders are removed afterwards.

What it cannot avoid: the agent itself writes its own transcript of the
doctor's run into its own session store, as it does for any run.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from orbital_plugin.core import agents, paths

DOCTOR_ENV = "ORBITAL_PLUGIN_DOCTOR"
PROMPT = "Reply with the single word OK."
DOCTOR_DIR = "doctor"


def _with_extra(argv: tuple[str, ...], extra: list[str]) -> list[str]:
    """``extra`` placed before the ``--`` that ends the options."""
    out = list(argv)
    if not extra:
        return out
    at = out.index("--") if "--" in out else len(out) - 1
    return out[:at] + list(extra) + out[at:]


def check(adapter, *, extra: list[str] | None = None, timeout: float = 180.0) -> dict:
    from orbital_plugin.core.dispatch import DISPATCHED_ENV, resolve_argv
    result = {"agent": adapter.slug, "name": adapter.name, "ran": False,
              "start_hook": False, "prompt_hook": False, "end_hook": False,
              "tool_server": False, "tools_listed": None, "answer_ok": False,
              "installed_package": None, "seconds": None, "note": None}
    try:
        result["installed_package"] = adapter.installed_package()
    except OSError:
        pass
    launch = adapter.dispatch_command(PROMPT)
    argv = resolve_argv(adapter, launch.argv) if launch is not None else None
    if not argv:
        result["note"] = "not found on this machine, or it cannot run headless"
        return result
    base = os.path.join(paths.state_dir(), DOCTOR_DIR)
    os.makedirs(base, exist_ok=True)
    work = tempfile.mkdtemp(prefix="run-", dir=base)
    markers = tempfile.mkdtemp(prefix="markers-", dir=base)
    env = {k: v for k, v in os.environ.items() if k != DISPATCHED_ENV}
    env[DOCTOR_ENV] = markers
    started = time.monotonic()
    try:
        try:
            proc = subprocess.run(_with_extra(tuple(argv), extra or []), cwd=work,
                                  stdin=subprocess.DEVNULL, capture_output=True,
                                  timeout=timeout, env=env)
            result["ran"] = True
            answer, _sid, ok = adapter.read_headless_output(proc.stdout.decode("utf-8", "replace"))
            result["answer_ok"] = bool(ok) and proc.returncode == 0 and "OK" in answer.upper()
            result["exit_code"] = proc.returncode
        except subprocess.TimeoutExpired:
            result["note"] = f"did not finish in {int(timeout)} s"
        except OSError as e:
            result["note"] = f"could not start: {type(e).__name__}"
        result["seconds"] = round(time.monotonic() - started, 1)
        names = set(os.listdir(markers))
        result["start_hook"] = f"hook-{adapter.slug}-session_start.json" in names
        result["prompt_hook"] = f"hook-{adapter.slug}-prompt.json" in names
        result["end_hook"] = f"hook-{adapter.slug}-round_end.json" in names
        result["tool_server"] = f"mcp-{adapter.slug}-initialize.json" in names
        tl = os.path.join(markers, f"mcp-{adapter.slug}-tools_list.json")
        if os.path.isfile(tl):
            try:
                with open(tl, encoding="utf-8") as fh:
                    result["tools_listed"] = len(json.load(fh).get("tools") or [])
            except (OSError, ValueError, AttributeError):
                result["tools_listed"] = 0
        result["markers"] = sorted(names)
        if result["ran"] and not result["start_hook"]:
            approval = adapter.install.approval if adapter.install else None
            result["note"] = ("the start hook did not run"
                              + (f": {approval}" if approval else
                                 ": the plugin is not installed or not enabled"))
        elif result["ran"] and not result["tool_server"]:
            result["note"] = "the tool server did not start"
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(markers, ignore_errors=True)
    return result


def run_cli(*, only: list[str] | None = None, extra: list[list[str]] | None = None,
            timeout: float = 180.0, as_json: bool = False, out=None) -> int:
    import shlex
    out = out or sys.stdout
    extra_by = {}
    for slug, args in extra or []:
        extra_by.setdefault(slug, []).extend(shlex.split(args))
    results = []
    # Orbit installed inside the agent is what is checked; ``check`` says so
    # when the agent cannot also run headless.
    for a in agents.pluggable():
        if only and a.slug not in only:
            continue
        results.append(check(a, extra=extra_by.get(a.slug), timeout=timeout))
    if as_json:
        json.dump({"agents": results}, out, indent=2)
        out.write("\n")
    else:
        for r in results:
            mark = lambda ok: "yes" if ok else "no"   # noqa: E731
            print(f"{r['name']}", file=out)
            print(f"  ran headless       {mark(r['ran'])}"
                  + (f" ({r['seconds']} s)" if r['seconds'] is not None else ""), file=out)
            print(f"  start hook fired   {mark(r['start_hook'])}", file=out)
            print(f"  tool server        {mark(r['tool_server'])}", file=out)
            print(f"  package installed  {r['installed_package'] or 'not found'}", file=out)
            if r["note"]:
                print(f"  note: {r['note']}", file=out)
    healthy = all(r["start_hook"] and r["tool_server"] for r in results) and bool(results)
    return 0 if healthy else 1
