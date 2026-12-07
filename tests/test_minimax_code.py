# SPDX-License-Identifier: GPL-3.0-or-later
"""MiniMax Code's plug-in side (``core/agents/minimax_code.py``,
``minimax_runtime.py``): the hook dialect, its package, the limit, the
tool server's folder, the app's sessions, the record step that is off.
Invented data only; MiniMax itself is never started."""

from __future__ import annotations

import io
import json
import os
import sqlite3

import pytest

from agent_side import event as hook_event, make_project, run_hook, write_jsonl
from orbital_plugin import mcp_server
from orbital_plugin.core import agents, record
from orbital_plugin.core.agents import minimax_runtime, package

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MM = agents.get("minimax-code")
ACP_TURN = "6cdd842d-0491-437f-bfa7-e946e7196d56"
TUI_TURN = "turn_mwwe4s18_hg0h5w"


def mm_event(kind: str, cwd: str, **fields) -> str:
    """A MiniMax hook input: Claude Code's shape plus its own fields."""
    data = json.loads(hook_event(kind, cwd, session_id=fields.pop("session_id", "mvs_1"),
                                 transcript_path=fields.pop("transcript_path", ""), **fields))
    data.setdefault("prompt_id", TUI_TURN)
    return json.dumps(data)


# --------------------------------------------------------------------------
# Levels, dialect, package
# --------------------------------------------------------------------------


def test_levels_and_what_is_off():
    assert MM.reads and MM.starts and MM.plugs
    caps = MM.capabilities()
    assert caps["load"] and caps["tools"] and caps["start"] and caps["record"]
    assert not caps["dispatch_to"]
    # The record step is on, written in the agent's reply: the end hook's
    # extra step cannot use tools, and its input carries the reply.
    assert MM.record_off is None and MM.record_via == agents.RECORD_BY_REPLY
    assert MM.dialect.can_block_stop and MM.dialect.fires_twice and MM.dialect.gives_last_reply
    assert MM.load_event == agents.SESSION_START
    assert MM.continue_commands == ("/orbit:continue",)
    assert MM.interactive_command("continue").argv == ("mcode", "--", "continue")
    assert MM.interactive_command(None).argv == ("mcode",)
    assert MM.headless_command("x") is None and MM.dispatch_command("x") is None


def test_the_dialect_reads_minimax_input_and_answers_in_claude_shape():
    ev = MM.dialect.parse(mm_event("stop", "/w", again=True, prompt_id=ACP_TURN))
    assert ev.kind == agents.ROUND_END and ev.second_firing and ev.turn_id == ACP_TURN
    ev = MM.dialect.parse(mm_event("prompt", "/w", prompt="continue"))
    assert ev.kind == agents.PROMPT and ev.prompt == "continue" and ev.turn_id == TUI_TURN
    out = json.loads(MM.dialect.render(ev, agents.AddContext("ctx", "note")).stdout)
    assert out == {"systemMessage": "note", "hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit", "additionalContext": "ctx"}}
    stop = MM.dialect.parse(mm_event("stop", "/w"))
    assert json.loads(MM.dialect.render(stop, agents.BlockStop("r")).stdout) == {
        "decision": "block", "reason": "r"}
    assert stop.last_reply is None
    # The Stop input's ``last_assistant_message`` is the turn's last reply.
    again = MM.dialect.parse(mm_event("stop", "/w", again=True,
                                      last_assistant_message="<orbit-record></orbit-record>"))
    assert again.second_firing and again.last_reply == "<orbit-record></orbit-record>"
    # Only at the end of a round.
    assert MM.dialect.parse(mm_event("prompt", "/w", prompt="x",
                                     last_assistant_message="y")).last_reply is None


def test_the_limit_is_measured_in_utf16_units():
    assert MM.context_limit_for(agents.SESSION_START) == 9_500
    assert MM.context_limit_for(agents.PROMPT) == 9_500
    assert MM.context_size("abc") == 3
    assert MM.context_size("汉字") == 2            # characters, not bytes
    assert MM.context_size("😀") == 2              # one astral character: two units
    assert MM.context_fits(agents.PROMPT, "汉" * 9_500)
    assert not MM.context_fits(agents.PROMPT, "x" * 9_501)


def test_plugin_minimax_code_is_what_the_adapter_renders():
    root = os.path.join(REPO, "plugin", MM.install.package)
    for rel, text in package.files(MM).items():
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            assert fh.read() == text, rel
    hooks = json.loads(package.files(MM)["hooks/hooks.json"])["hooks"]
    assert set(hooks) == {"SessionStart", "UserPromptSubmit", "Stop"}
    for entries in hooks.values():
        handler = entries[0]["hooks"][0]
        # MiniMax drops a hook whose timeout is over 10 s without a word.
        assert handler["timeout"] == 10
        assert handler["command"] == '"$HOME/.local/bin/orbit" hook minimax-code 2>/dev/null || true'
    # The other agents keep theirs (Codex trusts a hook by its text).
    for slug in ("claude-code", "codex"):
        a = agents.get(slug)
        assert a.install.hook_timeout is None
        for entries in package.hooks_json(a)["hooks"].values():
            assert entries[0]["hooks"][0]["timeout"] == package.HOOK_TIMEOUT_S == 30
    # No marketplace file of its own: it installs by copy.
    assert MM.install.marketplace is None
    assert set(package.marketplace_files()) == {".claude-plugin/marketplace.json",
                                                ".agents/plugins/marketplace.json"}


# --------------------------------------------------------------------------
# Install and state
# --------------------------------------------------------------------------


def _db(data: str) -> str:
    path = os.path.join(data, minimax_runtime.DB)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE local_runtime_plugin_local_disabled (canonical_root TEXT PRIMARY KEY,
            updated_at_ms INTEGER NOT NULL);
        CREATE TABLE local_runtime_sessions (session_id TEXT PRIMARY KEY, record_json TEXT NOT NULL,
            updated_at_ms INTEGER NOT NULL);
        CREATE TABLE local_runtime_turn_ingress (turn_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
            source TEXT NOT NULL, status TEXT NOT NULL, accepted_at_ms INTEGER NOT NULL,
            input_metadata_json TEXT NOT NULL DEFAULT '{}');
    """)
    con.commit()
    con.close()
    return path


def _turn(db: str, turn: str, session: str, pid: int, status: str, at: int, workspace: str):
    con = sqlite3.connect(db)
    meta = {"source": "api", "pluginHookSession": {"ownership": {
        "claimId": f"turn-lease:{pid}:abc.def", "turnId": turn}}}
    con.execute("INSERT INTO local_runtime_turn_ingress VALUES (?,?,?,?,?,?)",
                (turn, session, "turn", status, at, json.dumps(meta)))
    con.execute("INSERT OR REPLACE INTO local_runtime_sessions VALUES (?,?,?)",
                (session, json.dumps({"sessionId": session, "workspaceDir": workspace}), at))
    con.commit()
    con.close()


def test_install_copies_the_package_and_enables_it(tmp_path, monkeypatch):
    data = tmp_path / "mmdata"
    monkeypatch.setenv("MINIMAX_DATA_DIR", str(data))
    market = os.path.join(REPO, "plugin")
    steps = MM.install_commands(market)
    dest = os.path.join(str(data), "plugins", "orbit")
    assert steps[0].argv[1:] == ("-m", "orbital_plugin.core.agents.minimax_runtime", "copy",
                                 os.path.join(market, "minimax-code"), dest)
    assert steps[0].stdin_devnull
    assert MM.plugin_state() == {"installed": False, "enabled": False}
    assert minimax_runtime.copy_package(os.path.join(market, "minimax-code"), dest) == 0
    assert minimax_runtime.copy_package(os.path.join(market, "minimax-code"), dest) == 0
    assert sorted(os.listdir(os.path.join(str(data), "plugins"))) == ["orbit"]
    assert MM.plugin_state() == {"installed": True, "enabled": True}       # no database yet
    assert MM.plugged_in() and MM.user_step() is None
    assert MM.installed_package() == dest
    db = _db(str(data))
    assert MM.plugin_state()["enabled"]
    con = sqlite3.connect(db)
    con.execute("INSERT INTO local_runtime_plugin_local_disabled VALUES (?, 1)",
                (os.path.realpath(dest),))
    con.commit()
    con.close()
    assert MM.plugin_state() == {"installed": True, "enabled": False}
    assert "switched off" in MM.user_step()


def test_the_runtime_database_is_only_ever_read_from_a_copy(tmp_path, monkeypatch):
    data = str(tmp_path / "mmdata")
    db = _db(data)
    _turn(db, TUI_TURN, "mvs_a", 4242, "accepted", 10, "/proj/a")
    opened = []
    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda p, *a, **k: opened.append(p) or real(p, *a, **k))
    before = os.stat(db).st_mtime_ns, open(db, "rb").read()
    monkeypatch.setattr(minimax_runtime, "agent_pid", lambda *a, **k: 4242)
    assert minimax_runtime.session_folder(data) == "/proj/a"
    assert minimax_runtime.session_id(data) == "mvs_a"
    assert minimax_runtime.disabled_roots(data) == set()
    assert opened and all(os.path.realpath(p) != os.path.realpath(db) for p in opened)
    assert (os.stat(db).st_mtime_ns, open(db, "rb").read()) == before


# --------------------------------------------------------------------------
# The tool server's folder
# --------------------------------------------------------------------------


def test_the_session_folder_is_the_turn_the_agent_process_claimed(tmp_path, monkeypatch):
    data = str(tmp_path / "mmdata")
    db = _db(data)
    monkeypatch.setattr(minimax_runtime, "agent_pid", lambda *a, **k: 4242)
    monkeypatch.setattr(minimax_runtime, "process_cwd", lambda pid: "/where/it/started")
    # No record yet (the interactive screen before its first message): the
    # agent process's own folder.
    assert minimax_runtime.session_folder(data) == "/where/it/started"
    _turn(db, "t1", "mvs_old", 4242, "completed", 10, "/proj/old")
    _turn(db, "t2", "mvs_other", 9999, "accepted", 30, "/proj/someone-else")
    assert minimax_runtime.session_folder(data) == "/proj/old"       # its last turn
    _turn(db, "t3", "mvs_now", 4242, "accepted", 20, "/proj/now")
    assert minimax_runtime.session_folder(data) == "/proj/now"       # the one it runs now
    assert minimax_runtime.session_id(data) == "mvs_now"
    # Another process's claim never counts (pid 424 is a prefix of 4242).
    monkeypatch.setattr(minimax_runtime, "agent_pid", lambda *a, **k: 424)
    assert minimax_runtime.session_folder(data) == "/where/it/started"


@pytest.mark.parametrize("damage", ["garbage", "no_table", "bad_meta", "no_agent"])
def test_the_lookup_never_raises(tmp_path, monkeypatch, damage):
    data = str(tmp_path / "mmdata")
    monkeypatch.setattr(minimax_runtime, "agent_pid", lambda *a, **k: 4242)
    monkeypatch.setattr(minimax_runtime, "process_cwd", lambda pid: "/fallback")
    path = os.path.join(data, minimax_runtime.DB)
    os.makedirs(os.path.dirname(path))
    if damage == "garbage":
        open(path, "wb").write(b"not a database" * 100)
    elif damage == "no_table":
        sqlite3.connect(path).close()
    else:
        _db(data)
        con = sqlite3.connect(path)
        con.execute("INSERT INTO local_runtime_turn_ingress VALUES ('t','s','turn','accepted',1,?)",
                    ("turn-lease:4242: {not json",))
        con.commit()
        con.close()
    if damage == "no_agent":
        monkeypatch.setattr(minimax_runtime, "agent_pid", lambda *a, **k: None)
        assert minimax_runtime.session_folder(data) is None
    else:
        assert minimax_runtime.session_folder(data) == "/fallback"
    assert minimax_runtime.session_id(data) is None
    assert MM.tool_server_folder() in (None, "/fallback")


class _Out(io.BytesIO):
    pass


def _tools(server) -> list[str]:
    return [t["name"] for t in server.tools()]


def test_the_default_tool_server_path_is_unchanged_for_claude_code_and_codex(tmp_path,
                                                                         monkeypatch):
    ws = make_project(str(tmp_path))
    monkeypatch.chdir(ws)
    for slug in ("claude-code", "codex"):
        adapter = agents.get(slug)
        assert adapter.tool_server_folder() is None
        server = mcp_server.Server(slug, _Out())
        assert server.folder == os.getcwd() and server.project.workspace == ws
        before = (server.folder, server.project, server.runner)
        server._follow_folder()
        assert (server.folder, server.project, server.runner) == before


def test_the_minimax_tool_server_follows_the_session_folder(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.chdir(home)                    # MiniMax starts it in the home folder
    said = {"folder": None}
    monkeypatch.setattr(type(MM), "tool_server_folder", lambda self: said["folder"])
    server = mcp_server.Server("minimax-code", _Out())
    assert server.folder == str(home)          # nothing said yet: its own folder
    said["folder"] = ws
    server._follow_folder()
    assert server.folder == ws and server.project.workspace == ws and server.project.is_project
    assert "dispatch" in _tools(server) or "continue" in _tools(server)
    # Said at start-up: used at once.
    server = mcp_server.Server("minimax-code", _Out())
    assert server.folder == ws
    # A relative or failing answer is ignored.
    monkeypatch.setattr(type(MM), "tool_server_folder", lambda self: 1 / 0)
    assert mcp_server.Server("minimax-code", _Out()).folder == str(home)


# --------------------------------------------------------------------------
# Sessions the Orbital app started
# --------------------------------------------------------------------------


def test_a_session_the_app_drives_over_its_protocol_gets_nothing(monkeypatch):
    app_env = {"AGENT_OS_DATA_DIR": "/x", "PATH": "/bin"}
    monkeypatch.setattr(minimax_runtime, "agent_environment", lambda: app_env)
    acp = MM.dialect.parse(mm_event("start", "/w", prompt_id=ACP_TURN))
    tui = MM.dialect.parse(mm_event("start", "/w"))
    hook_env = {"PATH": "/bin", "HOME": "/h"}          # what MiniMax gives a hook
    assert MM.app_started(hook_env, acp, False) is True
    assert MM.app_started(hook_env, tui, False) is False       # the screen, exec: never
    # The agent process not under the app (an ACP client of the person's own).
    monkeypatch.setattr(minimax_runtime, "agent_environment", lambda: {"PATH": "/bin"})
    assert MM.app_started(hook_env, acp, False) is False
    monkeypatch.setattr(minimax_runtime, "agent_environment", lambda: None)
    assert MM.app_started(hook_env, acp, False) is False
    # The tool server is given the agent's whole environment.
    assert MM.app_started(app_env, None, True) is True
    assert MM.app_started({}, None, False) is False


def test_process_environment_reads_this_process():
    env = minimax_runtime.process_environment(os.getpid())
    if env is None:
        pytest.skip("this system does not give a process's environment")
    assert env.get("HOME") == os.environ.get("HOME")


# --------------------------------------------------------------------------
# The hooks, in-process
# --------------------------------------------------------------------------


def _transcript(tmp_path, records) -> str:
    return write_jsonl(str(tmp_path / "t" / "x.compatible.jsonl"), records)


def _wrote(tmp_path, name="a.txt") -> str:
    return _transcript(tmp_path, [
        {"type": "user", "timestamp": "2026-11-25T17:17:13Z",
         "message": {"role": "user", "content": [{"type": "text", "text": "make it"}]}},
        {"type": "assistant", "timestamp": "2026-11-25T17:17:14Z", "message": {
            "role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "write",
                                              "input": {"path": name, "content": "hi"}}]}}])


# What the real model replied at the record step (MiniMax-M3, 0.6.8,
# docs/evidence/minimax-record/REPORT.md), on the invented project's lines.
REAL_REPLY = """<orbit-record>
<add path="orbital/PROJECT_STATE.md">
## Parser
- The invented parser reads three formats.
</add>
<remove path="orbital/PROJECT_STATE.md">
- The invented parser reads two formats.
</remove>
<add path="orbital/DECISIONS.md">
- parse_tsv is a separate one-line function mirroring parse rather than a parameterized parse.
</add>
</orbit-record>"""


def test_load_at_the_first_message_and_the_record_step_in_the_reply(tmp_path, world):
    ws = make_project(str(tmp_path))
    empty = _transcript(tmp_path, [])
    out = run_hook("minimax-code", mm_event("start", ws, transcript_path=empty))
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "Every invented widget is painted teal" in ctx
    assert MM.context_size(ctx) <= 9_500
    # A round that wrote a file: the stop is blocked with the reply form.
    path = _wrote(tmp_path)
    assert MM.round_changes(path, ws) == (["a.txt"], False)
    out = run_hook("minimax-code", mm_event("stop", ws, transcript_path=path,
                                            last_assistant_message="Done."))
    assert out["decision"] == "block"
    reason = out["reason"]
    assert reason.startswith("[Orbital memory] Your last turn is ending.")
    assert "Files this turn changed: a.txt" in reason
    assert "do not call any tool" in reason and "<orbit-record>" in reason
    assert reason.endswith("If nothing durable happened, reply exactly: nothing to record")
    with open(record.pending_path(ws), encoding="utf-8") as fh:
        note = json.load(fh)
    assert note["via"] == "reply" and note["agent"] == "minimax-code" and note["session"] == "mvs_1"
    state_before = open(os.path.join(ws, "orbital", "PROJECT_STATE.md")).read()

    # The second firing carries the reply: Orbit writes it, under the app's rules.
    out = run_hook("minimax-code", mm_event("stop", ws, transcript_path=path, again=True,
                                            last_assistant_message=REAL_REPLY))
    assert out == {"systemMessage": "Orbit · Demo · +2 in project memory"}
    assert not record.has_pending(ws)
    state = open(os.path.join(ws, "orbital", "PROJECT_STATE.md")).read()
    assert "two formats" in state_before and "two formats" not in state
    lines = state.splitlines()
    i = lines.index("- The invented parser reads three formats.")
    assert "by:minimax-code" in lines[i + 1] and "session:minimax-code:mvs_1" in lines[i + 1]
    dec = open(os.path.join(ws, "orbital", "DECISIONS.md")).read()
    assert "<!--mem id:widgets-teal created:2026-11-01 touched:2026-11-01-->" in dec
    assert dec.count("by:minimax-code") == 1
    from orbital_plugin.core import events
    got = [e for e in events.read() if e["event"] in ("record_ask", "record_reply", "record")]
    assert [e["event"] for e in got] == ["record_ask", "record_reply", "record"]
    assert got[0]["via"] == "reply" and got[1]["blocks"] == 3 and got[2]["added"] == 2


def test_a_reply_without_the_form_is_asked_once_more(tmp_path, world):
    ws = make_project(str(tmp_path))
    path = _wrote(tmp_path)
    assert run_hook("minimax-code", mm_event("stop", ws, transcript_path=path))["decision"] == "block"
    before = {n: open(os.path.join(ws, "orbital", n)).read()
              for n in ("PROJECT_STATE.md", "DECISIONS.md", "LESSONS.md")}
    # The agent tried a tool (refused in the closed step) and wrote prose.
    out = run_hook("minimax-code", mm_event("stop", ws, transcript_path=path, again=True,
                                            last_assistant_message="I could not write the file."))
    assert out["decision"] == "block" and "found no record in your reply" in out["reason"]
    assert record.has_pending(ws)
    # Asked once only: a second reply without the form releases.
    out = run_hook("minimax-code", mm_event("stop", ws, transcript_path=path, again=True,
                                            last_assistant_message="Still prose."))
    assert out == ""
    assert not record.has_pending(ws)
    for n, text in before.items():
        assert open(os.path.join(ws, "orbital", n)).read() == text


def test_nothing_to_record_is_not_asked_again(tmp_path, world):
    ws = make_project(str(tmp_path))
    path = _wrote(tmp_path)
    run_hook("minimax-code", mm_event("stop", ws, transcript_path=path))
    out = run_hook("minimax-code", mm_event("stop", ws, transcript_path=path, again=True,
                                            last_assistant_message="nothing to record"))
    assert out == "" and not record.has_pending(ws)


def test_another_session_s_reply_is_never_written(tmp_path, world):
    ws = make_project(str(tmp_path))
    path = _wrote(tmp_path)
    run_hook("minimax-code", mm_event("stop", ws, transcript_path=path, session_id="mvs_a"))
    before = open(os.path.join(ws, "orbital", "PROJECT_STATE.md")).read()
    run_hook("minimax-code", mm_event("stop", ws, transcript_path=path, again=True,
                                      session_id="mvs_b", last_assistant_message=REAL_REPLY))
    assert open(os.path.join(ws, "orbital", "PROJECT_STATE.md")).read() == before


def test_the_first_message_is_told_from_the_hook_s_copy(tmp_path):
    empty = _transcript(tmp_path, [])
    assert MM.has_earlier_user_message(empty, "continue") is False
    earlier = _transcript(tmp_path, [{"type": "user", "timestamp": "2026-11-25T17:17:13Z",
                                      "message": {"role": "user", "content": [
                                          {"type": "text", "text": "<system-reminder>…"
                                                                   "</system-reminder>\n\nhi"}]}}])
    assert MM.has_earlier_user_message(earlier, "continue") is True
    assert MM.has_earlier_user_message("", "continue") is None
