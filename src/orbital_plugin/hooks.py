# SPDX-License-Identifier: GPL-3.0-or-later
"""``orbit hook <agent slug>``: the one entry for every agent and every
event (architecture §1, §3, §4).

The agent starts it with its hook input as JSON on stdin; the agent's
dialect (``agents.for_hook(slug)``) turns that into one neutral event and
renders the neutral answer back. The registered line is the adapter's
``install.hook_command`` (``orbit hook <slug>``) for all three events; it
never changes between releases, because Codex ties its trust to the hook's
text.

* session start: route, finish a pending record, load;
* the user's message: the "continue" shortcut, on the session's first
  message only;
* the end of a round: the record step.

Rules (§3): it reads a handful of small files and exits; it never scans and
never waits on another process (the one exception is a single ``git`` call
to place a worktree, ``core/route.py``). If anything at all goes wrong it
prints the agent's "do nothing" answer and exits 0, so the session goes on
as if the plugin were not installed; a watchdog does the same if it ever
runs long. A session the Orbital app started gets nothing at all
(``core/app_session.py``), and so does a call another agent made through an
agent's registered hook (Cursor or Devin running Claude Code's): the
agent's dialect does not take it as an event (``core/agents/claude_code.py``
``fired_by_another_agent``).

A folder in no project (``route.folder_only``) gets the reading side only:
the "continue" shortcut and ``/continue``'s list, on that folder's own
sessions, with a notice that the folder is not a project yet and the
command that makes it one (``adapter.init_commands``). No load, no record
step, nothing written to the registry or into the folder; the session
start is noted in the plugin's state folder only, so the tool server can
tell its own session from the others.

It must not import the scanner, the token reader, the server, the window or
the search index.
"""

from __future__ import annotations

import os
import sys

# The hook gives up (answering "do nothing") after this long. Well under the
# timeout the packages register, so the agent never waits on it.
WATCHDOG_S = 10.0
# ``orbit doctor`` sets this to a folder: the hook writes a marker there
# for each event it sees, whatever the route (core/doctor.py).
DOCTOR_ENV = "ORBITAL_PLUGIN_DOCTOR"
LOG_FILE = "hooks.log"

CONTINUE_WORDS = ("continue", "继续")
_TRAILING = ".!。！"

# A recap over what the agent lets the prompt hook add is rebuilt smaller,
# so the plugin, not the agent, chooses what is left out: first at the full
# budget less what was over and REBUILD_SLACK more (as much as fits is
# kept), then at 8,000 bytes, halving down to REBUILD_FLOOR.
REBUILD_SLACK = 200
REBUILD_FIRST = 8_000
REBUILD_FLOOR = 1_000


def _write(text: str) -> None:
    if text:
        os.write(1, text.encode("utf-8"))


def _log_error(slug: str, exc: BaseException) -> None:
    """One line in ``<state>/hooks.log``: the exception's type and where it
    was raised, never its message (it may quote a session)."""
    try:
        import traceback
        from datetime import datetime, timezone

        from orbital_plugin.core import paths
        tb = traceback.extract_tb(exc.__traceback__)
        where = f"{os.path.basename(tb[-1].filename)}:{tb[-1].lineno}" if tb else "?"
        line = (f"{datetime.now(timezone.utc).isoformat()} {slug} "
                f"{type(exc).__name__} at {where}\n")
        state = paths.state_dir()
        os.makedirs(state, exist_ok=True)
        with open(os.path.join(state, LOG_FILE), "a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception:
        pass


def _watchdog(nothing: str) -> None:
    try:
        from orbital_plugin.core import hostos

        def fire():
            _write(nothing)
            os._exit(0)
        # None on Windows (core/hostos): the agent's own hook timeout still applies.
        hostos.current().start_watchdog(WATCHDOG_S, fire)
    except (ImportError, AttributeError, ValueError, OSError):
        pass


def _doctor_marker(event, app_started: bool = False) -> None:
    folder = os.environ.get(DOCTOR_ENV)
    if not folder or not os.path.isdir(folder):
        return
    import json
    from orbital_plugin.core import agents
    prefixes = tuple(a.slug.split("-")[0].upper() for a in agents.ALL) + ("ORBITAL",)
    path = os.path.join(folder, f"hook-{event.agent}-{event.kind}.json")
    # Names and shapes only, never values: what the agent tells a hook.
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"agent": event.agent, "kind": event.kind, "pid": os.getpid(),
                   "app_started": bool(app_started),
                   "folder_given": bool(event.folder),
                   "transcript_given": bool(event.transcript_path),
                   "keys": sorted(event.raw),
                   "permission_mode": event.raw.get("permission_mode")
                   if isinstance(event.raw.get("permission_mode"), str) else None,
                   "env_names": sorted(k for k in os.environ if k.upper().startswith(prefixes)),
                   "session_hash": _short_hash(event.session_id),
                   "env_id_hashes": {k: _short_hash(v) for k, v in os.environ.items()
                                     if k.upper().endswith(("SESSION_ID", "THREAD_ID"))}},
                  fh)


def _short_hash(value) -> str | None:
    import hashlib
    return hashlib.sha1(value.encode()).hexdigest()[:8] if isinstance(value, str) and value else None


def continue_request(prompt: str | None) -> tuple[bool, str | None, str]:
    """``(is the shortcut, session ref or None, language)`` for a message:
    the single word "continue" (or "继续"), optionally followed by one
    session ref ``<agent slug>:<native id>``. Anything else ("continue with
    the tests") is not the shortcut."""
    words = (prompt or "").split()
    if not words or len(words) > 2:
        return False, None, "en"
    word = words[0].rstrip(_TRAILING).lower()
    if word not in CONTINUE_WORDS:
        return False, None, "en"
    lang = "zh" if word == "继续" else "en"
    if len(words) == 1:
        return True, None, lang
    from orbital_plugin.core import agents
    slug, sep, native = words[1].rstrip(_TRAILING).partition(":")
    if not sep or not native or agents.get(slug) is None:
        return False, None, lang
    return True, f"{slug}:{native}", lang


# --------------------------------------------------------------------------
# The three events
# --------------------------------------------------------------------------


def _session_start(adapter, event, project):
    from orbital_plugin.core import agents, events, load, record
    from orbital_plugin.core.dispatch import is_dispatched
    try:
        record.finish_pending(project.workspace)
    except Exception as e:      # never lose the load over it
        _log_error(adapter.slug, e)
    try:
        from orbital_plugin.core import route
        route.note_session_start(adapter.slug, project.workspace, event.session_id)
    except OSError as e:
        _log_error(adapter.slug, e)
    if event.start_source == "resume":
        return agents.NOTHING   # the earlier load is already in the conversation
    if adapter.load_event != agents.SESSION_START:
        return agents.NOTHING
    return _load(adapter, event, project, dispatched=is_dispatched())


def _load(adapter, event, project, *, dispatched: bool):
    import importlib.util

    from orbital_plugin.core import agents, events, load, route
    from orbital_plugin.core.dispatch import targets
    hidden = route.hidden_agents()
    # This agent and the ones it can hand work to (the app's "enabled
    # sub-agents": the seat note and the peers' notes), in the fixed order.
    team = set(targets(adapter.slug, hidden)) | {adapter.slug}
    enabled = [a.slug for a in agents.known() if a.slug in team]
    tools = adapter.install is not None and adapter.install.tool_server is not None
    loaded = load.build(project.workspace, project.name, adapter.slug, enabled=enabled,
                        tools=tools, dispatched=dispatched,
                        limit=adapter.context_limit_for(adapter.load_event),
                        measure=adapter.context_size,
                        continue_available=importlib.util.find_spec(
                            "orbital_plugin.core.recap") is not None)
    events.log("load", agent=adapter.slug, session=f"{adapter.slug}:{event.session_id or ''}",
               workspace=project.workspace, chars=loaded.chars, memory=loaded.memory,
               trimmed=loaded.trimmed, **loaded.counts)
    return agents.AddContext(loaded.text, loaded.notice)


def list_request(prompt: str | None, commands) -> tuple[bool, str | None, str] | None:
    """``(more, words, language)`` when the message is ``/continue``'s list
    command in one of the agent's typed forms (``/continue``, ``/continue
    more``, ``/continue <words>``), else None."""
    words = (prompt or "").split()
    if not words or not commands or words[0].lower() not in {c.lower() for c in commands}:
        return None
    rest = words[1:]
    lang = "zh" if any(_is_cjk(w) for w in rest) else "en"
    if [w.lower() for w in rest] in (["more"], ["更多"]):
        return True, None, lang
    return False, " ".join(rest) or None, lang


def _is_cjk(word: str) -> bool:
    return any("一" <= ch <= "鿿" for ch in word)


def pick_request(prompt: str | None) -> str | None:
    """The answer to a list: one number, or one ``<agent slug>:<id>`` of a
    known agent; else None."""
    words = (prompt or "").split()
    if len(words) != 1:
        return None
    word = words[0].rstrip(_TRAILING)
    if word.isdigit():
        return word
    from orbital_plugin.core import agents
    slug, sep, native = word.partition(":")
    return word if sep and native and agents.get(slug) is not None else None


# The notice in a folder in no project: not a project yet, and the command
# that makes it one. ``tail`` follows another notice; ``alone`` stands by
# itself.
NOT_A_PROJECT = {"en": {"tail": "not an Orbit project yet", "alone": "Orbit · not a project yet"},
                 "zh": {"tail": "还不是 Orbit 项目", "alone": "Orbit · 还不是项目"}}


def not_a_project_tail(adapter, lang: str = "en", *, alone: bool = False) -> str:
    words = NOT_A_PROJECT.get(lang, NOT_A_PROJECT["en"])["alone" if alone else "tail"]
    command = adapter.init_commands[0] if adapter.init_commands else ""
    return f"{words} · {command}" if command else words


def _with_tail(notice: str | None, adapter, project, lang: str = "en") -> str | None:
    """The notice, with the not-a-project tail in a folder in no project."""
    if getattr(project, "is_project", True):
        return notice
    if notice:
        return f"{notice} · {not_a_project_tail(adapter, lang)}"
    return not_a_project_tail(adapter, lang, alone=True)


def _project_field(project) -> dict:
    """What an event-log line says about the folder: ``project: false`` in a
    folder in no project, so a count of projects' events can leave it out."""
    return {} if getattr(project, "is_project", True) else {"project": False}


# What the model is told with the list and with a pick from it (context the
# user does not see).
LIST_LEAD = ("Orbit's list of sessions to continue. Show it to the user exactly as it is, "
             "then wait for their answer. Do not call the continue tool for it.\n\n")
PICK_LEAD = ("The user picked this session from Orbit's list; its recap follows. Do not "
             "call the continue tool for it.\n\n")


def _list_or_pick(adapter, event, project, recap):
    """``/continue``'s list, or the answer to the list shown last in this
    session; None when the message is neither (an open list is then
    forgotten)."""
    from orbital_plugin.core import agents, events, route
    hidden = tuple(route.hidden_agents())
    req = list_request(event.prompt, adapter.continue_commands)
    if req is not None:
        more, words, lang = req
        listing, text = recap.list_text(project.workspace, project=project.name,
                                        agent=adapter.slug, command=adapter.continue_commands[0],
                                        session=event.session_id, hidden=hidden, more=more,
                                        words=words, lang=lang, folder=event.folder,
                                        here_is_project=getattr(project, "is_project", True))
        events.log("continue_list", agent=adapter.slug, workspace=project.workspace,
                   page=listing.page, items=len(listing.items), words=bool(listing.words),
                   via="shortcut", **_project_field(project))
        return agents.AddContext(LIST_LEAD + text, _with_tail(None, adapter, project, lang))
    pending = recap.pending_list(adapter.slug, project.workspace)
    if pending is None or pending.get("session") not in (None, event.session_id):
        return None
    answer = pick_request(event.prompt)
    session = recap.resolve_pick(answer, project.workspace, agent=adapter.slug,
                                 hidden=hidden, folder=event.folder) if answer else None
    recap.forget_list(adapter.slug, project.workspace)
    if session is None:
        return None
    text = within_limit(adapter, recap, session, recap.build(session, for_agent=adapter.slug),
                        lead=PICK_LEAD)
    if not text:
        return None
    events.log("continue", workspace=project.workspace, via="list", **_project_field(project),
               **{"from": {"agent": session.agent, "session": session.ref,
                           "workspace": (getattr(session, "folder", None) or session.workspace
                                         or project.workspace)},
                  "to": {"agent": adapter.slug,
                         "session": f"{adapter.slug}:{event.session_id or ''}"}})
    return agents.AddContext(PICK_LEAD + text, _with_tail(recap.notice(session), adapter, project))


def within_limit(adapter, recap, session, text: str, *, lead: str = "") -> str:
    """``text``, a recap of ``session``, as the prompt hook may add it after
    ``lead``: whole when it fits what the agent lets the hook add, else
    rebuilt smaller (``REBUILD_SLACK``); "" when even the smallest is over."""
    from orbital_plugin.core import agents
    if not text or adapter.context_fits(agents.PROMPT, lead + text):
        return text
    over = adapter.context_size(lead + text) - adapter.context_limit_for(agents.PROMPT)
    full = getattr(recap, "BUDGET_BYTES", REBUILD_FIRST)
    sized = full - over - REBUILD_SLACK
    budgets = [sized] if REBUILD_FIRST < sized < full else []
    budget = REBUILD_FIRST
    while budget >= REBUILD_FLOOR:
        budgets.append(budget)
        budget //= 2
    for budget in budgets:
        text = recap.build(session, for_agent=adapter.slug, budget_bytes=budget)
        if not text or adapter.context_fits(agents.PROMPT, lead + text):
            return text
    return ""


def _prompt(adapter, event, project):
    from orbital_plugin.core import agents, events
    from orbital_plugin.core.dispatch import is_dispatched
    if adapter.continue_commands and not is_dispatched():
        try:
            from orbital_plugin.core import recap
        except ImportError:
            recap = None
        if recap is not None:
            answer = _list_or_pick(adapter, event, project, recap)
            if answer is not None:
                return answer
    is_continue, ref, lang = continue_request(event.prompt)
    in_project = getattr(project, "is_project", True)
    first = None
    if is_continue or (adapter.load_event == agents.PROMPT and in_project):
        first = adapter.has_earlier_user_message(event.transcript_path, event.prompt or "")
    if first is not False:      # a later message, or cannot tell: never the shortcut
        return agents.NOTHING
    loaded = None
    if adapter.load_event == agents.PROMPT and in_project:
        loaded = _load(adapter, event, project, dispatched=is_dispatched())
    if not is_continue or is_dispatched():
        return loaded or agents.NOTHING
    try:
        from orbital_plugin.core import recap
    except ImportError:
        return loaded or agents.NOTHING
    from orbital_plugin.core import route
    hidden = tuple(route.hidden_agents())
    # The session's own folder, when it is below the project's or in a
    # worktree of it outside it, offers its sessions too (recap.own_folders:
    # one more folder listing per folder, on this message only).
    if hasattr(recap, "pick_and_build"):
        session, text = recap.pick_and_build(project.workspace, for_agent=adapter.slug, ref=ref,
                                             not_session=event.session_id, hidden=hidden,
                                             folder=event.folder)
    else:
        session = recap.pick(project.workspace, ref=ref, not_session=event.session_id,
                             hidden=hidden, folder=event.folder)
        text = recap.build(session, for_agent=adapter.slug) if session else ""
    if session is None or not text:
        return loaded or agents.NOTHING
    text = within_limit(adapter, recap, session, text)
    if not text:
        return loaded or agents.NOTHING
    try:
        notice = recap.notice(session, lang=lang)
    except TypeError:
        notice = recap.notice(session)
    notice = _with_tail(notice, adapter, project, lang)
    source = {"agent": session.agent, "session": session.ref}
    if getattr(session, "folder", None):
        source["workspace"] = session.folder    # it ran below the project's folder
    events.log("continue", workspace=project.workspace, via="shortcut", **_project_field(project),
               **{"from": source,
                  "to": {"agent": adapter.slug,
                         "session": f"{adapter.slug}:{event.session_id or ''}"}})
    if loaded is not None:
        return agents.AddContext(loaded.text + "\n\n" + text, notice)
    return agents.AddContext(text, notice)


def _round_end(adapter, event, project):
    from orbital_plugin.core import agents, record
    from orbital_plugin.core.dispatch import is_dispatched
    what, value = record.round_end(adapter, event, project.workspace,
                                   dispatched=is_dispatched())
    if what == "block":
        return agents.BlockStop(value)
    if what == "released" and value and value.get("added"):
        n = value["added"]
        return agents.Notice(f"Orbit · {project.name} · +{n} in project memory")
    return agents.NOTHING


def _reads_here(adapter, prompt: str | None) -> bool:
    """Whether a message in a folder in no project is one the reading side
    answers: the bare word, the list command, or an answer to a list."""
    if continue_request(prompt)[0]:
        return True
    if list_request(prompt, adapter.continue_commands) is not None:
        return True
    return pick_request(prompt) is not None


def _not_a_project(adapter, event):
    """A folder in no project: the reading side only (module docstring).
    The stand-in is worked out only for an event that can use it."""
    from orbital_plugin.core import agents, route
    if event.kind == agents.SESSION_START:
        if not event.session_id:
            return agents.NOTHING
        stand_in = route.folder_only(event.folder)
        if stand_in is not None:
            try:
                route.note_session_start(adapter.slug, stand_in.workspace, event.session_id)
            except OSError as e:
                _log_error(adapter.slug, e)
        return agents.NOTHING
    if event.kind != agents.PROMPT or not _reads_here(adapter, event.prompt):
        return agents.NOTHING
    stand_in = route.folder_only(event.folder)
    if stand_in is None:
        return agents.NOTHING
    return _prompt(adapter, event, stand_in)


def handle(slug: str, stdin_text: str):
    """``(event or None, answer)`` for one hook call. Raises on any failure;
    ``main`` turns that into "do nothing"."""
    from orbital_plugin.core import agents, route
    dialect = agents.for_hook(slug)
    adapter = agents.get(slug)
    event = dialect.parse(stdin_text) if dialect is not None else None
    if event is None or adapter is None:
        return event, agents.NOTHING
    from orbital_plugin.core import app_session
    app = app_session.started_by_app(adapter, event)
    try:
        _doctor_marker(event, app_started=app)
    except OSError:
        pass
    if app:
        return event, agents.NOTHING    # the Orbital app's own worker: the app does all of it
    if slug in route.hidden_agents():
        return event, agents.NOTHING
    if event.kind == agents.SESSION_START:
        # Which terminal the person works in (core/places.py): from this
        # session's environment, one small file; nothing for a session
        # Orbit opened (its terminal's script marks it), nor for one that
        # runs in no terminal (this process and the agent above it have
        # none: a background server's, a desktop app's).
        from orbital_plugin.core import paths, places
        places.note_terminal(paths.state_dir())
    project = route.route(event.folder)
    if project is None:
        return event, _not_a_project(adapter, event)
    if event.kind == agents.SESSION_START:
        return event, _session_start(adapter, event, project)
    if event.kind == agents.PROMPT:
        return event, _prompt(adapter, event, project)
    if event.kind == agents.ROUND_END:
        return event, _round_end(adapter, event, project)
    return event, agents.NOTHING


def main(argv: list[str]) -> int:
    slug = argv[0] if argv else ""
    nothing = ""
    try:
        from orbital_plugin.core import agents
        dialect = agents.for_hook(slug)
        if dialect is None:
            return 0
        nothing = dialect.render(None, agents.NOTHING).stdout
        _watchdog(nothing)
        stdin_text = sys.stdin.read()
        event, answer = handle(slug, stdin_text)
        out = dialect.render(event, answer).stdout if event is not None else nothing
    except BaseException as e:      # noqa: BLE001 - the session must never see a failure
        _log_error(slug, e)
        out = nothing
    try:
        from orbital_plugin.core import hostos
        hostos.current().stop_watchdog()
    except (ImportError, AttributeError, ValueError, OSError):
        pass
    _write(out)
    return 0
