# SPDX-License-Identifier: GPL-3.0-or-later
"""``orbit``: the plugin's command line.

``orbit scan``: the projects on this machine and what was left
unfinished, from the sessions the agents already keep. ``--json`` prints the
same as one object.

``orbit setup``: choose the agents and import projects, in a native
window. ``orbit view``: the dashboard, with setup first when nothing is
set up. Both take ``--browser`` (print the address; serve when nothing
does). Both are clients of the host (``host.py``), which they start when it
is not running: ``orbit serve`` is the host in the foreground, ``orbit
quit`` stops it.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import unicodedata
from datetime import datetime, timezone

from orbital_plugin.core import agents

MAX_WIDTH = 100
MIN_WIDTH = 80   # narrower terminals wrap rather than lose a column

# The app's own words for a stop (web/src/i18n/strings.ts, leftOff.cause.*).
CAUSE_LABELS = {
    "usage_limit": "Usage limit",
    "model_unavailable": "Model not available",
    "network_auth": "Network or sign-in error",
    "interrupted": "Stopped",
    "no_reply": "No reply",
}


# --------------------------------------------------------------------------
# Display width (a CJK character takes two columns)
# --------------------------------------------------------------------------


def _char_width(ch: str) -> int:
    if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def cell_width(text: str) -> int:
    return sum(_char_width(ch) for ch in text)


def fit(text: str, width: int, *, right: bool = False) -> str:
    """``text`` cut to ``width`` columns (ending ``…`` when cut) and padded to
    exactly ``width``."""
    text = " ".join(text.split())
    if cell_width(text) > width:
        out, used = [], 0
        for ch in text:
            w = _char_width(ch)
            if used + w > width - 1:
                break
            out.append(ch)
            used += w
        text = "".join(out).rstrip() + "…"
    pad = " " * max(0, width - cell_width(text))
    return pad + text if right else text + pad


# --------------------------------------------------------------------------
# Times
# --------------------------------------------------------------------------


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def ago(value: str | None, now: datetime) -> str:
    at = _parse(value)
    if at is None:
        return ""
    seconds = (now - at).total_seconds()
    if seconds < 60:
        return "now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    if seconds < 7 * 86400:
        return f"{int(seconds // 86400)}d ago"
    local = at.astimezone()
    label = f"{local:%b} {local.day}"
    return label if local.year == now.astimezone().year else f"{label} {local.year}"


def cause_label(item: dict) -> str:
    label = CAUSE_LABELS.get(item["cause"], item["cause"])
    reset = _parse(item.get("resets_at"))
    if item["cause"] == "usage_limit" and reset is not None:
        label += f" · back at {reset.astimezone():%H:%M}"
    return label


# --------------------------------------------------------------------------
# The person's view
# --------------------------------------------------------------------------


def _home_relative(folder: str, home: str) -> str:
    prefix = home.rstrip("/") + "/"
    return "~/" + folder[len(prefix):] if folder.startswith(prefix) else folder


def _scan_agents() -> tuple[str, ...]:
    # Imported here, not at the top: ``orbit hook`` runs through this
    # module and must not load the scanner.
    from orbital_plugin.core.scan import AGENTS
    return AGENTS


def _counts(sessions: dict) -> str:
    return " · ".join(f"{agents.name_of(a)} {sessions[a]}" for a in _scan_agents() if sessions.get(a))


def render(result: dict, *, now: datetime, width: int = MAX_WIDTH) -> str:
    found = result["sessions"]
    projects = [p for p in result["projects"] if not p["minor"]]
    small = len(result["projects"]) - len(projects)
    # Every read agent with sessions; with none at all, each read agent's 0.
    named = [a for a in _scan_agents() if found[a]["found"]] or list(_scan_agents())
    lines = [
        " and ".join(f"{found[a]['found']} {agents.name_of(a)}" for a in named)
        + f" sessions · {len(projects)} projects · {result['seconds']:.1f} s",
    ]

    agent_w = max(cell_width(agents.name_of(a)) for a in named)
    when_w = 8
    if result["unfinished"]:
        lines += ["", "Didn't finish"]
        text_w = width - 2 - agent_w - 2 - 2 - when_w
        for item in result["unfinished"]:
            agent = agents.name_of(item["agent"])
            lines.append("  " + fit(agent, agent_w) + "  " + fit(item["user_text"] or "", text_w)
                         + "  " + fit(ago(item["at"], now), when_w, right=True))
            detail = f"{item['project_name']} · {cause_label(item)}"
            lines.append((" " * (2 + agent_w + 2) + fit(detail, text_w)).rstrip())

    if projects:
        lines += ["", "Projects"]
        # Two agents' counts ("<name> 123 · <name> 456") fit; the folder
        # takes what is left.
        name_w, counts_w = 20, 27
        folder_w = width - 2 - name_w - 2 - 2 - counts_w - 2 - when_w
        for p in projects:
            lines.append("  " + fit(p["name"], name_w) + "  "
                         + fit(_home_relative(p["folder"], result["home"]), folder_w) + "  "
                         + fit(_counts(p["sessions"]), counts_w) + "  "
                         + fit(ago(p["last_activity"], now), when_w, right=True))
        if small:
            # The app's import list words for its minor folders.
            noun = "folder" if small == 1 else "folders"
            lines.append(f"  {small} more {noun} with one or two conversations")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Installing, setup without the window, the check
# --------------------------------------------------------------------------

INIT_WORDS = {
    "already": "{folder} is already a project ({project}).",
    "not_here": "{folder} cannot be a project: home, Desktop, Documents, Downloads and "
                "temporary folders never are.",
    "created": "{folder} is now the project {project}. Its memory loads from the next session "
               "here; nothing is written into the folder until a round changes a file.",
}


def _setup_side(args) -> int:
    from orbital_plugin.core import install
    if args.command == "install":
        return install.run_install_cli(args.agent, as_json=args.json)
    if args.command == "status":
        return install.run_status_cli(as_json=args.json)
    if args.command == "agents":
        from orbital_plugin.core import agent_list
        return agent_list.run_cli(as_json=args.json)
    if args.command == "first-run":
        from orbital_plugin import firstrun
        return firstrun.run_cli(args.agent, as_json=args.json, view=not args.no_view)
    from orbital_plugin.core import paths
    if paths.app_overrides_mismatched():
        print("Set both ORBITAL_PLUGIN_APP_DATA and ORBITAL_PLUGIN_APP_PID_DIR, or neither.",
              file=sys.stderr)
        return 2
    from orbital_plugin.server import HTTPError
    from orbital_plugin.setup import defaults
    try:
        if args.command == "init":
            import os
            result = defaults.make_project(args.folder or os.getcwd())
        else:
            result = defaults.import_defaults()
    except HTTPError as e:
        print(f"Nothing was imported: {e}", file=sys.stderr)
        return 1
    if args.json:
        json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
        sys.stdout.write("\n")
    elif args.command == "init":
        key = "created" if result["created"] else result["reason"]
        text = INIT_WORDS.get(key, "{folder} was not imported: " + str(result["reason"]) + ".")
        print(text.format(folder=result["folder"], project=result["project"]))
    else:
        made = result["created"]
        print(f"{len(made)} project{'s' if len(made) != 1 else ''} imported "
              f"({result['offered']} offered, the ones the setup page ticks by default).")
        for p in made:
            print(f"  {p['name']}  {p['workspace']}")
    if args.command == "init":
        return 0 if result["created"] or result["reason"] == "already" else 1
    return 0


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None, *, now: datetime | None = None) -> int:
    # ---- the agent side (hooks.py, mcp_server.py, core/doctor.py) ---------
    # ``orbit hook <agent>`` is started by an agent at every event and has
    # a budget of a fraction of a second: straight to the hook, before
    # argparse. Its stdout belongs to the agent.
    given = sys.argv[1:] if argv is None else list(argv)
    if given[:1] == ["hook"]:
        from orbital_plugin.hooks import main as hook_main
        return hook_main(given[1:])
    if given[:1] == ["mcp"]:
        from orbital_plugin.mcp_server import main as mcp_main
        return mcp_main(given[1:])
    # ---- end of the agent side's fast path -----------------------------------
    parser = argparse.ArgumentParser(prog="orbit")
    from orbital_plugin import __version__
    parser.add_argument("--version", action="version", version=f"orbit {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    p_scan = commands.add_parser(
        "scan", help="list the projects and unfinished sessions on this machine")
    p_scan.add_argument("--json", action="store_true", help="print one JSON object")
    for name, text in (("view", "open the dashboard (runs setup first when nothing is set up)"),
                       ("setup", "choose your agents and import projects")):
        p = commands.add_parser(name, help=text)
        p.add_argument("--browser", action="store_true",
                       help="serve the pages and print the address instead of opening a window")
        if name == "setup":
            p.add_argument("--defaults", action="store_true",
                           help="no window: import what the setup page ticks by default")
            p.add_argument("--json", action="store_true", help="with --defaults: one JSON object")
    # ---- the host (host.py) -------------------------------------------------
    commands.add_parser("serve", help="run Orbit's background process in the foreground "
                                      "(what view and setup start when it is not running)")
    commands.add_parser("quit", help="stop Orbit's background process, its window and the launcher")
    # ---- the launcher (launcher.py) -----------------------------------------
    p_launcher = commands.add_parser(
        "launcher", help="the Orbit mark on the desktop (or in the menu bar) and its panel")
    p_launcher.add_argument("--make-app", metavar="FOLDER",
                            help="write Orbit.app, which starts the launcher, into FOLDER")
    # ---- installing and checking (core/install.py, firstrun.py) ------------
    p_install = commands.add_parser(
        "install", help="add the plugin to an agent with the agent's own command")
    p_install.add_argument("agent", help="the agent's id: " + ", ".join(agents.pluggable_slugs()))
    p_install.add_argument("--json", action="store_true", help="print one JSON object")
    p_first = commands.add_parser(
        "first-run", help="(run by an agent after the installer) install, import, scan, report")
    p_first.add_argument("agent", help="the calling agent's own name, any agent (Orbit is "
                         "installed into it when it can be: "
                         + ", ".join(agents.pluggable_slugs()) + ")")
    p_first.add_argument("--json", action="store_true", help="print one JSON object")
    p_first.add_argument("--no-view", action="store_true", help="do not open the dashboard")
    p_init = commands.add_parser("init", help="make this folder a project")
    p_init.add_argument("folder", nargs="?", help="the folder (default: this one)")
    p_init.add_argument("--json", action="store_true", help="print one JSON object")
    p_status = commands.add_parser(
        "status", help="is Orbit set up? (starts no agent)")
    p_status.add_argument("--json", action="store_true", help="print one JSON object")
    p_agents = commands.add_parser(
        "agents", help="the agents on this machine and what Orbit does with each")
    p_agents.add_argument("--json", action="store_true", help="print one JSON object")
    # ---- end of installing and checking --------------------------------------
    # ---- search and recap (core/search.py, core/recap.py) ------------------
    p_search = commands.add_parser("search", help="search every session of your projects")
    p_search.add_argument("words", nargs="+")
    p_search.add_argument("--folder", help="only this project folder")
    p_search.add_argument("--agent", action="append", help="only this agent (repeatable)")
    p_search.add_argument("--json", action="store_true", help="print one JSON object")
    p_search.add_argument("--refresh", action="store_true", help="update the index first")
    p_recap = commands.add_parser(
        "recap", help="show what \"continue\" would carry into a new session")
    p_recap.add_argument("--folder", help="the project folder (default: this one)")
    p_recap.add_argument("--session", help="a session's ref, <agent>:<id> (default: the newest)")
    p_recap.add_argument("--for", dest="for_agent", help="the agent that continues")
    p_recap.add_argument("--list", action="store_true", help="list this folder's sessions")
    p_recap.add_argument("--lang", default="en", choices=("en", "zh"), help="the notice's language")
    # ---- end of search and recap ------------------------------------------
    # ---- the agent side (hooks.py, mcp_server.py, core/doctor.py) ---------
    p_hook = commands.add_parser("hook", help="(run by an agent) one hook event, on stdin")
    p_hook.add_argument("agent", help="the calling agent's slug")
    p_mcp = commands.add_parser("mcp", help="(run by an agent) the tool server, on stdio")
    p_mcp.add_argument("agent", help="the calling agent's slug")
    p_doctor = commands.add_parser(
        "doctor", help="run each agent once in a scratch folder: do the hooks and tools answer?")
    p_doctor.add_argument("--agent", action="append", dest="agents",
                          help="only this agent (repeatable)")
    p_doctor.add_argument("--agent-args", nargs=2, action="append", metavar=("AGENT", "ARGS"),
                          default=[], help="extra arguments for one agent's run (testing)")
    p_doctor.add_argument("--timeout", type=float, default=180.0, help="seconds per agent")
    p_doctor.add_argument("--json", action="store_true", help="print one JSON object")
    # ---- end of the agent side ---------------------------------------------
    args = parser.parse_args(argv)

    if args.command in ("install", "status", "first-run", "init", "agents") or (
            args.command == "setup" and args.defaults):
        logging.basicConfig(level=logging.ERROR, format="%(message)s")
        return _setup_side(args)

    if args.command == "doctor":
        from orbital_plugin.core import doctor
        return doctor.run_cli(only=args.agents, extra=args.agent_args, timeout=args.timeout,
                              as_json=args.json)

    if args.command in ("search", "recap"):
        # Imported here: the other commands never load the index or the recap.
        logging.basicConfig(level=logging.ERROR, format="%(message)s")
        if args.command == "search":
            from orbital_plugin.core import search
            return search.run_cli(args.words, folder=args.folder, agent_slugs=args.agent,
                                  as_json=args.json, refresh_first=args.refresh)
        from orbital_plugin.core import recap
        return recap.run_cli(folder=args.folder, session=args.session, for_agent=args.for_agent,
                             list_only=args.list, lang=args.lang)

    if args.command in ("view", "setup"):
        # Imported here: the scan (and later the hooks) never load the server
        # or the window toolkit.
        from orbital_plugin.app import run
        logging.basicConfig(level=logging.ERROR, format="%(message)s")
        return run(args.command, browser=args.browser)

    if args.command == "launcher":
        # Imported here: nothing else loads the launcher or its windows.
        from orbital_plugin import launcher
        logging.basicConfig(level=logging.ERROR, format="%(message)s")
        if args.make_app:
            return launcher.run_make_app_cli(args.make_app)
        # what goes wrong in a weeks-long run is kept (trail.py: launcher.log)
        from orbital_plugin import trail
        trail.start("launcher")
        return launcher.run()

    if args.command in ("serve", "quit"):
        from orbital_plugin import host
        from orbital_plugin.core import paths
        logging.basicConfig(level=logging.ERROR, format="%(message)s")
        if args.command == "quit":
            return host.run_quit_cli()
        if paths.app_overrides_mismatched():
            print("Set both ORBITAL_PLUGIN_APP_DATA and ORBITAL_PLUGIN_APP_PID_DIR, or neither.",
                  file=sys.stderr)
            return 2
        # what goes wrong in a weeks-long run is kept (trail.py: host.log)
        from orbital_plugin import trail
        trail.start("host")
        return host.serve()

    # The lifted readers log a warning per unreadable file; a person running
    # the scan sees only real failures.
    logging.basicConfig(level=logging.ERROR, format="%(message)s")
    now = now or datetime.now(timezone.utc)
    from orbital_plugin.core.scan import scan
    result = scan(now=now)
    if args.json:
        json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    else:
        columns = shutil.get_terminal_size((MAX_WIDTH, 24)).columns
        print(render(result, now=now, width=max(MIN_WIDTH, min(MAX_WIDTH, columns))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
