# SPDX-License-Identifier: GPL-3.0-or-later
"""Antigravity's sessions (its command line ``agy`` and its app), read
from its own files (``antigravity.py`` is the adapter). Its protocol mode
is never used for reading: it takes seconds to list and opens network
connections (docs/evidence/acp-probe/REPORT.md).

**Where things are** (``~/.gemini/<data folder>``, one per surface:
``antigravity-cli`` for the command line, ``antigravity`` for the app,
``antigravity-ide`` for the editor; the app indexes the command line's
conversations too):

* ``conversations/<id>.db``: the conversation itself, SQLite with every
  step a protobuf blob (``steps.step_payload``). Not read: its schema is
  not published, and the plain copy below holds what Orbit needs.
* ``brain/<id>/.system_generated/logs/transcript.jsonl`` and
  ``transcript_full.jsonl``: the same steps as plain JSON, one per line,
  which Antigravity itself tells its agents to read as the conversation's
  log (the compact one cuts long fields and lists them in
  ``truncated_fields``; the full one does not). Each step: ``step_index``,
  ``type``, ``status`` (DONE, ERROR, RUNNING, CLEARED), ``source``,
  ``created_at`` (UTC), ``content``, and on the agent's steps
  ``tool_calls`` (``name``, ``args``), ``thinking`` and ``error``. Types:
  ``USER_INPUT`` (the person's words inside ``<USER_REQUEST>``),
  ``PLANNER_RESPONSE`` (the agent's words and tool calls; one with no tool
  calls is a final reply), ``GENERIC`` (a tool's result), ``ERROR_MESSAGE``
  (a model error), ``SYSTEM_MESSAGE``. The compact file is the one the scan
  watches; the full one is read.
* ``conversation_summaries.db`` (SQLite, read from a copy): the index, with
  ``workspace_uris`` (the folder, as ``file://`` addresses), ``title``,
  ``parent_conversation_id`` (a sub-agent's conversation: not listed on its
  own).

**Turn endings:** a final reply ends the turn; an ``ERROR_MESSAGE`` with
its text gives the stop cause; a session that stopped on a tool call
counts as interrupted. **Files:** ``write_to_file`` creates,
``replace_file_content`` / ``multi_replace_file_content`` edit, by their
``TargetFile``. **Not in the files:** a token figure Orbit reads; the
folder of a conversation the index has no row for.

Seen on this machine only with the person's messages and system messages
(the account here is refused before any reply); the agent's steps are read
as Antigravity's own transcript reader (shipped in ``agy``) reads them.
"""

from __future__ import annotations

import json
import os
from urllib.parse import unquote, urlsplit

from agent_os.onboarding.sources._native import error_stop, iso_text, json_lines

from orbital_plugin.core.agents import own_reader as own
from orbital_plugin.core.agents.own_reader import CREATE, EDIT, END, READ, SAY, TOOL, USER, Step

DATA_FOLDERS = ("antigravity-cli", "antigravity", "antigravity-ide")
INDEX = "conversation_summaries.db"
LOGS = os.path.join(".system_generated", "logs")
COMPACT, FULL = "transcript.jsonl", "transcript_full.jsonl"

TOOL_KINDS = {
    "write_to_file": CREATE, "write_file": CREATE, "create_file": CREATE,
    "replace_file_content": EDIT, "multi_replace_file_content": EDIT, "edit_file": EDIT,
    "view_file": READ, "read_file": READ,
}


def _user_words(content: str) -> str:
    words = own.inside(content, "USER_REQUEST")
    return words if words is not None else content


def steps_of(path: str) -> list[Step]:
    """One transcript as steps, in order."""
    out: list[Step] = []
    for rec in json_lines(path):
        kind = rec.get("type")
        at = iso_text(rec.get("created_at"))
        content = rec.get("content") if isinstance(rec.get("content"), str) else ""
        if kind == "USER_INPUT":
            out.append(Step(USER, text=_user_words(content), at=at))
        elif kind == "PLANNER_RESPONSE":
            if content.strip():
                out.append(Step(SAY, text=content, at=at))
            calls = rec.get("tool_calls") if isinstance(rec.get("tool_calls"), list) else []
            for call in calls:
                if isinstance(call, dict) and call.get("name"):
                    out.append(own.tool(call["name"], call.get("args"), at,
                                        TOOL_KINDS.get(call["name"])))
            if not calls:
                out.append(Step(END, at=at))        # a final reply
        elif kind == "ERROR_MESSAGE":
            text = rec.get("error") if isinstance(rec.get("error"), str) else content
            out.append(Step(END, stop=error_stop(text or None, at), at=at))
        # GENERIC (tool results), SYSTEM_MESSAGE and the rest: not the conversation
    if out and out[-1].kind == TOOL:
        out.append(Step(END, stop=own.interrupted()))
    return out


def folder_of(uris) -> str | None:
    """The first ``file://`` folder of an index row's ``workspace_uris``."""
    if isinstance(uris, str):
        try:
            uris = json.loads(uris) if uris.strip().startswith("[") else [uris]
        except ValueError:
            return None
    for uri in uris if isinstance(uris, list) else []:
        if isinstance(uri, str) and uri.startswith("file://"):
            path = unquote(urlsplit(uri).path)
            if path:
                return os.path.normpath(path)
    return None


class AntigravityReader:
    """The app's ``HistorySource`` shape for Antigravity."""

    agent = "antigravity"

    def __init__(self):
        self._index: dict[str, tuple] = {}      # index path -> (stat key, rows by id)

    def roots(self, home: str) -> list[str]:
        base = os.path.join(home, ".gemini")
        return [r for r in (os.path.join(base, d) for d in DATA_FOLDERS) if os.path.isdir(r)]

    def session_files(self, home: str) -> list[str]:
        out: list[str] = []
        for root in self.roots(home):
            brain = os.path.join(root, "brain")
            try:
                names = sorted(os.listdir(brain))
            except OSError:
                continue
            out += [p for p in (os.path.join(brain, n, LOGS, COMPACT) for n in names)
                    if os.path.isfile(p)]
        return out

    @staticmethod
    def _parts(path: str) -> tuple[str, str]:
        """``(data folder, conversation id)`` of a transcript path."""
        conv = os.path.dirname(os.path.dirname(os.path.dirname(path)))
        return os.path.dirname(os.path.dirname(conv)), os.path.basename(conv)

    def index(self, root: str) -> dict[str, dict]:
        """The index rows of one data folder by conversation id (memoized on
        the file's and its log's stat). Empty when there is none."""
        import sqlite3
        path = os.path.join(root, INDEX)
        key = own.stat_key(path)
        if key is None:
            return {}
        hit = self._index.get(path)
        if hit is not None and hit[0] == key:
            return hit[1]
        rows: dict[str, dict] = {}
        try:
            with own.sqlite_copy(path) as con:
                cols = {r[1] for r in con.execute("PRAGMA table_info(conversation_summaries)")}
                want = [c for c in ("conversation_id", "title", "workspace_uris",
                                    "parent_conversation_id", "last_modified_time") if c in cols]
                if "conversation_id" in want:
                    for r in con.execute(f"SELECT {', '.join(want)} FROM conversation_summaries"):
                        row = dict(zip(want, r))
                        if isinstance(row.get("conversation_id"), str):
                            rows[row["conversation_id"]] = row
                try:
                    for cid, parent in con.execute(
                            "SELECT conversation_id, parent_id FROM conversation_parents"):
                        rows.setdefault(cid, {"conversation_id": cid})["parent"] = parent
                except sqlite3.Error:
                    pass
        except (OSError, sqlite3.Error):
            rows = {}
        self._index[path] = (key, rows)
        return rows

    def row(self, path: str) -> dict:
        """The index row of the transcript's conversation: its own data
        folder's first, then the other folders' (the app indexes the command
        line's conversations too)."""
        root, cid = self._parts(path)
        home_base = os.path.dirname(root)
        for r in [root] + [os.path.join(home_base, d) for d in DATA_FOLDERS
                           if os.path.join(home_base, d) != root]:
            hit = self.index(r).get(cid) if os.path.isdir(r) else None
            if hit:
                return hit
        return {}

    def folder(self, path: str) -> str | None:
        return folder_of(self.row(path).get("workspace_uris"))

    def steps(self, path: str) -> list[Step]:
        full = os.path.join(os.path.dirname(path), FULL)
        return steps_of(full if os.path.isfile(full) else path)

    def transcript(self, path: str):
        row = self.row(path)
        if row.get("parent_conversation_id") or row.get("parent"):
            return None         # a sub-agent's conversation: part of its parent's
        try:
            steps = self.steps(path)
        except OSError:
            return None
        title = row.get("title") if isinstance(row.get("title"), str) else None
        return own.transcript(self.agent, self._parts(path)[1], path, steps,
                              cwd=folder_of(row.get("workspace_uris")), title=title)

    def read(self, path: str):
        try:
            return own.history(self.transcript(path))
        except Exception:  # never raises (the app's contract): a bad file is skipped
            return None

    def folder_sessions(self, workspace: str, home: str) -> list:
        return own.listed(self.agent, ((p, self.folder(p) or "") for p in self.session_files(home)),
                          workspace)


SOURCE = AntigravityReader()
own.register(SOURCE, "Antigravity")
