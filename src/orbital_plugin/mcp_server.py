# SPDX-License-Identifier: GPL-3.0-or-later
"""``orbit mcp <agent slug>``: the tool server, over stdio, living as long
as the agent's session (architecture §1, §4).

Written by hand on the standard library: JSON-RPC 2.0, one message per
line, the methods ``initialize``, ``notifications/initialized``, ``ping``,
``tools/list``, ``tools/call`` (and ``notifications/cancelled``, which stops
a running dispatch). No dependency.

Three tools, in the project the server's folder belongs to (``route``). In a
folder in no project (``route.folder_only``) the reading tools only,
``search`` and ``continue`` on that folder's own sessions; a container or
temporary folder, or a session the Orbital app started, lists no tools:

* ``search``: the other builder's index (``core/search.py``); a refresh is
  started in a background thread when the server starts.
* ``continue``: the same recap as the "continue" shortcut (``core/recap.py``).
* ``dispatch``: the app's tool (``core/dispatch.py``); left out in a
  dispatched session.

A tool whose module is missing is not listed. Stdout is the protocol: the
real descriptor is kept for it and descriptor 1 (and ``sys.stdout``) are
pointed at stderr before anything else runs, so a stray print, a library's
warning or a child process can never corrupt the stream.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import threading

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SERVER_VERSION = "0.0.1"
# The tool server's name: the plugin's (``package.PLUGIN_NAME``), not the
# Orbital app's own server, which is called ``orbital``.
SERVER_NAME = "orbit"
REFRESH_BUDGET_S = 20.0
# ``orbit doctor``: the folder the server writes its marker to.
DOCTOR_ENV = "ORBITAL_PLUGIN_DOCTOR"

# MCP tool annotations: search and continue only read.
READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}

SEARCH_DESCRIPTION = (
    "Search the words the user and the agents said in every session of every agent on this "
    "machine (tool output and the text Orbit and the Orbital app inject left out). Returns "
    "the matching "
    "sessions with a snippet each, files agents created or edited, and projects. Use it when "
    "the user refers to something said or done in another session.")
CONTINUE_DESCRIPTION = (
    "The recap of the latest session in this project from any agent (or of the session named "
    "by `session`, as `<agent>:<session id>`), to continue its work here: where it stood and "
    "the path of its whole log. Use it when the user asks to pick up earlier work. With `list`, "
    "the sessions of this project and of every other project to pick from; show that text as "
    "it is.")


def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


class Server:
    def __init__(self, slug: str, out, *, folder: str | None = None):
        from orbital_plugin.core import agents, app_session, route
        from orbital_plugin.core.dispatch import is_dispatched
        self.slug = slug
        self.out = out
        # The tool server is part of Orbit inside an agent: an agent Orbit
        # does not plug into gets the server with no project, as an unknown one.
        adapter = agents.get(slug)
        self.adapter = adapter if adapter is not None and adapter.plugs else None
        # An agent that starts its tool servers elsewhere (the home folder)
        # may say the session's folder another way (``tool_server_folder``);
        # it is asked again at each call (``_follow_folder``), since such an
        # agent may start the server before any session exists.
        self._fixed = folder is not None
        self.folder = folder or self._agent_folder() or os.getcwd()
        # A session the Orbital app started gets no tools (the app gives it
        # its own): as if the folder were in no project.
        self.app_started = app_session.started_by_app(self.adapter)
        self.hidden = route.hidden_agents()
        self.dispatched = is_dispatched()
        self._lock = threading.Lock()
        self._calls: dict = {}
        self._place(self.folder)

    def _place(self, folder: str) -> None:
        """The project (or the folder's stand-in), dispatch targets and
        runner for ``folder``."""
        from orbital_plugin.core import route
        from orbital_plugin.core.dispatch import Runner, targets
        self.folder = folder
        self.project = (route.route(folder) or route.folder_only(folder)) \
            if self.adapter is not None and not self.app_started else None
        if self.slug in self.hidden:
            self.project = None
        # Dispatch works in a project only: it records what the other agent
        # changed in the project's memory.
        in_project = self.project is not None and self.project.is_project
        self.targets = targets(self.slug, self.hidden) if in_project else []
        self.runner = Runner(self.slug, self.project.workspace) if in_project else None

    def _agent_folder(self) -> str | None:
        """What the adapter says the session's folder is; None when it says
        nothing (the default for every agent) or fails."""
        if self.adapter is None:
            return None
        try:
            folder = self.adapter.tool_server_folder()
        except Exception:
            return None
        return folder if isinstance(folder, str) and os.path.isabs(folder) else None

    def _follow_folder(self) -> None:
        """At a tool call: move to the folder the adapter names now, when it
        names one and it differs (the start-up folder stays otherwise)."""
        if self._fixed:
            return
        folder = self._agent_folder()
        if folder and folder != self.folder:
            self._place(folder)

    @property
    def session_id(self) -> str | None:
        """The asking session's native id: what the agent tells its tool
        server, else the latest start of this agent in this project."""
        sid = self.adapter.tool_server_session_id() if self.adapter is not None else None
        if sid or self.project is None:
            return sid
        from orbital_plugin.core import route
        return route.last_session_start(self.slug, self.project.workspace)

    # ---- the wire ----------------------------------------------------------

    def send(self, msg: dict) -> None:
        data = (json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        with self._lock:
            self.out.write(data)
            self.out.flush()

    def reply(self, mid, result=None, error=None) -> None:
        msg = {"jsonrpc": "2.0", "id": mid}
        if error is not None:
            msg["error"] = error
        else:
            msg["result"] = result if result is not None else {}
        self.send(msg)

    # ---- methods -----------------------------------------------------------

    def tools(self) -> list[dict]:
        if self.project is None:
            return []
        out = []
        if _has("orbital_plugin.core.search"):
            out.append({"name": "search", "description": SEARCH_DESCRIPTION,
                        "annotations": READ_ONLY, "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Words to find; \"quoted words\" "
                              "as a phrase."},
                    "project_only": {"type": "boolean", "default": False,
                                     "description": "true: only this project's sessions."},
                    "agents": {"type": "array", "items": {"type": "string"},
                               "description": "Only these agents' sessions (their ids)."},
                    "limit": {"type": "integer", "default": 10, "minimum": 1, "maximum": 50},
                },
                "required": ["query"]}})
        if _has("orbital_plugin.core.recap"):
            out.append({"name": "continue", "description": CONTINUE_DESCRIPTION,
                        "annotations": READ_ONLY, "inputSchema": {
                "type": "object",
                "properties": {
                    "session": {"type": "string", "description":
                                "A session as `<agent>:<session id>` (any project), or a number "
                                "from the last list; leave out for the latest here."},
                    "list": {"type": "boolean", "default": False, "description":
                             "true: the list of sessions to pick from, this project's first, "
                             "then every other project's."},
                    "more": {"type": "boolean", "default": False,
                             "description": "With list: the next page."},
                    "words": {"type": "string",
                              "description": "With list: only sessions that mention these words."},
                }}})
        if not self.dispatched and self.targets:
            from orbital_plugin.core.dispatch import tool_schema
            out.append({**tool_schema(self.slug, self.targets), "annotations": {
                "readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}})
        return out

    def handle(self, msg: dict) -> None:
        method = msg.get("method")
        mid = msg.get("id")
        is_request = "id" in msg and mid is not None
        if method == "initialize":
            params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
            asked = params.get("protocolVersion")
            version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            self._doctor_marker("initialize")
            self.reply(mid, {"protocolVersion": version,
                             "capabilities": {"tools": {"listChanged": False}},
                             "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}})
        elif method == "ping":
            self.reply(mid, {})
        elif method == "tools/list":
            tools = self.tools()
            self._doctor_marker("tools_list", tools=[t["name"] for t in tools])
            self.reply(mid, {"tools": tools})
        elif method == "tools/call":
            threading.Thread(target=self._call, args=(msg,), daemon=True).start()
        elif method == "notifications/cancelled":
            params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
            if self.runner is not None:
                self.runner.cancel(params.get("requestId"))
        elif method in ("notifications/initialized",) or not is_request:
            pass
        else:
            self.reply(mid, error={"code": -32601, "message": f"no method {method!r}"})

    def _call(self, msg: dict) -> None:
        mid = msg.get("id")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        name = params.get("name")
        args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            self._follow_folder()
        except Exception:
            pass
        listed = {t["name"] for t in self.tools()}
        if name not in listed:
            self.reply(mid, error={"code": -32602, "message": f"no tool {name!r}"})
            return
        try:
            if name == "search":
                text, is_error = self._search(args)
            elif name == "continue":
                text, is_error = self._continue(args)
            else:
                text, is_error = self._dispatch(args, mid)
        except Exception as e:   # noqa: BLE001 - a tool failure is the tool's answer
            text, is_error = f"Orbit could not run {name}: {type(e).__name__}", True
        self.reply(mid, {"content": [{"type": "text", "text": text}], "isError": is_error})

    # ---- the tools -----------------------------------------------------------

    def _search(self, args: dict) -> tuple[str, bool]:
        from orbital_plugin.core import events, search
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            return "Give the words to search for in `query`.", True
        limit = args.get("limit") if isinstance(args.get("limit"), int) else 10
        agents_in = [a for a in args.get("agents") or [] if isinstance(a, str)] or None
        workspace = self.project.workspace if args.get("project_only") else None
        found = search.search(query, workspace=workspace, agents=agents_in,
                              limit=max(1, min(limit, 50)))
        n = len(found.get("sessions") or [])
        events.log("search", agent=self.slug, workspace=self.project.workspace, results=n,
                   **self._project_field())
        return json.dumps(found, ensure_ascii=False, indent=1), False

    def _continue(self, args: dict) -> tuple[str, bool]:
        from orbital_plugin.core import events, recap
        raw = args.get("session")
        ref = str(raw).strip() if isinstance(raw, (str, int)) and str(raw).strip() else None
        hidden = tuple(self.hidden)
        commands = self.adapter.continue_commands or ("/continue",)
        if args.get("list") or args.get("more") or (isinstance(args.get("words"), str)
                                                    and args["words"].strip() and not ref):
            words = args.get("words") if isinstance(args.get("words"), str) else None
            listing, text = recap.list_text(self.project.workspace, project=self.project.name,
                                            agent=self.slug, command=commands[0],
                                            session=self.session_id, hidden=hidden,
                                            more=bool(args.get("more")), words=words,
                                            folder=self.folder,
                                            here_is_project=self.project.is_project)
            events.log("continue_list", agent=self.slug, workspace=self.project.workspace,
                       page=listing.page, items=len(listing.items), words=bool(listing.words),
                       via="tool", **self._project_field())
            return text, False
        if ref is not None and (ref.isdigit() or recap.parse_ref(ref) is not None):
            session = recap.resolve_pick(ref, self.project.workspace, agent=self.slug,
                                         hidden=hidden, folder=self.folder)
            if session is not None and (session.workspace or ref.isdigit()):
                return self._continue_from(session)
            if session is None:
                return ("No such session." if not ref.isdigit()
                        else "No such number in the last list."), True
        if hasattr(recap, "pick_and_build"):
            session, text = recap.pick_and_build(self.project.workspace, for_agent=self.slug,
                                                 ref=ref, not_session=self.session_id,
                                                 hidden=hidden, folder=self.folder)
        else:
            session = recap.pick(self.project.workspace, ref=ref, not_session=self.session_id,
                                 hidden=hidden, folder=self.folder)
            text = recap.build(session, for_agent=self.slug) if session else ""
        if session is None:
            return ("No such session in this project." if ref else
                    "There is no earlier session in this project to continue."), ref is not None
        if not text:
            return "That session has nothing to carry over.", False
        source = {"agent": session.agent, "session": session.ref}
        if getattr(session, "folder", None):
            source["workspace"] = session.folder    # it ran below the project's folder
        events.log("continue", workspace=self.project.workspace, via="tool",
                   **self._project_field(),
                   **{"from": source,
                      "to": {"agent": self.slug,
                             "session": f"{self.slug}:{self.session_id}" if self.session_id
                             else None}})
        return self._notice(session) + "\n\n" + text, False

    def _project_field(self) -> dict:
        """``project: false`` on event-log lines in a folder in no project."""
        return {} if self.project.is_project else {"project": False}

    def _notice(self, session) -> str:
        from orbital_plugin.core import recap
        from orbital_plugin.hooks import not_a_project_tail
        line = recap.notice(session)
        return line if self.project.is_project else f"{line} · {not_a_project_tail(self.adapter)}"

    def _continue_from(self, session) -> tuple[str, bool]:
        """The recap of a session picked from the list (any project)."""
        from orbital_plugin.core import events, recap
        text = recap.build(session, for_agent=self.slug)
        recap.forget_list(self.slug, self.project.workspace)
        if not text:
            return "That session has nothing to carry over.", False
        events.log("continue", workspace=self.project.workspace, via="tool",
                   **self._project_field(),
                   **{"from": {"agent": session.agent, "session": session.ref,
                               "workspace": (getattr(session, "folder", None) or session.workspace
                                             or self.project.workspace)},
                      "to": {"agent": self.slug,
                             "session": f"{self.slug}:{self.session_id}" if self.session_id
                             else None}})
        return self._notice(session) + "\n\n" + text, False

    def _dispatch(self, args: dict, mid) -> tuple[str, bool]:
        from orbital_plugin.core import events, record
        result = self.runner.run(args.get("agent"), args.get("task"), bool(args.get("fresh")),
                                 key=mid, allowed=self.targets)
        events.log("dispatch", workspace=self.project.workspace, fresh=bool(args.get("fresh")),
                   ok=bool(result.get("ok")), seconds=result.get("seconds"),
                   **{"from": {"agent": self.slug,
                               "session": f"{self.slug}:{self.session_id}" if self.session_id
                               else None},
                      "to": {"agent": result.get("agent"), "session": result.get("session")}})
        if result.get("changed"):
            record.note_dispatched_changes(self.project.workspace, result["agent"],
                                           result["changed"])
        if "error" in result:
            return result["error"], True
        from orbital_plugin.core import agents
        head = f"{agents.name_of(result['agent'])} answered"
        if result.get("changed"):
            head += " (files changed: " + ", ".join(result["changed"][:20]) + ")"
        if not result.get("ok"):
            head = f"{agents.name_of(result['agent'])} stopped with an error"
        return head + ":\n\n" + (result.get("answer") or "(no answer)"), not result.get("ok")

    # ---- doctor ------------------------------------------------------------

    def _doctor_marker(self, what: str, **extra) -> None:
        folder = os.environ.get(DOCTOR_ENV)
        if not folder or not os.path.isdir(folder):
            return
        try:
            # The names (never the values) of the agent's variables the
            # server was given, to learn what the agent tells a tool server.
            names = sorted(k for k in os.environ
                           if k.upper().startswith(_agent_env_prefixes()))
            with open(os.path.join(folder, f"mcp-{self.slug}-{what}.json"), "w",
                      encoding="utf-8") as fh:
                json.dump({"agent": self.slug, "what": what, "pid": os.getpid(),
                           "app_started": self.app_started,
                           "cwd": os.getcwd() == self.folder, "env_names": names,
                           "env_id_hashes": {k: hashlib.sha1(v.encode()).hexdigest()[:8]
                                             for k, v in os.environ.items()
                                             if k.upper().endswith(("SESSION_ID", "THREAD_ID"))},
                           **extra}, fh)
        except OSError:
            pass


def _agent_env_prefixes() -> tuple[str, ...]:
    from orbital_plugin.core import agents
    return tuple(a.slug.split("-")[0].upper() for a in agents.ALL) + ("ORBITAL", "MCP")


def _refresh_search() -> None:
    try:
        from orbital_plugin.core import search
        search.refresh(budget_seconds=REFRESH_BUDGET_S)
    except Exception:
        pass


def serve(slug: str, inp, out, *, folder: str | None = None, refresh: bool = True) -> int:
    """Read messages from ``inp`` (binary, one JSON object per line) until it
    closes; answers go to ``out`` (binary)."""
    server = Server(slug, out, folder=folder)
    if refresh and server.project is not None and _has("orbital_plugin.core.search"):
        threading.Thread(target=_refresh_search, daemon=True).start()
    for raw in inp:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            server.send({"jsonrpc": "2.0", "id": None,
                         "error": {"code": -32700, "message": "parse error"}})
            continue
        batch = msg if isinstance(msg, list) else [msg]
        for m in batch:
            if not isinstance(m, dict):
                continue
            try:
                server.handle(m)
            except Exception:
                if m.get("id") is not None:
                    server.reply(m.get("id"), error={"code": -32603, "message": "internal error"})
    return 0


def main(argv: list[str]) -> int:
    slug = argv[0] if argv else ""
    # Keep the real stdout for the protocol; everything else that writes to
    # descriptor 1 or sys.stdout lands on stderr.
    proto = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    import logging
    logging.basicConfig(level=logging.ERROR, stream=sys.stderr, format="%(message)s")
    return serve(slug, sys.stdin.buffer, proto)
