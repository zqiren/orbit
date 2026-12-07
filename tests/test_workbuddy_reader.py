# SPDX-License-Identifier: GPL-3.0-or-later
"""WorkBuddy's sessions (core/agents/workbuddy_reader.py): its session files
and sub-agents' files, and its index ``workbuddy.db`` for deleted sessions,
the person's own titles and background automation runs. The store is
invented here in the shapes WorkBuddy 5.12 writes (record types and keys
seen on a real store, no real text), plus agentsview's MIT fixture
(tests/fixtures/agentsview/). What it gives the rest of the plugin: the
scan's session, the app's conversation rows, the short session, write
times, tokens, the folder's listing, and WorkBuddy's own files untouched."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3

import pytest

from conftest import NOW, snapshot
from orbital_plugin.core import agents

T0 = 1_794_740_400_000          # 2026-11-15T11:00:00Z in epoch ms
AV = os.path.join(os.path.dirname(__file__), "fixtures", "agentsview")

SID = "11111111-1111-4111-8111-111111111111"
DELETED = "22222222-2222-4222-8222-222222222222"
AUTOMATION = "33333333-3333-4333-8333-333333333333"
RELEASED = "44444444-4444-4444-8444-444444444444"
NO_ROW = "01a22819-4e3d-791a-bae5-8be93fe636cd"
CRASHED = "55555555-5555-4555-8555-555555555555"
TEAMMATE = "helper-a1b2c3d4"


def _ms(s: int) -> int:
    return T0 + s * 1000


def _iso(s: int) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(_ms(s) / 1000, tz=timezone.utc).isoformat()


def _jsonl(path: str, records: list[dict]) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


def _slug(folder: str) -> str:
    return folder.strip("/").replace("/", "-").replace(" ", "-")


def _user(rid: str, s: int, words: str, cwd: str | None = None, **pd) -> dict:
    text = ('<system-reminder data-role="user-context">\n(invented context)\n</system-reminder>\n'
            '<system-reminder data-role="additional-data">\n(invented state)\n</system-reminder>\n'
            f"<user_query>\n{words}\n</user_query>")
    rec = {"id": rid, "timestamp": _ms(s), "type": "message", "role": "user",
           "content": [{"type": "input_text", "text": text}], "sessionId": SID,
           "providerData": {"agent": "craft", **pd}}
    if cwd:
        rec["cwd"] = cwd
    return rec


def _say(rid: str, s: int, text: str, cwd: str, **pd) -> dict:
    return {"id": rid, "timestamp": _ms(s), "type": "message", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": text}], "cwd": cwd,
            "providerData": {"agent": "craft", "messageId": rid, **pd}}


def _call(cid: str, s: int, name: str, args: dict, cwd: str, tokens: int | None = None) -> dict:
    pd = {"agent": "craft", "messageId": "m-" + cid, "model": "invented-model"}
    if tokens is not None:
        pd["usage"] = {"requests": 1, "inputTokens": tokens - 10, "outputTokens": 10,
                       "totalTokens": tokens, "inputTokensDetails": [{"cached_tokens": 0}],
                       "outputTokensDetails": [{"reasoning_tokens": 0}]}
    return {"id": "fc-" + cid, "parentId": "x", "timestamp": _ms(s), "type": "function_call",
            "callId": cid, "name": name, "arguments": json.dumps(args), "sessionId": SID, "cwd": cwd,
            "providerData": pd}


def _result(cid: str, s: int, status: str = "completed") -> dict:
    return {"id": "fr-" + cid, "parentId": "x", "timestamp": _ms(s), "type": "function_call_result",
            "callId": cid, "name": "x", "status": status, "output": {"type": "text", "text": "(invented)"},
            "providerData": {}}


def make_index(root: str, rows: list[dict], *, runs: tuple[str, ...] = (), live: dict | None = None):
    """An invented ``workbuddy.db`` with the columns the reader reads (and a
    few it does not). ``live``: ``{id: custom title}`` written in WAL mode by
    a connection left open (returned), so it is only in the ``-wal``."""
    os.makedirs(root, exist_ok=True)
    con = sqlite3.connect(os.path.join(root, "workbuddy.db"))
    con.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, cwd TEXT, user_id TEXT, title TEXT, "
                "custom_title TEXT, status TEXT NOT NULL DEFAULT 'Pending', created_at INTEGER NOT NULL, "
                "updated_at INTEGER NOT NULL, deleted_at INTEGER, is_playground INTEGER NOT NULL DEFAULT 0, "
                "is_background_automation INTEGER, transport TEXT, "
                "released_from_automation_id TEXT)")
    con.execute("CREATE TABLE automation_runs (thread_id TEXT, automation_id TEXT, status TEXT)")
    for r in rows:
        con.execute("INSERT INTO sessions (id, cwd, title, custom_title, created_at, updated_at, deleted_at, "
                    "is_background_automation, released_from_automation_id, transport) "
                    "VALUES (?,?,?,?,?,?,?,?,?, 'local')",
                    (r["id"], r.get("cwd"), r.get("title"), r.get("custom_title"), r.get("created_at", T0),
                     T0, r.get("deleted_at"), r.get("automation"), r.get("released")))
    con.executemany("INSERT INTO automation_runs VALUES (?, 'auto-1', 'done')", [(i,) for i in runs])
    con.commit()
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    for sid, title in (live or {}).items():
        con.execute("UPDATE sessions SET custom_title = ? WHERE id = ?", (title, sid))
    con.commit()
    return con


@pytest.fixture
def wb(world):
    home, _state = world
    atlas = os.path.join(home, "work", "atlas")
    notes = os.path.join(home, "work", "notes app")
    for d in (atlas, notes):
        os.makedirs(d, exist_ok=True)
    root = os.path.join(home, ".workbuddy")
    projects = os.path.join(root, "projects")
    path = _jsonl(os.path.join(projects, _slug(atlas), SID + ".jsonl"), [
        {"type": "session-meta", "id": "sm1", "sessionId": SID, "timestamp": _ms(0),
         "meta": {"codebuddy.ai/hostKind": "unopted"}},
        _user("u1", 1, "Write the invented hello file", atlas, startsNewUserRequest=True),
        {"id": "r1", "type": "reasoning", "timestamp": _ms(2), "content": [{"text": "(never read)"}],
         "rawContent": [], "cwd": atlas},
        _say("a1", 3, "Writing it.", atlas),
        _call("c1", 4, "Write", {"file_path": os.path.join(atlas, "hello.txt"), "content": "hi"}, atlas,
              tokens=120),
        _result("c1", 5),
        # A write that never completed wrote nothing.
        _call("c2", 6, "Edit", {"filePath": os.path.join(atlas, "broken.txt"), "old_string": "a",
                                "new_string": "b"}, atlas, tokens=80),
        _result("c2", 7, status="incomplete"),
        {"type": "ai-title", "aiTitle": "Invented hello file", "sessionId": SID, "timestamp": _ms(8),
         "cwd": atlas},
        {"id": "a2", "timestamp": _ms(9), "type": "message", "role": "assistant", "status": "completed",
         "content": [{"type": "output_text", "text": "Created hello.txt."}], "cwd": atlas,
         "providerData": {"agent": "craft", "messageId": "a2",
                          "usage": {"inputTokens": 40, "outputTokens": 5, "totalTokens": 45}}},
        {"id": "t1", "type": "acp-terminal-state", "timestamp": _ms(10), "stopReason": "end_turn",
         "requestId": "q1", "rootRequestId": "q1", "attempt": 1, "cwd": atlas,
         "providerData": {"finishReason": "stop"}},
        # WorkBuddy's own messages: a task notification, a compaction summary.
        {"id": "n1", "timestamp": _ms(11), "type": "message", "role": "user", "cwd": atlas,
         "content": [{"type": "input_text", "text": "<task-notification>(invented)</task-notification>"}],
         "providerData": {"isMeta": True}},
        {"id": "n2", "timestamp": _ms(12), "type": "message", "role": "user", "cwd": atlas,
         "content": [{"type": "input_text", "text": "<cb_summary>(invented)</cb_summary>"}],
         "providerData": {"isCompactInternal": True, "isCompacted": True}},
        # A message edited and sent again: the first try is taken back.
        _user("u2", 20, "Now edit the invented intro", atlas, startsNewUserRequest=True),
        _say("a3", 21, "(an answer to the first try)", atlas),
        {"type": "resend-fork-notice", "id": "f1", "timestamp": _ms(22), "editedUserItemId": "u2"},
        _user("u3", 23, "Now edit the invented intro, gently", atlas, startsNewUserRequest=True),
        _call("c3", 24, "Edit", {"file_path": os.path.join(atlas, "INTRO.md"), "old_string": "a",
                                 "new_string": "b"}, atlas),
        _result("c3", 25),
        # The request failed: its notice is not a reply, its error is the stop.
        {"id": "e1", "timestamp": _ms(26), "type": "message", "role": "assistant", "status": "incomplete",
         "content": [{"type": "output_text", "text": "(invented notice)"}], "cwd": atlas,
         "providerData": {"agent": "craft", "skipRun": True, "error": {
             "message": "429 You exceeded your current quota, please retry later", "isNetworkError": False,
             "isRetryable": True, "isStreamTimeout": False}}},
    ])
    # A sub-agent of the session: its files are the session's.
    _jsonl(os.path.join(projects, _slug(atlas), SID, "subagents", "agent-1.jsonl"), [
        {"id": "s1", "timestamp": _ms(30), "type": "message", "role": "user", "cwd": atlas,
         "content": [{"type": "input_text", "text": "A sub-agent's invented task"}], "providerData": {}},
        _call("s2", 31, "Write", {"file_path": os.path.join(atlas, "sub.txt"), "content": "x"}, atlas,
              tokens=1000)])
    os.makedirs(os.path.join(projects, _slug(atlas), SID, "tool-results"))
    # Deleted, an automation run, and an automation run the person took over.
    for sid in (DELETED, AUTOMATION, RELEASED):
        _jsonl(os.path.join(projects, _slug(notes), sid + ".jsonl"), [
            dict(_user("u1", 40, f"Invented task of {sid[:4]}", notes), sessionId=sid),
            _say("a1", 41, "Done.", notes)])
    # A run of the engine outside the app: no row, older words with no query tag.
    _jsonl(os.path.join(projects, _slug(notes), NO_ROW + ".jsonl"), [
        {"id": "u1", "timestamp": _ms(50), "type": "message", "role": "user", "cwd": notes,
         "content": [{"type": "input_text", "text": "Reply with the invented word"}], "providerData": {}},
        _say("a1", 51, "Word.", notes)])
    # A session with no folder in its file (the index has it), and a title only in the index.
    _jsonl(os.path.join(projects, "x", CRASHED + ".jsonl"), [
        {"id": "u1", "timestamp": _ms(60), "type": "message", "role": "user", "sessionId": CRASHED,
         "content": [{"type": "input_text", "text": "<user_query>Look at the invented log</user_query>"}],
         "providerData": {}},
        _call("c1", 61, "Bash", {"command": "ls"}, notes)])
    # A teammate's session of an agent team: only the lead's messages to it, no person's words.
    _jsonl(os.path.join(projects, _slug(notes), TEAMMATE + ".jsonl"), [
        {"id": "u1", "timestamp": _ms(70), "type": "message", "role": "user", "cwd": notes,
         "content": [{"type": "input_text", "text": '<teammate-message teammate_id="lead">(invented)'
                      "</teammate-message>"}], "providerData": {"agent": "craft"}},
        _say("a1", 71, "On it.", notes)])
    # Not a session file: an id with other characters.
    _jsonl(os.path.join(projects, "x", "not a session.jsonl"), [{"type": "message"}])
    con = make_index(root, [
        {"id": SID, "cwd": atlas, "title": "Invented hello file", "created_at": _ms(0)},
        {"id": DELETED, "cwd": notes, "deleted_at": _ms(99)},
        {"id": AUTOMATION, "cwd": notes, "automation": 1},
        {"id": RELEASED, "cwd": notes, "automation": 1, "released": "auto-2", "title": RELEASED},
        {"id": CRASHED, "cwd": notes, "title": "Invented log check"},
        {"id": "66666666-6666-4666-8666-666666666666", "cwd": notes, "deleted_at": _ms(98)},
    ], live={SID: "My invented hello"})
    assert os.path.getsize(os.path.join(root, "workbuddy.db-wal")) > 0
    yield home, atlas, notes, path
    con.close()


def test_workbuddy_is_read_from_its_files_and_index(wb):
    home, atlas, notes, path = wb
    a = agents.get("workbuddy")
    # Read, started only by opening its app, nothing continued in it, not plugged into.
    assert a.reads and a.starts and a.app_opens == agents.APP_ONLY and not a.starts_in_terminal
    assert not a.receives and not a.plugs and not a.reopens and not a.app_sessions
    assert a.tokens is not None and a.capabilities()["tokens"] and a.capabilities()["conversation"]
    before = snapshot(os.path.join(home, ".workbuddy"))
    files = a.reader().session_files(home)
    # Deleted and automation runs are not listed; the run taken over is.
    assert sorted(os.path.basename(f)[:-6] for f in files) == sorted([SID, RELEASED, NO_ROW, CRASHED,
                                                                     TEAMMATE])
    # A teammate's session holds no words of the person's: no session.
    assert a.reader().read(next(f for f in files if TEAMMATE in f)) is None
    s = a.reader().read(path)
    assert s.native_id == SID and s.cwd == atlas
    # The person's own title (only in the index's log) over the generated one.
    assert s.title == "My invented hello"
    assert s.started_at == _iso(0) and s.ended_at == _iso(24)
    assert s.first_user_text == "Write the invented hello file"
    assert s.last_user_text == "Now edit the invented intro, gently" and s.user_turns == 2
    assert s.creates == {os.path.join(atlas, "hello.txt"): 1, os.path.join(atlas, "sub.txt"): 1}
    assert s.edits == {os.path.join(atlas, "INTRO.md"): 1}
    assert s.stop.cause == "usage_limit"
    conv = a.conversation(path, native_id=SID)
    rows = json.dumps(conv.rows)
    replies = [r["_meta"]["reply"] for r in conv.rows if r["_meta"].get("event") == "sub_agent_terminal"]
    assert "Created hello.txt." in replies[0]
    for hidden in ("(invented context)", "(invented state)", "(never read)", "(invented notice)",
                   "(an answer to the first try)", "task-notification", "cb_summary"):
        assert hidden not in rows, hidden
    # The run taken over is the person's; an index title that is only the id is no title.
    r = next(a.reader().read(f) for f in files if RELEASED in f)
    assert r.title is None and r.first_user_text == f"Invented task of {RELEASED[:4]}"
    n = next(a.reader().read(f) for f in files if NO_ROW in f)
    assert n.cwd == notes and n.first_user_text == "Reply with the invented word" and n.title is None
    c = next(a.reader().read(f) for f in files if CRASHED in f)
    assert c.cwd == notes and c.title == "Invented log check" and c.stop.cause == "interrupted"
    # Not listed, and not read on their own either.
    assert a.reader().read(os.path.join(home, ".workbuddy", "projects", _slug(notes),
                                        DELETED + ".jsonl")) is None
    # WorkBuddy's own files are as they were, with nothing beside them.
    assert snapshot(os.path.join(home, ".workbuddy")) == before


def test_workbuddy_short_session_writes_and_tokens(wb):
    home, atlas, _notes, path = wb
    a = agents.get("workbuddy")
    items = a.session_items(path)
    assert [(i.kind, i.name or i.text) for i in items] == [
        ("user", "Write the invented hello file"), ("agent", "Writing it."), ("tool", "Write"),
        ("tool", "Edit"), ("agent", "Created hello.txt."), ("user", "Now edit the invented intro, gently"),
        ("tool", "Edit")]
    assert items[2].target == "hello.txt" and items[2].writes and not items[3].writes
    assert dict(a.write_times(path)) == {os.path.join(atlas, "hello.txt"): _iso(4),
                                         os.path.join(atlas, "INTRO.md"): _iso(24),
                                         os.path.join(atlas, "sub.txt"): _iso(31)}
    assert a.actions_after_last_words(path) == [
        {"name": "Edit", "arguments": json.dumps({"file_path": os.path.join(atlas, "INTRO.md"),
                                                  "old_string": "a", "new_string": "b"})}]
    # Each reply once, with the sub-agent's added to its session.
    tok = a.tokens
    files = dict(tok.files(home))
    assert files[path] is None and sum(1 for p in files.values() if p == path) == 1
    entries = {p: {**tok.read(p), **tok.file_fields(parent)} for p, parent in files.items()}
    assert tok.rollup(entries)[path] == 120 + 80 + 45 + 1000
    chunks = b"".join(a.transcript_chunks(path))
    assert b"sub.txt" in chunks and b"hello.txt" in chunks


def test_workbuddy_with_no_index_reads_the_files_alone(wb):
    home, atlas, _notes, path = wb
    a = agents.get("workbuddy")
    root = os.path.join(home, ".workbuddy")
    for name in os.listdir(root):
        if name.startswith("workbuddy.db"):
            os.rename(os.path.join(root, name), os.path.join(root, "moved-" + name))
    a.reader()._index.clear()
    files = a.reader().session_files(home)
    assert len(files) == 7              # nothing to tell deleted and automation runs apart
    s = a.reader().read(path)
    assert s.title == "Invented hello file" and s.cwd == atlas     # the file's own title
    # An index that is not a database: the files alone, never an error.
    with open(os.path.join(root, "workbuddy.db"), "w") as fh:
        fh.write("not a database")
    a.reader()._index.clear()
    assert len(a.reader().session_files(home)) == 7


def test_agentsviews_workbuddy_fixture(world, tmp_path):
    home, _state = world
    folder = os.path.join(home, ".workbuddy", "projects", "-home-user-code-app")
    os.makedirs(folder)
    path = os.path.join(folder, SID + ".jsonl")
    shutil.copyfile(os.path.join(AV, "workbuddy", "session.jsonl"), path)
    a = agents.get("workbuddy")
    s = a.reader().read(path)
    assert s.cwd == "/home/user/code/app" and s.title == "Check disk usage"
    assert s.first_user_text == "Check which directory uses the most disk" and s.user_turns == 1
    assert [(i.kind, i.name or i.text) for i in a.session_items(path)] == [
        ("user", "Check which directory uses the most disk"), ("tool", "Bash"),
        ("agent", "node_modules takes most of the space.")]
    entries = {p: {**a.tokens.read(p), **a.tokens.file_fields(parent)} for p, parent in a.tokens.files(home)}
    assert a.tokens.rollup(entries) == {path: 24 + 69}


def test_workbuddy_feeds_the_scan_and_continue(wb):
    from orbital_plugin.core import recap
    from orbital_plugin.core.scan import scan
    home, atlas, notes, path = wb
    result = scan(now=NOW)
    assert result["sessions"]["workbuddy"] == {"found": 4, "kept": 4}
    by_folder = {p["folder"]: p for p in result["projects"]}
    assert by_folder[atlas]["sessions"]["workbuddy"] == 1
    assert "workbuddy" in {a.slug for a in agents.found(home)}
    listed = {(s.agent, s.native_id) for s in recap.project_sessions(atlas)}
    assert ("workbuddy", SID) in listed
    listed = {(s.agent, s.native_id) for s in recap.project_sessions(notes)}
    assert listed >= {("workbuddy", RELEASED), ("workbuddy", NO_ROW), ("workbuddy", CRASHED)}
    assert ("workbuddy", DELETED) not in listed and ("workbuddy", AUTOMATION) not in listed
    ref = next(s for s in recap.project_sessions(atlas) if s.agent == "workbuddy")
    block = recap.recap_block(ref, for_agent="claude-code")
    assert "Created hello.txt." in block and "hello.txt" in block
