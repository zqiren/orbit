# SPDX-License-Identifier: GPL-3.0-or-later
"""The agent seam (core/agents): the registry, what each adapter can do, its
hook dialect on the shapes both agents were seen to send and accept, what
the last round of a session wrote (invented transcripts of both agents),
detection, start commands, and the rules around it: nothing outside
core/agents names an agent, and a hook pays for none of the heavy code."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys

import pytest

from orbital_plugin.core import agents
from orbital_plugin.core.agents import hooks
from orbital_plugin.core.agents.base import _auto_detect_candidates

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src",
                   "orbital_plugin")


def _write(path: str, records: list[dict]) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


# --------------------------------------------------------------------------
# The registry
# --------------------------------------------------------------------------


# Not read, only found (and some of them started, tests/test_more_agents.py).
FOUND_ONLY = ["goose", "aider", "continue-cli"]
# Found and opened bare from the launcher, not read (tests/test_more_agents.py).
STARTED_ONLY = ["cline", "codebuddy", "gemini-cli", "copilot-cli", "openclaw", "doubao",
                "codebuddy-cn"]
# A command line read by a reader of its own module's, from its database, and
# reopened by its own resume (tests/test_hermes_reader.py).
READ_COMMANDS = ["hermes"]
# Only a desktop app here that nothing opens on a folder: started by opening
# the app itself, no folder (``app_only``; the launcher's line says so).
APPS_ONLY = ["qwenwork", "doubao-work", "grok-bot"]
# Only a desktop app here, opened as it is, whose sessions are read by a
# reader of its own module's (tests/test_workbuddy_reader.py).
READ_APPS = ["workbuddy"]
# Read by the plugin's own readers (core/agents/own_reader.py).
OWN_READERS = ["kimi-code", "cursor", "antigravity"]
# Read by OpenCode's family reader (core/agents/opencode_reader.py), with a
# token figure, and opened bare.
FAMILY = ["opencode", "kilo-code"]
# Of those (and the agents read by the app's readers), the ones that take a
# typed first message from the launcher, beside Claude Code, Codex and
# MiniMax Code: proven by the send probe (docs/evidence/send-probe/REPORT.md).
TAKES_MESSAGE = {"pi", "opencode", "kilo-code"}


def test_every_adapter_in_a_fixed_order_at_three_levels():
    assert [a.slug for a in agents.ALL] == ["claude-code", "codex", "pi", "kimi-code",
                                            "minimax-code", "cursor", "antigravity", "dsh",
                                            "cline", "codebuddy", "gemini-cli", "copilot-cli",
                                            *FOUND_ONLY, *FAMILY, STARTED_ONLY[4], *READ_COMMANDS,
                                            *STARTED_ONLY[5:], *READ_APPS, *APPS_ONLY]
    assert agents.known() == agents.ALL and agents.known_slugs() == tuple(a.slug for a in agents.ALL)
    # Installed into few agents, reading all of them.
    assert agents.readable_slugs() == ("claude-code", "codex", "pi", "kimi-code", "minimax-code",
                                       "cursor", "antigravity", "dsh", *FAMILY, *READ_COMMANDS,
                                       *READ_APPS)
    # Every agent with a command line or a desktop app starts (the launcher
    # opens it; an app with no way to a folder opens as it is); a session is
    # continued only where it can reach the agent (landed, or Orbit plugged in).
    assert agents.startable_slugs() == ("claude-code", "codex", "pi", "kimi-code", "minimax-code",
                                        "cursor", "antigravity", "dsh", *STARTED_ONLY[:4], *FAMILY,
                                        STARTED_ONLY[4], *READ_COMMANDS, *STARTED_ONLY[5:],
                                        *READ_APPS, *APPS_ONLY)
    assert agents.receiving_slugs() == ("claude-code", "codex", "minimax-code")
    assert agents.pluggable_slugs()[-1] == "dsh"        # added after the others
    assert {"claude-code", "codex", "minimax-code", "dsh"} <= set(agents.pluggable_slugs())
    assert agents.get("codex") is agents.ALL[1] and agents.get("nope") is None
    assert agents.name_of("claude-code") == "Claude Code" and agents.name_of("nope") == "nope"
    # The slugs are the app's: each reader and each manifest spell them the same
    # (Antigravity has no app manifest; its command is its adapter's own).
    for a in agents.ALL:
        assert a.reader() is None or a.reader().agent == a.slug
        if a.manifest_file is None:
            # A command line's own module names it; an app has none.
            assert a.manifest is None and (a.command or a.slug in (*READ_APPS, *APPS_ONLY,
                                                                   "codebuddy-cn"))
            continue
        assert a.manifest.slug == a.slug and a.manifest.name == a.name
    assert not hasattr(agents, "ENABLED") and not hasattr(agents, "enabled")


def test_every_app_manifest_but_its_own_assistant_has_an_adapter():
    import agent_os.agents as pkg
    folder = os.path.join(os.path.dirname(pkg.__file__), "manifests")
    files = sorted(f for f in os.listdir(folder) if f.endswith(".yaml") and f != "built_in.yaml")
    assert sorted(a.manifest_file for a in agents.ALL if a.manifest_file) == files


def test_no_adapter_for_an_agent_this_machine_must_not_touch():
    # Company policy on this machine: never detected, opened or read, in any form.
    for a in agents.ALL:
        for text in (a.slug, a.name, a.manifest_file or "", a.reader_module or ""):
            assert "zcode" not in text.lower().replace("-", "").replace(" ", "")
    assert agents.match("ZCode") is None and agents.match("z-code") is None


def test_a_level_can_be_switched_off_in_the_adapter_with_a_reason():
    class ReadOff(type(agents.get("kimi-code"))):
        read_off = "its reader does not match the format"
    kimi = ReadOff()
    assert kimi.reader_module and not kimi.reads
    assert kimi.capabilities()["sessions"] is False and kimi.capabilities()["conversation"] is False

    class Off(type(agents.get("codex"))):
        start_off = "not now"
        plug_off = "not now"
    off = Off()
    assert not off.starts and not off.plugs
    assert off.capabilities()["start"] is False and off.capabilities()["dispatch_to"] is False
    assert off.capabilities()["load"] is False and off.capabilities()["tools"] is False
    assert off.plugged_in() is None and off.user_step() is None


def test_found_is_the_known_agents_on_this_machine(tmp_path, monkeypatch):
    for a in agents.ALL:
        monkeypatch.setattr(a, "find_command", lambda: None)
    assert agents.found(str(tmp_path)) == ()
    monkeypatch.setattr(agents.get("goose"), "find_command", lambda: "/x/goose")
    store = tmp_path / ".pi" / "agent" / "sessions" / "--w--"
    store.mkdir(parents=True)
    (store / "2026-11-15T10-00-00-000Z_s.jsonl").write_text("{}\n")
    assert [a.slug for a in agents.found(str(tmp_path))] == ["pi", "goose"]


@pytest.mark.parametrize("given,slug", [
    ("Claude Code", "claude-code"), ("claude", "claude-code"), ("claude-code", "claude-code"),
    ("CLAUDE_CODE", "claude-code"), ("Claude Code Desktop", "claude-code"),
    ("Codex", "codex"), ("codex cli", "codex"), ("MiniMax Code", "minimax-code"),
    ("minimax", "minimax-code"), ("mcode", "minimax-code"), ("Pi", "pi"),
    ("Kimi", "kimi-code"), ("Gemini", "gemini-cli"), ("GitHub Copilot", "copilot-cli"),
    ("DeepSeek Harness", "dsh"), ("cursor agent", "cursor"), ("  goose ", "goose"),
    ("Some Other Agent", None), ("", None), ("code", None),
])
def test_an_agent_by_the_name_it_gives(given, slug):
    a = agents.match(given)
    assert (a.slug if a else None) == slug


def test_capabilities_follow_the_pieces_each_adapter_has():
    for a in agents.ALL:
        caps = a.capabilities()
        assert tuple(caps) == agents.CAPABILITIES
        assert all(isinstance(v, bool) for v in caps.values())
        assert a.info() == {"slug": a.slug, "name": a.name, "capabilities": caps}
    for slug in ("claude-code", "codex"):
        assert all(agents.get(slug).capabilities().values()), slug
    # MiniMax Code: plugged in and started; the record step written in the
    # agent's reply (its end hook's extra step cannot use tools,
    # ``record_via``) and no headless dispatch.
    assert agents.get("minimax-code").capabilities() == {
        "sessions": True, "tokens": False, "conversation": True, "load": True, "record": True,
        "tools": True, "dispatch_to": False, "start": True, "continue_into": True}
    # DeepSeek Harness: read and plugged into (load, record), no tool server,
    # no token figure, started only by opening its app (tests/test_dsh.py),
    # nothing continued in it.
    assert agents.get("dsh").capabilities() == {
        "sessions": True, "tokens": False, "conversation": True, "load": True, "record": True,
        "tools": False, "dispatch_to": False, "start": True, "continue_into": False}
    assert agents.get("dsh").app_opens == agents.APP_ONLY and not agents.get("dsh").receives
    # Read and opened bare: in the dashboard (sessions, conversation), no
    # token figure, nothing plugged in; started, but nothing continued in it.
    for slug in ("pi", *OWN_READERS):
        a = agents.get(slug)
        assert a.capabilities() == {"sessions": True, "tokens": False, "conversation": True,
                                    "load": False, "record": False, "tools": False,
                                    "dispatch_to": False, "start": True, "continue_into": False}
        assert a.reads and a.starts and not a.plugs and not a.receives
        assert a.tokens is None and a.dialect is None and a.install is None
    # The same, with a token figure, and their own sessions reopen.
    for slug in FAMILY:
        a = agents.get(slug)
        assert a.capabilities() == {"sessions": True, "tokens": True, "conversation": True,
                                    "load": False, "record": False, "tools": False,
                                    "dispatch_to": False, "start": True, "continue_into": False}
        assert a.reads and a.starts and not a.plugs and not a.receives and a.reopens
    # Found only: no level at all.
    for slug in FOUND_ONLY:
        a = agents.get(slug)
        assert not any(a.capabilities().values()) and not (a.reads or a.starts or a.plugs)
        assert a.reader() is None and a.conversation("/x") is None
        assert a.plugged_in() is None and a.user_step() is None
    # Started only: the start level and nothing else.
    for slug in (*STARTED_ONLY, *APPS_ONLY):
        a = agents.get(slug)
        assert a.capabilities() == {**dict.fromkeys(agents.CAPABILITIES, False), "start": True}
        assert a.reader() is None and not a.reads and not a.plugs and not a.receives
    # Read, with a token figure, and started (opened bare, or its app opened
    # as it is); nothing plugged in, nothing continued in it.
    for slug in (*READ_COMMANDS, *READ_APPS):
        a = agents.get(slug)
        assert a.capabilities() == {**dict.fromkeys(agents.CAPABILITIES, False), "sessions": True,
                                    "tokens": True, "conversation": True, "start": True}
        assert a.reads and not a.plugs and not a.receives
        assert a.reopens is (slug in READ_COMMANDS)
    # An app with no way to a folder: opens only the app, no command line
    for slug in (*READ_APPS, *APPS_ONLY):
        a = agents.get(slug)
        assert a.app_opens == agents.APP_ONLY and not a.starts_in_terminal and not a.app_sessions
    for slug in ("pi", *OWN_READERS, *FAMILY, *FOUND_ONLY, *STARTED_ONLY, *READ_COMMANDS,
                 *READ_APPS, *APPS_ONLY):
        a = agents.get(slug)
        assert a.last_round_files("/nonexistent") is None
        assert a.round_changes("/nonexistent", "/w") is None
        assert a.headless_command("x") is None
        # A first message only where the agent's own run proved it takes one
        # (docs/evidence/send-probe/REPORT.md §3); elsewhere a message is
        # refused, never dropped.
        assert a.takes_message is (slug in TAKES_MESSAGE)
        if slug not in TAKES_MESSAGE:
            assert a.interactive_command("x") is None
    # Every agent that takes a first message (the launcher's text area).
    assert {a.slug for a in agents.ALL if a.takes_message} == {
        "claude-code", "codex", "minimax-code", *TAKES_MESSAGE}


def test_start_commands_come_from_the_manifests():
    cc, cx = agents.get("claude-code"), agents.get("codex")
    assert cc.interactive_command("continue").argv == ("claude", "continue")
    assert cc.interactive_command().argv == ("claude",)
    assert cc.headless_command("do it") == agents.Launch(("claude", "-p", "do it"), False)
    assert cx.headless_command("do it") == agents.Launch(("codex", "exec", "do it"), True)
    assert cc.acp_command() is None and cx.acp_command() is None
    # ACP only where the app drives the agent over ACP.
    assert agents.get("kimi-code").acp_command().argv == ("kimi", "acp")
    assert agents.get("minimax-code").acp_command().argv == ("mcode", "acp")
    assert agents.get("pi").acp_command() is None      # pi-rpc, not ACP
    assert (cc.instruction_file, cx.instruction_file) == ("CLAUDE.md", "AGENTS.md")
    assert cc.load_event == cx.load_event == hooks.SESSION_START


# --------------------------------------------------------------------------
# Detection
# --------------------------------------------------------------------------


def test_installed_when_the_store_has_files(world):
    home, _ = world
    # The fixture home holds stores of these two (MiniMax Code's is in
    # tests/test_minimax_code.py).
    for slug in ("claude-code", "codex"):
        assert agents.get(slug).installed(home)


def test_the_command_is_found_on_the_path(tmp_path, monkeypatch, real_find_command):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "codex"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir))
    assert agents.get("codex").find_command() == str(exe)
    assert agents.get("codex").installed(str(tmp_path / "empty"))


def test_auto_detect_entries_expand_as_the_app_does(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for v in ("20.1.0", "22.3.0"):
        d = tmp_path / ".nvm" / "versions" / "node" / v / "bin"
        d.mkdir(parents=True)
        (d / "claude").write_text("")
    os.utime(tmp_path / ".nvm/versions/node/20.1.0/bin/claude", (1, 1))
    got = _auto_detect_candidates("$HOME/.nvm/versions/node/*/bin/claude")
    assert got[0].endswith("22.3.0/bin/claude") and len(got) == 2      # newest first
    assert _auto_detect_candidates("$HOME/.local/bin/claude") == [
        str(tmp_path / ".local/bin/claude")]


# --------------------------------------------------------------------------
# Hook dialects (docs/evidence/plugin-probe/hooks/REPORT.md)
# --------------------------------------------------------------------------


@pytest.mark.parametrize("slug", ["claude-code", "codex"])
def test_hook_input_becomes_one_neutral_event(slug):
    d = agents.for_hook(slug)
    # Codex's SessionStart input as seen live; Claude Code's has the same keys.
    start = d.parse(json.dumps({"session_id": "s-1", "transcript_path": "/t/r.jsonl",
                                "cwd": "/w/atlas", "hook_event_name": "SessionStart",
                                "model": "m", "permission_mode": "default",
                                "source": "startup"}))
    assert (start.agent, start.kind, start.session_id, start.folder, start.transcript_path,
            start.start_source, start.second_firing) == (
        slug, hooks.SESSION_START, "s-1", "/w/atlas", "/t/r.jsonl", "startup", False)
    assert start.raw["model"] == "m"
    first = d.parse(json.dumps({"session_id": "s-1", "cwd": "/w", "transcript_path": "",
                                "hook_event_name": "UserPromptSubmit", "prompt": "continue"}))
    assert (first.kind, first.prompt, first.transcript_path) == (hooks.PROMPT, "continue", None)
    stop = {"session_id": "s-1", "transcript_path": "/t/r.jsonl", "cwd": "/w", "turn_id": "u-3",
            "hook_event_name": "Stop", "stop_hook_active": False, "last_assistant_message": "ok"}
    once = d.parse(json.dumps(stop))
    again = d.parse(json.dumps({**stop, "stop_hook_active": True}))
    assert (once.kind, once.second_firing, once.turn_id) == (hooks.ROUND_END, False, "u-3")
    assert again.second_firing is True
    # Anything else: no event, and the hook exits quietly.
    for text in ("", "not json", "[]", json.dumps({"hook_event_name": "PreToolUse"}),
                 json.dumps({"session_id": "x"})):
        assert d.parse(text) is None


@pytest.mark.parametrize("slug,nothing", [("claude-code", ""), ("codex", "{}")])
def test_three_answers_render_as_the_agent_expects(slug, nothing):
    d = agents.for_hook(slug)
    start = d.parse(json.dumps({"hook_event_name": "SessionStart", "session_id": "s"}))
    prompt = d.parse(json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "p"}))
    stop = d.parse(json.dumps({"hook_event_name": "Stop", "stop_hook_active": False}))
    out = d.render(start, agents.AddContext("Project memory…", notice="Orbital: atlas · 3 learnings"))
    assert out.exit_code == 0
    assert json.loads(out.stdout) == {
        "systemMessage": "Orbital: atlas · 3 learnings",
        "hookSpecificOutput": {"hookEventName": "SessionStart",
                               "additionalContext": "Project memory…"}}
    assert out.stdout.isascii()     # safe on any console encoding
    assert json.loads(d.render(prompt, agents.AddContext("recap")).stdout) == {
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "recap"}}
    # Claude Code takes the block as Stop's non-error feedback (no "hook
    # error" notice, seen live); Codex keeps the ``decision: block`` form.
    blocked = ({"hookSpecificOutput": {"hookEventName": "Stop",
                                       "additionalContext": "[Orbital memory] …"}}
               if d.block_as_context else {"decision": "block", "reason": "[Orbital memory] …"})
    assert json.loads(d.render(stop, agents.BlockStop("[Orbital memory] …")).stdout) == blocked
    assert d.block_as_context is (slug == "claude-code")
    for event in (start, prompt, stop):
        assert d.render(event, agents.NOTHING) == agents.HookOutput(nothing)
    assert d.render(start, agents.AddContext("")).stdout == nothing
    with pytest.raises(ValueError):
        d.render(stop, agents.AddContext("x"))
    with pytest.raises(ValueError):
        d.render(start, agents.BlockStop("x"))
    assert d.events == {hooks.SESSION_START: "SessionStart", hooks.PROMPT: "UserPromptSubmit",
                        hooks.ROUND_END: "Stop"}
    assert d.can_block_stop and d.fires_twice


# --------------------------------------------------------------------------
# What the last round wrote: Claude Code
# --------------------------------------------------------------------------


def cc(kind, at, *, content=None, tools=(), side=False, **extra):
    """One Claude Code record: a user row (``content``) or an assistant row
    with ``tools`` [(name, input)] and some text."""
    if kind == "user":
        rec = {"type": "user", "timestamp": at, "message": {"role": "user", "content": content}}
    else:
        blocks = [{"type": "text", "text": "ok"}]
        blocks += [{"type": "tool_use", "id": f"t{i}", "name": n, "input": inp}
                   for i, (n, inp) in enumerate(tools)]
        rec = {"type": "assistant", "timestamp": at,
               "message": {"role": "assistant", "model": "claude-test", "content": blocks}}
    if side:
        rec["isSidechain"] = True
    rec.update(extra)
    return rec


def tool_result(at):
    return cc("user", at, content=[{"type": "tool_result", "tool_use_id": "t0", "content": "done"}])


@pytest.fixture
def claude_transcript(tmp_path):
    ws = str(tmp_path / "w")
    path = str(tmp_path / "projects" / "-w" / "sess.jsonl")
    _write(path, [
        cc("user", "2026-11-15T09:00:00Z", content="First, fix the reader"),
        cc("assistant", "2026-11-15T09:00:05Z", tools=[("Edit", {"file_path": f"{ws}/old.py"})]),
        tool_result("2026-11-15T09:00:06Z"),
        # The last round starts here (a list with a text block counts too).
        cc("user", "2026-11-15T10:00:00Z", content=[{"type": "text", "text": "Now the writer"}]),
        cc("assistant", "2026-11-15T10:00:05Z", tools=[
            ("Read", {"file_path": f"{ws}/read-only.py"}),
            ("Write", {"file_path": f"{ws}/src/writer.py", "content": "x"}),
            ("TodoWrite", {"todos": []})]),
        tool_result("2026-11-15T10:00:06Z"),
        cc("user", "2026-11-15T10:00:07Z", content="<local-command-caveat>…", isMeta=True),
        cc("user", "2026-11-15T10:00:08Z", content="[Request interrupted by user]"),
        # An older version's in-file sub-agent: its rows never start a round.
        cc("user", "2026-11-15T10:00:09Z", content="sub-agent task", side=True),
        cc("assistant", "2026-11-15T10:00:10Z", side=True,
           tools=[("MultiEdit", {"file_path": f"{ws}/src/side.py", "edits": []})]),
        cc("assistant", "2026-11-15T10:00:11Z", tools=[
            ("Edit", {"file_path": f"{ws}/src/writer.py"}),
            ("Edit", {"file_path": f"{ws}/orbital/PROJECT_STATE.md"}),
            ("Write", {"file_path": f"{ws}/orbital/sessions/x.jsonl"}),
            ("NotebookEdit", {"notebook_path": f"{ws}/nb.ipynb"})]),
    ])
    # A newer version's sub-agent file: one call before the round, one during it.
    sub = os.path.join(path[:-len(".jsonl")], "subagents", "agent-a1.jsonl")
    _write(sub, [
        cc("assistant", "2026-11-15T09:30:00Z", side=True, tools=[("Write", {"file_path": f"{ws}/early.py"})]),
        cc("assistant", "2026-11-15T10:00:20Z", side=True, tools=[("Write", {"file_path": f"{ws}/docs/sub.md"})]),
    ])
    return path, ws


def test_claude_last_round_files_and_the_record_gate(claude_transcript):
    path, ws = claude_transcript
    a = agents.get("claude-code")
    assert a.last_round_files(path) == [
        f"{ws}/src/writer.py", f"{ws}/src/side.py", f"{ws}/orbital/PROJECT_STATE.md",
        f"{ws}/orbital/sessions/x.jsonl", f"{ws}/nb.ipynb", f"{ws}/docs/sub.md"]
    # The app's rule: relative to the workspace, nothing under orbital/, and
    # whether a memory file was written.
    assert a.round_changes(path, ws) == (
        ["src/writer.py", "src/side.py", "nb.ipynb", "docs/sub.md"], True)


def test_claude_a_round_that_only_talked_records_nothing(tmp_path):
    path = _write(str(tmp_path / "p" / "s.jsonl"), [
        cc("user", "2026-11-15T09:00:00Z", content="Edit it"),
        cc("assistant", "2026-11-15T09:00:05Z", tools=[("Edit", {"file_path": "/w/a.py"})]),
        tool_result("2026-11-15T09:00:06Z"),
        cc("user", "2026-11-15T10:00:00Z", content="What did you change?"),
        cc("assistant", "2026-11-15T10:00:05Z", tools=[("Read", {"file_path": "/w/a.py"})]),
        tool_result("2026-11-15T10:00:06Z"),
        cc("assistant", "2026-11-15T10:00:07Z"),
    ])
    a = agents.get("claude-code")
    assert a.last_round_files(path) == []
    assert a.round_changes(path, "/w") == ([], False)
    assert a.last_round_files(str(tmp_path / "missing.jsonl")) is None


def test_claude_interrupt_marker_is_the_readers():
    from agent_os.onboarding.sources import claude_code as reader
    from orbital_plugin.core.agents import claude_code
    assert claude_code._INTERRUPT_PREFIX == reader._INTERRUPT_PREFIX


def test_the_last_round_is_read_from_the_end_of_a_large_file(tmp_path):
    from orbital_plugin.core.agents.base import lines_newest_first
    path = str(tmp_path / "big.jsonl")
    # Lines shorter and far longer than one read, multi-byte text across reads.
    rows = [{"n": i, "pad": "é" * (i % 300 if i % 997 else 50_000)} for i in range(5000)]
    _write(path, rows)
    got = [json.loads(line)["n"] for line in lines_newest_first(path, chunk=4096)]
    assert got == list(range(4999, -1, -1))
    with open(path, "a", encoding="utf-8") as fh:
        fh.write('{"n": 5000, "half-writ')       # a last line still being written
    from orbital_plugin.core.agents.base import json_lines_newest_first
    assert next(json_lines_newest_first(path))["n"] == 4999


# --------------------------------------------------------------------------
# What the last round wrote: Codex
# --------------------------------------------------------------------------


def cx(rtype, payload, at="2026-11-15T09:00:00Z"):
    return {"timestamp": at, "type": rtype, "payload": payload}


def cx_user(text):
    return cx("response_item", {"type": "message", "role": "user",
                                "content": [{"type": "input_text", "text": text}]})


def cx_patch(name, ptype, blob_key, *paths, kind="Update"):
    patch = "*** Begin Patch\n" + "".join(f"*** {kind} File: {p}\n@@\n-a\n+b\n" for p in paths) \
        + "*** End Patch"
    if name == "exec":     # newer: the patch inside the code tool's JS source, escaped
        blob = 'text(await tools.apply_patch(' + json.dumps(patch) + '))'
    elif blob_key == "arguments":
        blob = json.dumps({"command": ["apply_patch", patch]})
    else:
        blob = patch
    return cx("response_item", {"type": ptype, "name": name, blob_key: blob, "call_id": "c"})


def file_change(turn, *paths):
    return cx("event_msg", {"type": "item_completed", "turn_id": turn,
                            "item": {"type": "FileChange", "id": "i",
                                     "changes": {p: {"type": "update", "unified_diff": "",
                                                     "move_path": None} for p in paths}}})


def test_codex_last_turn_by_turn_id(tmp_path):
    ws = str(tmp_path / "w")
    path = _write(str(tmp_path / "rollout-2026-11-15T09-00-00-t.jsonl"), [
        cx("session_meta", {"id": "t", "cwd": ws}),
        cx("event_msg", {"type": "task_started", "turn_id": "u1"}),
        cx("turn_context", {"turn_id": "u1", "cwd": ws}),
        cx_user("Fix the reader"),
        cx_patch("exec", "custom_tool_call", "input", f"{ws}/old.py"),
        file_change("u1", f"{ws}/old.py"),
        cx("event_msg", {"type": "task_complete", "turn_id": "u1"}),
        # The last turn.
        cx("event_msg", {"type": "task_started", "turn_id": "u2"}),
        cx("turn_context", {"turn_id": "u2", "cwd": ws}),
        cx_user("<environment_context>…</environment_context>"),
        cx_user("Now the writer"),
        cx_patch("exec", "custom_tool_call", "input", f"{ws}/src/writer.py", kind="Add"),
        file_change("u2", f"{ws}/src/writer.py"),
        cx_patch("apply_patch", "custom_tool_call", "input", "docs/rel.md"),      # relative
        cx_patch("shell", "function_call", "arguments", f"{ws}/orbital/LESSONS.md"),
        cx("response_item", {"type": "function_call", "name": "exec_command",
                             "arguments": json.dumps({"cmd": "ls"})}),
        file_change("u2", f"{ws}/src/gone.py"),
        cx("token_usage_record", {"turn_id": "u2", "usage": {"total_tokens": 5}}),
    ])
    a = agents.get("codex")
    assert a.last_round_files(path) == [f"{ws}/src/writer.py", f"{ws}/docs/rel.md",
                                        f"{ws}/orbital/LESSONS.md", f"{ws}/src/gone.py"]
    assert a.round_changes(path, ws) == (["src/writer.py", "docs/rel.md", "src/gone.py"], True)


def test_codex_a_turn_that_only_talked_and_older_rollouts(tmp_path):
    ws = str(tmp_path / "w")
    talk = _write(str(tmp_path / "rollout-a.jsonl"), [
        cx("session_meta", {"id": "t", "cwd": ws}),
        cx("event_msg", {"type": "task_started", "turn_id": "u1"}),
        cx_patch("apply_patch", "custom_tool_call", "input", f"{ws}/a.py"),
        cx("event_msg", {"type": "task_started", "turn_id": "u2"}),
        cx_user("What changed?"),
        cx("response_item", {"type": "message", "role": "assistant",
                             "content": [{"type": "output_text", "text": "a.py"}]}),
    ])
    a = agents.get("codex")
    assert a.last_round_files(talk) == [] and a.round_changes(talk, ws) == ([], False)
    # Older rollouts carry no turn ids: the round is what follows the user's
    # last message (tagged context blocks are not the user's).
    old_records = [
        cx("session_meta", {"id": "t", "cwd": ws}),
        cx("turn_context", {"cwd": ws}),
        cx_user("First"),
        cx_patch("shell", "function_call", "arguments", "a.py"),
        cx("turn_context", {"cwd": ws}),
        cx_user("Second"),
        cx_patch("shell", "function_call", "arguments", "b.py", kind="Delete"),
        cx_user("<turn_aborted>…</turn_aborted>"),
        cx_patch("apply_patch", "custom_tool_call", "input", "c.py", kind="Add"),
    ]
    old = _write(str(tmp_path / "rollout-b.jsonl"), old_records)
    assert a.last_round_files(old) == [f"{ws}/b.py", f"{ws}/c.py"]
    # The same, compressed, as Codex keeps older rollouts.
    import zstandard
    zst = str(tmp_path / "rollout-c.jsonl.zst")
    with open(old, "rb") as src, open(zst, "wb") as dst:
        dst.write(zstandard.ZstdCompressor().compress(src.read()))
    assert a.last_round_files(zst) == [f"{ws}/b.py", f"{ws}/c.py"]


# --------------------------------------------------------------------------
# Conversations and the folder's session list (the vendored app code)
# --------------------------------------------------------------------------


def test_one_session_as_the_apps_conversation_rows(world):
    home, _ = world
    from agent_os.onboarding.sources import claude_code as cr, codex as cxr
    for slug, reader in (("claude-code", cr.SOURCE), ("codex", cxr.SOURCE)):
        path = sorted(reader.session_files(home))[0]
        conv = agents.get(slug).conversation(path, now="2026-11-15T12:00:00+00:00")
        header = conv.rows[0]
        assert header["_meta"]["event"] == "imported_transcript" and header["_meta"]["agent"] == slug
        assert conv.thread_record["event"] == "sub_agent_thread"
    assert agents.get("pi").conversation is not None and agents.get("pi").converts


def test_list_native_sessions_runs_with_the_transport_stand_in(world):
    home, _ = world
    from agent_os.agent.transports import sdk_transport
    from agent_os.onboarding.session_import import list_native_sessions
    assert os.path.join("vendor", "agent_os") in sdk_transport.__file__
    atlas = os.path.join(home, "work", "atlas")
    got = list_native_sessions(atlas, claude_dir=os.path.join(home, ".claude"),
                               codex_dir=os.path.join(home, ".codex"), history_dir=home)
    by_agent = {}
    for s in got:
        by_agent[s.agent] = by_agent.get(s.agent, 0) + 1
    # The scan's atlas sessions, Orbital's own sdk-py run left out.
    assert by_agent == {"claude-code": 2, "codex": 1}
    assert sdk_transport.SDKTransport.claude_project_slug("/a b/c.d") == "-a-b-c-d"


# --------------------------------------------------------------------------
# The rules around the seam
# --------------------------------------------------------------------------


def _terms() -> tuple[list[str], set[str]]:
    """(words to find in string constants, identifier parts) for every agent
    the plugin knows."""
    words, parts = [], set()
    for a in agents.ALL:
        words += [a.slug, a.name] + ([a.command] if a.command else [])
        parts |= {a.slug.split("-")[0].lower()} | ({a.command.lower()} if a.command else set())
    # Two agents' commands or slugs start with a word the plugin uses for
    # itself (Cursor's command is ``agent``, Continue CLI's slug starts
    # ``continue``): those words alone tell nothing; the rest still count.
    return [w for w in words if w.lower() not in OWN_WORDS], parts - OWN_WORDS


OWN_WORDS = frozenset({"agent", "continue"})


def _docstrings(tree: ast.AST) -> set[int]:
    return {id(n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
            and isinstance(n.value.value, str)}


def test_nothing_outside_core_agents_names_an_agent():
    """No module outside core/agents (and the app's copied texts) names an
    agent's slug, product name or command, or branches on one, in its code:
    strings and identifiers. Docstrings and comments may describe them."""
    assert agent_mentions(SRC) == []


def agent_mentions(src: str) -> list[tuple[str, int, str]]:
    """(file, line, what) for every mention of an agent in ``src``'s code."""
    words, parts = _terms()
    word_re = re.compile("|".join(rf"(?<![A-Za-z0-9_]){re.escape(w)}(?![A-Za-z0-9_])"
                                  for w in sorted(set(words), key=len, reverse=True)))
    skip = (os.path.join(src, "core", "agents") + os.sep, os.path.join(src, "core", "app_texts.py"))
    found = []
    for dirpath, _dirs, files in os.walk(src):
        for name in files:
            path = os.path.join(dirpath, name)
            if not name.endswith(".py") or path.startswith(skip[0]) or path == skip[1]:
                continue
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            docs = _docstrings(tree)
            for node in ast.walk(tree):
                ids = []
                if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                        and id(node) not in docs and word_re.search(node.value):
                    found.append((os.path.relpath(path, src), node.lineno, node.value[:40]))
                elif isinstance(node, ast.Name):
                    ids = [node.id]
                elif isinstance(node, ast.Attribute):
                    ids = [node.attr]
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    ids = [node.name]
                elif isinstance(node, ast.arg):
                    ids = [node.arg]
                elif isinstance(node, ast.alias):
                    ids = [node.name, node.asname or ""]
                elif isinstance(node, ast.ImportFrom):
                    ids = [node.module or ""]
                for ident in ids:
                    if set(re.split(r"[._]", ident.lower())) & parts:
                        found.append((os.path.relpath(path, src), getattr(node, "lineno", 0), ident))
    return found


def _loaded_after(code: str) -> tuple[list[str], float]:
    out = subprocess.run(
        [sys.executable, "-c", "import time; _t = time.perf_counter()\n" + code
         + "\nimport sys, json\nprint(json.dumps([time.perf_counter() - _t, sorted(sys.modules)]))"],
        capture_output=True, text=True, check=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    seconds, mods = json.loads(out.stdout.strip().splitlines()[-1])
    return mods, seconds


HEAVY = ("yaml", "webview", "agent_os.onboarding.history", "agent_os.onboarding.session_import",
         "agent_os.onboarding.sources.claude_code", "agent_os.agents.manifest",
         "orbital_plugin.core.scan", "orbital_plugin.core.tokens", "orbital_plugin.core.live",
         "orbital_plugin.core.firstread", "orbital_plugin.core.readworker", "orbital_plugin.server", "orbital_plugin.dashboard", "orbital_plugin.setup")


def _heavy(mods: list[str]) -> list[str]:
    return [m for m in mods if any(m == h or m.startswith(h + ".") for h in HEAVY)]


def test_a_hook_parsing_and_answering_imports_nothing_heavy():
    code = ("import json\nfrom orbital_plugin.core import agents\n"
            "for slug in agents.pluggable_slugs():\n"
            "    d = agents.for_hook(slug)\n"
            "    e = d.parse(json.dumps({'hook_event_name': 'Stop', 'cwd': '/w'}))\n"
            "    d.render(e, agents.BlockStop('x'))\n"
            "    agents.get(slug).capabilities()\n")
    mods, seconds = _loaded_after(code)
    assert not [m for m in mods if m.startswith("agent_os")]   # none of the app's code at all
    assert _heavy(mods) == []
    print(f"hook parse+render: {seconds:.3f} s in-process")


def test_the_record_gate_imports_nothing_heavy(claude_transcript, tmp_path):
    path, ws = claude_transcript
    rollout = _write(str(tmp_path / "rollout-x.jsonl"), [
        cx("session_meta", {"id": "t", "cwd": ws}),
        cx("event_msg", {"type": "task_started", "turn_id": "u1"}),
        cx_patch("apply_patch", "custom_tool_call", "input", f"{ws}/a.py")])
    code = ("from orbital_plugin.core import agents\n"
            f"assert agents.get('claude-code').round_changes({path!r}, {ws!r})[0]\n"
            f"assert agents.get('codex').round_changes({rollout!r}, {ws!r})[0]\n")
    mods, seconds = _loaded_after(code)
    assert _heavy(mods) == []
    print(f"record gate, both agents: {seconds:.3f} s in-process")
