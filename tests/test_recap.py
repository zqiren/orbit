# SPDX-License-Identifier: GPL-3.0-or-later
""""Continue": listing a folder's sessions, picking one, the recap and the
notice. Invented sessions only."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys

import pytest

from orbital_plugin import cli
from orbital_plugin.core import recap
from orbital_plugin.core.recap import SessionRef

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")


# --------------------------------------------------------------------------
# Invented stores
# --------------------------------------------------------------------------


def _write(path: str, records: list[dict]) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


def claude_session(home, folder, sid, turns, *, entrypoint="cli", title=None):
    """``turns``: [(at, user text, reply text)]."""
    slug = re.sub(r"[^A-Za-z0-9-]", "-", os.path.realpath(folder))
    recs = []
    if title:
        recs.append({"type": "ai-title", "aiTitle": title, "sessionId": sid})
    for i, (at, user, reply) in enumerate(turns):
        base = {"sessionId": sid, "cwd": folder, "entrypoint": entrypoint}
        recs.append({**base, "type": "user", "timestamp": at,
                     "message": {"role": "user", "content": user}})
        recs.append({**base, "type": "assistant", "timestamp": at,
                     "message": {"role": "assistant", "model": "m", "id": f"msg{i}",
                                 "content": [{"type": "text", "text": reply}]}})
    return _write(os.path.join(home, ".claude", "projects", slug, f"{sid}.jsonl"), recs)


def codex_rollout(home, folder, tid, at, turns, *, originator="codex_cli_rs"):
    day = at[:10].replace("-", "/")
    recs = [{"type": "session_meta", "timestamp": at,
             "payload": {"id": tid, "cwd": folder, "originator": originator}}]
    for user, reply in turns:
        recs.append({"type": "response_item", "timestamp": at, "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": user}]}})
        recs.append({"type": "response_item", "timestamp": at, "payload": {
            "type": "message", "role": "assistant",
            "content": [{"type": "output_text", "text": reply}]}})
    path = os.path.join(home, ".codex", "sessions", day, f"rollout-{at[:19].replace(':', '-')}-{tid}.jsonl")
    return _write(path, recs)


def _epoch(at: str) -> int:
    from datetime import datetime
    return int(datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp())


def codex_index(home, rows):
    """The threads index Codex keeps (``state_5.sqlite``), the columns the
    app's listing reads."""
    path = os.path.join(home, ".codex", "state_5.sqlite")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE threads (id TEXT, rollout_path TEXT, cwd TEXT, title TEXT,"
                " first_user_message TEXT, updated_at INTEGER, source TEXT,"
                " thread_source TEXT, originator TEXT, archived INTEGER)")
    con.executemany("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,0)", rows)
    con.commit()
    con.close()


@pytest.fixture
def proj(tmp_path, monkeypatch):
    """A home with one project folder and sessions of both agents in it:
    newest first, a Codex session, an Orbital-run Claude Code session, the
    user's own Claude Code session; plus a Codex sub-agent thread, a session
    in another folder, and an Orbital bookkeeping run (only injected text)."""
    from agent_os.onboarding import session_import
    session_import.clear_cache()
    home = str(tmp_path / "home")
    folder = os.path.join(home, "work", "proj")
    other = os.path.join(home, "work", "other")
    os.makedirs(folder)
    os.makedirs(other)
    monkeypatch.setenv("ORBITAL_PLUGIN_SCAN_HOME", home)
    f = {}
    f["own"] = claude_session(home, folder, "11111111-0000-4000-8000-000000000001", [
        ("2026-11-10T09:00:00Z", "Plan the importer for the atlas data", "Here is a plan."),
        ("2026-11-10T09:05:00Z", "Write it to docs/importer-plan.md", "Written."),
    ], title="Importer plan")
    f["orbital"] = claude_session(home, folder, "11111111-0000-4000-8000-000000000002", [
        ("2026-11-12T09:00:00Z",
         "Conversation so far (earlier messages in this chat, provided as context; prior "
         "replies are labeled \"assistant\"):\n\nuser: old words\n\n--- end of conversation "
         "so far ---\n\nFix the failing parser test", "Fixed the parser test."),
    ], entrypoint="sdk-py")
    f["bookkeeping"] = claude_session(home, folder, "11111111-0000-4000-8000-000000000003", [
        ("2026-11-13T09:00:00Z", "[Orbital memory] Record what you learned.", "Nothing to record."),
    ], entrypoint="sdk-py")
    f["elsewhere"] = claude_session(home, other, "11111111-0000-4000-8000-000000000004", [
        ("2026-11-16T09:00:00Z", "Unrelated work", "Done."),
    ])
    cx = "019a0000-0000-7000-8000-0000000000c1"
    sub = "019a0000-0000-7000-8000-0000000000c2"
    f["codex"] = codex_rollout(home, folder, cx, "2026-11-14T10:00:00Z",
                               [("把导入器改成流式读取", "好的，已经改成流式。")])
    f["sub"] = codex_rollout(home, folder, sub, "2026-11-15T10:00:00Z",
                             [("sub-agent task", "sub-agent reply")])
    codex_index(home, [
        (cx, f["codex"], folder, "流式导入", "把导入器改成流式读取", _epoch("2026-11-14T10:00:00Z"), "cli", "", "codex_cli_rs"),
        (sub, f["sub"], folder, "", "sub-agent task", _epoch("2026-11-15T10:00:00Z"), "{\"subagent\": {}}",
         "subagent", "codex_cli_rs"),
    ])
    return home, folder, f


def test_the_folders_sessions_from_both_agents_newest_first(proj):
    home, folder, f = proj
    got = recap.project_sessions(folder)
    assert [s.path for s in got] == [f["codex"], f["bookkeeping"], f["orbital"], f["own"]]
    assert [s.agent for s in got] == ["codex", "claude-code", "claude-code", "claude-code"]
    s = got[0]
    assert s.ref == f"codex:{s.native_id}" and s.title == "流式导入"
    assert s.last_activity.startswith("2026-11-14T10:00:00")
    # Orbital's own run is titled by the task, not by the recap ahead of it.
    assert got[2].title == "Fix the failing parser test"


def test_pick_the_newest_but_never_the_asking_session(proj):
    home, folder, f = proj
    newest = recap.pick(folder)
    assert newest.path == f["codex"]
    assert recap.pick(folder, not_session=newest.native_id).path == f["bookkeeping"]
    assert recap.pick(folder, not_session=newest.ref).path == f["bookkeeping"]
    named = recap.pick(folder, ref="claude-code:11111111-0000-4000-8000-000000000001")
    assert named.path == f["own"]
    assert recap.pick(folder, ref="claude-code:11111111-0000-4000-8000-000000000004") is None
    assert recap.pick(folder, ref="nonsense") is None
    assert recap.pick(os.path.join(home, "nowhere")) is None


def test_a_run_the_plugin_dispatched_is_not_the_default(proj):
    from orbital_plugin.core import events
    home, folder, f = proj
    newest = recap.pick(folder)
    events.log("dispatch", workspace=folder, **{"from": {"agent": "claude-code", "session": None},
                                                "to": {"agent": "codex", "session": newest.ref}})
    assert recap.pick(folder).path == f["bookkeeping"]
    assert recap.pick(folder, ref=newest.ref).path == newest.path    # still there by name
    assert newest.ref in [s.ref for s in recap.project_sessions(folder)]


def test_hidden_agents_are_never_listed_or_picked(proj, monkeypatch):
    home, folder, f = proj
    assert {s.agent for s in recap.project_sessions(folder, hidden=("codex",))} == {"claude-code"}
    data = os.environ["ORBITAL_PLUGIN_APP_DATA"]
    os.makedirs(data, exist_ok=True)
    with open(os.path.join(data, "settings.json"), "w") as fh:
        json.dump({"sub_agents_hidden": ["claude-code"]}, fh)
    assert {s.agent for s in recap.project_sessions(folder)} == {"codex"}
    assert recap.pick(folder, ref="claude-code:11111111-0000-4000-8000-000000000001") is None


def test_the_recap_carries_the_apps_markers_and_the_session_file(proj):
    from agent_os.onboarding.text_clean import KIND_USER, clean_user_text
    home, folder, f = proj
    s = recap.pick(folder, ref="claude-code:11111111-0000-4000-8000-000000000001")
    text = recap.build(s, for_agent="codex")
    assert "Conversation so far (" in text and "--- end of conversation so far ---" in text
    assert "user: Plan the importer for the atlas data" in text
    assert "assistant: Written." in text
    assert "Previous session logs" in text and json.dumps(f["own"]) in text
    assert text.index("--- end of conversation so far ---") < text.index("Previous session logs")
    # A later scan never takes the recap for the user's words.
    assert clean_user_text(text + "continue") == (KIND_USER, "continue")
    # Orbital's own run: the recap it was given is not carried again.
    orbital = recap.build(recap.pick(folder, ref="claude-code:11111111-0000-4000-8000-000000000002"),
                          for_agent="codex")
    assert "old words" not in orbital and "user: Fix the failing parser test" in orbital
    # Chinese, from the other agent.
    cx = recap.build(recap.pick(folder), for_agent="claude-code")
    assert "user: 把导入器改成流式读取" in cx and "assistant: 好的，已经改成流式。" in cx


def test_nothing_to_carry_is_empty_and_pick_and_build_passes_it_over(proj):
    home, folder, f = proj
    book = recap.pick(folder, ref="claude-code:11111111-0000-4000-8000-000000000003")
    assert recap.build(book, for_agent="codex") == ""
    s, text = recap.pick_and_build(folder, for_agent="claude-code",
                                   not_session=recap.pick(folder).native_id)
    assert s.path == f["orbital"] and text


def test_a_long_session_keeps_its_first_message_and_newest_turns_within_budget(tmp_path):
    home = str(tmp_path / "home")
    folder = os.path.join(home, "w")
    os.makedirs(folder)
    turns = [(f"2026-11-10T09:{i:02d}:00Z", f"step {i}: " + "word " * 120, f"reply {i} " + "x" * 600)
             for i in range(60)]
    turns[0] = ("2026-11-10T08:00:00Z", "The goal: ship the importer", "ok")
    path = claude_session(home, folder, "22222222-0000-4000-8000-000000000001", turns)
    s = SessionRef("claude-code", "22222222-0000-4000-8000-000000000001", path, "t", None)
    block = recap.recap_block(s, for_agent="codex")
    assert len(block.encode()) <= recap.BUDGET_BYTES
    assert "user: The goal: ship the importer" in block
    assert "reply 59" in block and "reply 1 " not in block
    assert "step 58: " in block                  # the user's messages before the replies
    assert "messages left out here; they are in the session file named below." in block
    assert "Orbital chat log" not in block      # the app's note would misname a native file
    small = recap.recap_block(s, for_agent="codex", budget_bytes=3000)
    assert len(small.encode()) <= 3000
    # budget_bytes only shrinks it.
    assert len(recap.recap_block(s, for_agent="codex", budget_bytes=10**6).encode()) \
        <= recap.BUDGET_BYTES


def test_the_notice_names_the_agent_title_and_when():
    from datetime import datetime, timezone
    now = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
    s = SessionRef("codex", "x", "/p", "流式导入 " * 20, "2026-11-17T10:00:00Z")
    en = recap.notice(s, now=now)
    zh = recap.notice(s, lang="zh", now=now)
    assert en.startswith("Continuing · Codex · 流式导入") and en.endswith(" · 2 h ago")
    assert zh.startswith("继续 · Codex · ") and zh.endswith(" · 2 小时前")
    assert "…" in en and "\n" not in en and len(en) < 100


def test_the_command_lists_and_shows_the_recap(proj, capsys):
    home, folder, f = proj
    assert cli.main(["recap", "--folder", folder, "--list"]) == 0
    listed = capsys.readouterr().out.splitlines()
    assert len(listed) == 4 and listed[0].startswith("codex:")
    assert cli.main(["recap", "--folder", folder,
                     "--session", "claude-code:11111111-0000-4000-8000-000000000001"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Continuing · Claude Code · Importer plan")
    assert "--- end of conversation so far ---" in out
    assert cli.main(["recap", "--folder", folder, "--session", "codex:none"]) == 1


def test_listing_and_building_load_no_scan_no_yaml_and_no_setup(proj):
    home, folder, f = proj
    # The recap reads which files a session wrote through the app's session
    # reader; Claude Code's imports yaml (about 5 ms of a 70 ms process,
    # measured on the plain-repository cases), so yaml is allowed here.
    code = ("import sys, json\nfrom orbital_plugin.core import recap\n"
            f"s = recap.pick({folder!r})\nt = recap.build(s, for_agent='claude-code')\n"
            "assert t\n"
            f"c = recap.pick({folder!r}, ref='claude-code:11111111-0000-4000-8000-000000000001')\n"
            "assert recap.build(c, for_agent='codex')\n"
            "heavy = ('webview', 'agent_os.onboarding.history', 'orbital_plugin.core.scan',"
            " 'orbital_plugin.core.live', 'orbital_plugin.setup', 'orbital_plugin.server',"
            " 'orbital_plugin.dashboard', 'orbital_plugin.core.search')\n"
            "print(json.dumps(sorted(m for m in sys.modules if any(m == h or m.startswith(h + '.')"
            " for h in heavy))))\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []


def test_a_long_first_message_is_clipped_and_still_carried(tmp_path):
    home = str(tmp_path / "home")
    folder = os.path.join(home, "w")
    os.makedirs(folder)
    first = "目标：" + "把导入器写完。" * 400          # about 8,400 bytes, over a quarter
    turns = [("2026-11-10T08:00:00Z", first, "ok")]
    turns += [(f"2026-11-10T09:{i:02d}:00Z", f"step {i} " + "w " * 300, f"reply {i} " + "x" * 900)
              for i in range(30)]
    path = claude_session(home, folder, "33333333-0000-4000-8000-000000000001", turns)
    s = SessionRef("claude-code", "33333333-0000-4000-8000-000000000001", path, "t", None)
    block = recap.recap_block(s, for_agent="codex")
    assert len(block.encode()) <= recap.BUDGET_BYTES
    assert "user: 目标：把导入器写完。" in block and recap.CUT_MARK in block
    assert "reply 29" in block
    # A first message that fits is never clipped.
    short = claude_session(home, folder, "33333333-0000-4000-8000-000000000002",
                           [("2026-11-10T08:00:00Z", "short goal", "ok")] + turns[1:])
    block = recap.recap_block(SessionRef("claude-code", "33333333-0000-4000-8000-000000000002",
                                         short, "t", None), for_agent="codex")
    assert "user: short goal" in block and recap.CUT_MARK not in block


def test_a_chain_of_continues_lists_the_earlier_files_oldest_last(tmp_path, monkeypatch):
    from agent_os.onboarding import session_import
    from orbital_plugin.core import events
    session_import.clear_cache()
    home = str(tmp_path / "home")
    folder = os.path.join(home, "w")
    os.makedirs(folder)
    monkeypatch.setenv("ORBITAL_PLUGIN_SCAN_HOME", home)
    ids = [f"44444444-0000-4000-8000-00000000000{i}" for i in range(1, 6)]
    files = [claude_session(home, folder, sid, [(f"2026-11-1{i}T09:00:00Z",
                                                 "continue" if i else "start the work", "ok")])
             for i, sid in enumerate(ids)]
    refs = [f"claude-code:{sid}" for sid in ids]
    events.log("continue", workspace=folder, via="tool",
               **{"from": {"agent": "claude-code", "session": refs[0]},
                  "to": {"agent": "claude-code", "session": None}})     # fields missing: ignored
    for a, b in zip(refs, refs[1:]):
        events.log("continue", workspace=folder, via="shortcut",
                   **{"from": {"agent": "claude-code", "session": a},
                      "to": {"agent": "claude-code", "session": b}})
    newest = recap.pick(folder)
    assert newest.ref == refs[4]
    assert [s.ref for s in recap.earlier_sessions(newest)] == [refs[3], refs[2], refs[1]]
    text = recap.build(newest, for_agent="codex")
    logs = text.split("Previous session logs", 1)[1]
    assert [logs.index(json.dumps(f)) for f in files[4:0:-1]] == sorted(
        logs.index(json.dumps(f)) for f in files[4:0:-1])        # newest first, oldest last
    assert json.dumps(files[0]) not in logs                      # at most three back
    assert "start the work" not in text                          # paths only, no older words
    assert recap.earlier_sessions(recap.pick(folder, ref=refs[0])) == []


# --------------------------------------------------------------------------
# What the session left behind, and decisions from its middle
# (docs/evidence/cold-continue-plain-repo: cases A and C)
# --------------------------------------------------------------------------


def claude_records(home, folder, sid, steps):
    """A Claude Code session from ``steps``: ("user", text), ("say", text),
    ("tool", name, input) (its result follows it)."""
    slug = re.sub(r"[^A-Za-z0-9-]", "-", os.path.realpath(folder))
    base = {"sessionId": sid, "cwd": folder, "entrypoint": "cli"}
    recs = []
    for i, step in enumerate(steps):
        at = f"2026-11-20T10:{i:02d}:00Z"
        if step[0] == "user":
            recs.append({**base, "type": "user", "timestamp": at,
                         "message": {"role": "user", "content": step[1]}})
        elif step[0] == "say":
            recs.append({**base, "type": "assistant", "timestamp": at,
                         "message": {"role": "assistant", "model": "m", "id": f"m{i}",
                                     "content": [{"type": "text", "text": step[1]}]}})
        else:
            recs.append({**base, "type": "assistant", "timestamp": at,
                         "message": {"role": "assistant", "model": "m", "id": f"m{i}",
                                     "content": [{"type": "tool_use", "id": f"t{i}",
                                                  "name": step[1], "input": step[2]}]}})
            recs.append({**base, "type": "user", "timestamp": at,
                         "message": {"role": "user", "content": [
                             {"type": "tool_result", "tool_use_id": f"t{i}",
                              "content": "invented tool output"}]}})
    return _write(os.path.join(home, ".claude", "projects", slug, f"{sid}.jsonl"), recs)


def _inside_block(text: str, needle: str) -> bool:
    head, _, rest = text.partition("Conversation so far (")
    block = rest.split("--- end of conversation so far ---", 1)[0]
    return needle in block


def test_a_session_stopped_after_its_last_words_says_what_it_did_and_edited(tmp_path):
    from agent_os.onboarding.text_clean import KIND_USER, clean_user_text
    home = str(tmp_path / "home")
    folder = os.path.join(home, "w")
    os.makedirs(folder)
    sid = "55555555-0000-4000-8000-000000000001"
    path = claude_records(home, folder, sid, [
        ("user", "Add the widget feature in three steps."),
        ("tool", "Read", {"file_path": os.path.join(folder, "src", "widget.py")}),
        ("say", "Step 1 is done. Step 2: the colours."),
        ("tool", "Edit", {"file_path": os.path.join(folder, "src", "widget.py"),
                          "old_string": "a", "new_string": "b"}),
        ("tool", "Write", {"file_path": os.path.join(folder, "tests", "test_widget.py"),
                           "content": "def test(): pass\n"}),
        ("tool", "Bash", {"command": "python3 - <<'EOF'\np='src/colours.py'\n"
                                     "open(p,'w').write('teal')\nEOF"}),
    ])
    s = SessionRef("claude-code", sid, path, "t", None)
    text = recap.build(s, for_agent="codex")
    # Every file the session created or edited, by its own tools, relative.
    for name in ("src/widget.py", "tests/test_widget.py"):
        assert _inside_block(text, name)
    # What it did after its last words, shell commands included.
    assert _inside_block(text, "src/colours.py") and _inside_block(text, "Bash")
    assert _inside_block(text, "after its last words")
    assert text.index("Step 1 is done") < text.index("src/colours.py")
    assert clean_user_text(text + "continue") == (KIND_USER, "continue")
    assert len(recap.recap_block(s, for_agent="codex").encode()) <= recap.BUDGET_BYTES


def test_a_session_that_ended_on_its_words_names_its_files_only(tmp_path):
    home = str(tmp_path / "home")
    folder = os.path.join(home, "w")
    os.makedirs(folder)
    sid = "55555555-0000-4000-8000-000000000002"
    path = claude_records(home, folder, sid, [
        ("user", "Fix the parser."),
        ("tool", "Edit", {"file_path": os.path.join(folder, "parser.py"),
                          "old_string": "a", "new_string": "b"}),
        ("tool", "Edit", {"file_path": os.path.join(folder, "orbital", "PROJECT_STATE.md"),
                          "old_string": "a", "new_string": "b"}),
        ("say", "Fixed."),
    ])
    text = recap.build(SessionRef("claude-code", sid, path, "t", None), for_agent="codex")
    assert _inside_block(text, "parser.py")
    assert "PROJECT_STATE.md" not in text            # Orbital's own memory files are not work
    assert "after its last words" not in text


def test_a_codex_session_stopped_mid_work_names_its_patch_and_commands(tmp_path):
    home = str(tmp_path / "home")
    folder = os.path.join(home, "w")
    os.makedirs(folder)
    tid = "019a0000-0000-7000-8000-0000000000d1"
    at = "2026-11-20T10:00:00Z"
    recs = [{"type": "session_meta", "timestamp": at,
             "payload": {"id": tid, "cwd": folder, "originator": "codex_cli_rs"}},
            {"type": "response_item", "timestamp": at, "payload": {
                "type": "message", "role": "user",
                "content": [{"type": "input_text", "text": "Make the importer stream."}]}},
            {"type": "response_item", "timestamp": at, "payload": {
                "type": "message", "role": "assistant",
                "content": [{"type": "output_text", "text": "Starting with the reader."}]}},
            {"type": "response_item", "timestamp": at, "payload": {
                "type": "custom_tool_call", "name": "apply_patch", "call_id": "c1",
                "input": "*** Begin Patch\n*** Update File: src/reader.py\n@@\n-a\n+b\n"
                         "*** End Patch\n"}},
            {"type": "response_item", "timestamp": at, "payload": {
                "type": "function_call", "name": "exec_command", "call_id": "c2",
                "arguments": json.dumps({"cmd": "python -m pytest -q tests/test_reader.py"})}}]
    path = _write(os.path.join(home, ".codex", "sessions", "2026", "11", "20",
                               f"rollout-2026-11-20T10-00-00-{tid}.jsonl"), recs)
    text = recap.build(SessionRef("codex", tid, path, "t", None), for_agent="claude-code")
    assert _inside_block(text, "src/reader.py")
    assert _inside_block(text, "after its last words")
    assert _inside_block(text, "apply_patch") and _inside_block(text, "pytest -q tests/test_reader.py")


def _case_c(home, folder, sid):
    """Case C's shape: decisions in the user's 2nd message; long replies,
    the 3rd of them too big for what is left."""
    decisions = ("Thanks. My decisions:\n" + "\n".join(
        f"- DECISION-{i}: invented rule number {i} for the hook, " + "kept short. " * 6
        for i in range(1, 6)))
    turns = [
        ("2026-11-20T09:00:00Z", "FIRST-REQUEST: add an optional hook. " + "detail " * 70,
         "REPLY-1 " + "explanation " * 480),                     # ~5.8 KB
        ("2026-11-20T09:10:00Z", decisions, "REPLY-2 " + "progress " * 175),   # ~1.6 KB
        ("2026-11-20T09:20:00Z", "USER-3: review the error messages first. " + "x " * 100,
         "REPLY-3 " + "table-row " * 670),                       # ~6.7 KB
        ("2026-11-20T09:30:00Z", "USER-4: show the five as a diff. " + "y " * 85,
         "REPLY-4 " + "diffline " * 620 + "LAST-WORDS"),         # ~5.6 KB
    ]
    return claude_session(home, folder, sid, turns)


def test_the_users_decisions_from_the_middle_are_kept_and_the_budget_is_used(tmp_path):
    home = str(tmp_path / "home")
    folder = os.path.join(home, "w")
    os.makedirs(folder)
    sid = "66666666-0000-4000-8000-000000000001"
    path = _case_c(home, folder, sid)
    s = SessionRef("claude-code", sid, path, "t", None)
    block = recap.recap_block(s, for_agent="codex")
    size = len(block.encode())
    assert size <= recap.BUDGET_BYTES
    assert size >= 0.9 * recap.BUDGET_BYTES          # the room is used, not left empty
    assert "FIRST-REQUEST" in block                   # the first request
    for i in range(1, 6):                             # every decision of the 2nd message
        assert f"DECISION-{i}:" in block
    assert "USER-3" in block and "USER-4" in block    # every message of the user's
    assert "REPLY-4" in block and "LAST-WORDS" in block   # the last reply, whole
    assert "REPLY-3" in block and recap.CUT_MARK in block  # too big: cut, not dropped
    # The old recipe kept the first message and the last reply only.
    from agent_os.daemon_v2.recap import build_recap
    from orbital_plugin.core.agents import get
    rows = get("claude-code").conversation(path).rows
    old = build_recap(rows, "codex", fresh=True, budget_bytes=recap.BUDGET_BYTES)
    assert "DECISION-1:" not in old and len(old.encode()) < 0.6 * recap.BUDGET_BYTES


def test_a_message_from_another_session_is_capped(tmp_path):
    home = str(tmp_path / "home")
    folder = os.path.join(home, "w")
    os.makedirs(folder)
    sid = "66666666-0000-4000-8000-000000000002"
    peer = ("Another Claude session sent a message:\n" + "PEER-REPORT " + "noise " * 1500)
    path = claude_session(home, folder, sid, [
        ("2026-11-20T09:00:00Z", "Build the thing.", "ok"),
        ("2026-11-20T09:10:00Z", peer, "Noted."),
    ])
    block = recap.recap_block(SessionRef("claude-code", sid, path, "t", None), for_agent="codex")
    line = next(part for part in block.split("\n\n") if "PEER-REPORT" in part)
    assert len(line) <= recap.INJECTED_MAX + len("user: ") + len(recap.CUT_MARK)
    assert recap.CUT_MARK in line
