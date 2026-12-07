# SPDX-License-Identifier: GPL-3.0-or-later
"""The plugin's own session readers (core/agents/own_reader.py): Kimi Code
(its 2.7 event log, and the 2.1 format where it still exists), Cursor's
command line (its chats, its protocol-mode sessions, its transcript) and
Antigravity (its plain transcript and its index). Each agent's store is
invented here by a small writer in the shapes the agents' files were seen
in; no real session text. What each gives the rest of the plugin: the scan's
session (folder, title, times, the stop cause, files created and edited),
the app's conversation rows, the short session's items, each write's time,
the folder's listing for continue, and the agent's own files untouched."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3

import pytest

from conftest import NOW, snapshot
from orbital_plugin.core import agents, short_session

T0 = 1_794_740_400_000          # 2026-11-15T11:00:00Z in epoch ms


def _ms(offset_s: int) -> int:
    return T0 + offset_s * 1000


def _iso(offset_s: int) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(_ms(offset_s) / 1000, tz=timezone.utc).isoformat()


def _jsonl(path: str, records: list[dict]) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


@pytest.fixture
def home(world):
    home, _state = world
    for d in ("atlas", "notes app"):
        os.makedirs(os.path.join(home, "work", d), exist_ok=True)
    return home


def _atlas(home: str) -> str:
    return os.path.join(home, "work", "atlas")


# --------------------------------------------------------------------------
# Kimi Code
# --------------------------------------------------------------------------


def kimi_session(home: str, folder: str, sid: str, wire: list[dict], *, title: str | None = None,
                 child: bool = False, subagents: dict[str, list[dict]] | None = None) -> str:
    """An invented Kimi Code session: ``state.json`` and the main agent's
    ``wire.jsonl`` (and sub-agents' logs)."""
    sdir = os.path.join(home, ".kimi-code", "sessions", "wd_atlas_0123456789ab", f"session_{sid}")
    os.makedirs(sdir, exist_ok=True)
    state = {"id": f"session_{sid}", "version": 1, "cwd": folder, "createdAt": _ms(0),
             "updatedAt": _ms(60), "archived": False, "agents": {}, "isCustomTitle": False,
             "custom": {"child_session_kind": "child"} if child else {}}
    if title:
        state["title"] = title
    with open(os.path.join(sdir, "state.json"), "w", encoding="utf-8") as fh:
        json.dump(state, fh)
    for name, recs in (subagents or {}).items():
        _jsonl(os.path.join(sdir, "agents", name, "wire.jsonl"), recs)
    return _jsonl(os.path.join(sdir, "agents", "main", "wire.jsonl"), wire)


def _kuser(text: str, t: int, *, kind: str = "user", hook: str | None = None) -> dict:
    parts = []
    if hook:
        parts.append({"type": "text", "text": f'<hook_result hook_event="UserPromptSubmit">\n{hook}\n'
                      "</hook_result>", "meta": {"contentType": "text/xml",
                                                  "source": "user prompt submit hook"}})
    parts.append({"type": "text", "text": text})
    return {"type": "context.append_message", "agentId": "main", "time": _ms(t),
            "message": {"role": "user", "content": parts, "toolCalls": [], "origin": {"kind": kind}}}


def _kloop(event: dict, t: int) -> dict:
    return {"type": "context.append_loop_event", "agentId": "main", "event": event, "time": _ms(t)}


def _kstep(uuid: str, turn: str, step: int, t: int, parts: list, finish: str = "stop") -> list[dict]:
    out = [_kloop({"type": "step.begin", "uuid": uuid, "turnId": turn, "step": step}, t)]
    for p in parts:
        if p[0] == "text":
            out.append(_kloop({"type": "content.part", "stepUuid": uuid, "turnId": turn,
                               "part": {"type": "text", "text": p[1]}}, t))
        elif p[0] == "think":
            out.append(_kloop({"type": "content.part", "stepUuid": uuid, "turnId": turn,
                               "part": {"type": "think", "think": p[1]}}, t))
        else:
            out.append(_kloop({"type": "tool.call", "stepUuid": uuid, "turnId": turn,
                               "toolCallId": f"c-{uuid}-{p[1]}", "name": p[1], "args": p[2]}, t))
            out.append(_kloop({"type": "tool.result", "toolCallId": f"c-{uuid}-{p[1]}",
                               "result": {"output": "(invented output)", "isError": False}}, t))
    out.append(_kloop({"type": "step.end", "uuid": uuid, "turnId": turn, "step": step,
                       "finishReason": finish}, t))
    return out


def _kend(turn: int, t: int, reason: str = "completed", message: str | None = None) -> dict:
    rec = {"type": "turn.ended", "agentId": "main", "turnId": turn, "reason": reason, "time": _ms(t)}
    if message:
        rec["error"] = {"code": "provider_error", "message": message}
    return rec


KIMI_ID = "0a1b2c3d-0000-4000-8000-00000000c0de"


@pytest.fixture
def kimi(home):
    atlas = _atlas(home)
    wire = [
        {"type": "metadata", "protocol_version": "1.5", "created_at": _ms(0)},
        {"type": "turn.prompt", "agentId": "main", "turnId": 1, "time": _ms(0)},
        _kuser("Fix the invented parser in atlas", 0, hook="Orbit: this folder's memory"),
        _kuser("<system>today's date</system>", 0, kind="injection"),
        *_kstep("s1", "1", 1, 10, [("think", "(never read)"), ("text", "Looking at it."),
                                   ("call", "Write", {"path": "notes/plan.md", "content": "x"})],
                finish="tool_calls"),
        # A step that failed and was retried at the same index: dropped.
        *_kstep("s2", "1", 2, 20, [("text", "Half a sentence")], finish="error"),
        *_kstep("s3", "1", 2, 30, [("call", "Edit", {"path": os.path.join(atlas, "src", "parser.py"),
                                                     "old_string": "a", "new_string": "b"}),
                                   ("text", "Done: the parser is fixed.")]),
        _kend(1, 31),
        _kuser("Now run the invented tests", 40),
        _kend(2, 41, "failed", "403 Your current subscription does not have access to this model"),
    ]
    sub = {"agent-7": [_kloop({"type": "step.begin", "uuid": "x1", "turnId": "1", "step": 1}, 15),
                       _kloop({"type": "tool.call", "stepUuid": "x1", "turnId": "1",
                               "toolCallId": "k", "name": "Write",
                               "args": {"path": os.path.join(atlas, "docs", "sub.md")}}, 15),
                       _kloop({"type": "step.end", "uuid": "x1", "turnId": "1", "step": 1,
                               "finishReason": "stop"}, 15)]}
    path = kimi_session(home, atlas, KIMI_ID, wire, title="Invented parser fix", subagents=sub)
    return home, atlas, path


def test_kimi_code_is_read_in_its_current_format(kimi):
    home, atlas, path = kimi
    a = agents.get("kimi-code")
    assert a.reads and a.capabilities()["sessions"] and a.capabilities()["conversation"]
    assert a.tokens is None                               # no figure, never zero
    s = a.reader().read(path)
    assert s.native_id == f"session_{KIMI_ID}" and s.cwd == atlas
    assert s.title == "Invented parser fix"
    assert s.started_at == _iso(0) and s.ended_at == _iso(40)
    # The prompt hook's text in front of the person's words is not theirs.
    assert s.first_user_text == "Fix the invented parser in atlas"
    assert s.user_turns == 2
    # The files, the sub-agent's included; the failed step's words are gone.
    assert set(s.creates) == {os.path.join(atlas, "notes", "plan.md"),
                              os.path.join(atlas, "docs", "sub.md")}
    assert set(s.edits) == {os.path.join(atlas, "src", "parser.py")}
    assert s.stop.cause == "network_auth"
    conv = a.conversation(path, native_id=s.native_id)
    assert conv.rows[0]["_meta"]["agent"] == "kimi-code"
    assert "Kimi Code" in conv.rows[0]["content"]
    replies = [r["_meta"]["reply"] for r in conv.rows if r["_meta"].get("event") == "sub_agent_terminal"]
    assert len(replies) == 1
    assert "Looking at it." in replies[0] and "Done: the parser is fixed." in replies[0]
    assert "Half a sentence" not in replies[0] and "(never read)" not in replies[0]
    assert "(tools: Write ×1, Edit ×1)" in replies[0]
    users = [r["content"] for r in conv.rows if r["role"] == "user"]
    assert users == ["Fix the invented parser in atlas", "Now run the invented tests"]


def test_kimi_code_short_session_writes_and_last_actions(kimi):
    _home, atlas, path = kimi
    a = agents.get("kimi-code")
    items = a.session_items(path)
    assert [(i.kind, i.name or i.text) for i in items] == [
        ("user", "Fix the invented parser in atlas"), ("agent", "Looking at it."),
        ("tool", "Write"), ("tool", "Edit"), ("agent", "Done: the parser is fixed."),
        ("user", "Now run the invented tests")]
    assert items[2].target == os.path.join("notes", "plan.md") and items[2].writes
    assert items[3].target == os.path.join("src", "parser.py") and items[3].writes
    short = short_session.for_session(a, a.reader().read(path))
    assert short.agent_name == "Kimi Code" and "Invented parser fix" in short.lead()
    writes = dict(a.write_times(path))
    assert writes == {os.path.join(atlas, "notes", "plan.md"): _iso(10),
                      os.path.join(atlas, "src", "parser.py"): _iso(30),
                      os.path.join(atlas, "docs", "sub.md"): _iso(15)}
    # The last round said nothing after the person's words.
    assert a.actions_after_last_words(path) == []


def test_kimi_code_older_format_undo_and_child_sessions(home):
    atlas = _atlas(home)
    old = kimi_session(home, atlas, "0a1b2c3d-0000-4000-8000-000000000001", [
        {"type": "context.append_message", "time": _ms(0),
         "message": {"role": "user", "content": "Rename the invented module"}},
        {"type": "context.append_message", "time": _ms(5),
         "message": {"role": "assistant", "content": [{"type": "text", "text": "Renamed."}],
                     "toolCalls": [{"function": {"name": "WriteFile", "arguments": json.dumps(
                         {"path": os.path.join(atlas, "mod.py")})}}]}},
        {"type": "context.append_message", "time": _ms(6),
         "message": {"role": "tool", "content": "(invented output)"}},
        _kend(1, 6),
        # Undone: the person's second message and what followed are taken back.
        _kuser("Delete the invented module", 10),
        *_kstep("u1", "2", 1, 11, [("text", "Deleting.")]),
        {"type": "context.undo", "agentId": "main", "count": 1, "time": _ms(12)},
    ])
    s = agents.get("kimi-code").reader().read(old)
    assert s.user_turns == 1 and s.last_user_text == "Rename the invented module"
    assert s.creates == {os.path.join(atlas, "mod.py"): 1} and s.stop is None
    conv = agents.get("kimi-code").conversation(old)
    assert any("Renamed." in (r["_meta"].get("reply") or "") for r in conv.rows)
    assert not any("Deleting." in (r["_meta"].get("reply") or "") for r in conv.rows)
    child = kimi_session(home, atlas, "0a1b2c3d-0000-4000-8000-000000000002",
                         [_kuser("A sub-agent's invented task", 0)], child=True)
    assert agents.get("kimi-code").reader().read(child) is None


# --------------------------------------------------------------------------
# Cursor's command line
# --------------------------------------------------------------------------


def _varint(n: int) -> bytes:
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def cursor_store(path: str, messages: list[dict], *, name: str = "New Agent",
                 written_order: list[int] | None = None) -> None:
    """An invented ``store.db``: each message a JSON blob under its sha256,
    the root a protobuf blob listing them (field 1) with a few other fields,
    and ``meta`` key 0 as hex JSON. ``written_order``: the rows' insertion
    order (the root's order is the conversation's)."""
    blobs = [json.dumps(m).encode("utf-8") for m in messages]
    ids = [hashlib.sha256(b).digest() for b in blobs]
    root = b"".join(b"\x0a" + _varint(32) + i for i in ids)
    root += b"\x2a" + _varint(5) + b"hello" + b"\x50" + _varint(3)      # f5 bytes, f10 int
    root_id = hashlib.sha256(root).hexdigest()
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE blobs (id TEXT PRIMARY KEY, data BLOB)")
    con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    for k in written_order or range(len(blobs)):
        con.execute("INSERT INTO blobs VALUES (?, ?)", (ids[k].hex(), blobs[k]))
    con.execute("INSERT INTO blobs VALUES (?, ?)", (root_id, root))
    meta = {"agentId": "a", "latestRootBlobId": root_id, "name": name, "mode": "default",
            "createdAt": _ms(0)}
    con.execute("INSERT INTO meta VALUES ('0', ?)", (json.dumps(meta).encode().hex(),))
    con.commit()
    con.close()


def _cquery(text: str, stamp: str = "Sunday, Nov 15, 2026, 7:00 pm (UTC+8)") -> str:
    return f"<timestamp>{stamp}</timestamp>\n<user_query>\n{text}\n</user_query>"


def cursor_chat(home: str, folder: str, sid: str, *, meta: dict | None = None) -> str:
    d = os.path.join(home, ".cursor", "chats", hashlib.md5(folder.encode()).hexdigest(), sid)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta or {"schemaVersion": 1, "createdAtMs": _ms(0), "hasConversation": True,
                           "updatedAtMs": _ms(90), "cwd": folder}, fh)
    return os.path.join(d, "meta.json")


CHAT_ID = "1b2c3d4e-0000-4000-8000-0000000000c1"
ACP_ID = "1b2c3d4e-0000-4000-8000-0000000000c2"
FAILED_ID = "1b2c3d4e-0000-4000-8000-0000000000c3"


@pytest.fixture
def cursor(home):
    atlas = _atlas(home)
    notes = os.path.join(home, "work", "notes app")
    chat = cursor_chat(home, atlas, CHAT_ID)
    messages = [
        {"role": "system", "content": "(invented system prompt)"},
        {"role": "user", "content": "<agent_skills>(invented context)</agent_skills>"},
        {"role": "user", "content": [{"type": "text", "text": _cquery("Create the invented hello file")}]},
        {"role": "assistant", "id": "m1", "content": [
            {"type": "reasoning", "text": "", "signature": "(opaque)"},
            {"type": "text", "text": "Creating it."},
            {"type": "tool-call", "toolCallId": "t1", "toolName": "Write",
             "args": {"path": os.path.join(atlas, "hello.txt"), "contents": "hi"}}]},
        {"role": "tool", "id": "t1", "content": [{"type": "tool-result", "toolCallId": "t1",
                                                  "toolName": "Write", "result": "(ok)"}]},
        {"role": "assistant", "id": "m2", "content": [{"type": "text", "text": "Created hello.txt."}]},
    ]
    # Rows written out of order: the root blob gives the conversation's order.
    cursor_store(os.path.join(os.path.dirname(chat), "store.db"), messages,
                 written_order=[5, 0, 1, 2, 3, 4])
    # A protocol-mode session that stopped on a tool call.
    acp = os.path.join(home, ".cursor", "acp-sessions", ACP_ID)
    os.makedirs(acp)
    with open(os.path.join(acp, "meta.json"), "w") as fh:
        json.dump({"schemaVersion": 1, "cwd": notes, "title": "Invented notes cleanup"}, fh)
    cursor_store(os.path.join(acp, "store.db"), [
        {"role": "user", "content": [{"type": "text", "text": _cquery(
            "Tidy the invented notes", "Sunday, Nov 15, 2026, 3:05 am (UTC-8)")}]},
        {"role": "assistant", "id": "m1", "content": [
            {"type": "tool-call", "toolCallId": "t1", "toolName": "Shell",
             "args": {"command": "ls notes"}}]}], name="Invented notes cleanup")
    # A command-line chat with only its transcript: the model was refused.
    failed = cursor_chat(home, atlas, FAILED_ID)
    # Its folder slug: the folder with each run of other characters as "-".
    _jsonl(os.path.join(home, ".cursor", "projects", re.sub(r"[^A-Za-z0-9]+", "-", atlas).strip("-"),
                        "agent-transcripts", FAILED_ID, FAILED_ID + ".jsonl"), [
        {"role": "user", "message": {"content": [{"type": "text", "text": _cquery(
            "Write the invented changelog")}]}},
        {"type": "turn_ended", "status": "error",
         "error": "Model unavailable on Free: pick another model"}])
    # A chat nobody wrote in: no session.
    cursor_chat(home, atlas, "1b2c3d4e-0000-4000-8000-0000000000c4")
    return home, atlas, notes, chat, os.path.join(acp, "meta.json"), failed


def test_cursor_is_read_from_its_chats_and_protocol_sessions(cursor):
    home, atlas, notes, chat, acp, failed = cursor
    a = agents.get("cursor")
    # Read, and opened bare from the launcher; nothing continued in it.
    assert a.reads and a.starts and not a.receives and not a.plugs and a.tokens is None
    assert len(a.reader().session_files(home)) == 4
    before = snapshot(os.path.join(home, ".cursor"))
    s = a.reader().read(chat)
    assert s.native_id == CHAT_ID and s.cwd == atlas and s.title is None   # "New Agent" is no title
    assert s.started_at == _iso(0)
    assert s.last_user_at == "2026-11-15T11:00:00+00:00"                     # 7:00 pm UTC+8
    assert s.ended_at == _iso(90)                                           # updatedAtMs
    assert s.first_user_text == "Create the invented hello file" and s.user_turns == 1
    assert s.creates == {os.path.join(atlas, "hello.txt"): 1} and s.stop is None
    conv = a.conversation(chat, native_id=CHAT_ID)
    reply = next(r["_meta"]["reply"] for r in conv.rows
                 if r["_meta"].get("event") == "sub_agent_terminal")
    assert reply.index("Creating it.") < reply.index("Created hello.txt.")
    assert "(invented context)" not in json.dumps(conv.rows)
    p = a.reader().read(acp)
    assert p.title == "Invented notes cleanup" and p.cwd == notes
    assert p.last_user_at == "2026-11-15T11:05:00+00:00"                     # 3:05 am UTC-8
    assert p.stop.cause == "interrupted"                                     # stopped on a tool call
    assert a.actions_after_last_words(acp) == [{"name": "Shell", "arguments": {"command": "ls notes"}}]
    f = a.reader().read(failed)
    assert f.first_user_text == "Write the invented changelog"
    assert f.stop.cause == "model_unavailable"
    # Read from copies: the agent's own files are as they were, with nothing beside them.
    assert snapshot(os.path.join(home, ".cursor")) == before


def test_cursor_short_session_and_write_times(cursor):
    _home, atlas, _notes, chat, _acp, _failed = cursor
    a = agents.get("cursor")
    items = a.session_items(chat)
    assert [(i.kind, i.name or i.text) for i in items] == [
        ("user", "Create the invented hello file"), ("agent", "Creating it."), ("tool", "Write"),
        ("agent", "Created hello.txt.")]
    assert items[2].target == "hello.txt" and items[2].writes
    # The tool call carries no time of its own.
    assert a.write_times(chat) == []


# --------------------------------------------------------------------------
# Antigravity
# --------------------------------------------------------------------------


def agy_index(root: str, rows: list[dict], parents: list[tuple[str, str]] = (),
              live: dict | None = None) -> sqlite3.Connection:
    """An invented index. ``live``: ``{conversation id: workspace uris}``
    written after it is in WAL mode by a connection left open (returned), so
    that row is only in the ``-wal`` file, as while Antigravity runs."""
    os.makedirs(root, exist_ok=True)
    con = sqlite3.connect(os.path.join(root, "conversation_summaries.db"))
    con.execute("CREATE TABLE `conversation_summaries` (`conversation_id` text,`title` text NOT NULL "
                "DEFAULT \"\",`preview` text NOT NULL DEFAULT \"\",`step_count` integer NOT NULL "
                "DEFAULT 0,`last_modified_time` datetime NOT NULL,`workspace_uris` text NOT NULL,"
                "`status` text NOT NULL DEFAULT \"\",`parent_conversation_id` text)")
    con.execute("CREATE TABLE conversation_parents (conversation_id TEXT PRIMARY KEY, "
                "parent_id TEXT NOT NULL) WITHOUT ROWID")
    for r in rows:
        con.execute("INSERT INTO conversation_summaries (conversation_id, title, step_count, "
                    "last_modified_time, workspace_uris, parent_conversation_id) VALUES (?,?,?,?,?,?)",
                    (r["id"], r.get("title", ""), 3, "2026-11-15 11:00:00+00:00",
                     json.dumps(r["uris"]) if r.get("uris") else "", r.get("parent", "")))
    con.executemany("INSERT INTO conversation_parents VALUES (?, ?)", list(parents))
    con.commit()
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_autocheckpoint=0")
    for cid, uris in (live or {}).items():
        con.execute("UPDATE conversation_summaries SET workspace_uris = ? WHERE conversation_id = ?",
                    (json.dumps(uris), cid))
    con.commit()
    return con


def agy_conversation(root: str, cid: str, records: list[dict], *, compact: list[dict] | None = None) -> str:
    logs = os.path.join(root, "brain", cid, ".system_generated", "logs")
    _jsonl(os.path.join(logs, "transcript_full.jsonl"), records)
    return _jsonl(os.path.join(logs, "transcript.jsonl"), compact or records)


def _step(i: int, kind: str, t: int, content: str = "", **extra) -> dict:
    return {"step_index": i, "source": "USER_EXPLICIT" if kind == "USER_INPUT" else "MODEL",
            "type": kind, "status": "DONE", "created_at": _iso(t).replace("+00:00", "Z"),
            "content": content, **extra}


def _request(text: str) -> str:
    return (f"<USER_REQUEST>\n{text}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\n(invented state)\n"
            "</ADDITIONAL_METADATA>")


AGY_ID = "2c3d4e5f-0000-4000-8000-0000000000a1"


@pytest.fixture
def agy(home):
    root = os.path.join(home, ".gemini", "antigravity-cli")
    notes = os.path.join(home, "work", "notes app")
    long_words = "Write the invented release notes " + "and more " * 50
    records = [
        _step(0, "USER_INPUT", 0, _request(long_words.strip())),
        _step(1, "SYSTEM_MESSAGE", 1, "<SYSTEM_MESSAGE>(invented)</SYSTEM_MESSAGE>"),
        _step(2, "PLANNER_RESPONSE", 10, "I'll write them.", thinking="(never read)",
              tool_calls=[{"name": "write_to_file", "args": {
                  "TargetFile": os.path.join(notes, "RELEASE.md"), "CodeContent": "x"}}]),
        _step(3, "GENERIC", 11, "(invented tool output)"),
        _step(4, "PLANNER_RESPONSE", 20, "Done: the notes are written.", tool_calls=[]),
        _step(5, "USER_INPUT", 30, _request("Now edit the invented intro")),
        _step(6, "PLANNER_RESPONSE", 35, "", tool_calls=[{"name": "replace_file_content", "args": {
            "TargetFile": os.path.join(notes, "INTRO.md")}}]),
        _step(7, "GENERIC", 36, "(invented tool output)"),
        _step(8, "ERROR_MESSAGE", 40, "", error="You exceeded your current quota, please retry"),
    ]
    compact = [dict(records[0], content=records[0]["content"][:80], truncated_fields=["content"]),
               *records[1:]]
    path = agy_conversation(root, AGY_ID, records, compact=compact)
    child = "2c3d4e5f-0000-4000-8000-0000000000a2"
    agy_conversation(root, child, [_step(0, "USER_INPUT", 5, _request("A sub-agent's invented task"))])
    con = agy_index(root, [{"id": AGY_ID}, {"id": child, "uris": ["file://" + notes]}],
                    parents=[(child, AGY_ID)],
                    live={AGY_ID: ["file://" + notes.replace(" ", "%20")]})
    assert os.path.getsize(os.path.join(root, "conversation_summaries.db-wal")) > 0
    yield home, notes, path, long_words.strip()
    con.close()


def test_antigravity_is_read_from_its_plain_transcript(agy):
    home, notes, path, words = agy
    a = agents.get("antigravity")
    assert a.reads and a.starts and not a.receives and not a.plugs and a.tokens is None
    assert a.command == "agy" and a.acp_command() is None       # its protocol mode: never
    before = snapshot(os.path.join(home, ".gemini"))
    assert len(a.reader().session_files(home)) == 2
    s = a.reader().read(path)
    # The folder is only in the index's log: read from a copy with it.
    assert s.native_id == AGY_ID and s.cwd == notes and s.title is None
    # The end is the last words or tool call; the error's own time is not a reply's.
    assert s.started_at == _iso(0) and s.ended_at == _iso(35)
    assert s.first_user_text == words                           # the full transcript's, not cut
    assert s.user_turns == 2
    assert s.creates == {os.path.join(notes, "RELEASE.md"): 1}
    assert s.edits == {os.path.join(notes, "INTRO.md"): 1}
    assert s.stop.cause == "usage_limit"
    conv = a.conversation(path, native_id=AGY_ID)
    replies = [r["_meta"]["reply"] for r in conv.rows if r["_meta"].get("event") == "sub_agent_terminal"]
    assert "Done: the notes are written." in replies[0] and "(never read)" not in replies[0]
    assert "(invented tool output)" not in json.dumps(conv.rows)
    items = a.session_items(path)
    assert [(i.kind, i.name or i.text[:9]) for i in items] == [
        ("user", "Write the"), ("agent", "I'll writ"), ("tool", "write_to_file"),
        ("agent", "Done: the"), ("user", "Now edit "), ("tool", "replace_file_content")]
    assert items[2].target == "RELEASE.md" and items[2].writes
    assert dict(a.write_times(path)) == {os.path.join(notes, "RELEASE.md"): _iso(10),
                                         os.path.join(notes, "INTRO.md"): _iso(35)}
    assert a.actions_after_last_words(path) == [
        {"name": "replace_file_content", "arguments": {"TargetFile": os.path.join(notes, "INTRO.md")}}]
    # A sub-agent's conversation is its parent's, not a session of its own.
    child = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(path)))),
                         "2c3d4e5f-0000-4000-8000-0000000000a2", ".system_generated", "logs",
                         "transcript.jsonl")
    assert a.reader().read(child) is None
    assert snapshot(os.path.join(home, ".gemini")) == before


# --------------------------------------------------------------------------
# All three in the rest of the plugin
# --------------------------------------------------------------------------


def test_the_new_readers_feed_the_scan_and_continue(kimi, cursor, agy):
    from orbital_plugin.core import recap
    from orbital_plugin.core.scan import scan
    home = kimi[0]
    result = scan(now=NOW)
    assert result["sessions"]["kimi-code"] == {"found": 1, "kept": 1}
    assert result["sessions"]["cursor"] == {"found": 3, "kept": 3}
    assert result["sessions"]["antigravity"] == {"found": 1, "kept": 1}
    by_folder = {p["folder"]: p for p in result["projects"]}
    atlas = _atlas(home)
    assert by_folder[atlas]["sessions"]["kimi-code"] == 1
    assert by_folder[atlas]["sessions"]["cursor"] == 2
    # Found on this machine by its store.
    assert {"kimi-code", "cursor", "antigravity"} <= {a.slug for a in agents.found(home)}
    # Continue lists the folder's sessions of every agent read.
    listed = {(s.agent, s.native_id) for s in recap.project_sessions(atlas)}
    assert {("kimi-code", f"session_{KIMI_ID}"), ("cursor", CHAT_ID), ("cursor", FAILED_ID)} <= listed
    notes = os.path.join(home, "work", "notes app")
    listed = {(s.agent, s.native_id) for s in recap.project_sessions(notes)}
    assert listed == {("cursor", ACP_ID), ("antigravity", AGY_ID)}
    ref = next(s for s in recap.project_sessions(notes) if s.agent == "antigravity")
    block = recap.recap_block(ref, for_agent="claude-code")
    assert "Done: the notes are written." in block and "RELEASE.md" in block
