# SPDX-License-Identifier: GPL-3.0-or-later
"""OpenCode and Kilo Code, read by one family reader
(core/agents/opencode_reader.py): OpenCode's 2.x tables (``session_v2``,
``session_message``), the 1.x tables Kilo Code 7.8 keeps (``session``,
``message``, ``part``), an upgraded file holding both, and the oldest
``storage/`` layout. Each store is invented here in the shapes seen in the
probe's stores (column and field names only), plus agentsview's own
fixtures (tests/fixtures/agentsview/, MIT). What each gives the rest of the
plugin: the scan's session, the conversation, the short session, each
write's time, tokens, the folder's listing for continue, reopening, and
the agent's own files untouched."""

from __future__ import annotations

import json
import os
import sqlite3

import pytest

from conftest import NOW, snapshot
from orbital_plugin.core import agents
from orbital_plugin.core.agents import opencode_reader, row_files

T0 = 1_794_740_400_000          # 2026-11-15T11:00:00Z in epoch ms
FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "agentsview")


def _ms(s: int) -> int:
    return T0 + s * 1000


def _iso(s: int) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(_ms(s) / 1000, tz=timezone.utc).isoformat()


V2_SCHEMA = """
CREATE TABLE project (id text PRIMARY KEY, worktree text NOT NULL, time_created integer, time_updated integer);
CREATE TABLE session_v2 (id text PRIMARY KEY, project_id text NOT NULL, parent_id text, slug text,
  directory text NOT NULL, title text, version text, time_created integer NOT NULL,
  time_updated integer NOT NULL, time_busy integer, time_idle integer, idle_outcome text,
  time_archived integer);
CREATE TABLE session_message (id text PRIMARY KEY, session_id text NOT NULL, type text NOT NULL,
  seq integer NOT NULL, time_created integer NOT NULL, time_updated integer NOT NULL, data text NOT NULL);
CREATE TABLE session_part (message_id text, session_id text, ordinal integer, type text,
  time_created integer, time_updated integer, data text);
CREATE TABLE kv (key text PRIMARY KEY, value text);
"""

V1_SCHEMA = """
CREATE TABLE project (id text PRIMARY KEY, worktree text NOT NULL, time_created integer, time_updated integer);
CREATE TABLE session (id text PRIMARY KEY, project_id text NOT NULL, parent_id text, slug text,
  directory text NOT NULL, title text, version text, time_created integer NOT NULL,
  time_updated integer NOT NULL, time_archived integer);
CREATE TABLE message (id text PRIMARY KEY, session_id text NOT NULL, time_created integer NOT NULL,
  time_updated integer NOT NULL, data text NOT NULL);
CREATE TABLE part (id text PRIMARY KEY, message_id text NOT NULL, session_id text NOT NULL,
  time_created integer NOT NULL, time_updated integer NOT NULL, data text NOT NULL);
CREATE TABLE session_message (id text PRIMARY KEY, session_id text NOT NULL, type text NOT NULL,
  seq integer NOT NULL, time_created integer NOT NULL, time_updated integer NOT NULL, data text NOT NULL);
"""


def _db(path: str, schema: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(schema)
    return con


class V2:
    """An invented OpenCode 2.x store."""

    def __init__(self, path: str):
        self.path = path
        self.con = _db(path, V2_SCHEMA)
        self.seq = 0

    def session(self, sid, folder, *, title=None, at=0, parent=None, archived=None,
                busy=None, idle=None, outcome="succeeded", project="p1", worktree="/"):
        self.con.execute("INSERT OR IGNORE INTO project VALUES (?, ?, 0, 0)", (project, worktree))
        self.con.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (sid, project, parent, "slug", folder, title, "2.3.2", _ms(at), _ms(at),
                          busy, idle, outcome, archived))

    def message(self, sid, kind, at, data):
        self.seq += 1
        self.con.execute("INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                         (f"msg_{sid}_{self.seq}", sid, kind, self.seq, _ms(at), _ms(at),
                          json.dumps(data)))
        self.con.execute("UPDATE session_v2 SET time_updated = ? WHERE id = ?", (_ms(at), sid))

    def close(self):
        self.con.commit()
        self.con.close()


def _assistant(at, content, *, finish="stop", tokens=None, error=None):
    d = {"time": {"created": _ms(at), "completed": _ms(at + 1)}, "agent": "build",
         "model": {"id": "invented-model", "providerID": "invented"}, "content": content,
         "finish": finish}
    if tokens:
        d["tokens"] = tokens
    if error:
        d["error"] = error
    return d


def _tool(name, args, at, call="call_1"):
    return {"type": "tool", "id": call, "name": name,
            "state": {"status": "completed", "input": args, "content": []},
            "time": {"created": _ms(at), "ran": _ms(at), "completed": _ms(at)}}


def _data_home(home: str, folder: str) -> str:
    return os.path.join(home, ".local", "share", folder)


def opencode_one(home: str, folder: str, sid: str, text: str = "Plan the invented release",
                 *, at: int = 0) -> str:
    """One finished OpenCode 2.x session of ``folder`` (its database: made
    when missing). The database's path."""
    db = os.path.join(_data_home(home, "opencode"), "opencode.db")
    if os.path.isfile(db):
        s = V2.__new__(V2)
        s.path, s.con, s.seq = db, sqlite3.connect(db), 1000
    else:
        s = V2(db)
    s.session(sid, folder, title=text, at=at, idle=_ms(at + 5))
    s.message(sid, "user", at, {"time": {"created": _ms(at)}, "text": text})
    s.message(sid, "assistant", at + 1, _assistant(at + 1, [
        {"type": "text", "id": "t", "text": "The plan is ready.", "time": {"created": _ms(at + 1)}}]))
    s.close()
    return db


def kilo_one(home: str, folder: str, sid: str, text: str = "Plan the invented release",
             *, at: int = 0) -> str:
    """One finished Kilo Code session of ``folder`` (1.x tables). The
    database's path."""
    db = os.path.join(_data_home(home, "kilo"), "kilo.db")
    con = sqlite3.connect(db) if os.path.isfile(db) else _db(db, V1_SCHEMA)
    _v1(con, sid, folder, title=text, at=at)
    _v1_message(con, sid, f"msg_{sid}_u", at, {"role": "user", "time": {"created": _ms(at)}},
                [{"type": "text", "text": text}])
    _v1_message(con, sid, f"msg_{sid}_a", at + 1, {
        "role": "assistant", "finish": "stop", "time": {"created": _ms(at + 1), "completed": _ms(at + 2)}},
        [{"type": "text", "text": "The plan is ready."}])
    con.commit()
    con.close()
    return db


@pytest.fixture
def home(world):
    home, _state = world
    for d in ("atlas", "notes app"):
        os.makedirs(os.path.join(home, "work", d), exist_ok=True)
    return home


def _atlas(home):
    return os.path.join(home, "work", "atlas")


S_MAIN, S_RUN, S_CHILD, S_ARCH, S_EMPTY = ("ses_main0001", "ses_running01", "ses_child001",
                                           "ses_archived1", "ses_empty0001")


@pytest.fixture
def opencode(home):
    atlas = _atlas(home)
    notes = os.path.join(home, "work", "notes app")
    db = os.path.join(_data_home(home, "opencode"), "opencode.db")
    s = V2(db)
    # Its folder is the session's own directory; the global project's "/" is no folder.
    s.session(S_MAIN, atlas, title="Invented hello file", at=0, idle=_ms(9))
    s.message(S_MAIN, "user", 0, {"time": {"created": _ms(0)}, "text": "Create the invented hello file",
                                   "files": [], "agents": []})
    s.message(S_MAIN, "system", 0, {"time": {"created": _ms(0)}, "text": "(invented skills list)"})
    s.message(S_MAIN, "assistant", 1, _assistant(1, [
        {"type": "reasoning", "id": "r0", "text": "(invented thinking)"},
        {"type": "text", "id": "t0", "text": "Creating it.", "time": {"created": _ms(1)}},
        _tool("write", {"path": "hello.txt", "content": "hi"}, 2)], finish="tool-calls",
        tokens={"input": 100, "output": 10, "reasoning": 5, "cache": {"read": 50, "write": 0}}))
    s.message(S_MAIN, "assistant", 3, _assistant(3, [
        {"type": "text", "id": "t1", "text": "Created hello.txt.", "time": {"created": _ms(3)}}],
        tokens={"input": 200, "output": 20, "reasoning": 0, "cache": {"read": 0, "write": 0}}))
    s.message(S_MAIN, "idle", 4, {"time": {"created": _ms(4)}, "outcome": "succeeded"})
    # A sub-agent's run: not listed, its files count as its parent's.
    s.session(S_CHILD, atlas, title="Child", at=2, parent=S_MAIN)
    s.message(S_CHILD, "user", 2, {"time": {"created": _ms(2)}, "text": "(the task)"})
    s.message(S_CHILD, "assistant", 2, _assistant(2, [
        _tool("edit", {"filePath": os.path.join(atlas, "README.md"), "oldString": "a",
                       "newString": "b"}, 2)], finish="tool-calls",
        tokens={"input": 7, "output": 3, "cache": {"read": 0, "write": 0}}))
    # Working now, stopped on a tool call: busy, so not "interrupted".
    s.session(S_RUN, notes, title="New session - 2026-11-15T11:10:00.000Z", at=10, busy=_ms(10),
              idle=_ms(5))
    s.message(S_RUN, "user", 10, {"time": {"created": _ms(10)}, "text": "Tidy the invented notes"})
    s.message(S_RUN, "assistant", 11, _assistant(11, [_tool("bash", {"command": "ls"}, 11)],
                                                finish="tool-calls"))
    # Archived (hidden from its own list) and empty: not listed / no session.
    s.session(S_ARCH, atlas, title="Old", at=20, archived=_ms(21))
    s.message(S_ARCH, "user", 20, {"time": {"created": _ms(20)}, "text": "Old work"})
    s.session(S_EMPTY, atlas, at=30)
    s.close()
    return home, atlas, notes, db


def _stub(a, home, sid):
    return next(p for p in a.reader().session_files(home) if row_files.stub_row(p)[1] == sid)


def test_opencode_2x_is_read(opencode):
    home, atlas, notes, db = opencode
    a = agents.get("opencode")
    assert a.reads and a.starts and not a.receives and not a.plugs and a.tokens is not None
    store = os.path.dirname(db)
    before = snapshot(store)
    files = a.reader().session_files(home)
    # One stub per listed session, in Orbit's state folder, none beside the store.
    assert sorted(row_files.stub_row(p)[1] for p in files) == sorted([S_MAIN, S_RUN, S_EMPTY])
    assert all(p.startswith(os.environ["ORBITAL_PLUGIN_HOME"]) for p in files)
    main = _stub(a, home, S_MAIN)
    s = a.reader().read(main)
    assert s.native_id == S_MAIN and s.cwd == atlas and s.title == "Invented hello file"
    assert s.started_at == _iso(0) and s.first_user_text == "Create the invented hello file"
    assert s.user_turns == 1 and s.stop is None
    assert s.creates == {os.path.join(atlas, "hello.txt"): 1}
    assert s.edits == {os.path.join(atlas, "README.md"): 1}         # its sub-agent's
    # Input, output with reasoning, cache: each reply's, the sub-agent's added.
    assert a.reader().tokens(main) == (100 + 10 + 5 + 50) + (200 + 20) + (7 + 3)
    conv = a.conversation(main, native_id=S_MAIN)
    reply = next(r["_meta"]["reply"] for r in conv.rows
                 if r["_meta"].get("event") == "sub_agent_terminal")
    assert reply.index("Creating it.") < reply.index("Created hello.txt.")
    assert "(invented thinking)" not in json.dumps(conv.rows)
    assert "(invented skills list)" not in json.dumps(conv.rows)
    items = a.session_items(main)
    assert [(i.kind, i.name or i.text) for i in items] == [
        ("user", "Create the invented hello file"), ("agent", "Creating it."), ("tool", "write"),
        ("agent", "Created hello.txt.")]
    assert items[2].target == "hello.txt" and items[2].writes
    assert a.write_times(main) == [(os.path.join(atlas, "hello.txt"), _iso(2))]
    run = a.reader().read(_stub(a, home, S_RUN))
    assert run.cwd == notes and run.title is None                  # the placeholder is no title
    assert run.stop is None                                         # working, not interrupted
    assert a.actions_after_last_words(_stub(a, home, S_RUN)) == [
        {"name": "bash", "arguments": {"command": "ls"}}]
    assert a.reader().read(_stub(a, home, S_EMPTY)) is None         # nobody said anything
    # Reopened by its own id, in the store's own database.
    assert a.reopen_id(S_MAIN, main) == S_MAIN
    assert a.open_command(None, session=S_MAIN).argv == ("opencode", "-s", S_MAIN)
    # Read-only: the store is as it was, with nothing beside it.
    assert snapshot(store) == before


def test_a_changed_session_is_read_again_an_unchanged_one_is_not(opencode):
    home, atlas, _notes, db = opencode
    a = agents.get("opencode")
    main = _stub(a, home, S_MAIN)
    run = _stub(a, home, S_RUN)
    st_main, st_run = os.stat(main), os.stat(run)
    con = sqlite3.connect(db)
    s = V2.__new__(V2)
    s.con, s.seq = con, 100
    s.message(S_MAIN, "user", 40, {"time": {"created": _ms(40)}, "text": "And the invented bye file"})
    s.close()
    assert a.reader().session_files(home)
    assert (os.stat(run).st_mtime_ns, os.stat(run).st_size) == (st_run.st_mtime_ns, st_run.st_size)
    assert (os.stat(main).st_mtime_ns, os.stat(main).st_size) != (st_main.st_mtime_ns,
                                                                   st_main.st_size)
    assert a.reader().read(main).user_turns == 2


def test_a_store_that_cannot_be_read_keeps_its_sessions_listed(opencode, monkeypatch):
    home, _atlas_, _notes, _db = opencode
    a = agents.get("opencode")
    listed = a.reader().session_files(home)

    def locked(_db):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(opencode_reader, "list_db", locked)
    assert sorted(a.reader().session_files(home)) == sorted(listed)
    monkeypatch.undo()
    os.remove(_db)
    assert a.reader().session_files(home) == []


def test_rows_still_only_in_the_write_ahead_log_are_read(home):
    atlas = _atlas(home)
    db = os.path.join(_data_home(home, "opencode"), "opencode.db")
    s = V2(db)
    s.con.execute("PRAGMA journal_mode=WAL")
    s.con.execute("PRAGMA wal_autocheckpoint=0")
    s.session("ses_wal00001", atlas, title="In the log", at=0)
    s.message("ses_wal00001", "user", 0, {"time": {"created": _ms(0)}, "text": "Only in the log"})
    s.con.commit()                  # kept open: the rows stay in the -wal
    assert os.path.getsize(db + "-wal") > 0
    a = agents.get("opencode")
    (stub,) = a.reader().session_files(home)
    assert a.reader().read(stub).first_user_text == "Only in the log"
    s.con.close()


# --------------------------------------------------------------------------
# Kilo Code: the 1.x tables
# --------------------------------------------------------------------------

K_DONE, K_FAIL, K_ABORT = "ses_kilo0001", "ses_kilo0002", "ses_kilo0003"


def _v1(con, sid, folder, *, title, at, project="p1", worktree="/"):
    con.execute("INSERT OR IGNORE INTO project VALUES (?, ?, 0, 0)", (project, worktree))
    con.execute("INSERT INTO session VALUES (?,?,?,?,?,?,?,?,?,?)",
                (sid, project, None, "slug", folder, title, "7.8.40", _ms(at), _ms(at), None))


def _v1_message(con, sid, mid, at, data, parts):
    con.execute("INSERT INTO message VALUES (?,?,?,?,?)", (mid, sid, _ms(at), _ms(at), json.dumps(data)))
    for i, p in enumerate(parts):
        con.execute("INSERT INTO part VALUES (?,?,?,?,?,?)",
                    (f"prt_{mid}_{i}", mid, sid, _ms(at) + i, _ms(at) + i, json.dumps(p)))


@pytest.fixture
def kilo(home):
    atlas = _atlas(home)
    db = os.path.join(_data_home(home, "kilo"), "kilo.db")
    con = _db(db, V1_SCHEMA)
    _v1(con, K_DONE, "", title="Invented shout option", at=0, worktree=atlas)  # folder from the project
    _v1_message(con, K_DONE, "msg_1", 0, {"role": "user", "time": {"created": _ms(0)}}, [
        {"type": "text", "text": "Add the invented shout option"},
        {"type": "text", "text": "(added by a plugin)", "synthetic": True}])
    _v1_message(con, K_DONE, "msg_2", 1, {
        "role": "assistant", "time": {"created": _ms(1), "completed": _ms(5)}, "finish": "stop",
        "path": {"cwd": atlas, "root": atlas},
        "tokens": {"input": 100, "output": 30, "reasoning": 10, "total": 150,
                   "cache": {"read": 10, "write": 0}}}, [
        {"type": "step-start"},
        {"type": "reasoning", "text": "(invented thinking)"},
        {"type": "tool", "tool": "write", "callID": "c1", "state": {
            "status": "completed", "input": {"filePath": os.path.join(atlas, "cli.py"), "content": "x"},
            "time": {"start": _ms(2), "end": _ms(2)}}},
        {"type": "tool", "tool": "bash", "callID": "c2", "state": {
            "status": "completed", "input": {"command": "sed -i s/a/b/ util.py"},
            "time": {"start": _ms(3), "end": _ms(3)}}},
        {"type": "patch", "hash": "abc", "files": [os.path.join(atlas, "cli.py"),
                                                   os.path.join(atlas, "util.py")]},
        {"type": "text", "text": "Added --shout."},
        {"type": "step-finish", "tokens": {"input": 1, "output": 1}}])
    # A reply the provider refused.
    _v1(con, K_FAIL, atlas, title="New session - 2026-11-15T11:10:00.000Z", at=10)
    _v1_message(con, K_FAIL, "msg_3", 10, {"role": "user", "time": {"created": _ms(10)}},
                [{"type": "text", "text": "Write the invented changelog"}])
    _v1_message(con, K_FAIL, "msg_4", 11, {
        "role": "assistant", "time": {"created": _ms(11), "completed": _ms(12)},
        "error": {"name": "APIError", "data": {"message": "You have hit your weekly limit"}}}, [])
    # Stopped by the person.
    _v1(con, K_ABORT, atlas, title="Stopped", at=20)
    _v1_message(con, K_ABORT, "msg_5", 20, {"role": "user", "time": {"created": _ms(20)}},
                [{"type": "text", "text": "Rename the invented module"}])
    _v1_message(con, K_ABORT, "msg_6", 21, {
        "role": "assistant", "time": {"created": _ms(21), "completed": _ms(22)},
        "error": {"name": "MessageAbortedError", "data": {"message": "Aborted"}}}, [])
    con.commit()
    con.close()
    return home, atlas, db


def test_kilo_code_is_read_from_the_older_tables(kilo):
    home, atlas, db = kilo
    a = agents.get("kilo-code")
    assert a.reads and a.starts and not a.receives and a.tokens is not None
    before = snapshot(os.path.dirname(db))
    done = _stub(a, home, K_DONE)
    s = a.reader().read(done)
    assert s.cwd == atlas and s.title == "Invented shout option" and s.stop is None
    assert s.first_user_text == "Add the invented shout option"     # its own words only
    assert s.creates == {os.path.join(atlas, "cli.py"): 1}
    assert s.edits == {os.path.join(atlas, "util.py"): 1}            # from the patch part
    # Output stored without the reasoning (the total counts it on top).
    assert a.reader().tokens(done) == 100 + 30 + 10 + 10
    assert dict(a.write_times(done)) == {os.path.join(atlas, "cli.py"): _iso(2),
                                         os.path.join(atlas, "util.py"): _iso(5)}
    assert [i.kind for i in a.session_items(done)] == ["user", "tool", "tool", "agent"]
    fail = a.reader().read(_stub(a, home, K_FAIL))
    assert fail.title is None and fail.stop.cause == "usage_limit"
    assert a.reader().read(_stub(a, home, K_ABORT)).stop.cause == "interrupted"
    assert a.open_command(None, session=K_DONE).argv == ("kilo", "-s", K_DONE)
    assert a.reopen_id(K_DONE, done) == K_DONE
    assert snapshot(os.path.dirname(db)) == before


def test_an_upgraded_file_reads_each_session_once(home):
    """Both layouts in one file: a session in ``session_v2`` is read from it;
    1.x rows at or above the upgrade's cursor are backups; 1.x rows below it
    are sessions not yet copied."""
    atlas = _atlas(home)
    db = os.path.join(_data_home(home, "opencode"), "opencode.db")
    con = _db(db, V2_SCHEMA + V1_SCHEMA.replace("CREATE TABLE project", "CREATE TABLE project_v1")
              .replace("CREATE TABLE session_message", "CREATE TABLE session_message_v1"))
    s = V2.__new__(V2)
    s.con, s.seq = con, 0
    s.session("ses_b", atlas, title="Copied", at=0)
    s.message("ses_b", "user", 0, {"time": {"created": _ms(0)}, "text": "Copied words"})
    for sid in ("ses_a", "ses_b", "ses_c"):      # ses_c: at or above the cursor
        _v1(con, sid, atlas, title=f"Old {sid}", at=1)
        _v1_message(con, sid, f"m_{sid}", 1, {"role": "user", "time": {"created": _ms(1)}},
                    [{"type": "text", "text": f"Old words {sid}"}])
    con.execute("INSERT INTO kv VALUES ('migration.v1-v2', ?)",
                (json.dumps({"phase": "sessions", "cursor": "ses_c"}),))
    con.commit()
    con.close()
    a = agents.get("opencode")
    got = {row_files.stub_row(p)[1]: a.reader().read(p).first_user_text
           for p in a.reader().session_files(home)}
    assert got == {"ses_a": "Old words ses_a", "ses_b": "Copied words"}


# --------------------------------------------------------------------------
# The oldest layout: one JSON file per session, message and part
# --------------------------------------------------------------------------


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)


def test_the_oldest_storage_layout_is_read(home):
    atlas = _atlas(home)
    root = os.path.join(_data_home(home, "opencode"), "storage")
    _write(os.path.join(root, "project", "p1.json"), {"id": "p1", "worktree": atlas})
    _write(os.path.join(root, "session", "p1", "ses_json01.json"),
           {"id": "ses_json01", "title": "Invented json session",
            "time": {"created": _ms(0), "updated": _ms(5)}})
    _write(os.path.join(root, "message", "ses_json01", "msg_a.json"),
           {"id": "msg_a", "sessionID": "ses_json01", "role": "user", "time": {"created": _ms(0)}})
    _write(os.path.join(root, "part", "msg_a", "prt_1.json"),
           {"id": "prt_1", "messageID": "msg_a", "type": "text", "text": "Explain the invented port"})
    _write(os.path.join(root, "message", "ses_json01", "msg_b.json"),
           {"id": "msg_b", "sessionID": "ses_json01", "role": "assistant", "finish": "stop",
            "time": {"created": _ms(1), "completed": _ms(3)}})
    # agentsview's own part fixtures (MIT): a tool call, then the answer.
    with open(os.path.join(FIXTURES, "opencode_part_tool.json")) as fh:
        _write(os.path.join(root, "part", "msg_b", "prt_2.json"), {"id": "prt_2", **json.load(fh)})
    with open(os.path.join(FIXTURES, "opencode_part_text.json")) as fh:
        _write(os.path.join(root, "part", "msg_b", "prt_3.json"), {"id": "prt_3", **json.load(fh)})
    a = agents.get("opencode")
    before = snapshot(root)
    (stub,) = a.reader().session_files(home)
    s = a.reader().read(stub)
    assert s.cwd == atlas and s.title == "Invented json session" and s.stop is None
    assert s.first_user_text == "Explain the invented port"
    assert [(i.kind, i.name or i.text) for i in a.session_items(stub)] == [
        ("user", "Explain the invented port"), ("tool", "read"),
        ("agent", "The server listens on port 8080; change it in config/settings.toml.")]
    assert a.reopen_id("ses_json01", stub) is None      # never tried for this layout
    # A new part file is a change.
    st = os.stat(stub)
    _write(os.path.join(root, "part", "msg_b", "prt_4.json"),
           {"id": "prt_4", "type": "text", "text": "One more line.", "time": {"start": 1700000009000}})
    a.reader().session_files(home)
    assert (os.stat(stub).st_mtime_ns, os.stat(stub).st_size) != (st.st_mtime_ns, st.st_size)
    assert {k for k in snapshot(root)} - {k for k in before} == {"part/msg_b/prt_4.json"}


# --------------------------------------------------------------------------
# agentsview's 2.x fixtures (MIT)
# --------------------------------------------------------------------------


def test_agentsviews_opencode_2x_capture_is_read(home):
    db = os.path.join(_data_home(home, "opencode"), "opencode.db")
    os.makedirs(os.path.dirname(db))
    con = sqlite3.connect(db)
    with open(os.path.join(FIXTURES, "opencode_v2_beta.sql")) as fh:
        con.executescript(fh.read())
    con.commit()
    con.close()
    a = agents.get("opencode")
    files = {row_files.stub_row(p)[1]: p for p in a.reader().session_files(home)}
    assert len(files) == 3
    s = a.reader().read(files["ses_f78f34fafffeIugr4PB2oXkVD0"])
    assert s.cwd == "/workspace/project-a" and s.user_turns == 2
    # The capture's person typed the quotes too.
    assert s.first_user_text.startswith('"Read input.txt using the read tool.')
    assert [i.name for i in a.session_items(files["ses_f78f34fafffeIugr4PB2oXkVD0"])
            if i.kind == "tool"] == ["read"]
    failed = [i.name for i in a.session_items(files["ses_f78ee770effebwbWXea2fzwUIu"])
              if i.kind == "tool"]
    assert failed == ["shell"]
    assert a.reader().tokens(files["ses_f78f34fafffeIugr4PB2oXkVD0"]) > 0


def test_agentsviews_captured_messages_are_read(home):
    atlas = _atlas(home)
    db = os.path.join(_data_home(home, "opencode"), "opencode.db")
    s = V2(db)
    s.session("ses_captured", atlas, title="Count lines", at=0)
    with open(os.path.join(FIXTURES, "opencode_v2_messages.json")) as fh:
        for row in json.load(fh):
            s.con.execute("INSERT INTO session_message VALUES (?,?,?,?,?,?,?)",
                          (row["id"], "ses_captured", row["type"], row["seq"], row["time_created"],
                           row["time_updated"], json.dumps(row["data"])))
    s.close()
    a = agents.get("opencode")
    (stub,) = a.reader().session_files(home)
    items = a.session_items(stub)
    assert [i.kind for i in items] == ["user", "tool", "agent"]
    assert items[2].text.startswith("The three words in order are")
    assert a.reader().read(stub).stop is None


# --------------------------------------------------------------------------
# In the rest of the plugin
# --------------------------------------------------------------------------


def test_both_feed_the_scan_and_continue(opencode, kilo):
    from orbital_plugin.core import recap
    from orbital_plugin.core.scan import scan
    home, atlas, notes, _db = opencode
    result = scan(now=NOW)
    assert result["sessions"]["opencode"] == {"found": 2, "kept": 2}
    assert result["sessions"]["kilo-code"] == {"found": 3, "kept": 3}
    by_folder = {p["folder"]: p for p in result["projects"]}
    assert by_folder[atlas]["sessions"]["opencode"] == 1
    assert by_folder[atlas]["sessions"]["kilo-code"] == 3
    assert {"opencode", "kilo-code"} <= {a.slug for a in agents.found(home)}
    listed = {(s.agent, s.native_id) for s in recap.project_sessions(atlas)}
    assert {("opencode", S_MAIN), ("kilo-code", K_DONE), ("kilo-code", K_FAIL)} <= listed
    assert ("opencode", S_CHILD) not in listed and ("opencode", S_ARCH) not in listed
    ref = next(s for s in recap.project_sessions(atlas) if s.native_id == S_MAIN)
    block = recap.recap_block(ref, for_agent="claude-code")
    assert "Created hello.txt." in block


def test_the_real_home_honours_the_data_home_variable(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    r = agents.get("kilo-code").reader()
    assert r.root(os.path.expanduser("~")) == str(tmp_path / "xdg" / "kilo")
    assert r.root(str(tmp_path / "h")) == str(tmp_path / "h" / ".local" / "share" / "kilo")
