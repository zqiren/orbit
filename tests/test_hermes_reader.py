# SPDX-License-Identifier: GPL-3.0-or-later
"""Hermes Agent's sessions (core/agents/hermes_reader.py): its ``state.db``,
built here with the schema Hermes itself creates (the ``sessions`` and
``messages`` tables of its ``persistence/sqlite/_schema_ddl.py``, read from
its source; Hermes is MIT, Copyright (c) 2025 Nous Research), and with the
older, smaller schema agentsview's ``hermes_test.go`` builds, filled from
agentsview's MIT fixtures (tests/fixtures/agentsview/). No real session
text. What it gives the rest of the plugin: the scan's session (with the
folder agentsview never reads), the conversation, the short session,
write times, tokens, the folder's listing, a reopen command, one stub per
session in Orbit's own state folder, and Hermes's own files untouched."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone

import pytest

from conftest import NOW, snapshot
from orbital_plugin.core import agents, paths
from orbital_plugin.core.agents import row_files

AV = os.path.join(os.path.dirname(__file__), "fixtures", "agentsview")
T0 = 1_794_740_400.0            # 2026-11-15T11:00:00Z in epoch seconds

# Hermes's own tables (its _schema_ddl.py), the two Orbit reads.
SESSIONS_DDL = """CREATE TABLE sessions (
    id TEXT PRIMARY KEY, runtime_revision INTEGER NOT NULL DEFAULT 0,
    runtime_generation INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL, created_source TEXT,
    user_id TEXT, session_key TEXT, chat_id TEXT, chat_type TEXT, thread_id TEXT, display_name TEXT,
    origin_json TEXT, expiry_finalized INTEGER DEFAULT 0, model TEXT, model_config TEXT,
    system_prompt TEXT, system_prompt_hash TEXT, parent_session_id TEXT, started_at REAL NOT NULL,
    ended_at REAL, end_reason TEXT, message_count INTEGER DEFAULT 0, tool_call_count INTEGER DEFAULT 0,
    input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0, cache_read_tokens INTEGER DEFAULT 0,
    cache_write_tokens INTEGER DEFAULT 0, reasoning_tokens INTEGER DEFAULT 0, cwd TEXT, git_branch TEXT,
    git_repo_root TEXT, git_metadata_generation INTEGER NOT NULL DEFAULT 0, billing_provider TEXT,
    billing_base_url TEXT, billing_mode TEXT, estimated_cost_usd REAL, actual_cost_usd REAL,
    cost_status TEXT, cost_source TEXT, pricing_version TEXT, title TEXT, title_source TEXT,
    last_activity_at REAL, last_activity_description TEXT, last_activity_provenance TEXT,
    api_call_count INTEGER DEFAULT 0, handoff_state TEXT, handoff_platform TEXT, handoff_error TEXT,
    compression_failure_cooldown_until REAL, compression_failure_error TEXT,
    compression_fallback_streak INTEGER NOT NULL DEFAULT 0,
    compression_ineffective_count INTEGER NOT NULL DEFAULT 0, compression_recovery_deadline REAL,
    compression_overload_streak INTEGER NOT NULL DEFAULT 0, profile_name TEXT, transport_profile TEXT,
    rewind_count INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0,
    auto_archived INTEGER NOT NULL DEFAULT 0, pinned INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0, last_read_at REAL, tool_names TEXT,
    transcript_revision INTEGER NOT NULL DEFAULT 0, prompt_cache_clock TEXT)"""
MESSAGES_DDL = """CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL REFERENCES sessions(id),
    role TEXT NOT NULL, content TEXT, tool_call_id TEXT, tool_calls TEXT, tool_name TEXT,
    effect_disposition TEXT, timestamp REAL NOT NULL, token_count INTEGER, finish_reason TEXT,
    reasoning TEXT, reasoning_content TEXT, reasoning_details TEXT, codex_reasoning_items TEXT,
    codex_message_items TEXT, platform_message_id TEXT, observed INTEGER DEFAULT 0,
    _compressed_summary INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1,
    compacted INTEGER NOT NULL DEFAULT 0, api_content TEXT, display_kind TEXT, display_metadata TEXT,
    display_identity BLOB, display_order INTEGER, message_uid TEXT, absorbed_message_uids TEXT,
    tool_call_uids TEXT, tool_call_uid TEXT)"""
# The schema agentsview's hermes_test.go builds (an older Hermes): no folder,
# no active flag, no display columns.
OLD_SESSIONS_DDL = """CREATE TABLE sessions (
    id TEXT PRIMARY KEY, source TEXT NOT NULL, user_id TEXT, model TEXT, model_config TEXT,
    system_prompt TEXT, parent_session_id TEXT, started_at REAL NOT NULL, ended_at REAL,
    end_reason TEXT, message_count INTEGER DEFAULT 0, tool_call_count INTEGER DEFAULT 0,
    input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0, cache_read_tokens INTEGER DEFAULT 0,
    cache_write_tokens INTEGER DEFAULT 0, reasoning_tokens INTEGER DEFAULT 0, billing_provider TEXT,
    billing_base_url TEXT, billing_mode TEXT, estimated_cost_usd REAL, actual_cost_usd REAL,
    cost_status TEXT, cost_source TEXT, pricing_version TEXT, title TEXT, api_call_count INTEGER DEFAULT 0)"""
OLD_MESSAGES_DDL = """CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT,
    tool_call_id TEXT, tool_calls TEXT, tool_name TEXT, timestamp REAL NOT NULL, token_count INTEGER,
    finish_reason TEXT, reasoning TEXT, reasoning_content TEXT, reasoning_details TEXT,
    codex_reasoning_items TEXT, codex_message_items TEXT)"""

SID = "20261115_110000_a1b2c3d4"
ONESHOT = "20261115_120000_b1b2c3d4"
CHAT = "20261115_130000_c1b2c3d4"
CHILD = "20261115_110500_d1b2c3d4"
CRON = "cron_nightly_20261115_030000"
ARCHIVED = "20261114_100000_e1b2c3d4"


def _iso(s: float) -> str:
    return datetime.fromtimestamp(T0 + s, tz=timezone.utc).isoformat()


def _call(cid: str, name: str, args: dict) -> dict:
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def session(con, sid: str, source: str = "local", s: float = 0, **cols) -> None:
    cols = {"id": sid, "source": source, "started_at": T0 + s, **cols}
    con.execute(f"INSERT INTO sessions ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                list(cols.values()))


def message(con, sid: str, role: str, s: float, content: str | None = None, **cols) -> None:
    cols = {"session_id": sid, "role": role, "timestamp": T0 + s, "content": content, **cols}
    if isinstance(cols.get("tool_calls"), list):
        cols["tool_calls"] = json.dumps(cols["tool_calls"])
    con.execute(f"INSERT INTO messages ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                list(cols.values()))


def make_db(path: str, fill, *, old: bool = False) -> sqlite3.Connection:
    """A ``state.db`` in WAL mode, the last writes only in its log (a
    connection left open, returned), as while Hermes runs."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path)
    con.execute(OLD_SESSIONS_DDL if old else SESSIONS_DDL)
    con.execute(OLD_MESSAGES_DDL if old else MESSAGES_DDL)
    con.commit()
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    fill(con)
    con.commit()
    return con


@pytest.fixture
def hermes(world):
    home, _state = world
    atlas = os.path.join(home, "work", "atlas")
    notes = os.path.join(home, "work", "notes app")
    for d in (atlas, notes):
        os.makedirs(d, exist_ok=True)

    def fill(con):
        session(con, SID, cwd=atlas, title="Invented hello file", input_tokens=300, output_tokens=40,
                cache_read_tokens=1000, cache_write_tokens=60, reasoning_tokens=9)
        # The person's words, with what a hook added kept apart (api_content).
        message(con, SID, "user", 1, "Write the invented hello file",
                api_content="(invented hook text)\n\nWrite the invented hello file")
        message(con, SID, "assistant", 2, "Writing it.", reasoning="(never read)", tool_calls=[
            _call("t1", "write_file", {"path": os.path.join(atlas, "hello.txt"), "content": "hi"}),
            _call("t2", "patch", {"mode": "patch", "patch": "*** Begin Patch\n*** Update File: "
                                  + os.path.join(atlas, "README.md") + "\n@@\n-a\n+b\n*** End Patch"})])
        message(con, SID, "tool", 3, "(invented tool output)", tool_call_id="t1")
        message(con, SID, "assistant", 4, "Created hello.txt.")
        # Taken back by a rewind: not the conversation.
        message(con, SID, "user", 5, "(a rewound message)", active=0)
        # Hermes's own rows: a compaction summary, an auto-continue notice.
        message(con, SID, "user", 6, "[CONTEXT COMPACTION - REFERENCE ONLY] (invented)", _compressed_summary=1)
        message(con, SID, "user", 7, "(invented notice)", display_kind="auto_continue")
        message(con, SID, "user", 8, '[SYSTEM: The user has invoked the "release" skill (invented)]\n\n'
                'The user has provided the following instruction alongside the skill invocation: '
                'Now edit the invented intro\n\n[Runtime note: (invented)]', display_kind="skill_invocation")
        message(con, SID, "assistant", 9, None, tool_calls=[
            _call("t3", "patch", {"path": os.path.join(atlas, "INTRO.md"), "old_string": "a",
                                  "new_string": "b"})])
        message(con, SID, "tool", 10, "(invented tool output)", tool_call_id="t3")
        message(con, SID, "assistant", 11, "Your request was not processed.", display_kind="failed_turn",
                display_metadata=json.dumps({"error": "HTTP 429: You exceeded your current quota"}))
        # A sub-agent it delegated to: its files are the session's.
        session(con, CHILD, "subagent", 5, parent_session_id=SID, cwd=atlas, input_tokens=500,
                model_config=json.dumps({"_delegate_from": SID}))
        message(con, CHILD, "user", 5, "A sub-agent's invented task")
        message(con, CHILD, "assistant", 6, None, tool_calls=[
            _call("t9", "write_file", {"path": os.path.join(atlas, "sub.txt"), "content": "x"})])
        # A one-shot run: no title.
        session(con, ONESHOT, s=3600, cwd=notes)
        message(con, ONESHOT, "user", 3601, "Summarise the invented notes")
        message(con, ONESHOT, "assistant", 3602, "They are short.")
        # A messaging app's session: no folder.
        session(con, CHAT, "telegram", 7200, title="Invented chat")
        message(con, CHAT, "user", 7201, "Remind me about the invented meeting")
        message(con, CHAT, "assistant", 7202, "Noted.")
        # A scheduled run and an archived session: not listed.
        session(con, CRON, "cron", 100, cwd=atlas)
        message(con, CRON, "user", 101, "(invented scheduled task)")
        session(con, ARCHIVED, s=-86400, cwd=atlas, archived=1)
        message(con, ARCHIVED, "user", -86399, "(invented archived words)")

    db = os.path.join(home, ".hermes", "state.db")
    con = make_db(db, fill)
    assert os.path.getsize(db + "-wal") > 0
    yield home, atlas, notes, db, con
    con.close()


def _file(home: str, sid: str) -> str:
    return next(p for p in agents.get("hermes").reader().session_files(home) if p.endswith(sid + ".json"))


def test_hermes_is_read_from_its_database(hermes):
    home, atlas, notes, db, _con = hermes
    a = agents.get("hermes")
    assert a.reads and a.starts and a.reopens and not a.receives and not a.plugs
    assert a.capabilities()["tokens"] and a.capabilities()["conversation"]
    before = snapshot(os.path.join(home, ".hermes"))
    files = a.reader().session_files(home)
    # Stubs in Orbit's own state folder, one per listed session, in start order.
    assert [os.path.basename(f) for f in files] == [SID + ".json", ONESHOT + ".json", CHAT + ".json"]
    assert all(f.startswith(paths.state_dir() + os.sep) for f in files)
    assert row_files.stub_row(files[0]) == (os.path.realpath(db), SID)
    s = a.reader().read(files[0])
    assert s.native_id == SID and s.cwd == atlas and s.title == "Invented hello file"
    assert s.started_at == _iso(0) and s.ended_at == _iso(9)
    assert s.first_user_text == "Write the invented hello file"
    assert s.last_user_text == "Now edit the invented intro" and s.user_turns == 2
    assert s.creates == {os.path.join(atlas, "hello.txt"): 1, os.path.join(atlas, "sub.txt"): 1}
    assert s.edits == {os.path.join(atlas, "README.md"): 1, os.path.join(atlas, "INTRO.md"): 1}
    assert s.stop.cause == "usage_limit"
    conv = a.conversation(files[0], native_id=SID)
    rows = json.dumps(conv.rows)
    assert "Created hello.txt." in rows
    for hidden in ("(invented hook text)", "(never read)", "(invented tool output)", "(a rewound message)",
                   "CONTEXT COMPACTION", "(invented notice)", "Runtime note", "Your request was not"):
        assert hidden not in rows, hidden
    o = a.reader().read(files[1])
    assert o.title is None and o.first_user_text == "Summarise the invented notes" and o.cwd == notes
    c = a.reader().read(files[2])
    assert c.cwd is None and c.title == "Invented chat"
    # Hermes's own files are as they were, with nothing beside them.
    assert snapshot(os.path.join(home, ".hermes")) == before


def test_hermes_short_session_writes_tokens_and_reopen(hermes):
    home, atlas, _notes, _db, _con = hermes
    a = agents.get("hermes")
    path = _file(home, SID)
    items = a.session_items(path)
    assert [(i.kind, i.name or i.text) for i in items] == [
        ("user", "Write the invented hello file"), ("agent", "Writing it."), ("tool", "write_file"),
        ("tool", "patch"), ("agent", "Created hello.txt."), ("user", "Now edit the invented intro"),
        ("tool", "patch")]
    assert items[2].target == "hello.txt" and items[2].writes and items[3].target == "README.md"
    assert dict(a.write_times(path)) == {os.path.join(atlas, "hello.txt"): _iso(2),
                                         os.path.join(atlas, "README.md"): _iso(2),
                                         os.path.join(atlas, "INTRO.md"): _iso(9),
                                         os.path.join(atlas, "sub.txt"): _iso(6)}
    assert [r["name"] for r in a.actions_after_last_words(path)] == ["patch"]
    tok = a.tokens
    entries = {p: {**tok.read(p), **tok.file_fields(parent)} for p, parent in tok.files(home)}
    figures = tok.rollup(entries)
    assert figures[path] == 300 + 40 + 1000 + 60 + 500 and figures[_file(home, ONESHOT)] is None
    # Reopened by its own resume, in the session's folder; a chat with no folder is not.
    assert a.reopen_id(SID, path) == SID
    assert a.open_command(None, session=SID).argv == ("hermes", "--resume", SID)
    assert a.reopen_id(CHAT, _file(home, CHAT)) is None


def test_hermes_stubs_change_only_with_the_session(hermes):
    home, _atlas, _notes, _db, con = hermes
    r = agents.get("hermes").reader()
    first = {p: os.stat(p).st_mtime_ns for p in r.session_files(home)}
    again = {p: os.stat(p).st_mtime_ns for p in r.session_files(home)}
    assert again == first
    message(con, ONESHOT, "user", 3700, "And the invented appendix")
    con.commit()
    after = {p: os.stat(p).st_mtime_ns for p in r.session_files(home)}
    changed = [os.path.basename(p) for p in after if after[p] != first[p]]
    assert changed == [ONESHOT + ".json"]
    assert r.read(_file(home, ONESHOT)).last_user_text == "And the invented appendix"
    # Archived later: its stub goes.
    con.execute("UPDATE sessions SET archived = 1 WHERE id = ?", (CHAT,))
    con.commit()
    assert CHAT + ".json" not in {os.path.basename(p) for p in r.session_files(home)}


def test_hermes_unreadable_database_keeps_the_sessions_listed(hermes):
    home, _atlas, _notes, db, con = hermes
    r = agents.get("hermes").reader()
    files = r.session_files(home)
    con.close()
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(db + suffix):
            os.remove(db + suffix)
    with open(db, "w") as fh:
        fh.write("not a database")
    r._stores.clear()
    assert r.session_files(home) == files


def test_agentsviews_hermes_schema_and_fixtures(world):
    """The older schema agentsview tests against, filled from its two
    transcript fixtures: no folder column, no active flag."""
    home, _state = world

    def fill(con):
        for sid, name in (("20260403_152700_aaaa1111", "session_basic.jsonl"),
                          ("20260403_150000_bbbb2222", "session_tools.jsonl")):
            with open(os.path.join(AV, "hermes", name), encoding="utf-8") as fh:
                lines = [json.loads(line) for line in fh if line.strip()]
            start = datetime.fromisoformat(lines[0]["timestamp"]).replace(tzinfo=timezone.utc).timestamp()
            session(con, sid, "cli", start - T0, model=lines[0].get("model"))
            for m in lines[1:]:
                at = datetime.fromisoformat(m["timestamp"]).replace(tzinfo=timezone.utc).timestamp() - T0
                extra = {k: m[k] for k in ("tool_call_id", "reasoning", "finish_reason") if k in m}
                if m.get("tool_calls"):
                    extra["tool_calls"] = m["tool_calls"]
                message(con, sid, m["role"], at, m.get("content"), **extra)

    con = make_db(os.path.join(home, ".hermes", "state.db"), fill, old=True)
    try:
        a = agents.get("hermes")
        files = a.reader().session_files(home)
        assert len(files) == 2
        # In start order: the tools session started first.
        tools, basic = (a.reader().read(p) for p in files)
        assert tools.first_user_text == "Read main.go" and tools.cwd is None and tools.title is None
        assert basic.first_user_text == "Fix the flaky date parsing test" and basic.user_turns == 1
        assert basic.started_at == "2026-04-03T15:27:00+00:00"
        assert [(i.kind, i.name or i.text) for i in a.session_items(files[0])] == [
            ("user", "Read main.go"), ("tool", "read_file"), ("agent", "main.go only declares the package.")]
    finally:
        con.close()


def test_hermes_feeds_the_scan_and_continue(hermes):
    from orbital_plugin.core import recap
    from orbital_plugin.core.scan import scan
    home, atlas, notes, _db, _con = hermes
    result = scan(now=NOW)
    assert result["sessions"]["hermes"] == {"found": 3, "kept": 3}
    by_folder = {p["folder"]: p for p in result["projects"]}
    assert by_folder[atlas]["sessions"]["hermes"] == 1
    assert "hermes" in {a.slug for a in agents.found(home)}
    listed = {(s.agent, s.native_id) for s in recap.project_sessions(atlas)}
    assert ("hermes", SID) in listed and ("hermes", CRON) not in listed
    assert ("hermes", ONESHOT) in {(s.agent, s.native_id) for s in recap.project_sessions(notes)}
    ref = next(s for s in recap.project_sessions(atlas) if s.agent == "hermes")
    block = recap.recap_block(ref, for_agent="claude-code")
    assert "Created hello.txt." in block and "hello.txt" in block
