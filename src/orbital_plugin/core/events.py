# SPDX-License-Identifier: GPL-3.0-or-later
"""The plugin's event log: ``~/.orbital-plugin/events.jsonl``, one JSON
object per line, appended and never rewritten (architecture §2). It records
what nothing else can reconstruct. The agent side's events (load, record,
continue, search, dispatch) are listed above ``log`` below; the window writes:

``{"event": "visit", "at": <UTC>, "date": <local YYYY-MM-DD>, "counts": n,
   "agents": [...], "projects": {<workspace>: {"tokens": {agent: n},
   "sessions": {agent: n}, "learnings": n}}}``

a dashboard visit with the per-project totals it showed, which is what
"since you last looked" is measured against. ``counts`` names the rule the
figures were counted by (``dashboard.front.COUNTS``; absent means 1).

``ORBITAL_PLUGIN_NOW`` (an ISO time) sets the clock the visits are dated by,
for tests and for checking a later day by hand.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from orbital_plugin.core import hostos, paths

EVENTS_FILE = "events.jsonl"
NOW_ENV = "ORBITAL_PLUGIN_NOW"


def now() -> datetime:
    """The clock: ``ORBITAL_PLUGIN_NOW`` when set, else the system's (UTC)."""
    raw = os.environ.get(NOW_ENV)
    if raw:
        try:
            at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return at if at.tzinfo else at.astimezone()
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def local_date(at: datetime) -> str:
    return at.astimezone().date().isoformat()


def events_path(state: str | None = None) -> str:
    return os.path.join(state or paths.state_dir(), EVENTS_FILE)


def append(event: dict, state: str | None = None) -> None:
    """Add one line. A single ``write`` on a file opened for appending, under
    an exclusive advisory lock, so two processes (a hook, the tool server,
    the window) appending at the same moment never interleave."""
    path = events_path(state)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    line = (json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        try:
            hostos.current().lock_exclusive(fd)
        except OSError:
            pass
        os.write(fd, line)
    finally:
        os.close(fd)


# --------------------------------------------------------------------------
# What the agent side records (hooks and tool server). Each line is
# ``{"event": <kind>, "at": <UTC>, "date": <local YYYY-MM-DD>, ...}`` like a
# visit, with the fields below. No session text and no query text ever goes
# in; sessions are named by ``<agent slug>:<native id>``.
#
# load      agent, session, workspace, chars, decisions, lessons, memory (bool)
# record    agent, session, workspace, added, by_file {state, decisions, lessons}
#           (``added`` counts new entries; 0 when the agent had nothing)
# record_ask agent, session, workspace, files (count of changed files)
# continue  workspace, from {agent, session}, to {agent, session}, via (shortcut | tool)
# search    agent, workspace, results
# dispatch  workspace, from {agent, session}, to {agent, session}, fresh, ok, seconds
#
# A continue, continue_list or search line from a folder in no project
# (``route.folder_only``) carries ``"project": false``, its ``workspace``
# being that folder: it is work carried across agents, but in no project, so
# a count per project leaves it out and a machine-wide count may keep it. A
# line without the field is a project's.
# --------------------------------------------------------------------------

AGENT_SIDE_KINDS = ("load", "record", "record_ask", "continue", "search", "dispatch")


def log(kind: str, state: str | None = None, **fields) -> None:
    """Append one agent-side event, stamped with the clock. Never raises: the
    log must not break a hook or a tool call."""
    try:
        at = now()
        append({"event": kind, "at": at.astimezone(timezone.utc).isoformat(),
                "date": local_date(at), **fields}, state)
    except Exception:
        pass


def read(state: str | None = None) -> list[dict]:
    """Every readable event, oldest first; a damaged line is skipped."""
    out: list[dict] = []
    try:
        with open(events_path(state), encoding="utf-8") as fh:
            for line in fh:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    out.append(ev)
    except OSError:
        pass
    return out


def last_visit_before(date: str, state: str | None = None, *,
                      counts: int | None = None) -> dict | None:
    """The most recent visit dated (in local time) before ``date``. With
    ``counts``, only a visit whose figures were counted by that rule (its
    ``counts`` field; 1 when absent), so a change in what is counted never
    shows as growth."""
    best = None
    for ev in read(state):
        if ev.get("event") != "visit" or not isinstance(ev.get("projects"), dict):
            continue
        if counts is not None and ev.get("counts", 1) != counts:
            continue
        d = ev.get("date")
        if isinstance(d, str) and d < date and (best is None or (ev.get("at") or "") >= (best.get("at") or "")):
            best = ev
    return best
