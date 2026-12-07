# SPDX-License-Identifier: GPL-3.0-or-later
"""Cursor's command line (``agent``): its sessions, read from its own files
(``cursor.py`` is the adapter). The editor's own store is not read.

**Where things are** (``~/.cursor``; seen with ``agent`` 2026.07.09):

* A session is a folder with a ``meta.json``: ``chats/<md5 of the
  folder>/<id>/`` for the command line's own chats, ``acp-sessions/<id>/``
  for sessions started over its protocol mode. ``meta.json`` holds ``cwd``
  (the folder), and on chats ``createdAtMs`` / ``updatedAtMs``; a ``title``
  when one was set. It is rewritten whenever the session is, so it is the
  file the scan watches.
* ``store.db`` beside it (SQLite, often with a ``-wal``), when the session
  got as far as a message. ``meta`` key ``0`` is hex-encoded JSON
  (``latestRootBlobId``, ``name``, ``createdAt``); ``blobs(id, data)``
  holds each message as plain JSON in the AI SDK's shape (``role`` system,
  user, assistant, tool; an assistant's ``content`` parts are ``text``,
  ``reasoning`` and ``tool-call`` with ``toolName`` / ``args``), and the
  root blob is protobuf whose field 1 lists the message blobs in order (by
  their 32-byte ids). Read from a copy (``own_reader.sqlite_copy``).
* ``projects/<folder slug>/agent-transcripts/<id>/<id>.jsonl``, for the
  command line's chats: one line per message (``role`` user / assistant,
  ``message.content`` with ``text`` and ``tool_use`` blocks) and one
  ``{"type": "turn_ended", "status", "error"}`` per finished turn. The slug
  is the folder with every run of other characters as ``-`` (a long folder
  may be shortened with a hash: then this file is not found).

The person's words are the ``<user_query>`` of a user message (the others
are Cursor's own context); its ``<timestamp>`` (local, to the minute, with
the zone) is the message's time.

**Read:** the transcript when it has the person's words, else
``store.db``. **Turn endings:** the transcript's ``turn_ended`` (success, or
the error's text); without one, a session that stopped on a tool call
counts as interrupted. **Not in the files:** the time of each reply (the
last one takes ``updatedAtMs`` where there is one), tool results' effect
on files beyond the call (``Write`` counts as created, as the app counts
it), a token figure.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone

from agent_os.onboarding.sources._native import error_stop, iso_ms, json_lines

from orbital_plugin.core.agents import own_reader as own
from orbital_plugin.core.agents.own_reader import END, SAY, TOOL, USER, Step

CHATS, ACP_SESSIONS, PROJECTS = "chats", "acp-sessions", "projects"
META, STORE = "meta.json", "store.db"
DEFAULT_NAME = "New Agent"      # the name Cursor gives a session before it has one

_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
# "Monday, Nov 22, 2026, 5:10 pm (UTC+8)"
_STAMP_RE = re.compile(
    r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),\s*(\d{4}),?\s+(\d{1,2}):(\d{2})\s*([ap]m)?"
    r"\s*\((?:UTC|GMT)(?:([+-])(\d{1,2})(?::?(\d{2}))?)?\)", re.I)


def stamp(text: str | None) -> str | None:
    """The time in a ``<timestamp>`` as UTC ISO; None when it does not parse."""
    m = _STAMP_RE.search(text or "")
    if not m:
        return None
    month = _MONTHS.get(m.group(1).lower())
    hour, minute = int(m.group(4)), int(m.group(5))
    if m.group(6):
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if m.group(6).lower() == "pm" else 0)
    offset = timedelta(hours=int(m.group(8) or 0), minutes=int(m.group(9) or 0))
    if m.group(7) == "-":
        offset = -offset
    try:
        local = datetime(int(m.group(3)), month, int(m.group(2)), hour, minute,
                         tzinfo=timezone(offset))
    except (TypeError, ValueError):
        return None
    return local.astimezone(timezone.utc).isoformat()


def _person(text: str) -> Step | None:
    query = own.inside(text, "user_query")
    if query is None:
        return None
    return Step(USER, text=query, at=stamp(own.inside(text, "timestamp")))


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n\n".join(p["text"] for p in content if isinstance(p, dict)
                       and p.get("type") == "text" and isinstance(p.get("text"), str))


# ---- the transcript (JSONL) ------------------------------------------------


def _end(rec: dict) -> Step:
    status = rec.get("status")
    if status == "success":
        return Step(END)
    if status == "error":
        err = rec.get("error")
        text = err if isinstance(err, str) else err.get("message") if isinstance(err, dict) else None
        return Step(END, stop=error_stop(text or status, None))
    return Step(END, stop=own.interrupted())


def transcript_steps(path: str) -> list[Step]:
    out: list[Step] = []
    for rec in json_lines(path):
        if rec.get("type") == "turn_ended":
            out.append(_end(rec))
            continue
        msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
        role = rec.get("role") or msg.get("role")
        content = msg.get("content")
        if role == "user":
            step = _person(_text_of(content))
            if step is not None:
                out.append(step)
        elif role == "assistant":
            for b in content if isinstance(content, list) else [{"type": "text", "text": content}]:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and isinstance(b.get("text"), str) and b["text"].strip():
                    out.append(Step(SAY, text=b["text"]))
                elif b.get("type") == "tool_use":
                    out.append(own.tool(b.get("name"), b.get("input"), None))
    return out


# ---- store.db --------------------------------------------------------------


def _varint(b: bytes, i: int) -> tuple[int, int]:
    shift = value = 0
    while True:
        c = b[i]
        i += 1
        value |= (c & 0x7F) << shift
        shift += 7
        if c < 0x80:
            return value, i


def root_order(root: bytes) -> list[str]:
    """The message ids the root blob lists (protobuf field 1, 32 bytes each,
    as hex), in order. Raises ``IndexError`` / ``ValueError`` on bytes that
    are not that."""
    out, i = [], 0
    while i < len(root):
        key, i = _varint(root, i)
        field, wire = key >> 3, key & 7
        if wire == 0:
            _, i = _varint(root, i)
        elif wire == 2:
            n, i = _varint(root, i)
            if field == 1 and n == 32:
                out.append(root[i:i + n].hex())
            i += n
        elif wire == 1:
            i += 8
        elif wire == 5:
            i += 4
        else:
            raise ValueError("not a root blob")
    return out


def _db_messages(db: str) -> tuple[list[dict], dict]:
    """``(messages in order, the session's meta)`` from a copy of store.db."""
    with own.sqlite_copy(db) as con:
        meta: dict = {}
        row = con.execute("SELECT value FROM meta WHERE key = '0'").fetchone()
        if row and isinstance(row[0], str):
            try:
                meta = json.loads(bytes.fromhex(row[0]).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                meta = {}
        rows = con.execute("SELECT rowid, id, data FROM blobs ORDER BY rowid").fetchall()
    blobs = {bid: data for _rowid, bid, data in rows}
    order: list[str] = []
    root = blobs.get(meta.get("latestRootBlobId")) if isinstance(meta, dict) else None
    if isinstance(root, bytes):
        try:
            order = [h for h in root_order(root) if h in blobs]
        except (IndexError, ValueError):
            order = []
    if not order:       # no root to go by: the order they were written in
        order = [bid for _rowid, bid, _data in rows]
    out = []
    for bid in order:
        try:
            msg = json.loads(blobs[bid])
        except (ValueError, TypeError, UnicodeDecodeError):
            continue
        if isinstance(msg, dict) and isinstance(msg.get("role"), str):
            out.append(msg)
    return out, meta if isinstance(meta, dict) else {}


def db_steps(db: str) -> tuple[list[Step], dict]:
    messages, meta = _db_messages(db)
    out: list[Step] = []
    for msg in messages:
        role, content = msg.get("role"), msg.get("content")
        if role == "user":
            step = _person(_text_of(content))
            if step is not None:
                out.append(step)
        elif role == "assistant":
            parts = content if isinstance(content, list) else [{"type": "text", "text": content}]
            for p in parts:
                if not isinstance(p, dict):
                    continue
                if p.get("type") == "text" and isinstance(p.get("text"), str) and p["text"].strip():
                    out.append(Step(SAY, text=p["text"]))
                elif p.get("type") == "tool-call":
                    out.append(own.tool(p.get("toolName"), p.get("args"), None))
                # reasoning: never read
        # system, tool results: not the conversation
    return out, meta


# ---- the reader --------------------------------------------------------------


def slug(folder: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", folder).strip("-")


class CursorReader:
    """The app's ``HistorySource`` shape for Cursor's command line."""

    agent = "cursor"

    def root(self, home: str) -> str:
        return os.path.join(home, ".cursor")

    def session_files(self, home: str) -> list[str]:
        root = self.root(home)
        dirs: list[str] = []
        chats = os.path.join(root, CHATS)
        try:
            groups = sorted(os.listdir(chats))
        except OSError:
            groups = []
        for g in groups:
            try:
                dirs += [os.path.join(chats, g, n) for n in sorted(os.listdir(os.path.join(chats, g)))]
            except OSError:
                continue
        acp = os.path.join(root, ACP_SESSIONS)
        try:
            dirs += [os.path.join(acp, n) for n in sorted(os.listdir(acp))]
        except OSError:
            pass
        return [p for p in (os.path.join(d, META) for d in dirs) if os.path.isfile(p)]

    @staticmethod
    def meta(path: str) -> dict:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def folder(self, path: str) -> str | None:
        cwd = self.meta(path).get("cwd")
        return cwd if isinstance(cwd, str) and cwd else None

    def _root_of(self, path: str) -> str:
        sdir = os.path.dirname(path)
        up = os.path.dirname(sdir)
        if os.path.basename(up) == ACP_SESSIONS:
            return os.path.dirname(up)
        return os.path.dirname(os.path.dirname(up))     # chats/<md5>/<id>

    def transcript_file(self, path: str) -> str | None:
        """The command line's JSONL transcript of the session, when found."""
        cwd = self.folder(path)
        if not cwd:
            return None
        sid = os.path.basename(os.path.dirname(path))
        f = os.path.join(self._root_of(path), PROJECTS, slug(cwd), "agent-transcripts", sid,
                         sid + ".jsonl")
        return f if os.path.isfile(f) else None

    def steps(self, path: str) -> tuple[list[Step], dict]:
        """``(steps, the store's meta)`` of the session whose ``meta.json``
        is ``path``."""
        steps: list[Step] = []
        db_meta: dict = {}
        jsonl = self.transcript_file(path)
        if jsonl:
            steps = transcript_steps(jsonl)
        if not any(s.kind == USER for s in steps):
            db = os.path.join(os.path.dirname(path), STORE)
            if os.path.isfile(db):
                import sqlite3
                try:
                    steps, db_meta = db_steps(db)
                except (OSError, sqlite3.Error):
                    pass
        if steps and steps[-1].kind == TOOL:
            # Stopped on a tool call with no turn end recorded after it.
            steps.append(Step(END, stop=own.interrupted()))
        updated = iso_ms(self.meta(path).get("updatedAtMs"))
        if updated:
            # The last reply's time: when the session was last written.
            for i in range(len(steps) - 1, -1, -1):
                if steps[i].kind in (SAY, TOOL):
                    s = steps[i]
                    steps[i] = Step(s.kind, s.text, s.name, s.args, s.tool_kind, updated, s.stop)
                    break
                if steps[i].kind == USER:
                    break
        return steps, db_meta

    def transcript(self, path: str):
        meta = self.meta(path)
        if not meta:
            return None
        steps, db_meta = self.steps(path)
        title = meta.get("title") if isinstance(meta.get("title"), str) else None
        if not title and isinstance(db_meta.get("name"), str) and db_meta["name"] != DEFAULT_NAME:
            title = db_meta["name"]
        cwd = meta.get("cwd") if isinstance(meta.get("cwd"), str) and meta["cwd"] else None
        return own.transcript(self.agent, os.path.basename(os.path.dirname(path)), path, steps,
                              cwd=cwd, title=title,
                              started_at=iso_ms(meta.get("createdAtMs"))
                              or iso_ms(db_meta.get("createdAt")))

    def read(self, path: str):
        try:
            return own.history(self.transcript(path))
        except Exception:  # never raises (the app's contract): a bad file is skipped
            return None

    def folder_sessions(self, workspace: str, home: str) -> list:
        return own.listed(self.agent, ((p, self.folder(p) or "") for p in self.session_files(home)),
                          workspace)


SOURCE = CursorReader()
own.register(SOURCE, "Cursor")
