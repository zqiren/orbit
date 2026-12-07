# SPDX-License-Identifier: GPL-3.0-or-later
"""The record step: the gate, the pending note and its snapshot, the app's
rules applied against the snapshot (ids carried forward), the author stamp,
"nothing to record", the switch, the second firing, and finishing when the
second firing never comes. Invented projects and transcripts only."""

from __future__ import annotations

import json
import os

import pytest

from agent_side import (
    RULE, claude_say, claude_user, claude_write, codex, codex_patch, codex_user, event,
    make_project, run_hook, write_jsonl,
)
from orbital_plugin.core import app_texts, events, paths, record, settings


def asked(out) -> str | None:
    """The record text a round-end answer blocks the stop with, in either
    agent's form (Claude Code: Stop's ``additionalContext``; Codex:
    ``decision: block``), or None when it does not block."""
    if not isinstance(out, dict):
        return None
    if out.get("decision") == "block":
        return out.get("reason")
    hso = out.get("hookSpecificOutput") or {}
    if hso.get("hookEventName") == "Stop":
        return hso.get("additionalContext")
    return None


def _memory(ws: str, name: str) -> str:
    with open(os.path.join(ws, "orbital", name), encoding="utf-8") as fh:
        return fh.read()


def _set_memory(ws: str, name: str, text: str) -> None:
    with open(os.path.join(ws, "orbital", name), "w", encoding="utf-8") as fh:
        fh.write(text)


def _claude_round(tmp_path, ws, *, writes: str | None = "src/a.py") -> str:
    rows = [claude_user("make the parser read a third format")]
    if writes:
        rows.append(claude_write(os.path.join(ws, writes)))
    rows.append(claude_say("done"))
    return write_jsonl(str(tmp_path / "claude.jsonl"), rows)


def _codex_round(tmp_path, ws, *, sandbox: str = "workspace-write") -> str:
    return write_jsonl(str(tmp_path / "rollout.jsonl"), [
        codex("session_meta", {"id": "t", "cwd": ws}),
        codex("turn_context", {"cwd": ws, "sandbox_policy": {"type": sandbox}}),
        codex("event_msg", {"type": "task_started", "turn_id": "u1"}),
        codex_user("make the parser read a third format"),
        codex_patch(os.path.join(ws, "src", "a.py"))])


NEW_DECISION = "- Read the third format with the same parser because it shares the grammar."


def _agent_adds_a_decision(ws: str) -> None:
    """What an agent writes: plain Markdown, no hidden line."""
    text = _memory(ws, "DECISIONS.md").rstrip("\n") + "\n" + NEW_DECISION + "\n"
    _set_memory(ws, "DECISIONS.md", text)


# --------------------------------------------------------------------------
# The whole flow, both agents
# --------------------------------------------------------------------------


@pytest.mark.parametrize("slug", ["claude-code", "codex"])
def test_a_round_that_edits_a_file_records_an_entry_marked_with_its_agent(slug, tmp_path):
    ws = make_project(str(tmp_path))
    tr = _claude_round(tmp_path, ws) if slug == "claude-code" else _codex_round(tmp_path, ws)
    before = _memory(ws, "DECISIONS.md")

    out = run_hook(slug, event("stop", ws, transcript_path=tr, session_id="n-1"))
    assert asked(out) == app_texts.build_worker_memory_record_text(["src/a.py"])
    assert record.has_pending(ws)
    with open(record.pending_path(ws), encoding="utf-8") as fh:
        note = json.load(fh)
    assert note["agent"] == slug and note["session"] == "n-1"
    assert note["snapshot"]["decisions"] == before

    _agent_adds_a_decision(ws)
    out = run_hook(slug, event("stop", ws, transcript_path=tr, session_id="n-1", again=True))
    assert out == {"systemMessage": "Orbit · Demo · +1 in project memory"}
    assert not record.has_pending(ws)

    after = _memory(ws, "DECISIONS.md")
    assert after.startswith("<!--format DECISIONS")          # the app's header kept/added
    lines = after.splitlines()
    i = lines.index(NEW_DECISION)
    assert lines[i + 1].strip().startswith("<!--mem id:read-the-third-format")
    assert f"by:{slug}" in lines[i + 1] and f"session:{slug}:n-1" in lines[i + 1]
    # Old entries keep their ids and get no author.
    assert "<!--mem id:widgets-teal created:2026-11-01 touched:2026-11-01-->" in after
    assert after.count("by:") == 1
    rec = [e for e in events.read() if e["event"] == "record"][-1]
    assert rec["added"] == 1 and rec["by_file"] == {"decisions": 1} and rec["agent"] == slug


def test_the_next_session_knows_the_recorded_rule(tmp_path):
    ws = make_project(str(tmp_path))
    tr = _claude_round(tmp_path, ws)
    run_hook("claude-code", event("stop", ws, transcript_path=tr))
    _agent_adds_a_decision(ws)
    run_hook("claude-code", event("stop", ws, transcript_path=tr, again=True))
    out = run_hook("codex", event("start", ws))
    assert NEW_DECISION in out["hookSpecificOutput"]["additionalContext"]


def test_ids_carry_forward_when_the_agent_rewrites_the_file_plainly(tmp_path):
    """The app's write path diffs against the disk; the plugin's against the
    snapshot. An agent that rewrote the file without the hidden lines keeps
    every old entry's id."""
    ws = make_project(str(tmp_path))
    record.note_pending(ws, "codex", "n-2")
    plain = ("# DECISIONS\n\n## Build\n"
             f"- {RULE}\n"
             "- Keep the parser in one file because it is small.\n"
             f"{NEW_DECISION}\n")
    _set_memory(ws, "DECISIONS.md", plain)
    result = record.finish_pending(ws)
    assert result["added"] == 1
    after = _memory(ws, "DECISIONS.md")
    assert "id:widgets-teal created:2026-11-01" in after
    assert "id:parser-one-file created:2026-11-02" in after
    assert after.count("by:codex") == 1


def test_bring_under_rules_is_the_app_s_write_path_with_the_snapshot(tmp_path):
    """With the snapshot on disk, the app's own process_on_write and the
    plugin's function give the same text."""
    from agent_os.agent import memory_entries as me
    ws = make_project(str(tmp_path))
    prev = _memory(ws, "DECISIONS.md")
    new = prev.replace("  <!--mem id:parser-one-file created:2026-11-02 touched:2026-11-02-->\n", "")
    new += NEW_DECISION + "\n  supersedes: Keep the parser in one file because it is small.\n"
    path = os.path.join(ws, "orbital", "DECISIONS.md")
    app_text, _w = me.process_on_write(ws, path, new, today="2026-11-17")
    archive = os.path.join(ws, "orbital", "DECISIONS_ARCHIVE.md")
    app_archive = open(archive, encoding="utf-8").read()
    os.remove(archive)
    _set_memory(ws, "DECISIONS.md", new)                    # what the disk holds after the agent
    ours = record.bring_under_rules(ws, "decisions", new, prev, today="2026-11-17")
    assert ours == app_text
    assert open(archive, encoding="utf-8").read() == app_archive   # written by the app's code
    assert "Keep the parser in one file" not in ours                # superseded, moved


def test_state_lines_are_stamped_too(tmp_path):
    ws = make_project(str(tmp_path))
    record.note_pending(ws, "claude-code", "n-3")
    _set_memory(ws, "PROJECT_STATE.md", _memory(ws, "PROJECT_STATE.md")
                + "- The parser now reads a third format.\n")
    result = record.finish_pending(ws)
    assert result["by_file"] == {"state": 1}
    after = _memory(ws, "PROJECT_STATE.md")
    assert after.count("by:claude-code session:claude-code:n-3") == 1
    assert after.startswith("<!--format PROJECT_STATE")


def test_an_entry_already_marked_keeps_its_author(tmp_path):
    ws = make_project(str(tmp_path))
    record.note_pending(ws, "codex", "n-4")
    _set_memory(ws, "LESSONS.md", _memory(ws, "LESSONS.md")
                + "- A new lesson.\n  <!--mem id:a-new-lesson by:user created:2026-11-17-->\n")
    assert record.finish_pending(ws)["added"] == 0
    assert "by:user" in _memory(ws, "LESSONS.md") and "by:codex" not in _memory(ws, "LESSONS.md")


# --------------------------------------------------------------------------
# When nothing is recorded
# --------------------------------------------------------------------------


def test_nothing_to_record_clears_the_note_and_writes_nothing(tmp_path):
    ws = make_project(str(tmp_path))
    tr = _claude_round(tmp_path, ws)
    run_hook("claude-code", event("stop", ws, transcript_path=tr))
    files = {n: _memory(ws, n) for n in ("DECISIONS.md", "LESSONS.md", "PROJECT_STATE.md")}
    out = run_hook("claude-code", event("stop", ws, transcript_path=tr, again=True,
                                        last_assistant_message="nothing to record"))
    assert out == ""
    assert not record.has_pending(ws)
    assert {n: _memory(ws, n) for n in files} == files
    assert [e for e in events.read() if e["event"] == "record"][-1]["added"] == 0


@pytest.mark.parametrize("slug", ["claude-code", "codex"])
def test_a_round_that_only_talked_records_nothing(slug, tmp_path):
    ws = make_project(str(tmp_path))
    if slug == "claude-code":
        tr = _claude_round(tmp_path, ws, writes=None)
    else:
        tr = write_jsonl(str(tmp_path / "r.jsonl"), [
            codex("session_meta", {"id": "t", "cwd": ws}),
            codex("event_msg", {"type": "task_started", "turn_id": "u1"}),
            codex_user("what does the parser do?")])
    assert run_hook(slug, event("stop", ws, transcript_path=tr)) in ("", {})
    assert not record.has_pending(ws)


def test_a_round_that_only_wrote_orbital_files_records_nothing(tmp_path):
    ws = make_project(str(tmp_path))
    tr = _claude_round(tmp_path, ws, writes="orbital/notes.md")
    assert run_hook("claude-code", event("stop", ws, transcript_path=tr)) == ""


def test_switched_off_writes_nothing(tmp_path):
    ws = make_project(str(tmp_path))
    settings.set_record(ws, False)
    tr = _claude_round(tmp_path, ws)
    assert run_hook("claude-code", event("stop", ws, transcript_path=tr)) == ""
    assert not record.has_pending(ws)
    # A note left from before the switch went off is not applied either.
    settings.set_record(ws, True)
    record.note_pending(ws, "claude-code", "x")
    settings.set_record(ws, False)
    _agent_adds_a_decision(ws)
    before = _memory(ws, "DECISIONS.md")
    assert record.finish_pending(ws)["added"] == 0
    assert _memory(ws, "DECISIONS.md") == before


def test_the_second_firing_always_releases(tmp_path):
    ws = make_project(str(tmp_path))
    tr = _claude_round(tmp_path, ws)
    # No note pending (another process finished it, or none was made): still released.
    assert run_hook("claude-code", event("stop", ws, transcript_path=tr, again=True)) == ""
    assert run_hook("codex", event("stop", ws, transcript_path=tr, again=True)) == {}


def test_a_round_that_wrote_memory_itself_is_not_asked_again(tmp_path):
    ws = make_project(str(tmp_path))
    tr = write_jsonl(str(tmp_path / "c.jsonl"), [
        claude_user("record that we use teal"), claude_write(os.path.join(ws, "src", "a.py")),
        claude_write(os.path.join(ws, "orbital", "DECISIONS.md")), claude_say("done")])
    assert run_hook("claude-code", event("stop", ws, transcript_path=tr)) == ""
    # ... unless the project has no goals yet: then the app's goals text comes first.
    os.remove(os.path.join(ws, "orbital", "instructions", "project_goals.md"))
    out = run_hook("claude-code", event("stop", ws, transcript_path=tr))
    assert "This project has no goals yet" in asked(out)


def test_a_session_that_cannot_write_is_not_asked(tmp_path):
    ws = make_project(str(tmp_path))
    tr = _codex_round(tmp_path, ws, sandbox="read-only")
    assert run_hook("codex", event("stop", ws, transcript_path=tr)) == {}
    tr = _claude_round(tmp_path, ws)
    assert run_hook("claude-code", event("stop", ws, transcript_path=tr,
                                         permission_mode="plan")) == ""
    assert asked(run_hook("claude-code", event("stop", ws, transcript_path=tr,
                                               permission_mode="acceptEdits")))


def test_a_dispatched_session_does_not_record_and_its_files_count_for_the_dispatcher(
        tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    tr = _claude_round(tmp_path, ws)
    monkeypatch.setenv("ORBITAL_PLUGIN_DISPATCHED", "codex")
    assert run_hook("claude-code", event("stop", ws, transcript_path=tr)) == ""
    monkeypatch.delenv("ORBITAL_PLUGIN_DISPATCHED")
    record.note_dispatched_changes(ws, "claude-code", [os.path.join(ws, "src", "b.py")])
    talk = _claude_round(tmp_path, ws, writes=None)
    out = run_hook("codex", event("stop", ws, transcript_path=talk))
    assert "src/b.py" in asked(out)


# --------------------------------------------------------------------------
# Never depending on the second firing
# --------------------------------------------------------------------------


def test_the_next_session_start_finishes_a_record_left_pending(tmp_path):
    ws = make_project(str(tmp_path))
    tr = _claude_round(tmp_path, ws)
    run_hook("claude-code", event("stop", ws, transcript_path=tr, session_id="left"))
    _agent_adds_a_decision(ws)                     # ... and the end hook never fires again
    out = run_hook("codex", event("start", ws, session_id="next"))
    assert not record.has_pending(ws)
    assert "by:claude-code session:claude-code:left" in _memory(ws, "DECISIONS.md")
    assert NEW_DECISION in out["hookSpecificOutput"]["additionalContext"]


def test_the_next_round_end_finishes_an_earlier_note_first(tmp_path):
    ws = make_project(str(tmp_path))
    record.note_pending(ws, "codex", "old")
    _agent_adds_a_decision(ws)
    tr = _claude_round(tmp_path, ws)
    out = run_hook("claude-code", event("stop", ws, transcript_path=tr, session_id="new"))
    assert "by:codex session:codex:old" in _memory(ws, "DECISIONS.md")
    assert asked(out)
    with open(record.pending_path(ws)) as fh:
        assert json.load(fh)["session"] == "new"


def test_two_processes_never_finish_the_same_note(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    record.note_pending(ws, "codex", "n")
    _agent_adds_a_decision(ws)
    real_rename = os.rename
    seen = []

    def rename(a, b):
        real_rename(a, b)
        seen.append(b)
        # A second finisher arriving now finds nothing to claim.
        assert record.finish_pending(ws) is None
    monkeypatch.setattr(os, "rename", rename)
    assert record.finish_pending(ws)["added"] == 1
    assert _memory(ws, "DECISIONS.md").count("by:codex") == 1


def test_a_damaged_note_is_dropped_quietly(tmp_path):
    ws = make_project(str(tmp_path))
    os.makedirs(os.path.dirname(record.pending_path(ws)), exist_ok=True)
    open(record.pending_path(ws), "w").write("{broken")
    assert record.finish_pending(ws) is None
    assert not record.has_pending(ws)


def test_a_project_with_no_orbital_folder_gets_its_files_under_the_rules(tmp_path):
    ws = make_project(str(tmp_path), memory=False)
    tr = _claude_round(tmp_path, ws)
    out = run_hook("claude-code", event("stop", ws, transcript_path=tr, session_id="first"))
    assert "This project has no goals yet" in asked(out)
    os.makedirs(os.path.join(ws, "orbital"))
    _set_memory(ws, "DECISIONS.md", "# DECISIONS\n\n" + NEW_DECISION + "\n")
    out = run_hook("claude-code", event("stop", ws, transcript_path=tr, session_id="first",
                                        again=True))
    assert out["systemMessage"].endswith("+1 in project memory")
    after = _memory(ws, "DECISIONS.md")
    assert after.startswith("<!--format DECISIONS") and "by:claude-code" in after


def test_the_marks_survive_the_app_s_own_later_writes(tmp_path):
    """The dashboard builder's rule (docs/build/dashboard-data-report.md):
    a mark survives only in the entry's first hidden line, with its id.
    The stamped file is a fixed point of the app's write path, and a later
    agent write that strips the hidden lines keeps the marks."""
    from agent_os.agent import memory_entries as me
    ws = make_project(str(tmp_path))
    record.note_pending(ws, "codex", "n-5")
    _agent_adds_a_decision(ws)
    record.finish_pending(ws)
    path = os.path.join(ws, "orbital", "DECISIONS.md")
    stamped = _memory(ws, "DECISIONS.md")
    lines = stamped.splitlines()
    i = lines.index(NEW_DECISION)
    assert lines[i + 1].startswith("  <!--mem id:") and "by:codex" in lines[i + 1]
    assert me.process_on_write(ws, path, stamped)[0] == stamped
    stripped = "\n".join(l for l in lines if "<!--mem" not in l) + "\n"
    again, _w = me.process_on_write(ws, path, stripped)
    assert "by:codex session:codex:n-5" in again
