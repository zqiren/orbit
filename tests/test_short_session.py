# SPDX-License-Identifier: GPL-3.0-or-later
"""The short session (core/short_session.py), each agent's reading of a
session into it and landing one (core/agents/claude_short.py,
codex_short.py, codex_list.py), and the commands that open a session at a permission
level. Invented sessions only."""

from __future__ import annotations

import json
import os
import sys
import textwrap
from types import SimpleNamespace

import pytest

from orbital_plugin.core import agents, short_session as ss
from orbital_plugin.core.agents import claude_short, codex_short

from test_front import _write, codex_path, cx_meta, cx_user

CC = agents.get("claude-code")
CX = agents.get("codex")
SID = "55555555-0000-4000-8000-000000000001"
TID = "019a0000-0000-7000-8000-0000000005a1"


@pytest.fixture(autouse=True)
def _agent_homes(tmp_path, monkeypatch):
    """Where an agent's own store would be written: a scratch folder, never
    the real ``~/.claude`` or ``~/.codex``."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "agent-home" / ".claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "agent-home" / ".codex"))
    # A landing writes into the home the scan reads (core/listed.py's rule).
    monkeypatch.setenv("ORBITAL_PLUGIN_SCAN_HOME", str(tmp_path / "agent-home"))


# --------------------------------------------------------------------------
# Invented sessions
# --------------------------------------------------------------------------


def cc_row(kind, at, *, text=None, blocks=None, **extra):
    base = {"sessionId": SID, "cwd": extra.pop("cwd", "/w/proj"), "timestamp": at,
            "entrypoint": "cli", "uuid": f"u-{at}", **extra}
    if kind == "user":
        return {**base, "type": "user", "message": {"role": "user", "content": text if text is not None
                                                     else blocks}}
    return {**base, "type": "assistant",
            "message": {"id": f"m-{at}", "role": "assistant", "model": "claude-test",
                        "content": blocks if blocks is not None else [{"type": "text", "text": text}]}}


def claude_session(path, folder="/w/proj"):
    return _write(path, [
        cc_row("user", "2026-11-20T09:00:00Z", text="Add a --top option to tally.py", cwd=folder),
        cc_row("assistant", "2026-11-20T09:00:01Z", cwd=folder, blocks=[
            {"type": "thinking", "thinking": "SECRET-THOUGHT about the plan", "signature": "sig"},
            {"type": "text", "text": "Let me look at the file."},
            {"type": "tool_use", "id": "t1", "name": "Read",
             "input": {"file_path": f"{folder}/tally.py"}}]),
        cc_row("user", "2026-11-20T09:00:02Z", cwd=folder, blocks=[
            {"type": "tool_result", "tool_use_id": "t1", "content": "TOOL-OUTPUT def main(): ..."}]),
        cc_row("assistant", "2026-11-20T09:00:03Z", cwd=folder, blocks=[
            {"type": "tool_use", "id": "t2", "name": "Edit",
             "input": {"file_path": f"{folder}/tally.py", "old_string": "a", "new_string": "b"}},
            {"type": "tool_use", "id": "t3", "name": "Bash",
             "input": {"command": "python -m pytest -q\necho done", "description": "Run tests"}}]),
        cc_row("user", "2026-11-20T09:00:04Z", cwd=folder, blocks=[
            {"type": "tool_result", "tool_use_id": "t3", "content": "TOOL-OUTPUT 3 passed"}]),
        cc_row("assistant", "2026-11-20T09:00:05Z", cwd=folder, text="Added --top; the tests pass."),
        cc_row("user", "2026-11-20T09:00:06Z", cwd=folder, text="Thanks, leave it there."),
        cc_row("assistant", "2026-11-20T09:00:07Z", cwd=folder, isSidechain=True,
               text="SIDECHAIN words"),
        {"type": "assistant", "sessionId": SID, "timestamp": "2026-11-20T09:00:08Z",
         "message": {"model": "<synthetic>", "role": "assistant",
                     "content": [{"type": "text", "text": "SYNTHETIC no response"}]}},
    ])


def codex_session(path, folder="/w/proj"):
    js = ("const r = await tools.exec_command(" + json.dumps({"cmd": "rg -n top tally.py"})
          + ");\ntext(await tools.apply_patch(" + json.dumps(
              "*** Begin Patch\n*** Update File: tally.py\n@@\n-a\n+b\n*** End Patch\n") + "));\n")
    return _write(path, [
        cx_meta(TID, folder, "2026-11-21T09:00:00Z"),
        cx_user("2026-11-21T09:00:00Z", "Make the importer skip blank rows"),
        {"timestamp": "2026-11-21T09:00:01Z", "type": "response_item",
         "payload": {"type": "reasoning", "summary": [{"type": "summary_text",
                                                       "text": "SECRET-REASONING"}]}},
        {"timestamp": "2026-11-21T09:00:02Z", "type": "response_item",
         "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c1", "input": js}},
        {"timestamp": "2026-11-21T09:00:03Z", "type": "response_item",
         "payload": {"type": "custom_tool_call_output", "call_id": "c1",
                     "output": "TOOL-OUTPUT Success"}},
        {"timestamp": "2026-11-21T09:00:04Z", "type": "response_item",
         "payload": {"type": "function_call", "name": "shell", "call_id": "c2",
                     "arguments": json.dumps({"command": ["bash", "-lc", "pytest -q tests/"]})}},
        {"timestamp": "2026-11-21T09:00:05Z", "type": "response_item",
         "payload": {"type": "function_call_output", "call_id": "c2", "output": "TOOL-OUTPUT ok"}},
        {"timestamp": "2026-11-21T09:00:06Z", "type": "response_item",
         "payload": {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": "Blank rows are skipped now."}]}},
    ])


# --------------------------------------------------------------------------
# Reading: messages only, thinking dropped, tool calls as stubs
# --------------------------------------------------------------------------


def test_claude_session_reads_as_messages_and_stubs(tmp_path):
    path = claude_session(str(tmp_path / "s.jsonl"))
    items = CC.session_items(path)
    assert [(i.kind, i.text or f"{i.name} {i.target}") for i in items] == [
        ("user", "Add a --top option to tally.py"),
        ("agent", "Let me look at the file."),
        ("tool", "Read tally.py"),
        ("tool", "Edit tally.py"),
        ("tool", "Bash python -m pytest -q"),
        ("agent", "Added --top; the tests pass."),
        ("user", "Thanks, leave it there."),
    ]
    assert [i.writes for i in items if i.kind == ss.TOOL] == [False, True, False]
    short = ss.for_session(CC, SimpleNamespace(agent="claude-code", native_id=SID, path=path,
                                               cwd="/w/proj", title="Add --top", ended_at=None))
    text = short.text()
    for secret in ("SECRET-THOUGHT", "TOOL-OUTPUT", "SIDECHAIN", "SYNTHETIC"):
        assert secret not in text
    assert "[Read tally.py]\n[Edit tally.py]\n[Bash python -m pytest -q]" in text
    assert short.original_bytes == os.path.getsize(path) and short.size() < short.original_bytes


def test_codex_session_reads_its_script_tool_and_shell_calls(tmp_path):
    path = codex_session(str(tmp_path / "r.jsonl"))
    items = CX.session_items(path)
    assert [(i.kind, i.text or f"{i.name} {i.target}") for i in items] == [
        ("user", "Make the importer skip blank rows"),
        ("tool", "exec_command rg -n top tally.py"),
        ("tool", "apply_patch tally.py"),
        ("tool", "shell pytest -q tests/"),
        ("agent", "Blank rows are skipped now."),
    ]
    text = ss.build(items, agent="codex", agent_name="Codex", native_id=TID, title="t").text()
    assert "SECRET-REASONING" not in text and "TOOL-OUTPUT" not in text


def test_codex_script_with_bare_keys_as_a_real_rollout_writes_it():
    # The shape of a real Codex 0.157.1 rollout: object keys left unquoted,
    # two calls in one script, the patch naming an absolute path.
    script = ('text(await tools.exec_command({cmd:"pwd; rg --files -g \'a.py\'",'
              '"max_output_tokens":2000}));\n'
              'text(await tools.apply_patch("*** Begin Patch\\n*** Update File: /w/p/a.py\\n@@\\n-x\\n'
              '+y\\n*** End Patch"));\ntext(await tools.exec_command({cmd:"python3 a.py \\"q\\""}));\n')
    items = codex_short._call_items({"type": "custom_tool_call", "name": "exec", "input": script},
                                    "/w/p", None)
    assert [(i.name, i.target, i.writes) for i in items] == [
        ("exec_command", "pwd; rg --files -g 'a.py'", False),
        ("apply_patch", "a.py", True),
        ("exec_command", 'python3 a.py "q"', False),
    ]


def test_orbitals_own_recap_turn_is_not_the_users_words(tmp_path):
    recap = ("Conversation so far (Codex):\n[user] old\n--- end of conversation so far ---\n")
    path = _write(str(tmp_path / "s.jsonl"), [
        cc_row("user", "2026-11-20T09:00:00Z", text=recap),
        cc_row("user", "2026-11-20T09:00:01Z", text="Real words"),
    ])
    users = [i.text for i in CC.session_items(path) if i.kind == ss.USER]
    assert "Real words" in users[-1] and not any("end of conversation so far" in u for u in users)


def test_an_agent_without_its_own_reading_uses_the_apps_conversion():
    rows = [{"role": "user", "content": "Do it", "timestamp": "t1"},
            {"role": "system", "timestamp": "t2", "content": "x",
             "_meta": {"event": "sub_agent_terminal", "reply": "Done it.\n\n(tools: Read ×2, Edit ×1)"}}]
    items = ss.items_from_rows(rows)
    assert [(i.kind, i.text or i.name) for i in items] == [
        ("user", "Do it"), ("agent", "Done it."), ("tool", "tools: Read ×2, Edit ×1")]


# --------------------------------------------------------------------------
# Shapes: Chinese, no reply, long
# --------------------------------------------------------------------------


def test_a_chinese_session_keeps_its_words_and_counts_bytes():
    items = [ss.Item(ss.USER, text="帮我给这个库加一个命令行工具，并写测试"),
             ss.Item(ss.TOOL, name="Write", target="cli.py", writes=True),
             ss.Item(ss.AGENT, text="好的，先加了 cli.py，测试还没写。")]
    short = ss.build(items, agent="claude-code", agent_name="Claude Code", native_id="x",
                     title="命令行工具", last_at="2026-11-20T10:00:00Z")
    text = short.text()
    assert "帮我给这个库加一个命令行工具" in text and "[Write cli.py]" in text
    assert "\"命令行工具\"" in short.lead() and "2026-11-20" in short.lead()
    assert short.size() == len(text.encode("utf-8")) > len(text)
    # A long Chinese message is cut on a character boundary, head and tail kept.
    cut = ss.cut("开头" + "很长的中文" * 3000 + "结尾", 3000)
    assert cut.startswith("开头") and cut.endswith("结尾") and "characters left out" in cut
    assert len(cut.encode("utf-8")) <= 3000 + 60


def test_a_session_with_no_reply_is_the_users_message_only(tmp_path):
    path = _write(str(tmp_path / "s.jsonl"), [
        cc_row("user", "2026-11-20T09:00:00Z", text="Plan the trip to the islands")])
    short = ss.for_session(CC, SimpleNamespace(agent="claude-code", native_id=SID, path=path,
                                               cwd="/w/proj", title="Trip", ended_at=None))
    assert short.messages()[1:] == [(ss.USER, "Plan the trip to the islands")]
    assert "Plan the trip" in short.text() and "### Claude Code" not in short.text()
    cx = _write(codex_path(str(tmp_path), TID), [cx_meta(TID, "/w/p", "2026-11-21T09:00:00Z"),
                                                 cx_user("2026-11-21T09:00:00Z", "Only a question")])
    assert [(i.kind, i.text) for i in CX.session_items(cx)] == [(ss.USER, "Only a question")]


def long_items(turns=400):
    items = []
    for n in range(turns):
        items.append(ss.Item(ss.USER, text=f"Turn {n}: please change module_{n}.py " + "x" * 200,
                             at=f"2026-11-{1 + n // 40:02d}T09:00:00Z"))
        items.append(ss.Item(ss.TOOL, name="Edit", target=f"module_{n}.py", writes=True))
        items.append(ss.Item(ss.AGENT, text=f"Changed module_{n}.py. " + "y" * 300))
    return items


def test_a_long_session_collapses_its_older_turns_under_the_cap():
    items = long_items()
    whole = ss.build(items, agent="codex", agent_name="Codex", native_id="x", title="Long",
                     cap=10 ** 9)
    assert whole.size() > ss.CAP_BYTES and whole.standin is None
    short = ss.build(items, agent="codex", agent_name="Codex", native_id="x", title="Long")
    assert short.size() <= ss.CAP_BYTES
    assert short.collapsed > 0 and short.collapsed + len(short.turns) == 400
    assert short.turns[-1].user.startswith("Turn 399")          # the newest turn whole
    st = short.standin
    assert st.startswith(f"The {short.collapsed} earlier turns of this conversation (2026-11-01 to ")
    assert "- Turn 0: please change module_0.py" in st            # where the work began
    assert "more)" in st and len(st.encode()) <= ss.STANDIN_BYTES
    assert "Files changed in them: module_0.py, module_1.py" in st and "more." in st
    # The stand-in sits in the opening message, before the kept turns.
    first = short.messages()[0][1]
    assert first.startswith("This conversation is carried over from Codex") and st in first


def test_a_newest_turn_too_big_alone_keeps_its_end():
    items = [ss.Item(ss.USER, text="Do the big thing")]
    items += [ss.Item(ss.AGENT, text=f"Part {n} " + "z" * 6000) for n in range(30)]
    short = ss.build(items, agent="codex", agent_name="Codex", native_id="x", title="Big")
    assert short.size() <= ss.CAP_BYTES and len(short.turns) == 1
    reply = ss.render_reply(short.turns[0].reply)
    assert reply.startswith("[… the first ") and "Part 29 " in reply and "Part 0 " not in reply


def test_a_long_run_of_tool_calls_keeps_its_ends_and_counts_repeats():
    reply = [ss.Item(ss.TOOL, name="Read", target="a.py")] * 3
    reply += [ss.Item(ss.TOOL, name="Grep", target=f"p{n}") for n in range(40)]
    text = ss.render_reply(reply)
    lines = text.splitlines()
    assert lines[0] == "[Read a.py] ×3" and "[… 17 more tool calls …]" in lines
    assert lines[-1] == "[Grep p39]" and len(lines) == ss.RUN_HEAD + 1 + ss.RUN_TAIL


def test_tool_targets():
    assert ss.tool_target({"file_path": "/w/p/src/a.py"}, "/w/p") == "src/a.py"
    assert ss.tool_target({"file_path": "/elsewhere/a.py"}, "/w/p") == "/elsewhere/a.py"
    assert ss.tool_target({"command": ["bash", "-lc", "ls -la\npwd"]}) == "ls -la"
    assert ss.tool_target('{"cmd": "make test"}') == "make test"
    assert ss.tool_target({"pattern": "TODO", "path": "src"}) == "src"
    assert ss.tool_target({"todos": []}) == ""
    assert len(ss.tool_target({"command": "x" * 500})) == ss.TARGET_CHARS


# --------------------------------------------------------------------------
# Landing in Claude Code: a native session file
# --------------------------------------------------------------------------


def test_claude_code_lands_a_listed_native_session(tmp_path):
    folder = str(tmp_path / "work" / "proj")
    os.makedirs(folder)
    src = codex_session(codex_path(str(tmp_path), TID), folder)
    short = ss.for_session(CX, SimpleNamespace(agent="codex", native_id=TID, path=src, cwd=folder,
                                               title="Skip blank rows", ended_at=None))
    sid = CC.land_short_session(short, folder)
    root = os.environ["CLAUDE_CONFIG_DIR"]
    from agent_os.agent.transports.sdk_transport import SDKTransport
    path = os.path.join(root, "projects", SDKTransport.claude_project_slug(folder), sid + ".jsonl")
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    talk = [r for r in rows if r["type"] in ("user", "assistant")]
    assert [r["type"] for r in talk] == ["user", "user", "assistant"]
    assert all(r["entrypoint"] == "cli" and r["sessionId"] == sid and r["cwd"] == folder
               for r in talk)
    assert talk[0]["parentUuid"] is None
    assert all(b["parentUuid"] == a["uuid"] for a, b in zip(talk, talk[1:]))
    assert "model" not in talk[2]["message"]
    assert talk[2]["message"]["content"][0]["text"].startswith("[exec_command rg -n top tally.py]")
    assert rows[-1] == {"type": "custom-title", "customTitle": "Skip blank rows", "sessionId": sid}
    # The app's own listing lists it as the person's own session, titled as
    # the original; Orbit's leaves it out until the person continues it
    # (core/carried.py, tests/test_carried.py).
    from agent_os.onboarding import session_import as si
    listed = si._list_claude(folder, root)
    assert [(x.native_id, x.title) for x in listed] == [(sid, "Skip blank rows")]
    from orbital_plugin.core.agents import native
    assert native.list_sessions(folder, ["claude-code"], home=None) == []
    # Read back, it is the same short session again (no growth).
    again = ss.build(CC.session_items(path), agent="claude-code", agent_name="Claude Code",
                     native_id=sid, title="Skip blank rows")
    assert "Make the importer skip blank rows" in again.text()


def test_claude_code_never_writes_over_a_session(tmp_path):
    short = ss.build([ss.Item(ss.USER, text="hi")], agent="codex", agent_name="Codex",
                     native_id="x", title="t")
    projects = str(tmp_path / "projects")
    claude_short.write_session(short, "/w/p", projects, session_id=SID)
    with pytest.raises(FileExistsError):
        claude_short.write_session(short, "/w/p", projects, session_id=SID)


# --------------------------------------------------------------------------
# Landing in Codex: Codex's own import, over its app server's stdio (a
# stand-in server, a real pipe)
# --------------------------------------------------------------------------

FAKE_SERVER = textwrap.dedent('''
    import glob, json, os, sys
    log, cfg = open(sys.argv[1], "a"), json.load(open(sys.argv[2]))
    home, store = os.environ["HOME"], os.environ["CODEX_HOME"]
    records_file = os.path.join(store, "external_agent_session_imports.json")
    def records():
        try:
            return json.load(open(records_file))["records"]
        except OSError:
            return []
    def send(o):
        sys.stdout.write(json.dumps(o) + "\\n"); sys.stdout.flush()
    for line in sys.stdin:
        m = json.loads(line)
        log.write(line); log.flush()
        meth, i, p = m.get("method"), m.get("id"), m.get("params") or {}
        if meth == "initialize":
            send({"id": i, "result": {"userAgent": "fake"}})
        elif meth == "externalAgentConfig/detect":
            taken = {r["source_path"] for r in records()}
            found = [{"path": f, "cwd": json.loads(open(f).readline())["cwd"], "title": None}
                     for f in glob.glob(os.path.join(home, ".claude", "projects", "*", "*.jsonl"))
                     if os.path.realpath(f) not in taken]
            send({"id": i, "result": {"items": [{"itemType": "SESSIONS", "description": "x",
                                                 "cwd": None, "details": {"sessions": found}}]}})
        elif meth == "externalAgentConfig/import":
            recs, ok = records(), []
            for s in p["migrationItems"][0]["details"]["sessions"]:
                tid = "019b0000-0000-7000-8000-%012d" % (len(recs) + 1)
                rows = [json.loads(x) for x in open(s["path"])]
                d = os.path.join(store, "sessions", "2026", "11", "28")
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, "rollout-2026-11-28T12-00-00-%s.jsonl" % tid), "w") as fh:
                    fh.write(json.dumps({"type": "session_meta", "payload": {
                        "id": tid, "cwd": s["cwd"], "originator": "orbit", "source": "vscode"}}) + "\\n")
                    fh.write(json.dumps({"type": "event_msg", "payload": {
                        "type": "task_started", "turn_id": "external-import-turn-1"}}) + "\\n")
                    fh.write(json.dumps({"type": "response_item", "payload": {
                        "type": "message", "role": "user", "content": [
                            {"type": "input_text", "text": rows[0]["message"]["content"]}]}}) + "\\n")
                recs.append({"source_path": os.path.realpath(s["path"]), "content_sha256": "x",
                             "imported_thread_id": tid})
                ok.append({"itemType": "SESSIONS", "source": s["path"], "target": tid})
            json.dump({"records": recs}, open(records_file, "w"))
            send({"id": i, "result": {"importId": "i1"}})
            send({"id": 99, "method": "item/commandExecution/requestApproval", "params": {}})
            send({"method": "externalAgentConfig/import/completed", "params": {
                "importId": "i1", "itemTypeResults": [
                    {"itemType": "SESSIONS", "successes": ok, "failures": []}]}})
        elif meth == "thread/read":
            hit = glob.glob(os.path.join(store, "sessions", "*", "*", "*",
                                         "rollout-*%s.jsonl" % p["threadId"]))
            send({"id": i, "result": {"thread": {"id": p["threadId"], "path": hit[0]}}})
        elif meth == "project/list":
            send({"id": i, "result": {"data": [{"id": "proj-other", "name": "o", "roots": [
                {"path": "/somewhere/else"}]}, {"id": "proj-1", "name": "p", "roots": [
                {"path": cfg["root"]}]}], "nextCursor": None}})
        elif meth in ("thread/name/set", "thread/metadata/update"):
            send({"id": i, "result": {}})
        elif i is not None and meth is None:
            log.write("ANSWER " + line)
        else:
            send({"id": i, "error": {"code": -32600, "message": "not a call the route makes"}})
''')


@pytest.fixture
def fake_codex(tmp_path, monkeypatch):
    """A stand-in ``codex`` whose ``app-server`` speaks over a real pipe;
    the terminal's command line (``places.program``) is it."""
    from orbital_plugin.core import places
    script = tmp_path / "fake_app_server.py"
    script.write_text(FAKE_SERVER)
    log = tmp_path / "rpc.log"
    cfg = tmp_path / "fake.json"
    exe = tmp_path / "codex"
    exe.write_text(f"#!/bin/sh\n[ \"$1\" = app-server ] || exit 2\n"
                   f"exec {sys.executable} {script} {log} {cfg}\n")
    exe.chmod(0o755)
    monkeypatch.setattr(places, "program", lambda adapter: str(exe))
    return SimpleNamespace(exe=str(exe), log=log, cfg=cfg)


def test_codex_lands_a_thread_by_its_own_import_with_no_model_turn(tmp_path, fake_codex):
    folder = str(tmp_path / "proj")
    os.makedirs(folder)
    os.symlink(folder, str(tmp_path / "proj-link"))
    # The person's Codex project names the folder by another spelling of it.
    fake_codex.cfg.write_text(json.dumps({"root": str(tmp_path / "proj-link")}))
    src = claude_session(str(tmp_path / "s.jsonl"), folder)
    short = ss.for_session(CC, SimpleNamespace(agent="claude-code", native_id=SID, path=src,
                                               cwd=folder, title="Add --top", ended_at=None))
    thread = CX.land_short_session(short, folder)
    assert thread == "019b0000-0000-7000-8000-000000000001"
    sent = [json.loads(line) for line in fake_codex.log.read_text().splitlines()
            if line.startswith("{")]
    methods = [m.get("method") for m in sent if m.get("method")]
    assert methods == ["initialize", "initialized", "externalAgentConfig/detect",
                       "externalAgentConfig/import", "thread/read", "thread/name/set",
                       "project/list", "thread/metadata/update"]
    by = {m.get("method"): m.get("params") for m in sent}
    assert by["initialize"]["clientInfo"]["name"] == "orbit"
    assert by["thread/name/set"] == {"threadId": thread, "name": "Add --top"}
    assert by["thread/metadata/update"] == {"threadId": thread, "projectId": "proj-1"}
    # The conversation is Codex's own turns, Orbit's opening first: nothing
    # sent as a message, no model turn.
    from orbital_plugin.core.agents import codex_list
    rollout = codex_list.rollout_of(str(tmp_path / "agent-home" / ".codex"), thread)
    first = [json.loads(line) for line in open(rollout)][2]["payload"]["content"][0]["text"]
    assert first.startswith("This conversation is carried over from Claude Code by Orbit")
    assert codex_short.landed_source(thread) == f"claude-code:{SID}"
    # The server's own request (an approval) was refused, never granted.
    assert '"error"' in fake_codex.log.read_text().split("ANSWER", 1)[1]


def test_codex_that_ends_before_answering_is_refused_in_its_own_words(tmp_path, monkeypatch):
    from orbital_plugin.core import places
    from orbital_plugin.core.agents import codex_list
    exe = tmp_path / "codex"
    exe.write_text("#!/bin/sh\necho 'Error: config.toml: invalid type at line 3' >&2\nexit 1\n")
    exe.chmod(0o755)
    monkeypatch.setattr(places, "program", lambda adapter: str(exe))
    folder = str(tmp_path / "proj")
    os.makedirs(folder)
    short = ss.build([ss.Item(ss.USER, text="hi")], agent="claude-code", agent_name="Claude Code",
                     native_id=SID, title="t")
    with pytest.raises(codex_short.AppServerError,
                       match="no answer to initialize: Error: config.toml: invalid type at line 3"):
        CX.land_short_session(short, folder)
    staged = [f for _d, _x, fs in os.walk(codex_list.staging_home()) for f in fs]
    assert staged == []


# --------------------------------------------------------------------------
# Opening a session: the commands, at a permission level
# --------------------------------------------------------------------------


def test_open_commands_put_the_message_after_the_flags():
    assert CC.open_command("hi", permission="edits").argv == (
        "claude", "--permission-mode", "acceptEdits", "--", "hi")
    assert CC.open_command("-x", permission="ask", session=SID).argv == (
        "claude", "--resume", SID, "--", "-x")
    assert CC.open_command(None, permission="full").argv == ("claude", "--dangerously-skip-permissions")
    assert CX.open_command("hi", permission="edits").argv == (
        "codex", "--sandbox", "workspace-write", "--ask-for-approval", "on-request", "--", "hi")
    assert CX.open_command("go on", permission="ask", session=TID).argv == (
        "codex", "resume", "--sandbox", "read-only", "--ask-for-approval", "on-request", "--", TID,
        "go on")
    assert CX.open_command(None, permission="full", session=TID).argv == (
        "codex", "resume", "--dangerously-bypass-approvals-and-sandbox", "--", TID)


def test_every_level_is_mapped_by_the_agents_that_land_and_the_default_can_edit():
    for a in (CC, CX):
        assert a.permission_levels == agents.PERMISSIONS and a.lands_short_sessions
        assert all(a.permission_args(level) is not None for level in agents.PERMISSIONS)
    assert agents.DEFAULT_PERMISSION == "edits"
    assert "acceptEdits" in CC.permission_args("edits")
    assert "workspace-write" in CX.permission_args("edits")
    # An agent the seam knows nothing more about opens as before, no session of its own.
    pi = agents.get("pi")
    assert pi.permission_levels == () and pi.open_command("x", session="y") is None
