# SPDX-License-Identifier: GPL-3.0-or-later
"""The record step written in the agent's reply (``core/record_reply.py``,
``AgentAdapter.record_via``): the form, how it is applied to the memory
files, and proof that the agents that record with their own tools (Claude
Code, Codex, DeepSeek Harness) are unchanged, packages and behaviour.
Invented data only."""

from __future__ import annotations

import hashlib
import json
import os

import pytest

from agent_side import claude_say, claude_user, claude_write, event, make_project, run_hook, write_jsonl
from orbital_plugin.core import agents, app_texts, record, record_reply

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ws(tmp_path, state="# PROJECT_STATE\n\n## Parser\n- Reads CSV.\n- TSV is next.\n\n## Other\n- x\n"):
    ws = str(tmp_path / "w")
    os.makedirs(os.path.join(ws, "orbital", "instructions"))
    open(os.path.join(ws, "orbital", "PROJECT_STATE.md"), "w").write(state)
    open(os.path.join(ws, "orbital", "LESSONS.md"), "w").write(
        "# LESSONS\n\n- Old lesson.\n  <!--mem id:old created:2026-11-01 touched:2026-11-01-->\n")
    return ws


def _read(ws, rel):
    with open(os.path.join(ws, *rel.split("/")), encoding="utf-8") as fh:
        return fh.read()


# --------------------------------------------------------------------------
# The form
# --------------------------------------------------------------------------


def test_parse_takes_the_blocks_inside_the_wrapper_even_in_a_code_fence():
    reply = ('Here:\n```xml\n<orbit-record>\n<add path="orbital/LESSONS.md">\n\n- A.\n\n</add>\n'
             "<REMOVE path='orbital/PROJECT_STATE.md'>\n- B.\n</REMOVE>\n</orbit-record>\n```")
    assert record_reply.parse(reply) == [("add", "orbital/LESSONS.md", ["- A."]),
                                         ("remove", "orbital/PROJECT_STATE.md", ["- B."])]
    # Without the wrapper the blocks still count; nothing else does.
    assert record_reply.parse('<add path="orbital/LESSONS.md">- A.</add>') == [
        ("add", "orbital/LESSONS.md", ["- A."])]
    assert record_reply.parse("nothing to record") == []
    assert record_reply.parse(None) == []


def test_says_nothing():
    for r in ("nothing to record", "Nothing to record.", "`nothing to record`", "  nothing  to record "):
        assert record_reply.says_nothing(r), r
    for r in ("", None, "nothing to record yet, but", "<orbit-record></orbit-record>"):
        assert not record_reply.says_nothing(r), r


def test_the_text_is_the_app_s_record_text_with_the_reply_form():
    t = record_reply.text(["src/a.py", "b.txt"])
    app = app_texts.build_worker_memory_record_text(["src/a.py", "b.txt"])
    # The same first lines and last line as the app's text.
    assert t.splitlines()[:2] == app.splitlines()[:2]
    assert t.splitlines()[-1] == app.splitlines()[-1] == "If nothing durable happened, reply exactly: nothing to record"
    assert "do not call any tool" in t and "Edit only those files" not in t
    assert app_texts.MEMORY_SHAPE_RULES.split("To revise")[0].strip() in t
    goals = record_reply.text([], goals_missing=True)
    assert "This project has no goals yet." in goals and "(in an add block)" in goals


# --------------------------------------------------------------------------
# Applying it
# --------------------------------------------------------------------------


def test_add_goes_under_its_heading_and_remove_takes_the_line_out(tmp_path):
    ws = _ws(tmp_path)
    got = record_reply.apply(ws, """<orbit-record>
<remove path="orbital/PROJECT_STATE.md">
- TSV is next.
</remove>
<add path="orbital/PROJECT_STATE.md">
## Parser
- Reads CSV and TSV.
</add>
<add path="orbital/PROJECT_STATE.md">
## Tests
- The parser has tests.
</add>
</orbit-record>""")
    assert got == {"blocks": 3, "added": 2, "removed": 1, "files": ["orbital/PROJECT_STATE.md"],
                   "ignored": 0}
    assert _read(ws, "orbital/PROJECT_STATE.md") == (
        "# PROJECT_STATE\n\n## Parser\n- Reads CSV.\n- Reads CSV and TSV.\n\n## Other\n- x\n\n"
        "## Tests\n- The parser has tests.\n")


def test_remove_takes_the_bullet_with_its_hidden_and_detail_lines(tmp_path):
    ws = _ws(tmp_path, "# S\n\n- Gone soon.\n  <!--mem id:a created:2026-11-01 touched:2026-11-01-->\n"
                       "  - a detail\n- Stays.\n  <!--mem id:b created:2026-11-01 touched:2026-11-01-->\n")
    record_reply.apply(ws, '<remove path="orbital/PROJECT_STATE.md">\n-  Gone   soon.\n</remove>')
    assert _read(ws, "orbital/PROJECT_STATE.md") == (
        "# S\n\n- Stays.\n  <!--mem id:b created:2026-11-01 touched:2026-11-01-->\n")


def test_decisions_and_lessons_are_only_added_to(tmp_path):
    ws = _ws(tmp_path)
    before = _read(ws, "orbital/LESSONS.md")
    got = record_reply.apply(ws, '<remove path="orbital/LESSONS.md">\n- Old lesson.\n</remove>\n'
                                 '<add path="LESSONS.md">\n- New lesson.\n</add>')
    assert got["ignored"] == 1 and got["added"] == 1
    assert _read(ws, "orbital/LESSONS.md") == before + "- New lesson.\n"


def test_only_the_memory_files_and_a_missing_goals_file_are_written(tmp_path):
    ws = _ws(tmp_path)
    got = record_reply.apply(ws, '<add path="src/a.py">\nx = 1\n</add>\n'
                                 '<add path="/etc/hosts">\nx\n</add>\n'
                                 '<add path="orbital/ASKS.md">\n- open x\n</add>')
    assert got["ignored"] == 3 and got["files"] == []
    assert not os.path.exists(os.path.join(ws, "src", "a.py"))
    assert not os.path.exists(os.path.join(ws, "orbital", "ASKS.md"))
    # The goals file: written while missing, never added to once it has text.
    rel = "orbital/instructions/project_goals.md"
    record_reply.apply(ws, f'<add path="{rel}">\n# Goals (first draft)\n\nA parser.\n</add>')
    assert _read(ws, rel) == "# Goals (first draft)\n\nA parser.\n"
    got = record_reply.apply(ws, f'<add path="{rel}">\n- more\n</add>')
    assert got["ignored"] == 1 and _read(ws, rel) == "# Goals (first draft)\n\nA parser.\n"
    # An absolute path inside the project names the same file.
    record_reply.apply(ws, f'<add path="{os.path.join(ws, "orbital", "LESSONS.md")}">\n- Abs.\n</add>')
    assert _read(ws, "orbital/LESSONS.md").endswith("- Abs.\n")


def test_a_reply_with_no_change_writes_nothing(tmp_path):
    ws = _ws(tmp_path)
    path = os.path.join(ws, "orbital", "PROJECT_STATE.md")
    os.utime(path, (1, 1))
    got = record_reply.apply(ws, '<remove path="orbital/PROJECT_STATE.md">\n- Not there.\n</remove>')
    assert got["files"] == [] and os.stat(path).st_mtime == 1


# --------------------------------------------------------------------------
# The agents that record with their tools are unchanged
# --------------------------------------------------------------------------


# Git's blob ids of the packages under plugin/ at 268925a (before the reply
# form existed): Claude Code's, Codex's, DeepSeek Harness's and both
# marketplace files are byte for byte the same.
PACKAGES_AT_268925A = {
    "plugin/.agents/plugins/marketplace.json": "171468d92f4df35d4ef7192acdff47683c23ab9f",
    "plugin/.claude-plugin/marketplace.json": "bd13541f79f6e2534c9c6f8f4eb38519715816c7",
    "plugin/claude-code/.claude-plugin/plugin.json": "21dae06dee49d13ce00dc9c4f24049abc82e07e2",
    "plugin/claude-code/.mcp.json": "430c037da37098f5612c60744597a005e34c3d98",
    "plugin/claude-code/hooks/hooks.json": "22634335018b953039a92d8426e8cd6b4bb5ae31",
    "plugin/claude-code/skills/continue/SKILL.md": "77f3d8d05f47556f6272b54db85178b7bda89cd2",
    "plugin/claude-code/skills/init/SKILL.md": "3cb1cd4286968f394d82fc4b6e59bef784f73c20",
    "plugin/claude-code/skills/view/SKILL.md": "8929d9242ebcfff37e6ff31a633fc691b0f995e5",
    "plugin/codex/.codex-plugin/plugin.json": "96f15fd93923fd8b07f5288d4ad7f4dfe26f5624",
    "plugin/codex/.mcp.json": "0437702926ca4c136c1d1a5a29f44baeccd973c1",
    "plugin/codex/hooks/hooks.json": "9772bc92cd6255aed8c78d6cd17f3092f030b6e3",
    "plugin/codex/skills/continue/SKILL.md": "826705670d43f4837861a203f1c71f5dab0c0d79",
    "plugin/codex/skills/init/SKILL.md": "220e04ce69cc9d016d23c5d68124471c2a19ed8c",
    "plugin/codex/skills/view/SKILL.md": "9fdde974bd64c4194bca51c5bebc1aae2bd30936",
    "plugin/dsh/cordis.patch.yml": "a9510804e471d68dc5115d227bf567296967a513",
    "plugin/dsh/index.js": "8c434e3776bafc8eeec00d38700036d84b4d43ba",
    "plugin/dsh/locale/en.json": "869b2223cf65b60befb27e9bc857a74ae1e485ee",
    "plugin/dsh/locale/zh.json": "abdd51e6a1b48353b61ff51bfb5be4f0089bcb27",
    "plugin/dsh/package.json": "ef87e0d8807224c1f36bdbb9df693071d498715a",
}


def _blob(path: str) -> str:
    with open(path, "rb") as fh:
        data = fh.read()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def test_the_other_agents_packages_are_byte_for_byte_unchanged():
    for rel, blob in PACKAGES_AT_268925A.items():
        assert _blob(os.path.join(REPO, rel)) == blob, rel
    for slug in ("claude-code", "codex", "dsh"):
        root = os.path.join(REPO, "plugin", slug)
        on_disk = {os.path.relpath(os.path.join(d, f), REPO)
                   for d, _s, fs in os.walk(root) for f in fs}
        assert on_disk <= set(PACKAGES_AT_268925A), slug


@pytest.mark.parametrize("slug", ["claude-code", "codex", "dsh"])
def test_the_other_agents_still_record_with_their_tools(slug):
    a = agents.get(slug)
    assert a.record_via == agents.RECORD_BY_TOOLS and a.record_off is None
    assert a.capabilities()["record"]


def test_claude_code_ignores_a_reply_form_and_asks_with_the_app_s_own_text(tmp_path):
    """Claude Code's Stop input also has ``last_assistant_message``: the
    record step there is exactly what it was, the app's text, and a reply in
    the form writes nothing."""
    ws = make_project(str(tmp_path))
    tr = write_jsonl(str(tmp_path / "claude.jsonl"), [
        claude_user("make it"), claude_write(os.path.join(ws, "src", "a.py")), claude_say("done")])
    out = run_hook("claude-code", event("stop", ws, transcript_path=tr, session_id="c-1"))
    text = out.get("reason") or out["hookSpecificOutput"]["additionalContext"]
    assert text == app_texts.build_worker_memory_record_text(["src/a.py"])
    with open(record.pending_path(ws), encoding="utf-8") as fh:
        assert "via" not in json.load(fh)
    ev = agents.get("claude-code").dialect.parse(
        event("stop", ws, again=True, last_assistant_message="<orbit-record></orbit-record>"))
    assert ev.last_reply is None
    before = open(os.path.join(ws, "orbital", "PROJECT_STATE.md")).read()
    out = run_hook("claude-code", event(
        "stop", ws, transcript_path=tr, session_id="c-1", again=True,
        last_assistant_message='<orbit-record><add path="orbital/PROJECT_STATE.md">\n- X.\n'
                               '</add></orbit-record>'))
    assert out == ""
    assert open(os.path.join(ws, "orbital", "PROJECT_STATE.md")).read() == before
    assert not record.has_pending(ws)
