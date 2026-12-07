# SPDX-License-Identifier: GPL-3.0-or-later
#
# What state.db holds and how its messages read was taken from agentsview's
# Hermes parser (internal/parser/hermes.go and hermes_provider.go,
# kenn-io/agentsview), Copyright (c) 2026 Kenn Software LLC, MIT License.
# Translated into this codebase's reader shape; the folder (``cwd``), the
# hook text kept out (``api_content``), which sessions are listed, and the
# stubs per session are this module's own.
"""Hermes Agent's sessions, read from its own database (``hermes.py`` is
the adapter). The app has no reader for it.

**Where things are** (``~/.hermes``, or ``$HERMES_HOME`` for the person's
own home; each profile's ``profiles/<name>/`` the same): ``state.db``,
SQLite in WAL mode, read from a copy (``own_reader.sqlite_copy``), never
opened in place. Its transcript files (``sessions/``) are not read.

* ``sessions``: one row per session: ``id``, ``source`` (``local`` for the
  command line and the desktop app; ``telegram``, ``discord``, … for the
  messaging apps; ``cron``; ``subagent``; ``tool``), ``parent_session_id``,
  ``started_at`` / ``ended_at`` (epoch seconds), ``end_reason``, ``cwd``
  (the folder; none for a messaging app's), ``title``, ``archived``,
  ``hidden``, ``model_config`` (JSON; ``_delegate_from`` on a delegated
  sub-agent's), the token totals.
* ``messages``: ``session_id``, ``role`` (user, assistant, tool),
  ``content``, ``tool_calls`` (JSON, ``function.name`` /
  ``function.arguments``), ``timestamp``, ``active`` (0: rewound, not the
  conversation), ``_compressed_summary``, ``display_kind`` and
  ``display_metadata``, ``display_order``. The person's words are
  ``content``; what hooks added before the model saw it is in
  ``api_content``, which is never read.

**Listed:** every session not ``archived`` or ``hidden``, except a
sub-agent's (``source`` ``subagent`` or ``tool``, or ``_delegate_from``:
the files it created and edited are its parent's) and a scheduled run
(``source`` ``cron``: an automation, not the person's). A messaging app's
session is listed with no folder, so with no project. A compression
continuation (a child of a session that ended in ``compression``) is a
session of its own, as agentsview lists it, so a long conversation can
show as several. A session nobody said anything in gives none.

**The conversation:** a user row is the person's when it is no Hermes
notice (``display_kind`` none, or ``skill_invocation``, whose skill text is
cut to the person's own instruction, as agentsview does), not a
compaction summary (``_compressed_summary``, or text starting
``[CONTEXT COMPACTION``) and not a restatement of the task after one. An
assistant row gives its words and tool calls; one with ``display_kind``
``failed_turn`` is Hermes's notice that the turn failed: its
``display_metadata.error`` is how the turn ended. Tool rows (results) and
reasoning are never read. **Files:** ``write_file`` creates, ``patch``
edits (its ``path``, or each ``*** Add File`` / ``*** Update File`` of a
V4A patch), ``read_file`` reads; a sub-agent's are its parent's.

**Title:** ``title``; a session without one (a one-shot run) has none, and
the rest of Orbit shows its first words. **Tokens:** the row's totals,
input, output, cache read and cache write (none recorded: no figure).

**One file per session:** the scan knows a session by a file, so each
listed row gets a small stub in Orbit's state folder (``row_files.py``),
rewritten only when the row's fingerprint (its messages, end, title,
folder, tokens) changes; when the database cannot be read, the stubs
already there are listed as they are.
"""

from __future__ import annotations

import json
import os
import re

from agent_os.onboarding.sources._native import error_stop, is_default_home

from orbital_plugin.core.agents import own_reader as own
from orbital_plugin.core.agents import row_files
from orbital_plugin.core.agents.own_reader import CREATE, EDIT, END, READ, SAY, TOOL, USER, Step

ROOT, PROFILES, STATE = ".hermes", "profiles", "state.db"
HOME_ENV = "HERMES_HOME"
AGENT = "hermes"

# Not the person's sessions: a sub-agent's, a tool's, a scheduled run's.
SUB_SOURCES = ("subagent", "tool")
AUTOMATION_SOURCES = ("cron",)
# A user row Hermes wrote itself has a display kind; these are the person's.
PERSON_KINDS = (None, "", "skill_invocation")
FAILED_TURN = "failed_turn"
SKIP_ASSISTANT_KINDS = ("hidden",)
COMPACTION_PREFIXES = ("[CONTEXT COMPACTION - REFERENCE ONLY]", "[CONTEXT COMPACTION – REFERENCE ONLY]",
                       "[CONTEXT COMPACTION — REFERENCE ONLY]")
SKILL_PREFIX = '[SYSTEM: The user has invoked the "'
SKILL_MARKER = "The user has provided the following instruction alongside the skill invocation: "

TOOL_KINDS = {"write_file": CREATE, "patch": EDIT, "read_file": READ}
_V4A_RE = re.compile(r"^\*\*\* (Add|Update) File:\s*(.+?)\s*$", re.M)

_SESSION_COLUMNS = ("id", "source", "parent_session_id", "started_at", "ended_at", "end_reason", "cwd",
                    "title", "archived", "hidden", "model_config", "input_tokens", "output_tokens",
                    "cache_read_tokens", "cache_write_tokens")
_MESSAGE_COLUMNS = ("id", "session_id", "role", "content", "tool_calls", "timestamp", "active",
                    "_compressed_summary", "display_kind", "display_metadata", "display_order")
TOKEN_COLUMNS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


def iso_s(value) -> str | None:
    """Epoch seconds as Orbital's UTC ``isoformat()``."""
    from datetime import datetime, timezone
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _json(text) -> object:
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def _text(content) -> str:
    """A row's ``content``: plain text, or a JSON list of parts (an image
    message) whose text parts are kept."""
    if not isinstance(content, str):
        return ""
    if content.startswith("[") and content.rstrip().endswith("]"):
        parts = _json(content)
        if isinstance(parts, list) and all(isinstance(p, dict) for p in parts):
            return "\n\n".join(p["text"] for p in parts
                               if p.get("type") in ("text", "input_text") and isinstance(p.get("text"), str))
    return content


def skill_words(text: str) -> str:
    """The person's own instruction in a skill invocation (agentsview's
    ``stripHermesSkillPrefix``): the text after Hermes's marker, without
    the runtime note; else ``[Skill: <name>]``."""
    if not text.startswith(SKILL_PREFIX):
        return text
    name = text[len(SKILL_PREFIX):].split('"', 1)[0]
    if SKILL_MARKER in text:
        after = text.split(SKILL_MARKER, 1)[1].split("\n\n[Runtime note:", 1)[0].strip()
        if after:
            return after
    return f"[Skill: {name}]" if name else text


def _restatement(meta) -> bool:
    return isinstance(meta, dict) and (bool(meta.get("compaction_inflight_task_restatement"))
                                       or meta.get("display_kind") == "compaction_inflight_task_restatement")


def _tools(calls, at: str | None) -> list[Step]:
    out: list[Step] = []
    for call in calls if isinstance(calls, list) else []:
        if not isinstance(call, dict):
            continue
        fn = call.get("function") if isinstance(call.get("function"), dict) else call
        name = fn.get("name")
        if not isinstance(name, str) or not name:
            continue
        args = fn.get("arguments", fn.get("input"))
        kind = TOOL_KINDS.get(name)
        d = own.args_dict(args)
        if name == "patch" and not d.get("path") and isinstance(d.get("patch"), str):
            files = _V4A_RE.findall(d["patch"])
            for verb, path in files:
                out.append(own.tool(name, {**d, "path": path}, at, CREATE if verb == "Add" else EDIT))
            if files:
                continue
        out.append(own.tool(name, args, at, kind))
    return out


def steps_of(messages: list[dict]) -> list[Step]:
    """One session's message rows (in order) as steps."""
    out: list[Step] = []
    for m in messages:
        if m.get("active") == 0:
            continue
        role, at = m.get("role"), iso_s(m.get("timestamp"))
        kind = m.get("display_kind")
        meta = _json(m.get("display_metadata"))
        if _restatement(meta):
            continue
        if role == "user":
            if kind not in PERSON_KINDS or m.get("_compressed_summary"):
                continue
            text = skill_words(_text(m.get("content")).strip())
            if not text or text.startswith(COMPACTION_PREFIXES):
                continue
            out.append(Step(USER, text=text, at=at))
        elif role == "assistant":
            if kind == FAILED_TURN:
                err = meta.get("error") if isinstance(meta, dict) else None
                out.append(Step(END, stop=error_stop(err if isinstance(err, str) else None, at), at=at))
                continue
            if kind in SKIP_ASSISTANT_KINDS or m.get("_compressed_summary"):
                continue
            text = _text(m.get("content")).strip()
            if text:
                out.append(Step(SAY, text=text, at=at))
            out += _tools(_json(m.get("tool_calls")), at)
        # tool rows: results, never read
    if out and out[-1].kind == TOOL:
        out.append(Step(END, stop=own.interrupted()))     # stopped on a tool call
    return out


# ---- the database ------------------------------------------------------------


def read_store(db: str) -> dict:
    """``{"sessions": {id: row}, "messages": {id: [rows in order]}}`` from a
    copy of ``state.db``. Raises ``OSError`` / ``sqlite3.Error``."""
    with own.sqlite_copy(db) as con:
        have = {r[1] for r in con.execute("PRAGMA table_info(sessions)")}
        cols = [c for c in _SESSION_COLUMNS if c in have]
        sessions: dict[str, dict] = {}
        if "id" in cols:
            for r in con.execute(f"SELECT {', '.join(cols)} FROM sessions"):
                row = dict(zip(cols, r))
                if isinstance(row["id"], str):
                    sessions[row["id"]] = row
        mhave = {r[1] for r in con.execute("PRAGMA table_info(messages)")}
        mcols = [c for c in _MESSAGE_COLUMNS if c in mhave]
        order = ("(display_order IS NULL), display_order, " if "display_order" in mcols else "") \
            + "timestamp, id"
        messages: dict[str, list[dict]] = {}
        if {"session_id", "role"} <= set(mcols):
            for r in con.execute(f"SELECT {', '.join(mcols)} FROM messages ORDER BY session_id, {order}"):
                row = dict(zip(mcols, r))
                messages.setdefault(row["session_id"], []).append(row)
    return {"sessions": sessions, "messages": messages}


def is_sub(row: dict) -> bool:
    """A sub-agent's (or a tool's) session: its parent's, never listed."""
    if row.get("source") in SUB_SOURCES:
        return True
    cfg = _json(row.get("model_config"))
    return isinstance(cfg, dict) and cfg.get("_delegate_from") is not None


def is_listed(row: dict) -> bool:
    return not row.get("archived") and not row.get("hidden") and not is_sub(row) \
        and row.get("source") not in AUTOMATION_SOURCES


def tokens_of(row: dict) -> int | None:
    vals = [row.get(c) for c in TOKEN_COLUMNS]
    total = sum(v for v in vals if isinstance(v, int) and not isinstance(v, bool))
    return total or None


# ---- the reader --------------------------------------------------------------


class HermesReader:
    """The app's ``HistorySource`` shape for Hermes."""

    agent = AGENT

    def __init__(self):
        self._stores: dict[str, tuple] = {}      # db path -> (stat key, store)

    def root(self, home: str) -> str:
        env = os.environ.get(HOME_ENV, "").strip()
        if env and is_default_home(home):
            return os.path.expanduser(env)
        return os.path.join(home, ROOT)

    def stores(self, home: str) -> list[str]:
        """Each profile's ``state.db``: the home's own, then ``profiles/*``."""
        root = self.root(home)
        out = [os.path.join(root, STATE)]
        try:
            out += [os.path.join(root, PROFILES, n, STATE) for n in sorted(os.listdir(os.path.join(root, PROFILES)))]
        except OSError:
            pass
        return [p for p in out if os.path.isfile(p)]

    def store(self, db: str) -> dict | None:
        """The store, memoized on the file's and its log's stat; None when
        it cannot be read (the last good read while it is locked)."""
        import sqlite3
        key = own.stat_key(db)
        if key is None:
            return None
        hit = self._stores.get(db)
        if hit is not None and hit[0] == key:
            return hit[1]
        try:
            data = read_store(db)
        except (OSError, sqlite3.Error):
            return hit[1] if hit is not None else None
        self._stores[db] = (key, data)
        return data

    @staticmethod
    def children(data: dict, sid: str) -> list[str]:
        return [i for i, r in data["sessions"].items() if r.get("parent_session_id") == sid and is_sub(r)]

    def mark(self, data: dict, sid: str) -> str:
        """What changes when the session does (its stub is rewritten then)."""
        row = data["sessions"][sid]
        parts = []
        for i in [sid, *self.children(data, sid)]:
            msgs = data["messages"].get(i, [])
            r = data["sessions"].get(i, {})
            parts.append([len(msgs), max((m.get("id") or 0 for m in msgs), default=0),
                          sum(1 for m in msgs if m.get("active") == 0), r.get("ended_at"),
                          r.get("end_reason"), tokens_of(r)])
        parts.append([row.get("title"), row.get("cwd")])
        return json.dumps(parts, default=str)

    def session_files(self, home: str) -> list[str]:
        out: list[str] = []
        for db in self.stores(home):
            data = self.store(db)
            if data is None:
                out += row_files.existing(self.agent, db)
                continue
            rows = [(sid, self.mark(data, sid)) for sid, row in
                    sorted(data["sessions"].items(), key=lambda x: (x[1].get("started_at") or 0, x[0]))
                    if is_listed(row)]
            out += row_files.stub_files(self.agent, db, rows)
        return out

    def _row(self, path: str) -> tuple[dict | None, str | None, dict | None]:
        """``(the store, the session id, its row)`` of a stub."""
        got = row_files.stub_row(path)
        if got is None:
            return None, None, None
        db, sid = got
        data = self.store(db)
        row = data["sessions"].get(sid) if data is not None else None
        return data, sid, row

    def folder(self, path: str) -> str | None:
        _data, _sid, row = self._row(path)
        cwd = row.get("cwd") if row else None
        return cwd if isinstance(cwd, str) and cwd else None

    def steps(self, path: str) -> list[Step]:
        data, sid, row = self._row(path)
        if row is None:
            return []
        return steps_of(data["messages"].get(sid, []))

    def transcript(self, path: str):
        data, sid, row = self._row(path)
        if row is None or not is_listed(row):
            return None
        steps = steps_of(data["messages"].get(sid, []))
        title = row.get("title") if isinstance(row.get("title"), str) else None
        t = own.transcript(self.agent, sid, path, steps, cwd=self.folder(path), title=title,
                           started_at=iso_s(row.get("started_at")))
        for child in self.children(data, sid):
            own.add_files(t, steps_of(data["messages"].get(child, [])))
        return t

    def read(self, path: str):
        try:
            return own.history(self.transcript(path))
        except Exception:  # never raises (the app's contract): a bad file is skipped
            return None

    def write_times(self, path: str) -> list[tuple[str, str]]:
        data, sid, row = self._row(path)
        if row is None:
            return []
        cwd = self.folder(path)
        out = own.write_times(steps_of(data["messages"].get(sid, [])), cwd)
        for child in self.children(data, sid):
            out += own.write_times(steps_of(data["messages"].get(child, [])), cwd)
        return out

    def tokens(self, path: str) -> int | None:
        """The session's token totals, its sub-agents' added."""
        data, sid, row = self._row(path)
        if row is None:
            return None
        vals = [tokens_of(data["sessions"][i]) for i in [sid, *self.children(data, sid)]]
        return sum(v for v in vals if v) or None

    def folder_sessions(self, workspace: str, home: str) -> list:
        return own.listed(self.agent, ((p, self.folder(p) or "") for p in self.session_files(home)),
                          workspace)


SOURCE = HermesReader()
own.register(SOURCE, "Hermes Agent")
