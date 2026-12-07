# SPDX-License-Identifier: GPL-3.0-or-later
"""The tool server (``orbital mcp``): its protocol by hand on the standard
library, its three tools, stdout kept clean, and dispatch: command building
per agent, reading each agent's answer, ``fresh``, and the rule that a
dispatched session cannot dispatch again. Invented projects; the "agent"
a dispatch runs is a small script."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import threading
import time

import pytest

from agent_side import PROGRAM, make_project
from orbital_plugin import mcp_server
from orbital_plugin.core import agents, app_texts, dispatch, events, record
from orbital_plugin.core.agents import Launch


class Wire:
    """A server driven in-process: requests in, answers out."""

    def __init__(self, slug: str, folder: str):
        self.out = io.BytesIO()
        self.server = mcp_server.Server(slug, self.out, folder=folder)
        self.n = 0

    def call(self, method: str, params: dict | None = None, *, wait: float = 10.0):
        self.n += 1
        mid = self.n
        msg = {"jsonrpc": "2.0", "id": mid, "method": method}
        if params is not None:
            msg["params"] = params
        self.server.handle(msg)
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            for line in self.out.getvalue().splitlines():
                got = json.loads(line)
                if got.get("id") == mid:
                    return got
            time.sleep(0.01)
        raise AssertionError(f"no answer to {method}")

    def notify(self, method: str, params: dict | None = None) -> None:
        self.server.handle({"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})})


def test_initialize_ping_and_unknown_methods(tmp_path):
    ws = make_project(str(tmp_path))
    w = Wire("claude-code", ws)
    got = w.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                "clientInfo": {"name": "x", "version": "1"}})
    assert got["result"]["protocolVersion"] == "2025-06-18"
    # The plugin's own name, not the Orbital app's server's.
    assert got["result"]["serverInfo"]["name"] == "orbit" != app_texts.SERVER_NAME
    assert got["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert w.call("initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"] \
        == mcp_server.PROTOCOL_VERSIONS[0]
    before = w.out.getvalue()
    w.notify("notifications/initialized")
    assert w.out.getvalue() == before                       # a notification gets no answer
    assert w.call("ping")["result"] == {}
    assert w.call("no/such")["error"]["code"] == -32601


def test_tools_in_a_project_the_reading_ones_outside_none_in_a_container(tmp_path):
    ws = make_project(str(tmp_path))
    tools = {t["name"]: t for t in Wire("codex", ws).call("tools/list")["result"]["tools"]}
    assert set(tools) == {"search", "continue", "dispatch"}
    d = tools["dispatch"]
    assert d["description"] == app_texts._DESCRIPTION + " Agents: claude-code."
    props = d["inputSchema"]["properties"]
    assert props["agent"]["description"] == app_texts._AGENT_PARAM
    assert props["task"]["description"] == app_texts._TASK_PARAM
    assert props["fresh"]["description"] == app_texts._FRESH_PARAM
    assert props["agent"]["enum"] == ["claude-code"]
    assert d["inputSchema"]["required"] == ["agent", "task"]
    # A folder in no project: the reading tools, no dispatch.
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    names = [t["name"] for t in Wire("codex", str(outside)).call("tools/list")["result"]["tools"]]
    assert names == ["search", "continue"]
    # A container folder (the home): nothing.
    from orbital_plugin.core import paths
    assert Wire("codex", paths.home()).call("tools/list")["result"]["tools"] == []


def test_a_dispatched_session_cannot_dispatch(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    monkeypatch.setenv(dispatch.DISPATCHED_ENV, "codex")
    w = Wire("claude-code", ws)
    names = [t["name"] for t in w.call("tools/list")["result"]["tools"]]
    assert "dispatch" not in names and "search" in names
    got = w.call("tools/call", {"name": "dispatch", "arguments": {"agent": "codex", "task": "x"}})
    assert got["error"]["code"] == -32602


def test_a_tool_that_is_missing_is_not_listed(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    monkeypatch.setattr(mcp_server, "_has", lambda m: False)
    assert [t["name"] for t in Wire("codex", ws).call("tools/list")["result"]["tools"]] \
        == ["dispatch"]


def test_search_calls_the_index_and_logs_no_query(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    from orbital_plugin.core import search
    seen = {}

    def fake(query, *, workspace=None, agents=None, limit=20, state=None):
        seen.update(query=query, workspace=workspace, agents=agents, limit=limit)
        return {"sessions": [{"ref": "codex:a"}], "artifacts": [], "projects": []}
    monkeypatch.setattr(search, "search", fake)
    w = Wire("claude-code", ws)
    got = w.call("tools/call", {"name": "search", "arguments": {"query": "teal widget",
                                                                "project_only": True}})
    assert got["result"]["isError"] is False
    assert json.loads(got["result"]["content"][0]["text"])["sessions"] == [{"ref": "codex:a"}]
    assert seen == {"query": "teal widget", "workspace": ws, "agents": None, "limit": 10}
    ev = [e for e in events.read() if e["event"] == "search"][-1]
    assert ev["results"] == 1 and "teal" not in json.dumps(ev)
    got = w.call("tools/call", {"name": "search", "arguments": {"query": " "}})
    assert got["result"]["isError"] is True


def test_continue_returns_the_same_recap_as_the_shortcut(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    from orbital_plugin.core import recap

    class S:
        agent, native_id, ref = "codex", "abc", "codex:abc"
    monkeypatch.setattr(recap, "pick_and_build", lambda w, **k: (S(), "RECAP TEXT"))
    monkeypatch.setattr(recap, "notice", lambda s, **k: "Continuing · codex:abc")
    got = Wire("claude-code", ws).call("tools/call", {"name": "continue", "arguments": {}})
    assert got["result"]["content"][0]["text"] == "Continuing · codex:abc\n\nRECAP TEXT"
    monkeypatch.setattr(recap, "pick_and_build", lambda w, **k: (None, ""))
    got = Wire("claude-code", ws).call("tools/call", {"name": "continue",
                                                      "arguments": {"session": "codex:zz"}})
    assert got["result"]["isError"] is True


# --------------------------------------------------------------------------
# The wire as a process: framing, parse errors, stdout guarded
# --------------------------------------------------------------------------


@pytest.mark.skipif(not os.path.exists(PROGRAM), reason="no .venv/bin/orbital")
def test_the_server_as_a_process(tmp_path):
    ws = make_project(str(tmp_path))
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            "garbage",
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "ping"}]
    data = "\n".join(m if isinstance(m, str) else json.dumps(m) for m in msgs) + "\n"
    out = subprocess.run([PROGRAM, "mcp", "codex"], input=data.encode(), capture_output=True,
                         cwd=ws, timeout=30)
    lines = [json.loads(x) for x in out.stdout.decode().splitlines()]
    assert [x.get("id") for x in lines] == [1, None, 2, 3]
    assert lines[1]["error"]["code"] == -32700
    assert {t["name"] for t in lines[2]["result"]["tools"]} >= {"dispatch"}


def test_a_print_never_reaches_the_protocol_stream(tmp_path):
    ws = make_project(str(tmp_path))
    code = ("import sys\nfrom orbital_plugin import mcp_server\n"
            "real = mcp_server.Server.tools\n"
            "def noisy(self):\n    print('stray words')\n    import os; os.write(1, b'raw\\n')\n"
            "    return real(self)\n"
            "mcp_server.Server.tools = noisy\n"
            "sys.exit(mcp_server.main(['codex']))\n")
    data = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n"
    out = subprocess.run([sys.executable, "-c", code], input=data.encode(), capture_output=True,
                         cwd=ws, timeout=30)
    assert [json.loads(x)["id"] for x in out.stdout.decode().splitlines()] == [1]
    assert b"stray words" in out.stderr and b"raw" in out.stderr


# --------------------------------------------------------------------------
# Dispatch: commands, answers, fresh
# --------------------------------------------------------------------------


def test_dispatch_commands_per_agent():
    cc = agents.get("claude-code").dispatch_command("-fix it")
    assert cc.argv == ("claude", "-p", "--output-format", "json", "--permission-mode",
                       "acceptEdits", "--", "-fix it")
    assert cc.stdin_devnull is True
    cc = agents.get("claude-code").dispatch_command("go", resume="s-1")
    assert cc.argv[-4:] == ("--resume", "s-1", "--", "go")
    cx = agents.get("codex").dispatch_command("go")
    assert cx.argv == ("codex", "exec", "--json", "--skip-git-repo-check", "-c",
                       'sandbox_mode="workspace-write"', "--", "go")
    cx = agents.get("codex").dispatch_command("go", resume="t-1")
    assert cx.argv[:3] == ("codex", "exec", "resume") and cx.argv[-3:] == ("--", "t-1", "go")


def test_reading_each_agent_s_answer():
    cc = agents.get("claude-code")
    out = json.dumps({"type": "result", "subtype": "success", "is_error": False,
                      "result": " The answer. ", "session_id": "s-9"})
    assert cc.read_headless_output(out) == ("The answer.", "s-9", True)
    assert cc.read_headless_output(json.dumps({"type": "result", "is_error": True,
                                               "result": "limit"}))[2] is False
    assert cc.read_headless_output("not json")[2] is False
    cx = agents.get("codex")
    lines = [{"type": "thread.started", "thread_id": "t-9"}, {"type": "turn.started"},
             {"type": "item.completed", "item": {"type": "agent_message", "text": "first"}},
             {"type": "item.completed", "item": {"type": "command_execution"}},
             {"type": "item.completed", "item": {"type": "agent_message", "text": "last"}},
             {"type": "turn.completed"}]
    assert cx.read_headless_output("\n".join(map(json.dumps, lines))) == ("last", "t-9", True)
    bad = [{"type": "thread.started", "thread_id": "t"}, {"type": "turn.failed",
                                                          "error": {"message": "model refused"}}]
    assert cx.read_headless_output("\n".join(map(json.dumps, bad))) == ("model refused", "t", False)


FAKE_AGENT = r"""
import json, os, sys
argv = sys.argv[1:]
task = argv[argv.index("--") + 1:]
resumed = "--resume" in argv
with open(os.environ["FAKE_LOG"], "a") as fh:
    fh.write(json.dumps({"argv": argv, "dispatched": os.environ.get("ORBITAL_PLUGIN_DISPATCHED"),
                         "cwd": os.getcwd(), "stdin_closed": sys.stdin.read() == ""}) + "\n")
print(json.dumps({"type": "result", "is_error": False, "session_id": "child-1",
                  "result": ("again: " if resumed else "") + " ".join(task)}))
"""


@pytest.fixture
def fake_agent(tmp_path, monkeypatch):
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE_AGENT)
    log = tmp_path / "fake.log"
    monkeypatch.setenv("FAKE_LOG", str(log))
    a = agents.get("claude-code")

    def command(task, *, resume=None):
        argv = [sys.executable, str(script), "-p"] + (["--resume", resume] if resume else [])
        return Launch((*argv, "--", task), True)
    monkeypatch.setattr(a, "dispatch_command", command)
    monkeypatch.setattr(a, "headless_session_file", lambda nid, folder: None)
    return log


def test_dispatch_runs_the_other_agent_and_returns_its_answer(tmp_path, fake_agent):
    ws = make_project(str(tmp_path))
    w = Wire("codex", ws)
    got = w.call("tools/call", {"name": "dispatch",
                                "arguments": {"agent": "claude-code", "task": "add two numbers"}})
    assert got["result"]["isError"] is False
    assert got["result"]["content"][0]["text"] == "Claude Code answered:\n\nadd two numbers"
    run = json.loads(fake_agent.read_text().splitlines()[-1])
    assert run["dispatched"] == "codex"                # the child is marked
    assert os.path.realpath(run["cwd"]) == os.path.realpath(ws) and run["stdin_closed"]
    # fresh=false continues the child this server started; fresh=true starts over.
    got = w.call("tools/call", {"name": "dispatch", "arguments": {"agent": "claude-code",
                                                                  "task": "and again"}})
    assert got["result"]["content"][0]["text"].endswith("again: and again")
    got = w.call("tools/call", {"name": "dispatch", "arguments": {"agent": "claude-code",
                                                                  "task": "anew", "fresh": True}})
    assert got["result"]["content"][0]["text"].endswith("\n\nanew")
    ev = [e for e in events.read() if e["event"] == "dispatch"]
    assert len(ev) == 3 and ev[0]["to"] == {"agent": "claude-code",
                                            "session": "claude-code:child-1"}
    assert ev[0]["from"]["agent"] == "codex" and ev[0]["ok"] is True


def test_dispatch_refuses_itself_an_unknown_agent_and_an_empty_task(tmp_path, fake_agent):
    ws = make_project(str(tmp_path))
    w = Wire("claude-code", ws)
    for args in ({"agent": "claude-code", "task": "x"}, {"agent": "nobody", "task": "x"},
                 {"agent": "codex", "task": "  "}):
        got = w.call("tools/call", {"name": "dispatch", "arguments": args})
        assert got["result"]["isError"] is True


def test_a_missing_agent_program_is_an_answer_not_a_crash(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    a = agents.get("claude-code")
    monkeypatch.setattr(a, "dispatch_command",
                        lambda task, resume=None: Launch(("no-such-agent-cmd", "--", task), True))
    monkeypatch.setattr(type(a), "find_command", lambda self: None)
    got = Wire("codex", ws).call("tools/call", {"name": "dispatch",
                                                "arguments": {"agent": "claude-code", "task": "x"}})
    assert got["result"]["isError"] is True and "not found" in got["result"]["content"][0]["text"]


def test_the_files_a_dispatched_session_changed_are_noted(tmp_path, fake_agent, monkeypatch):
    ws = make_project(str(tmp_path))
    a = agents.get("claude-code")
    monkeypatch.setattr(a, "headless_session_file", lambda nid, folder: "/child.jsonl")
    monkeypatch.setattr(type(a), "round_changes", lambda self, p, w: (["src/c.py"], False))
    got = Wire("codex", ws).call("tools/call", {"name": "dispatch",
                                                "arguments": {"agent": "claude-code", "task": "x"}})
    assert "src/c.py" in got["result"]["content"][0]["text"]
    assert record.take_dispatched_changes(ws) == ["src/c.py"]
