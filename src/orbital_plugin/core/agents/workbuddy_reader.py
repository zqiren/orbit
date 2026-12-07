# SPDX-License-Identifier: GPL-3.0-or-later
#
# The session file format below was read from agentsview's WorkBuddy parser
# (internal/parser/workbuddy.go and workbuddy_provider.go, kenn-io/agentsview),
# Copyright (c) 2026 Kenn Software LLC, MIT License. Translated into this
# codebase's reader shape; the index (workbuddy.db) part is this module's own.
"""WorkBuddy's sessions, read from its own files (``workbuddy.py`` is the
adapter). The app has no reader for it.

**Where things are** (``~/.workbuddy``; seen with WorkBuddy 5.12 on the
owner's Mac, 169 session files, 2026-11-30):

* ``projects/<folder slug>/<session id>.jsonl``: one session, one JSON
  record per line, each with ``timestamp`` (epoch ms), most with ``cwd``
  (the folder) and ``sessionId``. The conversation is:

  - ``message``: ``role`` user or assistant, ``content`` a list of parts
    (``input_text`` / ``output_text`` with ``text``; ``input_image``,
    ``image_blob_ref``). ``providerData`` marks what is not the person's
    or the agent's words: ``isMeta`` (a task notification),
    ``isCompactInternal`` / ``isCompacted`` / ``isSummary`` (compaction),
    ``teammateMessage`` and ``backgroundTaskNotification``. A person's
    message carries WorkBuddy's context as ``<system-reminder data-role=…>``
    blocks with the words inside ``<user_query>`` (older messages: the
    words after the blocks). An assistant message with ``providerData.error``
    and ``skipRun`` is the failed request's notice, not a reply (its error
    is how the turn ended); ``isPartialAborted``: the person stopped it
    mid-reply; ``isSubAgent``: a sub-agent's words, not the session's.
  - ``function_call``: ``name``, ``arguments`` (JSON text), ``callId``;
    ``function_call_result`` (``callId``, ``status`` completed or
    incomplete): a call whose result is incomplete wrote nothing.
  - ``acp-terminal-state``: ``stopReason`` (``end_turn``, ``cancelled``).
  - ``resend-fork-notice``: ``editedUserItemId``, the person's message they
    edited and sent again: it and what followed it are taken back.
  - ``ai-title`` (``aiTitle``) and ``custom-title`` (``customTitle``, the
    person's own), the latest of each wins.

  Everything else (``reasoning``, ``file-history-snapshot``,
  ``session-meta``, ``credit-usage``, ``context-usage``, ``summary``) is
  bookkeeping and not read. Tool output is never read.
* ``projects/<folder slug>/<session id>/subagents/*.jsonl``: a sub-agent's
  transcript, in the same format. It belongs to its parent session (the
  files it created and edited, and its tokens, are the parent's), as Claude
  Code's sub-agents do (``claude_subagents.py``); never a session of its own.
* ``workbuddy.db`` (SQLite, WAL), table ``sessions``: WorkBuddy's own
  index, read from a copy (``own_reader.sqlite_copy``), never opened in
  place, and the files are read as they are when it is missing, locked or
  unreadable. From it: ``deleted_at`` (a session the person deleted: not
  listed), ``custom_title`` (the person's own title, over every other),
  ``title`` (the title WorkBuddy shows), ``cwd`` (the folder, when the
  file names none) and ``created_at``. **Background automation runs are
  told apart** by WorkBuddy's own rule (its ``isOrdinaryLocalTaskConversation``):
  ``is_background_automation`` set and no ``released_from_automation_id``
  (an automation run the person took over is theirs again); a session
  named in ``automation_runs.thread_id`` is one too. Neither is listed.
  A file with no row in the index (an engine run outside the app) is
  listed: it holds a real conversation. A teammate's file of an agent team
  (no row either, an id like ``<name>-<hex>``) holds only the lead's
  ``<teammate-message>`` blocks, no words of the person's, so it gives no
  session.

**Title**, first found: the index's ``custom_title``, the file's last
``custom-title``, the index's ``title`` (not when it is the id), the file's
last ``ai-title``; else none (the rest of Orbit shows the first words).
**Folder**: the file's first ``cwd``, else the index's.

**Tokens** (``tokens``): each reply's ``providerData.usage`` once (by its
``messageId``): ``totalTokens``, else input plus output; the sub-agents'
replies are added to their session's.

**Not in the files:** a time for a session's start other than the index's
``created_at`` and the first record's.
"""

from __future__ import annotations

import json
import os
import re

from agent_os.onboarding.sources._native import error_stop, iso_ms, json_lines

from orbital_plugin.core.agents import own_reader as own
from orbital_plugin.core.agents.own_reader import CREATE, EDIT, END, SAY, TOOL, USER, Step

ROOT, PROJECTS, SUBAGENTS, INDEX = ".workbuddy", "projects", "subagents", "workbuddy.db"
SUFFIX = ".jsonl"

# A person's message never carries these (``providerData``).
NOT_THE_PERSON = ("isMeta", "isCompactInternal", "isCompacted", "isSummary", "teammateMessage",
                  "backgroundTaskNotification")
# Messages that are whole blocks of WorkBuddy's own, not the person's words.
OWN_BLOCKS = ("teammate-message", "task-notification")

_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_REMINDER_RE = re.compile(r"<system-reminder\b[^>]*>[\s\S]*?</system-reminder>")
_QUERY_RE = re.compile(r"<user_query>\s*([\s\S]*?)\s*</user_query>")
_IMAGE_RE = re.compile(r"<image_local_path>[\s\S]*?</image_local_path>")
_LEAD_TAG_RE = re.compile(r"^<([A-Za-z_-]+)[\s>]")
# How far into a file its folder is looked for (it is on the first lines).
HEAD_LINES = 50


def _pd(rec: dict) -> dict:
    pd = rec.get("providerData")
    return pd if isinstance(pd, dict) else {}


def _texts(content) -> list[str]:
    if isinstance(content, str):
        return [content]
    if not isinstance(content, list):
        return []
    return [p["text"] for p in content if isinstance(p, dict) and isinstance(p.get("text"), str)
            and p.get("type") in (None, "text", "input_text", "output_text")]


def person_words(rec: dict) -> str | None:
    """The person's words in a user ``message`` record; None when it is not
    the person's (WorkBuddy's own context, a notification, compaction, a
    teammate's message) or holds no words."""
    pd = _pd(rec)
    if any(pd.get(k) for k in NOT_THE_PERSON):
        return None
    whole = "\n".join(_REMINDER_RE.sub("", t) for t in _texts(rec.get("content")))
    queries = [q for q in _QUERY_RE.findall(whole) if q.strip()]
    if queries:
        return "\n\n".join(queries)
    rest = _IMAGE_RE.sub("", whole).strip()
    m = _LEAD_TAG_RE.match(rest)
    if not rest or (m and m.group(1) in OWN_BLOCKS):
        return None
    return rest


def _end_of(reason) -> Step:
    if reason == "cancelled":
        return Step(END, stop=own.interrupted())
    return Step(END)


def steps_of(path: str) -> list[Step]:
    """One session (or sub-agent) file as steps, in order."""
    out: list[Step] = []
    users: dict[str, int] = {}          # a person's message's record id -> its index in out
    calls: dict[str, int] = {}          # a tool call's callId -> its index in out
    for rec in json_lines(path):
        kind = rec.get("type")
        at = iso_ms(rec.get("timestamp"))
        if kind == "message":
            pd = _pd(rec)
            if rec.get("role") == "user":
                words = person_words(rec)
                if words is not None:
                    if isinstance(rec.get("id"), str):
                        users[rec["id"]] = len(out)
                    out.append(Step(USER, text=words, at=at))
            elif rec.get("role") == "assistant":
                err = pd.get("error")
                if err:
                    text = err.get("message") if isinstance(err, dict) else err
                    out.append(Step(END, stop=error_stop(text if isinstance(text, str) else None, at),
                                    at=at))
                    continue
                if pd.get("skipRun") or pd.get("isSubAgent"):
                    continue
                text = "\n\n".join(t for t in _texts(rec.get("content")) if t.strip())
                if text:
                    out.append(Step(SAY, text=text, at=at))
                if pd.get("isPartialAborted"):
                    out.append(Step(END, stop=own.interrupted(), at=at))
        elif kind == "function_call":
            name = rec.get("name")
            if isinstance(name, str) and name:
                if isinstance(rec.get("callId"), str):
                    calls[rec["callId"]] = len(out)
                out.append(own.tool(name, rec.get("arguments"), at))
        elif kind == "function_call_result":
            i = calls.get(rec.get("callId"))
            if i is not None and rec.get("status") == "incomplete" and out[i].tool_kind in (EDIT, CREATE):
                s = out[i]
                out[i] = Step(s.kind, s.text, s.name, s.args, None, s.at, s.stop)   # wrote nothing
        elif kind == "acp-terminal-state":
            out.append(_end_of(rec.get("stopReason")))
        elif kind == "resend-fork-notice":
            i = users.get(rec.get("editedUserItemId"))
            if i is not None:
                del out[i:]
                users = {k: v for k, v in users.items() if v < i}
                calls = {k: v for k, v in calls.items() if v < i}
    if out and out[-1].kind == TOOL:
        out.append(Step(END, stop=own.interrupted()))     # stopped on a tool call
    return out


def titles_of(path: str) -> tuple[str | None, str | None]:
    """``(the person's own title, WorkBuddy's generated title)`` the file
    records last (either None)."""
    custom = ai = None
    for rec in json_lines(path):
        kind = rec.get("type")
        if kind == "custom-title" and isinstance(rec.get("customTitle"), str) \
                and rec["customTitle"].strip():
            custom = rec["customTitle"].strip()
        elif kind == "ai-title" and isinstance(rec.get("aiTitle"), str) and rec["aiTitle"].strip():
            ai = rec["aiTitle"].strip()
    return custom, ai


def head_folder(path: str) -> str | None:
    """The first ``cwd`` in the file's first lines."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh):
                if n >= HEAD_LINES:
                    break
                if '"cwd"' not in line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                cwd = rec.get("cwd") if isinstance(rec, dict) else None
                if isinstance(cwd, str) and cwd:
                    return cwd
    except OSError:
        return None
    return None


# ---- the index (workbuddy.db) -------------------------------------------------


_INDEX_COLUMNS = ("id", "cwd", "title", "custom_title", "created_at", "deleted_at",
                  "is_background_automation", "released_from_automation_id")


def automation(row: dict) -> bool:
    """A background automation run, by WorkBuddy's own rule."""
    if row.get("automation_run"):
        return True
    return bool(row.get("is_background_automation")) and not row.get("released_from_automation_id")


def read_index(db: str) -> dict[str, dict]:
    """``{session id: row}`` from a copy of ``workbuddy.db``. Raises
    ``OSError`` / ``sqlite3.Error``."""
    import sqlite3
    with own.sqlite_copy(db) as con:
        have = {r[1] for r in con.execute("PRAGMA table_info(sessions)")}
        cols = [c for c in _INDEX_COLUMNS if c in have]
        if "id" not in cols:
            return {}
        rows = {}
        for r in con.execute(f"SELECT {', '.join(cols)} FROM sessions"):
            row = dict(zip(cols, r))
            if isinstance(row["id"], str):
                rows[row["id"]] = row
        try:
            for (tid,) in con.execute("SELECT thread_id FROM automation_runs"):
                if isinstance(tid, str) and tid in rows:
                    rows[tid]["automation_run"] = True
        except sqlite3.Error:
            pass
    return rows


# ---- the reader --------------------------------------------------------------


class WorkBuddyReader:
    """The app's ``HistorySource`` shape for WorkBuddy."""

    agent = "workbuddy"

    def __init__(self):
        self._index: dict[str, tuple] = {}      # db path -> (stat key, rows)

    def root(self, home: str) -> str:
        return os.path.join(home, ROOT)

    def index(self, root: str) -> dict[str, dict] | None:
        """The index's rows by session id (memoized on the file's and its
        log's stat); None when there is no index or it cannot be read."""
        import sqlite3
        db = os.path.join(root, INDEX)
        key = own.stat_key(db)
        if key is None:
            return None
        hit = self._index.get(db)
        if hit is not None and hit[0] == key:
            return hit[1]
        try:
            rows = read_index(db)
        except (OSError, sqlite3.Error):
            return hit[1] if hit is not None else None    # locked mid-write: the last good read
        self._index[db] = (key, rows)
        return rows

    @staticmethod
    def _root_of(path: str) -> str:
        return os.path.dirname(os.path.dirname(os.path.dirname(path)))

    def row(self, path: str) -> dict:
        rows = self.index(self._root_of(path))
        return (rows or {}).get(self.native_id(path)) or {}

    @staticmethod
    def native_id(path: str) -> str:
        return os.path.basename(path)[:-len(SUFFIX)]

    def all_files(self, home: str) -> list[str]:
        """Every session file (sub-agents' not), listed or not."""
        projects = os.path.join(self.root(home), PROJECTS)
        out: list[str] = []
        try:
            groups = sorted(os.scandir(projects), key=lambda e: e.name)
        except OSError:
            return out
        for g in groups:
            try:
                if not g.is_dir():
                    continue
                names = sorted(e.name for e in os.scandir(g.path)
                               if e.name.endswith(SUFFIX) and e.is_file())
            except OSError:
                continue
            out += [os.path.join(g.path, n) for n in names if _ID_RE.match(n[:-len(SUFFIX)])]
        return out

    def is_listed(self, row: dict) -> bool:
        return not row.get("deleted_at") and not automation(row)

    def session_files(self, home: str) -> list[str]:
        """The sessions the person has: not deleted, not an automation run
        (the index is read on every listing, so a deletion drops the session
        out even though its file did not change)."""
        rows = self.index(self.root(home)) or {}
        return [p for p in self.all_files(home)
                if self.is_listed(rows.get(self.native_id(p)) or {})]

    @staticmethod
    def subagent_files(path: str) -> list[str]:
        folder = os.path.join(path[:-len(SUFFIX)], SUBAGENTS)
        try:
            return sorted(e.path for e in os.scandir(folder) if e.name.endswith(SUFFIX) and e.is_file())
        except OSError:
            return []

    def folder(self, path: str) -> str | None:
        cwd = head_folder(path) or self.row(path).get("cwd")
        return cwd if isinstance(cwd, str) and cwd else None

    def steps(self, path: str) -> list[Step]:
        return steps_of(path)

    def title(self, path: str, row: dict | None = None) -> str | None:
        row = self.row(path) if row is None else row
        custom, ai = titles_of(path)
        sid = self.native_id(path)
        for t in (row.get("custom_title"), custom, row.get("title"), ai):
            if isinstance(t, str) and t.strip() and t.strip() != sid:
                return t.strip()
        return None

    def transcript(self, path: str):
        row = self.row(path)
        if not self.is_listed(row):
            return None
        try:
            steps = steps_of(path)
        except OSError:
            return None
        t = own.transcript(self.agent, self.native_id(path), path, steps, cwd=self.folder(path),
                           title=self.title(path, row), started_at=iso_ms(row.get("created_at")))
        for sub in self.subagent_files(path):
            try:
                own.add_files(t, steps_of(sub))
            except OSError:
                continue
        return t

    def read(self, path: str):
        try:
            return own.history(self.transcript(path))
        except Exception:  # never raises (the app's contract): a bad file is skipped
            return None

    def write_times(self, path: str) -> list[tuple[str, str]]:
        cwd = self.folder(path)
        out = own.write_times(steps_of(path), cwd)
        for sub in self.subagent_files(path):
            out += own.write_times(steps_of(sub), cwd)
        return out

    def folder_sessions(self, workspace: str, home: str) -> list:
        return own.listed(self.agent, ((p, self.folder(p) or "") for p in self.session_files(home)),
                          workspace)


# ---- tokens ------------------------------------------------------------------


def reply_tokens(rec: dict) -> int | None:
    """One record's reply tokens (``providerData.usage``), or None."""
    pd = _pd(rec)
    usage = pd.get("usage")
    if not isinstance(usage, dict):
        return None

    def num(*keys):
        for k in keys:
            v = usage.get(k)
            if isinstance(v, int) and not isinstance(v, bool):
                return v
        return None
    total = num("totalTokens", "total_tokens")
    if total is None:
        i, o = num("inputTokens", "input_tokens"), num("outputTokens", "output_tokens")
        if i is None and o is None:
            return None
        total = (i or 0) + (o or 0)
    return total


def read_tokens(path: str) -> dict:
    """``{"ids": {reply id: tokens}}`` of one file: each reply once."""
    ids: dict[str, int] = {}
    n = 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            n += 1
            if '"usage"' not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            tokens = reply_tokens(rec)
            if tokens is None:
                continue
            key = _pd(rec).get("messageId")
            key = key if isinstance(key, str) and key else f"line:{n}"
            if tokens > ids.get(key, -1):
                ids[key] = tokens
    return {"ids": ids}


def token_files(home: str) -> list[tuple[str, str | None]]:
    """``(file, its session's file or None)``: each listed session and its
    sub-agents' files."""
    out: list[tuple[str, str | None]] = []
    for path in SOURCE.session_files(home):
        out.append((path, None))
        out += [(sub, path) for sub in SOURCE.subagent_files(path)]
    return out


def rollup_tokens(files: dict[str, dict]) -> dict[str, int | None]:
    """Session file -> its replies' tokens plus its sub-agents' (None: none
    recorded)."""
    out: dict[str, int | None] = {}
    for path, e in files.items():
        if not e.get("parent"):
            ids = e.get("ids") or {}
            out[path] = sum(ids.values()) if ids else None
    for path, e in files.items():
        parent = e.get("parent")
        ids = e.get("ids") or {}
        if parent in out and ids:
            out[parent] = (out[parent] or 0) + sum(ids.values())
    return out


SOURCE = WorkBuddyReader()
own.register(SOURCE, "WorkBuddy")
