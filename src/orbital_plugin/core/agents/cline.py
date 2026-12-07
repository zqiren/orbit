# SPDX-License-Identifier: GPL-3.0-or-later
"""Cline CLI: found, started, and other agents' sessions in its own list;
not read or plugged into.

Found as before (``found_only.py`` had it): its manifest's command. Orbit
has no reader for its sessions, so none are in the scan, search or the
dashboard (a reader is a separate task: ``<data>/sessions/<id>/<id>.json``
gives the folder, title, times and status, ``<id>.messages.json`` the
messages, tool calls with their input and results, the person's words
wrapped as ``<user_input mode=…>`` and added context in messages of their
own; about 150 lines on ``own_reader.py``, docs/evidence/agents-cli-live-2/
opencode-kilo-cline.md §2).

**Other agents' sessions in its own list** (``core/listed.py``):
``cline history`` lists ``<data>/sessions/<id>/`` from its two JSON files
alone, with no database row (docs/evidence/native-list/REPORT-2.md, Part 2;
Cline 3.0.75), newest ``started_at`` first. Orbit writes those two files:

* ``<id>.json``, the session's record: ``cwd`` the folder, the title as
  ``metadata.title`` (the original's title and its agent), ``started_at``
  and ``ended_at`` the original's last activity (the list's order),
  ``status`` completed, and ``provider`` and ``model``, which Cline requires
  to be non-empty, as ``orbit``: no model wrote these messages;
* ``<id>.messages.json``: the short session's messages, the person's in
  Cline's ``<user_input mode="act">`` wrapper, the agent's as text, and
  Orbit's mark: ``orbit`` in the record's ``metadata`` (the original's ref
  and when Orbit's part ends).

Orbit never runs Cline itself: merely starting it creates databases and a
background process, and any run of its command, ``--help`` included, starts
its own ``npm update --global cline`` in the background (seen 2026-11-26 on
3.0.75: two runs a few seconds apart raced, and the second update's failure
left Cline uninstalled). **Started** (``starts``) only in the sense of the
launcher: it opens ``cline`` bare in the folder in the person's terminal,
Cline's interactive screen with nothing typed (its README: "`cline` or
`cline -i` opens a full terminal UI"; a prompt argument would run one task
in yolo mode, so none is ever given). No session of another agent is
continued in it (``receives`` is off). A copy is rewritten only while both files are what
Orbit wrote, and removed by deleting its folder only while that folder
holds nothing but those two files. Cline's data folder is
``CLINE_SESSION_DATA_DIR``, else ``CLINE_DATA_DIR/sessions``, else
``CLINE_DIR`` (or ``~/.cline``) ``/data/sessions`` (read in its program).
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone

from orbital_plugin.core.agents.base import AgentAdapter, StartShape

MARK_KEY = "orbit"          # in the record's ``metadata``
_USER_RE = re.compile(r'^<user_input(?: [^>]*)?>(.*)</user_input>$', re.S)


def sessions_root(home: str | None) -> str:
    if not home:
        env = os.environ
        if env.get("CLINE_SESSION_DATA_DIR", "").strip():
            return env["CLINE_SESSION_DATA_DIR"].strip()
        if env.get("CLINE_DATA_DIR", "").strip():
            return os.path.join(env["CLINE_DATA_DIR"].strip(), "sessions")
        base = env.get("CLINE_DIR", "").strip() or os.path.join(os.path.expanduser("~"), ".cline")
        return os.path.join(base, "data", "sessions")
    return os.path.join(home, ".cline", "data", "sessions")


def _iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def _files(record_path: str) -> tuple[str, str]:
    folder = os.path.dirname(record_path)
    sid = os.path.basename(folder)
    return record_path, os.path.join(folder, sid + ".messages.json")


def fingerprint(path: str) -> list | None:
    """``[hash of both files]`` of a copy (``path``: its record): what
    changes when Cline adds anything. None when it is gone."""
    h = hashlib.sha1()
    try:
        for p in _files(path):
            with open(p, "rb") as fh:
                h.update(fh.read())
                h.update(b"\0")
    except OSError:
        return None
    return [h.hexdigest()]


def write_session(short, folder: str, root: str, *, session_id: str, at: float,
                  replace: list | None = None) -> tuple[str, str]:
    """Write ``short`` as a Cline session of ``folder`` under ``root``:
    ``(session id, path of its record)``. Rewritten only while
    ``fingerprint`` is ``replace`` (else ``FileExistsError``)."""
    t = datetime.fromtimestamp(at, timezone.utc)
    d = os.path.join(root, session_id)
    record, messages = os.path.join(d, session_id + ".json"), os.path.join(d, session_id
                                                                           + ".messages.json")
    msgs, ts = [], int(round(at * 1000))
    for role, text in short.messages():
        if role == "user":
            msgs.append({"id": str(uuid.uuid4()), "role": "user", "ts": ts,
                         "content": [{"type": "text",
                                      "text": f'<user_input mode="act">{text}</user_input>'}]})
        else:
            msgs.append({"id": "msg_" + uuid.uuid4().hex[:8], "role": "assistant", "ts": ts,
                         "content": [{"type": "text", "text": text}]})
        ts += 1
    landed = _iso(t + timedelta(milliseconds=len(msgs)))
    source = f"{short.agent}:{short.native_id}" if short.agent and short.native_id else None
    first = short.turns[0].user if short.turns and short.turns[0].user else short.title
    origin = {"source": "cli", "mode": "user", "sessionId": session_id}
    body = {"version": 1, "updated_at": landed, "agent": "lead", "sessionId": session_id,
            "origin": origin, "messages": msgs}
    row = {"version": 1, "session_id": session_id, "source": "cli", "pid": 0,
           "started_at": _iso(t), "ended_at": _iso(t), "exit_code": 0, "status": "completed",
           "interactive": True, "provider": "orbit", "model": "orbit", "cwd": folder,
           "workspace_root": folder, "enable_tools": True, "enable_spawn": False,
           "enable_teams": False, "prompt": first or "",
           "metadata": {"title": short.listed_title(),
                        MARK_KEY: {"source": source, "landedAt": landed}},
           "messages_path": messages}
    os.makedirs(d, exist_ok=True)
    tmps = []
    try:
        for p, data in ((messages, body), (record, row)):
            tmp = p + ".orbit-tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            tmps.append(tmp)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
        if (fingerprint(record) != list(replace)) if replace is not None \
                else (os.path.exists(record) or os.path.exists(messages)):
            raise FileExistsError(errno.EEXIST, "a session is there", record)
        os.replace(tmps[0], messages)
        os.replace(tmps[1], record)
    except BaseException:
        for tmp in tmps:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
    return session_id, record


def _record(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def carried(path: str):
    """The ``core.carried.Mark`` of a copy ``write_session`` wrote (``path``:
    its record), else None."""
    from orbital_plugin.core import carried as rule
    row = _record(path)
    meta = row.get("metadata") if row is not None else None
    mark = meta.get(MARK_KEY) if isinstance(meta, dict) else None
    if not isinstance(mark, dict):
        return None
    items = session_items(path) or []
    if not items or not rule.is_lead(items[0].text):
        return None
    landed = mark.get("landedAt") if isinstance(mark.get("landedAt"), str) else None
    source = mark.get("source") if isinstance(mark.get("source"), str) else None
    return rule.Mark(after=landed, source=source, landed_at=landed, how="mark")


def session_items(path: str, folder: str | None = None) -> list | None:
    """The messages of a session (``path``: its record), as items: only what
    recognising a copy and counting the person's messages after it needs
    (each message's first text, its time); not a reader."""
    from orbital_plugin.core import short_session as ss
    row = _record(path)
    if row is None:
        return None
    mp = row.get("messages_path") if isinstance(row.get("messages_path"), str) else None
    body = _record(mp or _files(path)[1])
    out = []
    for m in (body or {}).get("messages") or []:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            continue
        text = "".join(b.get("text") or "" for b in m.get("content") or []
                       if isinstance(b, dict) and b.get("type") == "text")
        at = None
        if isinstance(m.get("ts"), (int, float)) and not isinstance(m.get("ts"), bool):
            at = _iso(datetime.fromtimestamp(m["ts"] / 1000, timezone.utc))
        if m["role"] == "user":
            got = _USER_RE.match(text.strip())
            if got is None:
                continue        # added context ([SYSTEM], hook context): not the person's
            out.append(ss.Item(ss.USER, text=got.group(1), at=at))
        elif text.strip():
            out.append(ss.Item(ss.AGENT, text=text, at=at))
    return out


class Cline(AgentAdapter):
    slug = "cline"
    name = "Cline CLI"
    manifest_file = "cline.yaml"
    # ``cline``: the interactive screen, nothing typed.
    start = StartShape(interactive=())

    def session_items(self, path: str, folder: str | None = None) -> list | None:
        return session_items(path, folder)

    def carried(self, path: str):
        return carried(path)

    # ``cline history`` lists each session folder of its data folder
    # (REPORT-2.md Part 2): written, never started.
    lists_others = True

    def list_short_session(self, short, folder: str, *, home: str | None, at: float,
                           replace: tuple | None = None) -> tuple[str, str] | None:
        from orbital_plugin.core.agents import claude_short
        sid = claude_short.listed_id(f"{short.agent}:{short.native_id}", folder)
        return write_session(short, folder, sessions_root(home), session_id=sid, at=at,
                             replace=list(replace) if replace is not None else None)

    def listed_fingerprint(self, path: str) -> list | None:
        return fingerprint(path)

    def unlist(self, path: str) -> None:
        """The copy's folder, only while it holds nothing but Orbit's two
        files (anything Cline added there is the person's: kept)."""
        record, messages = _files(path)
        d = os.path.dirname(record)
        if set(os.listdir(d)) - {os.path.basename(record), os.path.basename(messages)}:
            raise OSError(errno.ENOTEMPTY, "Cline added files to the copy", d)
        for p in (messages, record):
            os.remove(p)
        os.rmdir(d)


ADAPTER = Cline()
