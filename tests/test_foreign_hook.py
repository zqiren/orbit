# SPDX-License-Identifier: GPL-3.0-or-later
"""A hook Claude Code registered, fired by another agent: Cursor imports the
plugins installed in Claude Code (its bundle reads ``~/.claude/plugins/
installed_plugins.json`` and their ``hooks/hooks.json``), and Devin's docs
say it picks Claude's hooks up. Its payload is Claude-shaped, so ``orbit
hook claude-code`` would load, record and file a Claude Code session that
does not exist. Such a call gets nothing at all, as a session the Orbital
app started does: no text, nothing written, exit 0. Told apart in the
Claude Code adapter: ``cursor_version`` in the payload (Cursor's hook
input), ``DEVIN_PROJECT_DIR`` in the environment. Invented payloads only;
no Cursor or Devin was run."""

from __future__ import annotations

import json
import os

import pytest

from agent_side import (
    RULE, claude_user, claude_write, claude_say, event, make_project, run_hook, write_jsonl,
)
from orbital_plugin.core import events, record


def _cursor(payload: str) -> str:
    data = json.loads(payload)
    data.update({"cursor_version": "2026.08.20-abc1234", "conversation_id": data["session_id"],
                 "generation_id": "gen-1", "workspace_roots": [data["cwd"]],
                 "is_background_agent": False, "model": "auto"})
    return json.dumps(data)


def _round(tmp_path, ws) -> str:
    return write_jsonl(str(tmp_path / "t.jsonl"), [
        claude_user("make the parser read a third format"),
        claude_write(os.path.join(ws, "src", "a.py")), claude_say("done")])


def _all(tmp_path, ws, wrap=lambda p: p) -> list:
    tr = _round(tmp_path, ws)
    return [run_hook("claude-code", wrap(event("start", ws, transcript_path=tr))),
            run_hook("claude-code", wrap(event("prompt", ws, prompt="continue",
                                               transcript_path=str(tmp_path / "none.jsonl")))),
            run_hook("claude-code", wrap(event("stop", ws, transcript_path=tr)))]


def _state_files() -> set[str]:
    root = os.environ["ORBITAL_PLUGIN_HOME"]
    return {os.path.relpath(os.path.join(d, f), root)
            for d, _dirs, files in os.walk(root) for f in files}


@pytest.mark.parametrize("who", ["cursor", "devin"])
def test_a_hook_another_agent_fired_does_nothing_at_all(who, tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    if who == "devin":
        monkeypatch.setenv("DEVIN_PROJECT_DIR", ws)
        wrap = lambda p: p      # noqa: E731
    else:
        wrap = _cursor
    before = {n: open(os.path.join(ws, "orbital", n)).read()
              for n in ("DECISIONS.md", "LESSONS.md", "PROJECT_STATE.md")}
    assert _all(tmp_path, ws, wrap) == ["", "", ""]
    assert events.read() == []
    assert not record.has_pending(ws)
    assert _state_files() == set()
    assert {n: open(os.path.join(ws, "orbital", n)).read() for n in before} == before


def test_claude_codes_own_hook_is_unchanged(tmp_path):
    ws = make_project(str(tmp_path))
    start, _prompt, stop = _all(tmp_path, ws)
    assert RULE in start["hookSpecificOutput"]["additionalContext"]
    assert stop != "" and record.has_pending(ws)
    assert [e["event"] for e in events.read()] == ["load", "record_ask"]


def test_the_telling_apart_is_the_adapters():
    from orbital_plugin.core.agents import claude_code
    from orbital_plugin.core.agents.hooks import HookEvent
    d = claude_code.ClaudeCodeDialect()
    base = json.loads(event("start", "/w"))
    assert d.parse(json.dumps(base)) is not None
    assert d.parse(json.dumps({**base, "cursor_version": "2026.08.20"})) is None
    assert isinstance(d.parse(json.dumps({**base, "cursor_version": None})), HookEvent)
    assert claude_code.fired_by_another_agent({**base}, {"DEVIN_PROJECT_DIR": "/w"})
    assert not claude_code.fired_by_another_agent({**base}, {"DEVIN_PROJECT_DIR": ""})
    assert not claude_code.fired_by_another_agent(base, {})
