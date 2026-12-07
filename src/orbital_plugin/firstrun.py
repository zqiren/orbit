# SPDX-License-Identifier: GPL-3.0-or-later
"""``orbit first-run <name>``: the one command the pasted install prompt
has the agent run after the installer, given the agent's own name (any
agent: the name is matched leniently, ``agents.match``).

It does the work, then prints the facts an agent cannot find out by
itself, as plain text for the agent to act on (measured: an agent works out
the steps, not facts such as Codex's trust screen or that the running
session must reload; docs/evidence/one-paste-install/REPORT.md):

1. when Orbit can be plugged into the named agent, installs it there with
   the agent's own command (``core/install.py``); if that fails (a
   sandbox), it stops there and says to run it again outside the sandbox.
   An agent Orbit cannot be installed in, or one it does not know, skips
   this step;
2. imports what the setup page ticks by default (``setup/defaults.py``);
3. brings the search index up to date and scans;
4. prints (a) what was done, and for an agent Orbit is not installed in,
   that it is not and whether its sessions are read, (b) the agents Orbit
   can be installed in on this machine with the command for each once the
   user says yes, (c) a few lines on what the scan found, (d) the newest
   session from another agent with the command that prints its recap, and
   (e) what the user must do themselves;
5. opens Orbit's front door (``open_front_door``): the launcher appears (the
   mark on the desktop, with its panel); the dashboard where the system has
   no launcher or its page is not built. After an upgrade in place, a host
   still running the older build is replaced first, and its launcher starts
   again on this one.

The session running the command is never the newest or an unfinished one
(``adapter.current_session_id``). Nothing here names an agent.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone

from orbital_plugin.core import agents, hostos, paths

SEARCH_BUDGET_S = 30.0
UNFINISHED_SHOWN = 3
TITLE_MAX = 70


def _short(text: str | None, n: int = TITLE_MAX) -> str:
    t = " ".join((text or "").split())
    return t if len(t) <= n else t[:n - 1].rstrip() + "…"


def _ago(value: str | None, now: datetime) -> str:
    from orbital_plugin.cli import ago
    return ago(value, now)


def open_dashboard() -> bool:
    """``orbit view`` in a process of its own that outlives this one."""
    try:
        hostos.current().popen_new_session(
            [sys.executable, "-I", "-m", "orbital_plugin.cli", "view"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, close_fds=True)
        return True
    except OSError:
        return False


def open_launcher() -> bool:
    """``orbit launcher`` in a process of its own (``launcher.start_detached``)."""
    from orbital_plugin import launcher
    return launcher.start_detached()


def replace_older_host() -> bool:
    """A host of this state folder that runs another build (an upgrade in
    place: the installer replaced its files under it) is replaced first, as
    the next ``orbit view`` would (``host.ensure_running``): its window
    closes, and its launcher starts again on this build (``close`` with
    ``restart``, architecture §19). Nothing is started when no host runs.
    Whether one was replaced."""
    from orbital_plugin import host as orbit_host
    running = orbit_host.running()
    if running is None or running.current():
        return False
    try:
        orbit_host.ensure_running()
    except orbit_host.HostDidNotStart:
        return False
    return True


def open_front_door() -> str | None:
    """What a first run opens at the end: the launcher (the owner's call:
    the paste ends with it appearing), else the dashboard when this system
    has no launcher or the launcher's page is not in the built pages; a
    host of an older build is replaced first (``replace_older_host``).
    ``"launcher"``, ``"dashboard"``, or None when neither could start."""
    from orbital_plugin import launcher
    replace_older_host()
    if launcher.available() and open_launcher():
        return "launcher"
    return "dashboard" if open_dashboard() else None


def run(name: str, *, view: bool = True, now: datetime | None = None) -> tuple[int, dict]:
    """Do the first run for the agent called ``name``; ``(exit code, facts)``."""
    from orbital_plugin.core import install
    now = now or datetime.now(timezone.utc)
    adapter = agents.match(name)
    slug = adapter.slug if adapter is not None else " ".join((name or "").split())
    facts: dict = {"agent": slug, "program": install.program(),
                   "known": adapter is not None,
                   "name": adapter.name if adapter is not None else slug,
                   "reads": bool(adapter and adapter.reads),
                   "plugs": bool(adapter and adapter.plugs)}
    current = adapter.current_session_id() if adapter is not None else None
    facts["current_session"] = f"{slug}:{current}" if current else None

    # 1. Into this agent, where Orbit can be installed.
    facts["install"] = install.install_into(adapter) if facts["plugs"] else None
    if facts["install"] is not None and not facts["install"]["ok"]:
        return 1, facts

    # 2. The import the setup page does by default.
    from orbital_plugin.server import HTTPError
    from orbital_plugin.setup import defaults
    try:
        facts["import"] = defaults.import_defaults()
    except HTTPError as e:
        facts["import"] = {"error": str(e)}

    # 3. The search index, then the scan.
    try:
        from orbital_plugin.core import search
        facts["search"] = search.refresh(budget_seconds=SEARCH_BUDGET_S)
    except Exception as e:      # search is a bonus: the rest stands without it
        facts["search"] = {"error": type(e).__name__}
    from orbital_plugin.core.scan import scan
    result = scan(now=now)
    facts["scan"] = result

    # 4. The agents Orbit can be installed in, and the newest session of
    # another agent.
    from orbital_plugin.core import agent_list, route
    hidden = set(route.hidden_agents())
    kept = {a: v.get("kept", 0) for a, v in (result.get("sessions") or {}).items()}
    facts["agents"] = agent_list.listing(kept=kept)
    facts["others"] = []
    for e in facts["agents"]:
        if not e["plugs"] or e["slug"] == slug or e["slug"] in hidden:
            continue
        state = agents.get(e["slug"]).plugin_state(paths.scan_home()) or {}
        facts["others"].append({"agent": e["slug"], "name": e["name"],
                                "installed": bool(state.get("installed"))})
    newest = None
    for other_slug, item in (result.get("latest") or {}).items():
        if other_slug == slug or other_slug in hidden:
            continue
        if f"{other_slug}:{item['session_id']}" == facts["current_session"]:
            continue
        if newest is None or (item.get("at") or "") > (newest.get("at") or ""):
            newest = {**item, "agent": other_slug}
    facts["newest_other"] = newest
    facts["unfinished"] = [u for u in result.get("unfinished") or []
                           if f"{u['agent']}:{u['session_id']}" != facts["current_session"]]

    # 5. Orbit's front door.
    door = open_front_door() if view else None
    facts["front_door"] = door
    facts["dashboard"] = door == "dashboard"
    return 0, facts


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def render(facts: dict, *, now: datetime | None = None) -> str:
    """The text the agent reads and acts on."""
    from orbital_plugin.core.install import install_text
    now = now or datetime.now(timezone.utc)
    prog = facts.get("program") or "orbit"
    name = facts["name"]
    inside = facts.get("install") is not None
    if inside and not facts["install"]["ok"]:
        return install_text(facts["install"], prog=prog,
                            retry=f"{prog} first-run {_quote(facts['agent'])}")

    out = [f"Orbit first run, for {name}.", "", "Done:"]
    if inside:
        out.append(f"- Orbit is installed in {name}.")
    else:
        why = "Orbit cannot be installed in it" if facts.get("known") \
            else "Orbit does not know this agent"
        out.append(f"- Orbit is not installed inside {name} ({why}): Orbit's hooks, tools and "
                   "the \"continue\" shortcut do not work there.")
        if facts.get("reads"):
            out.append(f"- {name}'s sessions are read: they are in the dashboard and in search, "
                       "and an agent Orbit is installed in can continue them.")
        else:
            out.append(f"- Orbit does not read {name}'s sessions.")
    imp = facts.get("import") or {}
    if "error" in imp:
        out.append(f"- Projects were not imported: {imp['error']}")
    else:
        n = len(imp.get("created") or [])
        out.append(f"- {n} project{'s' if n != 1 else ''} imported: the folders the setup page "
                   "ticks by default. The user can untick any on the dashboard.")
    if facts.get("front_door") == "launcher":
        out.append("- Orbit's launcher appeared: the Orbit mark on the right edge of the screen "
                   "(or in the menu bar). A click on it lists every session, file and project "
                   "to continue or start from; it starts at login, and its right-click menu "
                   "opens the dashboard.")
    elif facts.get("dashboard"):
        out.append("- The dashboard is opening in its own window.")

    scan = facts.get("scan") or {}
    kept = {a: v.get("kept", 0) for a, v in (scan.get("sessions") or {}).items()}
    projects = [p for p in scan.get("projects") or [] if not p.get("minor")]
    small = len(scan.get("projects") or []) - len(projects)
    out += ["", "Found in past sessions:"]
    counts = [f"{kept[a]} {agents.name_of(a)}" for a in kept if kept[a]]
    n = len(projects)
    line = f"- {_and(counts) if counts else 'no'} sessions; {n} project{'s' if n != 1 else ''}"
    if small:
        line += f", and {small} small folder{'s' if small != 1 else ''} left unticked"
    out.append(line + ".")
    unfinished = facts.get("unfinished") or []
    if unfinished:
        out.append(f"- Didn't finish: {len(unfinished)}. Newest:")
        from orbital_plugin.cli import cause_label
        for u in unfinished[:UNFINISHED_SHOWN]:
            out.append(f"  - {agents.name_of(u['agent'])} · \"{_short(u.get('user_text'))}\" · "
                       f"{u.get('project_name')} · {cause_label(u)} · {_ago(u.get('at'), now)}")
    else:
        out.append("- Nothing left unfinished.")

    others = facts.get("others") or []
    if others:
        out += ["", ("Other agents on this machine. Ask the user once whether to add Orbit to "
                     "them too; if they say yes, run:") if inside else
                ("Agents on this machine Orbit can be installed in. Ask the user once whether "
                 "to add Orbit to them; if they say yes, run:")]
        for o in others:
            if o["installed"]:
                out.append(f"- {o['name']}: already installed")
            else:
                out.append(f"- {o['name']}: {prog} install {o['agent']}")

    newest = facts.get("newest_other")
    if newest:
        folder = newest.get("folder")
        where = f" · {_home(folder)}" if folder else ""
        out += ["", "Newest session from another agent (offer to continue it here):",
                f"- {agents.name_of(newest['agent'])} · \"{_short(newest.get('user_text'))}\""
                f"{where} · {_ago(newest.get('at'), now)}"]
        if folder:
            # --for: the receiving agent, when Orbit knows it.
            target = f" --for {facts['agent']}" if facts.get("known") else ""
            out.append(f"- Its recap, if the user says yes: {prog} recap --session "
                       f"{newest['agent']}:{newest['session_id']} --folder {_quote(folder)}"
                       + target)
            out.append("  Then say in two or three sentences where it stood and the next step; "
                       "do not start the work.")

    adapter = agents.get(facts["agent"]) if inside else None
    step = adapter.install.next_step if adapter and adapter.install else None
    out += ["", "For the user to do (tell them in their own language):"]
    if step:
        out.append(f"- {step}")
    if inside:
        # "then": after the step above; with no step it works from now on.
        out.append(f"- From {'then' if step else 'now'} on, in any folder with a past session, "
                   "the first message \"continue\" (or \"继续\") picks up the latest session "
                   "from any agent.")
    elif others:
        out.append("- The first message \"continue\" (or \"继续\") picks up the latest session "
                   f"only in an agent Orbit is installed in, not in {name}: open one of the "
                   "agents above (once Orbit is added to it) and type it there.")
    else:
        can = _and([a.name for a in agents.pluggable()])
        out.append("- The first message \"continue\" (or \"继续\") picks up the latest session "
                   f"only in an agent Orbit is installed in. None is on this machine; Orbit can "
                   f"be installed in {can}.")
    return "\n".join(out)


def _home(folder: str) -> str:
    home = os.path.expanduser("~")
    return "~" + folder[len(home):] if folder == home or folder.startswith(home + os.sep) \
        else folder


def _quote(folder: str) -> str:
    import shlex
    return shlex.quote(folder)


def run_cli(name: str, *, as_json: bool = False, view: bool = True, out=None) -> int:
    out = out or sys.stdout
    code, facts = run(name, view=view)
    if as_json:
        slim = {k: v for k, v in facts.items() if k != "scan"}
        json.dump(slim, out, ensure_ascii=False, indent=1, default=str)
        out.write("\n")
    else:
        print(render(facts), file=out)
    return code
