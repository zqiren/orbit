# SPDX-License-Identifier: GPL-3.0-or-later
#
# The knowledge of OpenCode's storage formats here is derived from
# kenn-io/agentsview (https://github.com/kenn-io/agentsview), files
# internal/parser/opencode.go, opencode_v2.go, opencode_provider.go, kilo.go
# and discovery.go, read at commit 9902a66 (2026-11-29), translated into this
# reader's shape. Those files are:
#   Copyright (c) 2026 Kenn Software LLC
#   MIT License (the full text: tests/fixtures/agentsview/LICENSE.agentsview-opencode)
"""OpenCode's sessions, and those of the agents that keep OpenCode's store
(Kilo Code): one reader for the family, given each agent's store by its
own module (``opencode.py``'s ``Store``, ``kilo_code.py``'s). The adapters
are ``opencode.py`` and ``kilo_code.py``.

**Where things are** (``<data home>/<folder>``: ``~/.local/share/opencode``,
``~/.local/share/kilo``; ``$XDG_DATA_HOME`` for the real home):

* ``<db>`` (``opencode.db``, ``kilo.db``; OpenCode also keeps
  ``opencode-<channel>.db`` for other release channels), SQLite. Two table
  layouts, often both in one file:

  - **2.x** (OpenCode 2): ``session_v2`` (``directory``, ``title``,
    ``parent_id``, ``time_created`` / ``time_updated`` / ``time_busy`` /
    ``time_idle`` in epoch ms, ``idle_outcome``, ``time_archived``) and
    ``session_message`` (``type`` user, assistant, idle, shell, system,
    synthetic, skill, compaction; ``seq``; ``data`` JSON: a user's
    ``text``, an assistant's ``content`` list of ``text``, ``reasoning``
    and ``tool`` items (``name``, ``state.input``), ``finish``,
    ``tokens``; an idle row's ``outcome``).
  - **1.x** (older OpenCode, and Kilo Code 7.8): ``session`` with
    ``message`` (``data``: ``role``, ``time.created`` / ``completed``,
    ``finish``, ``error``, ``tokens``) and ``part`` (``data``: ``type``
    text, reasoning, tool (``tool``, ``state.input``, ``state.time``),
    patch (``files``: the files the step changed), step-start,
    step-finish, file). A text part marked ``synthetic`` or ``ignored``
    is the agent's own addition to the person's message, not their words.
    An upgraded file keeps its 1.x rows: a session in both is read from
    ``session_v2``, and rows the upgrade already copied (its
    ``migration.v1-v2`` cursor in ``kv``) are backups, not sessions.
* ``storage/session/<project>/<id>.json`` with ``storage/message/<id>/`` and
  ``storage/part/<message id>/``: the oldest layout, one JSON file per
  session, message and part, in the 1.x shapes. A session also in a
  database is read from the database.

**Opened read-only**, never written: ``mode=ro``, and ``immutable=1`` when
the database's write-ahead log is empty or absent (nothing is in it to
miss, and SQLite then touches no file beside the store). A store that is
locked, missing or torn gives what it can and is tried again next time.

**One file per session** (``row_files.py``): the scan knows a session by a
file it stats, so each session gets a stub in Orbit's own state folder,
rewritten when the session's rows change.

**Left out:** child sessions (``parent_id``: a sub-agent's run, whose files
count as its parent's), archived sessions (hidden from the agent's own
list), reasoning, tool output, attachments, and the 2.x ``session_part``
table (seen empty in OpenCode 2.3.2; it counts toward a session's change).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from urllib.request import pathname2url

from agent_os.onboarding.sources._native import error_stop, iso_ms, is_default_home

from orbital_plugin.core.agents import own_reader as own
from orbital_plugin.core.agents import row_files
from orbital_plugin.core.agents.own_reader import END, SAY, TOOL, USER, Step

# The placeholder title before one is made ("New session - 2026-03-22T10:00:00.000Z").
_DEFAULT_TITLE = re.compile(
    r"(New session|Child session) - \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z")
# An assistant step that hands over to its tools: the turn goes on.
_GOES_ON = ("tool-calls", "tool_calls", "unknown", "")
_ABORTED = ("MessageAbortedError",)
_STORAGE = "storage"


# --------------------------------------------------------------------------
# Opening a database without touching it
# --------------------------------------------------------------------------


def connect(db: str) -> sqlite3.Connection:
    """A read-only connection to the store ``db``. Raises ``sqlite3.Error``
    or ``OSError`` (missing)."""
    if not os.path.isfile(db):
        raise OSError(f"no store at {db}")
    try:
        log_empty = os.path.getsize(db + "-wal") == 0
    except OSError:
        log_empty = True
    uri = f"file:{pathname2url(os.path.abspath(db))}?mode=ro" + ("&immutable=1" if log_empty else "")
    return sqlite3.connect(uri, uri=True, timeout=1.0)


def _tables(con) -> dict[str, set[str]]:
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    return {n: {r[1] for r in con.execute(f'PRAGMA table_info("{n}")')} for n in names}


def _json(raw) -> dict:
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", "replace")
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        return {}
    return d if isinstance(d, dict) else {}


def _int(v) -> int:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def _usable(folder) -> str | None:
    """A session's folder; the global project's ``/`` is no folder."""
    return folder.strip() if isinstance(folder, str) and folder.strip() not in ("", "/") else None


def _v1_backups(con, tables) -> str:
    """The condition leaving out the 1.x rows an upgrade already copied."""
    if "value" not in tables.get("kv", ()):
        return ""
    return (" AND NOT EXISTS (SELECT 1 FROM kv WHERE key = 'migration.v1-v2' AND ("
            "json_extract(value, '$.phase') = 'completed' OR "
            "(json_extract(value, '$.phase') = 'sessions' AND s.id >= json_extract(value, '$.cursor'))))")


# --------------------------------------------------------------------------
# One session's rows -> steps
# --------------------------------------------------------------------------


class Read:
    """One session as read: its steps, the files its patch parts name
    (``(path, ISO time)``), its token figure (None: none recorded) and
    whether it is working now."""

    def __init__(self):
        self.steps: list[Step] = []
        self.patched: list[tuple[str, str | None]] = []
        self.tokens: int | None = None
        self.busy = False

    def add_tokens(self, data: dict, *, v2: bool) -> None:
        tok = data.get("tokens") if isinstance(data.get("tokens"), dict) else None
        if not tok or not any(k in tok for k in ("input", "output", "cache")):
            return
        cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
        inp, out, reasoning = _int(tok.get("input")), _int(tok.get("output")), _int(tok.get("reasoning"))
        read, write = _int(cache.get("read")), _int(cache.get("write"))
        base = inp + read + write + out
        # Later writers store the output without the reasoning (all of 2.x;
        # in 1.x, a total that counts it on top says so).
        if reasoning > 0 and (v2 or _int(tok.get("total")) == base + reasoning):
            base += reasoning
        self.tokens = (self.tokens or 0) + base


def _at(*values) -> str | None:
    for v in values:
        got = iso_ms(v)
        if got:
            return got
    return None


def _end_of(data: dict, at: str | None) -> Step | None:
    """How an assistant message ended its turn: with an error, normally, or
    not at all (it handed over to its tools, or is still being written)."""
    err = data.get("error")
    if isinstance(err, dict) and err:
        if err.get("name") in _ABORTED:
            return Step(END, stop=own.interrupted(), at=at)
        inner = err.get("data") if isinstance(err.get("data"), dict) else {}
        text = inner.get("message") if isinstance(inner.get("message"), str) else None
        return Step(END, stop=error_stop(text or err.get("name") or "error", at), at=at)
    t = data.get("time") if isinstance(data.get("time"), dict) else {}
    finish = data.get("finish") if isinstance(data.get("finish"), str) else ""
    if finish not in _GOES_ON and t.get("completed"):
        return Step(END, at=at)
    return None


def v2_message(r: Read, kind: str, created, data: dict) -> None:
    """One ``session_message`` row."""
    t = data.get("time") if isinstance(data.get("time"), dict) else {}
    at = _at(t.get("created"), created)
    if kind == "user":
        text = data.get("text") if isinstance(data.get("text"), str) else ""
        if text.strip():
            r.steps.append(Step(USER, text=text, at=at))
    elif kind == "assistant":
        for item in data.get("content") if isinstance(data.get("content"), list) else ():
            if not isinstance(item, dict):
                continue
            it = item.get("time") if isinstance(item.get("time"), dict) else {}
            if item.get("type") == "text" and isinstance(item.get("text"), str) \
                    and item["text"].strip():
                r.steps.append(Step(SAY, text=item["text"], at=_at(it.get("created")) or at))
            elif item.get("type") == "tool" and item.get("name"):
                state = item.get("state") if isinstance(item.get("state"), dict) else {}
                r.steps.append(own.tool(item["name"], state.get("input"),
                                        _at(it.get("ran"), it.get("created")) or at))
            # reasoning: never read
        r.add_tokens(data, v2=True)
        end = _end_of(data, _at(t.get("completed")) or at)
        if end is not None:
            r.steps.append(end)
    elif kind == "shell":
        command = data.get("command")
        if isinstance(command, str) and command.strip():
            r.steps.append(own.tool("bash", {"command": command}, at))
    elif kind == "idle":
        outcome = data.get("outcome") if isinstance(data.get("outcome"), str) else ""
        if outcome and outcome != "succeeded":
            low = outcome.lower()
            stop = own.interrupted() if any(w in low for w in ("interrupt", "abort", "cancel")) \
                else error_stop(outcome, at)
            r.steps.append(Step(END, stop=stop, at=at))
    # system, synthetic, skill, compaction, agent and model switches: not
    # the conversation


def v1_message(r: Read, created, data: dict, parts: list[dict]) -> None:
    """One 1.x message with its parts, in order."""
    role = data.get("role")
    t = data.get("time") if isinstance(data.get("time"), dict) else {}
    at = _at(t.get("created"), created)
    if role == "user":
        words = [p["text"] for p in parts if p.get("type") == "text" and isinstance(p.get("text"), str)
                 and not p.get("synthetic") and not p.get("ignored") and p["text"].strip()]
        if words:
            r.steps.append(Step(USER, text="\n".join(words), at=at))
        return
    if role != "assistant":
        return
    for p in parts:
        kind = p.get("type")
        pt = p.get("time") if isinstance(p.get("time"), dict) else {}
        if kind == "text" and isinstance(p.get("text"), str) and p["text"].strip() \
                and not p.get("synthetic"):
            r.steps.append(Step(SAY, text=p["text"], at=_at(pt.get("start")) or at))
        elif kind == "tool" and p.get("tool"):
            state = p.get("state") if isinstance(p.get("state"), dict) else {}
            st = state.get("time") if isinstance(state.get("time"), dict) else {}
            r.steps.append(own.tool(p["tool"], state.get("input"), _at(st.get("start")) or at))
        elif kind == "patch":
            for f in p.get("files") if isinstance(p.get("files"), list) else ():
                if isinstance(f, str) and f.strip():
                    r.patched.append((f, _at(t.get("completed")) or at))
        # reasoning, step-start, file: not the conversation
    if isinstance(data.get("tokens"), dict):
        r.add_tokens(data, v2=False)
    else:       # no total on the message: its steps' figures
        for p in parts:
            if p.get("type") == "step-finish":
                r.add_tokens(p, v2=False)
    end = _end_of(data, _at(t.get("completed")) or at)
    if end is not None:
        r.steps.append(end)
    elif not t.get("completed") and not data.get("error"):
        r.busy = True           # still being written
    else:
        r.busy = False


def _finish(r: Read) -> Read:
    if r.steps and r.steps[-1].kind == TOOL and not r.busy:
        # Stopped on a tool call with no answer after it.
        r.steps.append(Step(END, stop=own.interrupted()))
    return r


# --------------------------------------------------------------------------
# The databases
# --------------------------------------------------------------------------


class Row:
    """One session of a store, as listed."""
    __slots__ = ("id", "mark", "folder")

    def __init__(self, sid: str, mark: str, folder: str | None):
        self.id, self.mark, self.folder = sid, mark, folder


def _aggregate(con, tables, table: str) -> dict[str, tuple]:
    cols = tables.get(table, ())
    if "session_id" not in cols:
        return {}
    newest = "MAX(time_updated)" if "time_updated" in cols else "0"
    return {sid: (n, mx) for sid, mx, n in con.execute(
        f'SELECT session_id, {newest}, COUNT(*) FROM "{table}" GROUP BY session_id')}


def _projects(con, tables) -> dict[str, str]:
    if not {"id", "worktree"} <= tables.get("project", set()):
        return {}
    return {pid: wt for pid, wt in con.execute("SELECT id, worktree FROM project")
            if isinstance(wt, str)}


def _session_rows(con, tables, table: str, where: str = "", args: tuple = ()) -> list[dict]:
    cols = tables.get(table, set())
    want = [c for c in ("id", "project_id", "parent_id", "directory", "title", "time_created",
                        "time_updated", "time_busy", "time_idle", "time_archived") if c in cols]
    if "id" not in want:
        return []
    sql = f'SELECT {", ".join("s." + c for c in want)} FROM "{table}" s WHERE 1 = 1{where}'
    return [dict(zip(want, r)) for r in con.execute(sql, args)]


def list_db(db: str) -> list[Row]:
    """The sessions of one database that are listed: not a child, not
    archived, each once (2.x first), with what changes when it does."""
    con = connect(db)
    try:
        tables = _tables(con)
        projects = _projects(con, tables)
        rows: list[tuple[str, dict]] = []
        if "session_v2" in tables:
            rows += [("v2", s) for s in _session_rows(con, tables, "session_v2")]
        if "session" in tables:
            where = " AND NOT EXISTS (SELECT 1 FROM session_v2 v WHERE v.id = s.id)" \
                if "session_v2" in tables else ""
            rows += [("v1", s) for s in _session_rows(con, tables, "session",
                                                     where + _v1_backups(con, tables))]
        counts = [_aggregate(con, tables, t) for t in
                  ("session_message", "session_part", "message", "part")]
    finally:
        con.close()
    out: list[Row] = []
    for layout, s in rows:
        sid = s.get("id")
        if not isinstance(sid, str) or not sid or s.get("parent_id") or s.get("time_archived"):
            continue
        mark = "|".join(str(x) for x in (layout, s.get("time_updated"), s.get("time_busy"),
                                          s.get("time_idle"), *(c.get(sid) for c in counts)))
        folder = _usable(s.get("directory")) or _usable(projects.get(s.get("project_id")))
        out.append(Row(sid, mark, folder))
    return out


def _v2_rows(con, tables, sid: str) -> list[tuple]:
    cols = tables.get("session_message", set())
    if not {"session_id", "type", "data"} <= cols:
        return []
    order = "seq" if "seq" in cols else "time_created, id"
    created = "time_created" if "time_created" in cols else "0"
    return list(con.execute(f"SELECT id, type, {created}, data FROM session_message "
                            f"WHERE session_id = ? ORDER BY {order}", (sid,)))


def _v1_rows(con, tables, sid: str) -> tuple[list[tuple], dict[str, list[dict]]]:
    if not {"id", "session_id", "data"} <= tables.get("message", set()):
        return [], {}
    skip = ""
    if {"id", "session_id"} <= tables.get("session_message", set()):
        skip = (" AND NOT EXISTS (SELECT 1 FROM session_message v WHERE v.id = m.id"
                " AND v.session_id = m.session_id)")
    messages = list(con.execute(
        f"SELECT m.id, m.time_created, m.data FROM message m WHERE m.session_id = ?{skip} "
        "ORDER BY m.time_created, m.id", (sid,)))
    parts: dict[str, list[dict]] = {}
    pcols = tables.get("part", set())
    if {"message_id", "data"} <= pcols:
        where, args = ("session_id = ?", (sid,)) if "session_id" in pcols else (
            "message_id IN (SELECT id FROM message WHERE session_id = ?)", (sid,))
        for mid, data in con.execute(
                f"SELECT message_id, data FROM part WHERE {where} ORDER BY time_created, id", args):
            parts.setdefault(mid, []).append(_json(data))
    return messages, parts


def _read_rows(con, tables, sid: str, layout: str, busy: bool) -> Read:
    r = Read()
    projected = []
    for _mid, kind, created, data in _v2_rows(con, tables, sid):
        projected.append((_int(created), "v2", kind, data))
    legacy = []
    if layout == "v1":
        messages, parts = _v1_rows(con, tables, sid)
        legacy = [(_int(created), "v1", mid, data, parts.get(mid, [])) for mid, created, data in messages]
    # An upgrade that reuses a session appends 2.x rows without converting
    # the old ones: the 2.x order, with each unmatched 1.x row by its time.
    merged: list[tuple] = []
    for p in projected:
        while legacy and legacy[0][0] <= p[0]:
            merged.append(legacy.pop(0))
        merged.append(p)
    merged += legacy
    for row in merged:
        if row[1] == "v2":
            v2_message(r, row[2], row[0], _json(row[3]))
        else:
            v1_message(r, row[0], _json(row[3]), row[4])
    if layout == "v2":
        r.busy = busy
    return _finish(r)


def read_db(db: str, sid: str) -> tuple[dict, Read, list[Read]] | None:
    """``(session row with its folder, the session, its children)`` of one
    database session; None when it is not there."""
    con = connect(db)
    try:
        tables = _tables(con)
        layout, row = None, None
        for name, tag in (("session_v2", "v2"), ("session", "v1")):
            if name in tables:
                found = _session_rows(con, tables, name, " AND s.id = ?", (sid,))
                if found:
                    layout, row = tag, found[0]
                    break
        if row is None:
            return None
        projects = _projects(con, tables)
        row["folder"] = _usable(row.get("directory")) or _usable(projects.get(row.get("project_id")))
        busy = _int(row.get("time_busy")) > _int(row.get("time_idle"))
        r = _read_rows(con, tables, sid, layout, busy)
        children = []
        for name, tag in (("session_v2", "v2"), ("session", "v1")):
            if "parent_id" in tables.get(name, ()):
                for (cid,) in con.execute(f'SELECT id FROM "{name}" WHERE parent_id = ?', (sid,)):
                    children.append(_read_rows(con, tables, cid, tag, False))
        return row, r, children
    finally:
        con.close()


# --------------------------------------------------------------------------
# The oldest layout: one JSON file per session, message and part
# --------------------------------------------------------------------------


def _load_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return _json(json.load(fh))
    except (OSError, ValueError):
        return {}


def _json_files(folder: str) -> list[str]:
    try:
        return sorted(os.path.join(folder, n) for n in os.listdir(folder) if n.endswith(".json"))
    except OSError:
        return []


def storage_sessions(storage: str) -> dict[str, str]:
    """``{session id: its file}`` under ``storage/session/<project>/``."""
    out: dict[str, str] = {}
    base = os.path.join(storage, "session")
    try:
        projects = sorted(os.listdir(base))
    except OSError:
        return out
    for p in projects:
        for f in _json_files(os.path.join(base, p)):
            out.setdefault(os.path.basename(f)[:-len(".json")], f)
    return out


def _storage_messages(storage: str, sid: str) -> list[tuple[str, int, dict]]:
    out = []
    for f in _json_files(os.path.join(storage, "message", sid)):
        d = _load_json(f)
        t = d.get("time") if isinstance(d.get("time"), dict) else {}
        mid = d.get("id") if isinstance(d.get("id"), str) else os.path.basename(f)[:-5]
        out.append((mid, _int(t.get("created")) or _int(t.get("start")), d))
    out.sort(key=lambda m: (m[1], m[0]))
    return out


def _storage_parts(storage: str, mid: str) -> list[dict]:
    parts = []
    for f in _json_files(os.path.join(storage, "part", mid)):
        d = _load_json(f)
        t = d.get("time") if isinstance(d.get("time"), dict) else {}
        state = d.get("state") if isinstance(d.get("state"), dict) else {}
        st = state.get("time") if isinstance(state.get("time"), dict) else {}
        parts.append((_int(t.get("start")) or _int(st.get("start")) or _int(t.get("created")),
                      d.get("id") or "", d))
    parts.sort(key=lambda p: (p[0], p[1]))
    return [p[2] for p in parts]


def storage_mark(storage: str, sid: str, session_file: str) -> str:
    """What changes when a stored session does: the newest write and the
    number of files among its own, its messages' and their parts'."""
    newest, n = 0, 0
    files = [session_file]
    msgs = _json_files(os.path.join(storage, "message", sid))
    files += msgs
    for m in msgs:
        files += _json_files(os.path.join(storage, "part", os.path.basename(m)[:-5]))
    for f in files:
        try:
            st = os.stat(f)
        except OSError:
            continue
        n += 1
        newest = max(newest, st.st_mtime_ns)
    return f"{newest}|{n}"


def storage_folder(storage: str, session_file: str, data: dict) -> str | None:
    folder = _usable(data.get("directory"))
    if folder:
        return folder
    project = _load_json(os.path.join(storage, "project",
                                      os.path.basename(os.path.dirname(session_file)) + ".json"))
    return _usable(project.get("worktree"))


def read_storage(storage: str, sid: str) -> tuple[dict, Read, list[Read]] | None:
    session_file = storage_sessions(storage).get(sid)
    if session_file is None:
        return None
    data = _load_json(session_file)
    if not data:
        return None
    t = data.get("time") if isinstance(data.get("time"), dict) else {}
    row = {"id": sid, "title": data.get("title"), "time_created": t.get("created"),
           "time_updated": t.get("updated"), "folder": storage_folder(storage, session_file, data),
           "parent_id": data.get("parentID")}
    r = Read()
    for mid, created, d in _storage_messages(storage, sid):
        v1_message(r, created, d, _storage_parts(storage, mid))
    return row, _finish(r), []


# --------------------------------------------------------------------------
# The reader
# --------------------------------------------------------------------------


class FamilyReader:
    """The app's ``HistorySource`` shape for one agent of OpenCode's family.
    ``store`` is the agent's own facts (``opencode.Store``): ``agent``
    (slug), ``name``, ``folder`` (under the data home), ``db`` and whether
    the release channels' databases count (``channels``)."""

    def __init__(self, store):
        self.store = store
        self.agent = store.agent
        self._lock = threading.Lock()
        self._memo: dict[str, tuple] = {}         # stub -> (stat key, result)
        self._folders: dict[str, str | None] = {}

    # ---- where -------------------------------------------------------------

    def root(self, home: str) -> str:
        data = os.environ.get("XDG_DATA_HOME") if is_default_home(home) else None
        return os.path.join(os.path.expanduser(data) if data else os.path.join(home, ".local", "share"),
                            self.store.folder)

    def databases(self, root: str) -> list[str]:
        """The store's database, then its release channels' (``<name>-<channel>.db``)."""
        db = self.store.db
        out = [os.path.join(root, db)] if os.path.isfile(os.path.join(root, db)) else []
        if self.store.channels:
            stem = db[:-len(".db")] + "-"
            try:
                names = sorted(os.listdir(root))
            except OSError:
                names = []
            out += [os.path.join(root, n) for n in names
                    if n.startswith(stem) and n.endswith(".db") and re.fullmatch(
                        r"[A-Za-z0-9._-]+", n[len(stem):-3] or "!")
                    and os.path.isfile(os.path.join(root, n))]
        return out

    # ---- listing -------------------------------------------------------------

    def session_files(self, home: str) -> list[str]:
        root = self.root(home)
        out: list[str] = []
        in_db: set[str] = set()
        for db in self.databases(root):
            try:
                rows = list_db(db)
            except (OSError, sqlite3.Error):
                # Locked or torn just now: keep what was listed.
                kept = row_files.existing(self.agent, db)
                in_db |= {got[1] for got in map(row_files.stub_row, kept) if got}
                out += kept
                continue
            rows = [r for r in rows if r.id not in in_db]
            in_db |= {r.id for r in rows}
            stubs = row_files.stub_files(self.agent, db, [(r.id, r.mark) for r in rows])
            for stub, r in zip(stubs, rows):
                self._folders[stub] = r.folder
            out += stubs
        storage = os.path.join(root, _STORAGE)
        sessions = {sid: f for sid, f in storage_sessions(storage).items() if sid not in in_db}
        if sessions or os.path.isdir(os.path.join(storage, "session")):
            rows = []
            for sid, f in sessions.items():
                data = _load_json(f)
                if data.get("parentID") or (isinstance(data.get("time"), dict)
                                            and data["time"].get("archived")):
                    continue
                rows.append((sid, storage_mark(storage, sid, f), storage_folder(storage, f, data)))
            stubs = row_files.stub_files(self.agent, storage, [(sid, mark) for sid, mark, _ in rows])
            for stub, (_sid, _mark, folder) in zip(stubs, rows):
                self._folders[stub] = folder
            out += stubs
        return out

    # ---- one session -------------------------------------------------------

    def load(self, path: str) -> tuple[dict, Read, list[Read]] | None:
        """The session behind a stub, memoized on the stub's stat."""
        got = row_files.stub_row(path)
        if got is None:
            return None
        try:
            st = os.stat(path)
        except OSError:
            return None
        key = (st.st_mtime_ns, st.st_size)
        with self._lock:
            hit = self._memo.get(path)
        if hit is not None and hit[0] == key:
            return hit[1]
        store, sid = got
        try:
            result = read_storage(store, sid) if os.path.isdir(store) else read_db(store, sid)
        except (OSError, sqlite3.Error):
            return None
        with self._lock:
            if len(self._memo) > 64:
                self._memo.clear()
            self._memo[path] = (key, result)
        return result

    def native_id(self, path: str) -> str | None:
        got = row_files.stub_row(path)
        return got[1] if got else None

    def folder(self, path: str) -> str | None:
        if path in self._folders:
            return self._folders[path]
        got = self.load(path)
        return got[0].get("folder") if got else None

    def steps(self, path: str) -> list[Step]:
        got = self.load(path)
        return got[1].steps if got else []

    def write_times(self, path: str) -> list[tuple[str, str]]:
        got = self.load(path)
        if not got:
            return []
        row, r, _children = got
        out = own.write_times(r.steps, row.get("folder"))
        seen = {p for p, _at in out}
        for f, at in r.patched:
            p = f if os.path.isabs(f) or not row.get("folder") else os.path.join(row["folder"], f)
            if at and p not in seen:
                out.append((p, at))
                seen.add(p)
        return out

    def tokens(self, path: str) -> int | None:
        got = self.load(path)
        if not got:
            return None
        figures = [r.tokens for r in (got[1], *got[2]) if r.tokens is not None]
        return sum(figures) if figures else None

    def transcript(self, path: str):
        got = self.load(path)
        if not got:
            return None
        row, r, children = got
        title = row.get("title") if isinstance(row.get("title"), str) else None
        if title and _DEFAULT_TITLE.fullmatch(title.strip()):
            title = None
        t = own.transcript(self.agent, row["id"], path, r.steps, cwd=row.get("folder"),
                           title=title, started_at=iso_ms(row.get("time_created")))
        for child in children:
            own.add_files(t, child.steps)
        for f, _at in r.patched:
            p = t._abs(f)
            if p and p not in t.creates and p not in t.edits:
                t.edits[p] = 1
        return t

    def read(self, path: str):
        try:
            return own.history(self.transcript(path))
        except Exception:  # never raises (the app's contract): a bad file is skipped
            return None

    def folder_sessions(self, workspace: str, home: str) -> list:
        return own.listed(self.agent, ((p, self.folder(p) or "") for p in self.session_files(home)),
                          workspace)


_SOURCES: dict[str, FamilyReader] = {}
_SOURCES_LOCK = threading.Lock()


def source(store) -> FamilyReader:
    """The one reader of ``store``'s agent, put in the app's conversion
    table the first time (``own_reader.register``)."""
    with _SOURCES_LOCK:
        got = _SOURCES.get(store.agent)
        if got is None:
            got = _SOURCES[store.agent] = FamilyReader(store)
            own.register(got, store.name)
        return got

