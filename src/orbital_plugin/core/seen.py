# SPDX-License-Identifier: GPL-3.0-or-later
"""Unread: a session that finished while the person was, by construction,
not watching it, and that they have not looked at since. The launcher's
blue mark (``dashboard/launcher.py``).

A reply the person watched in their own terminal must not light up, and
nothing on disk says whether someone watched a terminal. So a session can
be unread only when Orbit knows nobody was typing into it:

* **Started or continued through Orbit with a message sent** (the
  dashboard's start, the launcher's): Orbit sent the first words, so the
  agent worked on its own from there. A launch with nothing sent (a new
  session opened empty, for the person to type in) never counts.
* **Started by an agent**: a dispatch (the plugin's own, from the event
  log, or the Orbital app's) or a headless run (``core/origin.py``).

In both, the person's own later message ends it: a message later than
``SLACK_SECONDS`` after the launch (or the headless run's start) means the
person was typing there, so they watch it from then on.

It is unread when the agent's reply is its last record (the readers'
``stop`` is None and the last activity is after the person's last
message), after the newest of: the time this file was first made (so on a
fresh install nothing is unread), and the time the session was last seen
through Orbit (its session page, a continue, the launcher's ``seen``).
The caller decides precedence (needs you, error and running come first).

What the count on the launcher's mark counts is decided in one place,
``dashboard/feed.py`` ``Feed.counted``, from the same file: a session that
needs the person, an unread one, and a stop on a failure only when it is
new (``new_since_seen``: after ``since`` and after it was last seen).

One file, ``seen.json`` in the plugin's state folder (``_file`` is the
only code that reads or writes it): ``{"since", "seen": {ref: at},
"launched": [{"agent", "folder", "ref", "at"}]}``, trimmed to the last
``KEEP_DAYS``. A task sent with no window (``core/sent.py``) also says
``"unseen": true`` and, once its agent was asked about it, ``"answer"``
(``needs``, ``running`` or ``done``) and ``"asked_at"``.

What it cannot see: a session started from a terminal and left running
(nothing says nobody watched it), and a launch's new session that started
more than ``MATCH_SECONDS`` after the launch (an agent slow to start) or in
another folder (it went elsewhere).
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone

from orbital_plugin.core import paths

SEEN_FILE = "seen.json"
# Orbit's own first message lands in the session within this of the launch.
SLACK_SECONDS = 120.0
# A new session of the launched agent, in the launched folder, that starts
# this soon after a launch is that launch's.
MATCH_SECONDS = 120.0
EARLY_SECONDS = 5.0
KEEP_DAYS = 30
MAX_SEEN = 5000
MAX_LAUNCHES = 500

_lock = threading.Lock()


def _now() -> datetime:
    from orbital_plugin.core import events
    return events.now()


def _ts(value) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()


def _file(change=None, *, state: str | None = None, now: datetime | None = None) -> dict:
    """The file's contents, made (``since`` = now) when there is none;
    ``change(data)`` applied and written back when given. One process
    writes it (the host); a damaged file is made afresh."""
    path = os.path.join(state or paths.state_dir(), SEEN_FILE)
    now = now or _now()
    with _lock:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = None
        fresh = not (isinstance(data, dict) and _ts(data.get("since")))
        if fresh:
            data = {"since": now.isoformat(), "seen": {}, "launched": []}
        if not isinstance(data.get("seen"), dict):
            data["seen"] = {}
        if not isinstance(data.get("launched"), list):
            data["launched"] = []
        if change is None and not fresh:
            return data
        if change is not None:
            change(data)
        cut = now.timestamp() - KEEP_DAYS * 86400
        seen = sorted(((r, a) for r, a in data["seen"].items() if (_ts(a) or 0) >= cut),
                      key=lambda x: x[1])[-MAX_SEEN:]
        data["seen"] = dict(seen)
        data["launched"] = [x for x in data["launched"] if isinstance(x, dict)
                            and (_ts(x.get("at")) or 0) >= cut][-MAX_LAUNCHES:]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(path + ".tmp", path)
        return data


def load(*, state: str | None = None) -> dict:
    return _file(state=state)


def launches(*, state: str | None = None) -> list[dict]:
    """The launches noted (``note_launch``), read only: nothing is made
    when there is no file (``core/places.py`` asks it on every agents list)."""
    try:
        with open(os.path.join(state or paths.state_dir(), SEEN_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    got = data.get("launched") if isinstance(data, dict) else None
    return [x for x in got if isinstance(x, dict)] if isinstance(got, list) else []


def mark_seen(refs, *, state: str | None = None, now: datetime | None = None) -> None:
    """The person looked at these sessions through Orbit now."""
    at = (now or _now()).isoformat()
    refs = [r for r in refs if isinstance(r, str) and r]
    if refs:
        _file(lambda d: d["seen"].update({r: at for r in refs}), state=state, now=now)


def note_launch(agent: str, folder: str, ref: str | None, *, state: str | None = None,
                now: datetime | None = None, unseen: bool = False) -> None:
    """Orbit opened ``agent`` in ``folder`` with a message sent: in the
    session ``ref`` (a continue in its own agent, a landed short session,
    or a task sent with no window, whose new session's id is known), or a
    new one (None: the first session of that agent to start there next).
    ``unseen``: the task went to the agent's own background way, no window
    made (``core/sent.py``); such a launch is asked about until known done."""
    at = (now or _now()).isoformat()
    item = {"agent": agent, "folder": os.path.normpath(folder), "ref": ref, "at": at}
    if unseen:
        item["unseen"] = True
    _file(lambda d: d["launched"].append(item), state=state, now=now)


def unseen_pending(*, state: str | None = None) -> list[tuple[str, str]]:
    """``(agent, ref)`` of the tasks sent with no window whose session is
    not known done (``note_answers``), oldest first. Read only."""
    return [(x["agent"], x["ref"]) for x in launches(state=state)
            if x.get("unseen") and isinstance(x.get("agent"), str) and isinstance(x.get("ref"), str)
            and x.get("answer") != "done"]


def note_answers(answers: dict[str, str], *, state: str | None = None,
                 now: datetime | None = None) -> None:
    """What the agents answered just now about tasks sent with no window
    (``{ref: "needs" | "running" | "done"}``), kept on the launch with the
    time it was asked."""
    if not answers:
        return
    at = (now or _now()).isoformat()

    def change(d):
        for x in d["launched"]:
            if isinstance(x, dict) and x.get("unseen") and x.get("ref") in answers:
                x["answer"], x["asked_at"] = answers[x["ref"]], at
    _file(change, state=state, now=now)


def answers(*, state: str | None = None) -> dict[str, tuple[str, float]]:
    """``{ref: (answer, asked at)}`` of the tasks sent with no window that
    an agent was asked about (``note_answers``). Read only."""
    out = {}
    for x in launches(state=state):
        t = _ts(x.get("asked_at"))
        if x.get("unseen") and isinstance(x.get("ref"), str) and isinstance(x.get("answer"), str) \
                and t is not None:
            out[x["ref"]] = (x["answer"], t)
    return out


def _eligible(row: dict, launches: list[dict], dispatched: set) -> bool:
    user = _ts(row.get("user_at"))
    if row.get("by_agent") or row["ref"] in dispatched:
        start = _ts(row.get("started")) or user
        if user is None or start is None or user <= start + SLACK_SECONDS:
            return True
    folder = os.path.normpath(row["workspace"]) if row.get("workspace") else None
    started = _ts(row.get("started"))
    for item in reversed(launches):            # the newest launch decides
        at = _ts(item.get("at"))
        if at is None:
            continue
        if item.get("ref") == row["ref"] or (
                item.get("ref") is None and item.get("agent") == row["agent"]
                and folder and item.get("folder") == folder and started is not None
                and at - EARLY_SECONDS <= started <= at + MATCH_SECONDS):
            return user is None or user <= at + SLACK_SECONDS
    return False


def new_since_seen(rows: list[dict], *, state: str | None = None) -> set[str]:
    """Of ``rows`` (``{"ref", "at"}``), the refs whose last activity came
    after this file was first made (Orbit's first start on this machine)
    and after the person last looked at the session through Orbit. A stop
    on a failure counts on the mark only then (``dashboard/feed.py``
    ``Feed.counted``): an old failure never does, and a seen one stops."""
    data = _file(state=state)
    since = _ts(data["since"]) or 0.0
    seen = data["seen"]
    out = set()
    for row in rows:
        at = _ts(row.get("at"))
        if at is not None and at > since and at > (_ts(seen.get(row["ref"])) or 0.0):
            out.add(row["ref"])
    return out


def unread(rows: list[dict], *, dispatched=(), state: str | None = None) -> set[str]:
    """Of ``rows`` (``{"ref", "agent", "workspace", "at", "user_at",
    "started", "by_agent", "stopped"}``), the refs that are unread (module
    docstring). ``dispatched``: the refs the plugin's own dispatch started
    (``recap.dispatched_refs``)."""
    data = _file(state=state)
    since = _ts(data["since"]) or 0.0
    seen, launches = data["seen"], data["launched"]
    dispatched = set(dispatched)
    out = set()
    for row in rows:
        at = _ts(row.get("at"))
        if at is None or row.get("stopped") is not None or at <= since:
            continue
        user = _ts(row.get("user_at"))
        if user is not None and at <= user:
            continue                            # the person's message is the last word
        if at <= (_ts(seen.get(row["ref"])) or 0.0):
            continue
        if _eligible(row, launches, dispatched):
            out.add(row["ref"])
    return out

