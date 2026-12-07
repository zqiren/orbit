# SPDX-License-Identifier: GPL-3.0-or-later
"""Sessions the Orbital app started: every hook answers "do nothing" and the
tool server lists no tools. A session the user started, and one the plugin
dispatched, are unchanged. Invented projects and transcripts only; the app's
marks are set on the test's own environment."""

from __future__ import annotations

import io
import json
import os
import time

import pytest

from agent_side import (
    PROGRAM, RULE, claude_say, claude_user, claude_write, codex, codex_patch, codex_user, event,
    make_project, run_hook, run_hook_process, write_jsonl,
)
from orbital_plugin import mcp_server
from orbital_plugin.core import agents, app_session, dispatch, events, record
from orbital_plugin.core.agents import claude_code as cc_mod
from orbital_plugin.core.agents import codex as cx_mod
from orbital_plugin.core.agents import package

NOTHING = {"claude-code": "", "codex": {}}
# What the packaged app's Claude Code worker has (seen in a real one).
APP = {"AGENT_OS_DATA_DIR": "/invented/app-data", "AGENT_OS_PORT": "8000",
       "__CFBundleIdentifier": "com.orbital.desktop"}
APP_ENV = {
    "claude-code": {**APP, "CLAUDE_CODE_ENTRYPOINT": "sdk-py"},
    "codex": {**APP, "ORBITAL_PROJECT_ID": "proj_x", "ORBITAL_SESSION_ID": "s_x"},
}


def _set(monkeypatch, env: dict) -> None:
    for k, v in env.items():
        monkeypatch.setenv(k, v)


def _round(slug, tmp_path, ws, *, originator: str | None = None) -> str:
    if slug == "claude-code":
        return write_jsonl(str(tmp_path / "claude.jsonl"), [
            claude_user("make the parser read a third format"),
            claude_write(os.path.join(ws, "src", "a.py")), claude_say("done")])
    meta = {"id": "t", "cwd": ws}
    if originator:
        meta["originator"] = originator
    return write_jsonl(str(tmp_path / "rollout.jsonl"), [
        codex("session_meta", meta),
        codex("turn_context", {"cwd": ws, "sandbox_policy": {"type": "workspace-write"}}),
        codex("event_msg", {"type": "task_started", "turn_id": "u1"}),
        codex_user("make the parser read a third format"),
        codex_patch(os.path.join(ws, "src", "a.py"))])


def _every_event(slug, tmp_path, ws, tr) -> list:
    return [run_hook(slug, event("start", ws, transcript_path=tr)),
            run_hook(slug, event("prompt", ws, prompt="continue",
                                 transcript_path=str(tmp_path / "none.jsonl"))),
            run_hook(slug, event("stop", ws, transcript_path=tr))]


def _tools(slug, ws) -> list[str]:
    server = mcp_server.Server(slug, io.BytesIO(), folder=ws)
    return [t["name"] for t in server.tools()]


@pytest.mark.parametrize("slug", ["claude-code", "codex"])
def test_a_session_the_app_started_gets_nothing_at_all(slug, tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    tr = _round(slug, tmp_path, ws)
    _set(monkeypatch, APP_ENV[slug])
    before = {n: open(os.path.join(ws, "orbital", n)).read()
              for n in ("DECISIONS.md", "LESSONS.md", "PROJECT_STATE.md")}
    assert _every_event(slug, tmp_path, ws, tr) == [NOTHING[slug]] * 3
    assert events.read() == []                          # no load, no record ask, nothing
    assert not record.has_pending(ws)
    assert not os.path.exists(os.path.join(os.environ["ORBITAL_PLUGIN_HOME"], "starts"))
    assert {n: open(os.path.join(ws, "orbital", n)).read() for n in before} == before
    assert _tools(slug, ws) == []


@pytest.mark.parametrize("slug", ["claude-code", "codex"])
def test_a_session_the_user_started_is_unchanged(slug, tmp_path):
    ws = make_project(str(tmp_path))
    tr = _round(slug, tmp_path, ws, originator="codex_cli_rs")
    start, _prompt, stop = _every_event(slug, tmp_path, ws, tr)
    assert RULE in start["hookSpecificOutput"]["additionalContext"]
    assert stop != NOTHING[slug] and record.has_pending(ws)
    assert [e["event"] for e in events.read()] == ["load", "record_ask"]
    assert "continue" in _tools(slug, ws) and "search" in _tools(slug, ws)


@pytest.mark.parametrize("partial", [
    {"CLAUDE_CODE_ENTRYPOINT": "sdk-py"},                       # another SDK host
    {"CLAUDE_CODE_ENTRYPOINT": "cli", **APP},                   # a terminal the app opened
    {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli", **APP},               # `claude -p` under the app
])
def test_claude_code_needs_both_the_sdk_and_the_app(partial, tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    _set(monkeypatch, partial)
    out = run_hook("claude-code", event("start", ws))
    assert RULE in out["hookSpecificOutput"]["additionalContext"]
    assert "dispatch" in _tools("claude-code", ws)


def test_codex_is_known_by_its_rollout_when_the_environment_says_nothing(tmp_path):
    ws = make_project(str(tmp_path))
    tr = _round("codex", tmp_path, ws, originator="orbital")
    assert _every_event("codex", tmp_path, ws, tr) == [{}] * 3
    assert events.read() == []
    # One of the two variables alone is not the app's spawn.
    other = _round("codex", tmp_path / "x", ws, originator="codex_exec")
    os.environ["ORBITAL_SESSION_ID"] = "s_x"
    try:
        out = run_hook("codex", event("start", ws, transcript_path=other))
    finally:
        del os.environ["ORBITAL_SESSION_ID"]
    assert RULE in out["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("slug", ["claude-code", "codex"])
def test_a_session_the_plugin_dispatched_is_unchanged_even_under_the_app(slug, tmp_path,
                                                                          monkeypatch):
    ws = make_project(str(tmp_path))
    _set(monkeypatch, {**APP_ENV[slug], dispatch.DISPATCHED_ENV: "codex"})
    out = run_hook(slug, event("start", ws))
    text = out["hookSpecificOutput"]["additionalContext"]
    assert RULE in text and "You are a sub-agent dispatched" in text     # today's dispatched load
    assert _tools(slug, ws) == ["search", "continue"]                    # no dispatch, as today


def test_the_marks_are_the_app_s_own():
    from agent_os.onboarding import session_import as si
    from agent_os.onboarding.sources import claude_code as src_cc, codex as src_cx
    assert cc_mod.APP_ENTRYPOINTS == si._CLAUDE_SKIP_ENTRYPOINTS == src_cc._ORBITAL_ENTRYPOINTS
    assert cx_mod.APP_ORIGINATORS == si._CODEX_SKIP_ORIGINATORS == src_cx._ORBITAL_ORIGINATORS
    assert app_session._DISPATCHED_ENV == dispatch.DISPATCHED_ENV
    # Codex filters a tool server's environment: the signal is passed by name.
    server = package.tool_server_json(agents.get("codex"))["mcpServers"]["orbit"]
    assert set(cx_mod.APP_SIGNAL_ENV) <= set(server["env_vars"])


def test_the_rollout_originator_reads_the_first_line_only(tmp_path):
    p = write_jsonl(str(tmp_path / "r.jsonl"), [codex("session_meta", {"id": "t",
                                                                      "originator": "orbital"})])
    assert cx_mod.rollout_originator(p) == "orbital"
    p2 = write_jsonl(str(tmp_path / "r2.jsonl"), [codex_user("hi"),
                                                  codex("session_meta", {"originator": "orbital"})])
    assert cx_mod.rollout_originator(p2) is None
    assert cx_mod.rollout_originator(str(tmp_path / "missing.jsonl")) is None


def test_the_hook_process_stays_cheap_in_an_app_session(tmp_path, monkeypatch):
    if not os.path.exists(PROGRAM):
        pytest.skip("no .venv/bin/orbital")
    ws = make_project(str(tmp_path))
    times = []
    for _ in range(5):
        t = time.perf_counter()
        r = run_hook_process("codex", event("start", ws), env=APP_ENV["codex"])
        times.append(time.perf_counter() - t)
        assert r.returncode == 0 and r.stdout == b"{}"
    assert sorted(times)[2] < 0.5
