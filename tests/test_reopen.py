# SPDX-License-Identifier: GPL-3.0-or-later
"""A session continued from the launcher in its own agent reopens with that
agent's own resume of it, in its folder, nothing typed, the launch noted
with the session's ref (docs/architecture.md §29). Each agent's resume is
declared in its own module (``resume``), with the id it wants mapped from
the one its reader keeps (``reopen_id``), proved here on sessions written in
each reader's own fixture shapes. A session its agent cannot reopen is never
opened as an empty session under the name of a continue: the launcher's row
opens the picker, and the host refuses it. Another agent's session is never
"continued" with nothing typed in an agent Orbit cannot land it in.

Invented sessions only; no agent is run."""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import time

import pytest

from orbital_plugin import app as plugin_app
from orbital_plugin.core import agents, events, hostos, paths, places, search
from orbital_plugin.dashboard import start as start_mod
from test_dash_pages import cc, cc_path
from test_front import _write
from test_levels import pi_session
from test_own_readers import (
    _cquery, _kend, _kstep, _kuser, _ms, _request, _step, agy_conversation, agy_index, cursor_chat,
    cursor_store, kimi_session,
)
from test_opencode_reader import kilo_one, opencode_one
from test_server import Client

MACOS = hostos.for_platform("darwin")
NOW = "2026-11-17T06:00:00Z"
CC_ID = "66666666-0000-4000-8000-000000000001"
MM_ID = "mvs_0b1c2d3e4f5a6b7c8d9e"
PI_ID = "0b1c2d3e-0000-4000-8000-0000000000b1"
KIMI_ID = "0a1b2c3d-0000-4000-8000-00000000c0d1"
CHAT_ID = "1b2c3d4e-0000-4000-8000-0000000000d1"
ACP_ID = "1b2c3d4e-0000-4000-8000-0000000000d2"
AGY_ID = "2c3d4e5f-0000-4000-8000-0000000000b1"
AGY_APP_ID = "2c3d4e5f-0000-4000-8000-0000000000b2"
# The agents that reopen a session of their own, and their commands.
REOPENING = {"claude-code": "claude", "codex": "codex", "minimax-code": "mcode", "pi": "pi",
             "kimi-code": "kimi", "cursor": "agent", "antigravity": "agy", "opencode": "opencode",
             "kilo-code": "kilo", "hermes": "hermes"}
OC_ID = "ses_reopen0000000000000001"
KILO_ID = "ses_reopen0000000000000002"


# --------------------------------------------------------------------------
# Each agent's store, in its reader's own shapes
# --------------------------------------------------------------------------


def mm_session(home: str, folder: str, sid: str = MM_ID) -> str:
    """An invented MiniMax Code session (``sources/minimax_code.py``'s
    layout): ``manifest.json`` with the ``mvs_…`` id, ``messages.jsonl``, and
    the runtime database's row, the only record of its folder."""
    v2 = os.path.join(home, ".minimax", "v2")
    b64 = base64.urlsafe_b64encode(sid.encode()).decode().rstrip("=")
    sdir = os.path.join(v2, "sessions", "2026", "11", "15", f"110000-session_{b64}")
    os.makedirs(sdir, exist_ok=True)
    with open(os.path.join(sdir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"sessionId": sid}, fh)
    path = os.path.join(sdir, "messages.jsonl")
    with open(path, "w", encoding="utf-8") as fh:
        for rec in (
                {"message_id": "m1", "turn_id": "turn_1", "message": {
                    "role": "user", "content": [{"type": "text", "text": "Sort the invented receipts"}],
                    "timestamp": _ms(0)}},
                {"message_id": "m2", "turn_id": "turn_1", "message": {
                    "role": "assistant", "content": [{"type": "text", "text": "Sorted them."}],
                    "stopReason": "stop", "timestamp": _ms(20)}}):
            fh.write(json.dumps(rec) + "\n")
    os.makedirs(os.path.join(v2, "sqlite"), exist_ok=True)
    con = sqlite3.connect(os.path.join(v2, "sqlite", "runtime-state.sqlite"))
    con.execute("CREATE TABLE IF NOT EXISTS local_runtime_sessions (session_id TEXT, workspace_dir TEXT,"
                " title TEXT, status TEXT, error_message TEXT, archived INTEGER, parent_session_id TEXT,"
                " session_kind TEXT, created_at_ms INTEGER, updated_at_ms INTEGER,"
                " history_relative_dir TEXT)")
    con.execute("INSERT INTO local_runtime_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (sid, folder, "Invented receipts", "completed", None, 0, None, "conversation",
                 _ms(0), _ms(20), None))
    con.commit()
    con.close()
    return path


def kimi_one(home: str, folder: str) -> str:
    return kimi_session(home, folder, KIMI_ID, [
        {"type": "metadata", "protocol_version": "1.5", "created_at": _ms(0)},
        _kuser("Rename the invented photos", 0),
        *_kstep("s1", "1", 1, 10, [("text", "Renamed them.")]),
        _kend(1, 11)], title="Invented photos")


def cursor_both(home: str, folder: str) -> tuple[str, str]:
    """A command-line chat and a protocol-mode session, both in ``folder``."""
    chat = cursor_chat(home, folder, CHAT_ID)
    cursor_store(os.path.join(os.path.dirname(chat), "store.db"), [
        {"role": "user", "content": [{"type": "text", "text": _cquery("Write the invented hello file")}]},
        {"role": "assistant", "id": "m1", "content": [{"type": "text", "text": "Written."}]}])
    acp = os.path.join(home, ".cursor", "acp-sessions", ACP_ID)
    os.makedirs(acp)
    with open(os.path.join(acp, "meta.json"), "w") as fh:
        json.dump({"schemaVersion": 1, "cwd": folder, "title": "Invented protocol session"}, fh)
    cursor_store(os.path.join(acp, "store.db"), [
        {"role": "user", "content": [{"type": "text", "text": _cquery("Tidy the invented notes")}]},
        {"role": "assistant", "id": "m1", "content": [{"type": "text", "text": "Tidied."}]}])
    return chat, os.path.join(acp, "meta.json")


def agy_both(home: str, folder: str) -> tuple[str, str]:
    """A conversation of agy's own data folder, its store there, and one of
    the app's."""
    out = []
    for data, cid in (("antigravity-cli", AGY_ID), ("antigravity", AGY_APP_ID)):
        root = os.path.join(home, ".gemini", data)
        out.append(agy_conversation(root, cid, [
            _step(0, "USER_INPUT", 0, _request("Write the invented release notes")),
            _step(1, "PLANNER_RESPONSE", 10, "Written.", tool_calls=[])]))
        agy_index(root, [{"id": cid, "uris": ["file://" + folder]}]).close()
        os.makedirs(os.path.join(root, "conversations"), exist_ok=True)
        with open(os.path.join(root, "conversations", cid + ".db"), "wb") as fh:
            fh.write(b"(invented store)")
    return out[0], out[1]


# --------------------------------------------------------------------------
# Each agent's own resume, from its reader's own session
# --------------------------------------------------------------------------


def _read(slug: str, path: str):
    s = agents.get(slug).reader().read(path)
    assert s is not None
    return s


def _reopen(slug: str, path: str):
    a = agents.get(slug)
    s = _read(slug, path)
    rid = a.reopen_id(s.native_id, s.path)
    return s, rid, (a.open_command(None, session=rid) if rid else None)


def test_minimax_code_reopens_by_its_session_id(world):
    home, _state = world
    path = mm_session(home, os.path.join(home, "work"))
    s, rid, launch = _reopen("minimax-code", path)
    assert s.native_id == MM_ID and rid == MM_ID
    assert launch == agents.Launch(("mcode", "--session", MM_ID), False)
    # with the dashboard's message: after "--", the screen's first message
    assert agents.get("minimax-code").open_command("go on", session=MM_ID).argv == (
        "mcode", "--session", MM_ID, "--", "go on")


def test_pi_reopens_by_its_session_file(world):
    home, _state = world
    path = pi_session(home, os.path.join(home, "work"), PI_ID)
    s, rid, launch = _reopen("pi", path)
    # the reader keeps the header's id; Pi is handed the file it read
    assert s.native_id == PI_ID and rid == path == s.path
    assert launch.argv == ("pi", "--session", path)
    # its resume takes no message: refused, never dropped
    assert agents.get("pi").open_command("go on", session=path) is None
    os.remove(path)
    assert agents.get("pi").reopen_id(PI_ID, path) is None          # gone: nothing to reopen


def test_kimi_code_reopens_by_its_state_id(world):
    home, _state = world
    path = kimi_one(home, os.path.join(home, "work"))
    s, rid, launch = _reopen("kimi-code", path)
    assert s.native_id == rid == f"session_{KIMI_ID}"
    assert launch.argv == ("kimi", "--session", f"session_{KIMI_ID}")


def test_cursor_reopens_its_chats_only(world):
    home, _state = world
    folder = os.path.join(home, "work")
    chat, acp = cursor_both(home, folder)
    s, rid, launch = _reopen("cursor", chat)
    assert s.native_id == rid == CHAT_ID and launch.argv == ("agent", "--resume", CHAT_ID)
    # a protocol-mode session is not one of its chats; a chat kept under
    # another folder's hash is not where its resume looks
    s, rid, launch = _reopen("cursor", acp)
    assert s.native_id == ACP_ID and rid is None and launch is None
    elsewhere = cursor_chat(home, os.path.join(home, "other"), CHAT_ID,
                            meta={"schemaVersion": 1, "cwd": folder, "createdAtMs": _ms(0)})
    assert agents.get("cursor").reopen_id(CHAT_ID, elsewhere) is None


def test_antigravity_reopens_its_own_data_folder_s_conversations(world):
    home, _state = world
    cli, app = agy_both(home, os.path.join(home, "work"))
    s, rid, launch = _reopen("antigravity", cli)
    assert s.native_id == rid == AGY_ID and launch.argv == ("agy", f"--conversation={AGY_ID}")
    s, rid, launch = _reopen("antigravity", app)
    assert s.native_id == AGY_APP_ID and rid is None            # the app's: agy would not find it
    os.remove(os.path.join(home, ".gemini", "antigravity-cli", "conversations", AGY_ID + ".db"))
    assert agents.get("antigravity").reopen_id(AGY_ID, cli) is None   # its store is gone


def test_claude_code_and_codex_declare_the_resume_they_build():
    for slug in ("claude-code", "codex"):
        a = agents.get(slug)
        assert a.reopens and a.reopen_id("abc", None) == "abc"
        built = tuple(p.replace("{session}", "abc") for p in a.resume)
        assert a._launch(built, None, False) == a.open_command(None, session="abc")
        assert a._launch(built, "go on", False) == a.open_command("go on", session="abc")


def test_each_resume_is_its_own_module_s_and_no_id_reads_as_a_flag():
    for a in agents.known():
        # declared in the agent's own class (its own module), nowhere else
        own = "resume" in type(a).__dict__
        assert a.reopens == own == (a.slug in REOPENING), a.slug
        if own:
            assert a.command == REOPENING[a.slug]
            for bad in ("", "-rf", "--help", "a\nb", "{prompt}"):
                assert a.reopen_id(bad, None) is None, (a.slug, bad)
    # the generic layer names no agent and no agent's flag
    folder = os.path.join(os.path.dirname(start_mod.__file__))
    for name in ("start.py", "feed.py"):
        with open(os.path.join(folder, name), encoding="utf-8") as fh:
            text = fh.read()
        for flag in ("--session", "--resume", "--conversation", "mcode", "kimi", "agy"):
            assert flag not in text, (name, flag)


# --------------------------------------------------------------------------
# The launcher
# --------------------------------------------------------------------------


@pytest.fixture
def reopen_world(tmp_path, monkeypatch):
    """``(client, home, folder, state, paths by ref)``: one folder in no
    project with a session of each agent that reopens (two of Cursor, two of
    Antigravity) and a Claude Code session; the host's routes on it, the
    index built; every command found at ``/fake/bin``."""
    home = str(tmp_path / "home")
    loose = os.path.join(home, "work", "loose")
    os.makedirs(loose)
    _write(cc_path(home, loose, CC_ID), [
        cc(CC_ID, loose, "2026-11-16T10:00:00Z", "user", text="Plan the invented trip"),
        cc(CC_ID, loose, "2026-11-16T10:00:09Z", "assistant", text="The plan is ready.")])
    files = {f"minimax-code:{MM_ID}": mm_session(home, loose),
             f"pi:{PI_ID}": pi_session(home, loose, PI_ID),
             f"kimi-code:session_{KIMI_ID}": kimi_one(home, loose)}
    chat, acp = cursor_both(home, loose)
    cli, app = agy_both(home, loose)
    files.update({f"cursor:{CHAT_ID}": chat, f"cursor:{ACP_ID}": acp,
                  f"antigravity:{AGY_ID}": cli, f"antigravity:{AGY_APP_ID}": app,
                  f"opencode:{OC_ID}": opencode_one(home, loose, OC_ID),
                  f"kilo-code:{KILO_ID}": kilo_one(home, loose, KILO_ID)})
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    monkeypatch.setenv(events.NOW_ENV, NOW)
    monkeypatch.setattr(hostos, "_current", MACOS)
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    for a in agents.known():
        if a.slug in REOPENING:
            monkeypatch.setattr(type(a), "find_command", lambda self: f"/fake/bin/{self.command}")
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    state = paths.state_dir()
    try:
        assert live.wait(30) and live.wait_tokens(30)
        end = time.monotonic() + 30
        while time.monotonic() < end:
            st = search.status(state)
            if st["complete"] and st["sessions"] == 10:
                break
            time.sleep(0.05)
        assert search.status(state)["sessions"] == 10
        yield Client(srv), home, loose, state, files
    finally:
        srv.shutdown()


URL = "/api/plugin/launcher/start"


def test_a_session_continued_in_its_own_agent_reopens_it(reopen_world, monkeypatch):
    c, _home, loose, state, files = reopen_world
    want = {f"minimax-code:{MM_ID}": ["/fake/bin/mcode", "--session", MM_ID],
            f"pi:{PI_ID}": ["/fake/bin/pi", "--session", files[f"pi:{PI_ID}"]],
            f"kimi-code:session_{KIMI_ID}": ["/fake/bin/kimi", "--session", f"session_{KIMI_ID}"],
            f"cursor:{CHAT_ID}": ["/fake/bin/agent", "--resume", CHAT_ID],
            f"antigravity:{AGY_ID}": ["/fake/bin/agy", f"--conversation={AGY_ID}"],
            f"opencode:{OC_ID}": ["/fake/bin/opencode", "-s", OC_ID],
            f"kilo-code:{KILO_ID}": ["/fake/bin/kilo", "-s", KILO_ID],
            f"claude-code:{CC_ID}": ["/fake/bin/claude", "--resume", CC_ID]}
    for ref, argv in want.items():
        agent = ref.split(":", 1)[0]
        status, body, _ = c.call("POST", URL, {"agent": agent, "folder": loose, "session": ref,
                                               "dry_run": True})
        assert status == 200, (ref, body)
        assert body["how"] == "own" and body["argv"] == argv and body["sent"] is None, ref
        assert body["permission"] is None and body["folder"] == loose
    # the row says whether Enter reopens it (else Enter opens the picker)
    rows = {r["ref"]: r for r in c.get("/api/plugin/launcher/sessions?limit=50")["sessions"]}
    assert set(rows) == set(want) | {f"cursor:{ACP_ID}", f"antigravity:{AGY_APP_ID}"}
    assert {ref for ref, r in rows.items() if r.get("reopens")} == set(want)
    # really opened: the terminal is given exactly that, and the launch is
    # noted with the session's ref (the owner's report: ref None, a new session)
    opened = []
    monkeypatch.setattr(MACOS, "open_terminal",
                        lambda folder, argv, **k: opened.append((folder, list(argv))) or "Terminal")
    for ref in (f"minimax-code:{MM_ID}", f"pi:{PI_ID}", f"cursor:{CHAT_ID}"):
        agent = ref.split(":", 1)[0]
        status, body, _ = c.call("POST", URL, {"agent": agent, "folder": loose, "session": ref})
        assert status == 200 and body["launched"] and opened[-1] == (loose, want[ref])
        last = places.launched(state)[-1]
        assert (last["agent"], last["ref"], last["folder"], last["place"]) == (agent, ref, loose, "cli")


def test_a_session_its_agent_cannot_reopen_is_never_an_empty_continue(reopen_world, monkeypatch):
    c, _home, loose, state, _files = reopen_world
    opened = []
    monkeypatch.setattr(MACOS, "open_terminal", lambda *a, **k: opened.append(a) or "Terminal")
    for ref in (f"cursor:{ACP_ID}", f"antigravity:{AGY_APP_ID}"):
        status, body, _ = c.call("POST", URL, {"agent": ref.split(":", 1)[0], "folder": loose,
                                               "session": ref})
        assert status == 409 and "cannot continue" in body["detail"], ref
    assert opened == [] and places.launched(state) == []


def test_another_agent_s_session_is_offered_only_where_it_lands(reopen_world, monkeypatch):
    c, _home, loose, state, _files = reopen_world
    by = {a["slug"]: a for a in c.get("/api/plugin/launcher/agents")["agents"]}
    # Claude Code and Codex land it; MiniMax Code would open empty (its
    # plugin needs a typed "continue"); the others take nothing
    assert {s for s, a in by.items() if a["receives"]} == {"claude-code", "codex"}
    assert by["minimax-code"]["receives"] is False and by["minimax-code"]["starts"]
    opened = []
    monkeypatch.setattr(MACOS, "open_terminal", lambda *a, **k: opened.append(a) or "Terminal")
    status, body, _ = c.call("POST", URL, {"agent": "minimax-code", "folder": loose,
                                           "session": f"claude-code:{CC_ID}"})
    assert (status, body) == (409, {"detail": "MiniMax Code cannot continue this session with "
                                              "nothing typed", "kind": "needs_words"})
    assert opened == [] and places.launched(state) == []
    # the other way stays as it was: Claude Code lands MiniMax Code's session
    status, body, _ = c.call("POST", URL, {"agent": "claude-code", "folder": loose,
                                           "session": f"minimax-code:{MM_ID}", "dry_run": True})
    assert status == 200 and body["how"] == "short" and body["sent"] is None
