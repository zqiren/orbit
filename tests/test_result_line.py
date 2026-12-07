# SPDX-License-Identifier: GPL-3.0-or-later
"""The launcher's result line (docs/architecture.md §41): a session row's
second line is the agent's final message of its last turn (the text after
its last tool call), cleaned (docs/evidence/result-line/REPORT.md §4 steps
1, 2, 3 and 5); the selected row opens to more of it (``GET
/api/plugin/launcher/result``). Where the final message starts is found per
agent (``AgentAdapter.final_message``) and kept in the search index
(``sessions.final_at``, ``before_at``); an index from before is filled in
place, its words not read again. Invented sessions only."""

from __future__ import annotations

import json
import os
import sqlite3

import pytest

from orbital_plugin.core import agents, search
from orbital_plugin.core.agents import base
from orbital_plugin.core.agents.base import CALLED, FINAL, SAID, final_in
from orbital_plugin.dashboard import feed as feed_mod
from orbital_plugin.server import HTTPError
from test_dash_pages import cc, cc_path
from test_front import _write, codex_path, cx_meta, cx_user

WS = "/w/proj"
CC = "55555555-0000-4000-8000-000000000001"
CX = "019a0000-0000-7000-8000-0000000000d1"
WB = "66666666-6666-4666-8666-666666666666"
RECORD = "[Orbital memory] The round changed files. Record what is worth keeping."


# --------------------------------------------------------------------------
# Finding the final message (core/agents/base.py final_in)
# --------------------------------------------------------------------------


def test_the_final_message_is_the_text_after_the_last_tool_call():
    reply = "Checking the gate now.\n\nThe gate passed; the build is out."
    turn = [(SAID, "Checking the gate now."), (CALLED, None), (SAID, "The gate passed; the build is out.")]
    start, before = final_in(reply, [turn])
    assert reply[start:] == "The gate passed; the build is out."
    assert reply[before:start].strip() == "Checking the gate now."
    # no tool call: the whole turn
    assert final_in(reply, [[(SAID, "Checking the gate now."), (SAID, "The gate passed; the build is out.")]]) \
        == (0, None)
    # a blank line inside a block is not a block boundary
    two = "Done.\n\nFirst paragraph.\n\nSecond paragraph."
    start, _ = final_in(two, [[(SAID, "Done."), (CALLED, None), (SAID, "First paragraph.\n\nSecond paragraph.")]])
    assert two[start:] == "First paragraph.\n\nSecond paragraph."


def test_a_later_turn_the_index_does_not_keep_is_passed_over():
    # Orbit's own record turn ("Recorded.") came after the real answer; the
    # app's conversion drops it, so the index's reply is the turn before
    reply = "Looking.\n\nThe fix is in; 12 tests pass."
    turns = [[(SAID, "Recorded.")],                                     # newest first
             [(SAID, "Looking."), (CALLED, None), (SAID, "The fix is in; 12 tests pass.")]]
    start, _ = final_in(reply, turns)
    assert reply[start:] == "The fix is in; 12 tests pass."
    assert final_in("Something else entirely.", turns) is None
    assert final_in("", turns) is None


def test_a_turn_that_ended_on_a_tool_call_has_an_empty_final_message():
    reply = "Running the suite."
    start, before = final_in(reply, [[(SAID, "Running the suite."), (CALLED, None)]])
    assert reply[start:] == "" and reply[before:start] == "Running the suite."


def test_a_final_answer_the_file_marks_wins_over_the_last_tool_call():
    reply = "Plan: read the spec.\n\nReviewed. Verdict: ready."
    turn = [(SAID, "Plan: read the spec."), (FINAL, "Reviewed. Verdict: ready."), (CALLED, None)]
    start, _ = final_in(reply, [turn])
    assert reply[start:] == "Reviewed. Verdict: ready."


def test_whitespace_the_conversion_changed_does_not_matter():
    reply = "Step one.\n\nAll   done here."
    start, _ = final_in(reply, [[(SAID, "Step one.  "), (CALLED, None), (SAID, "  All   done here.\n")]])
    assert reply[start:] == "All   done here."


# --------------------------------------------------------------------------
# Per agent: Claude Code, Codex, WorkBuddy; every other agent keeps the whole reply
# --------------------------------------------------------------------------


def _cc_session(home):
    path = cc_path(home, WS, CC)
    _write(path, [
        cc(CC, WS, "2026-11-30T09:00:00Z", "user", text="Review the release gate"),
        cc(CC, WS, "2026-11-30T09:00:02Z", "assistant", text="Checking the review gate now.",
           tools=[("Bash", {"command": "make gate"})]),
        {"sessionId": CC, "cwd": WS, "timestamp": "2026-11-30T09:00:03Z", "type": "user",
         "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                                  "content": "ok"}]}},
        cc(CC, WS, "2026-11-30T09:00:05Z", "assistant",
           text="**Verdict**\n\nThe gate holds: 42 tests pass and the build is signed."),
        cc(CC, WS, "2026-11-30T09:00:06Z", "assistant", text="Nothing else changed."),
        cc(CC, WS, "2026-11-30T09:00:10Z", "user", text=RECORD),
        cc(CC, WS, "2026-11-30T09:00:12Z", "assistant", text="Recorded."),
    ])
    return path


def test_claude_code_from_its_file(tmp_path):
    path = _cc_session(str(tmp_path))
    turns, _ = search.conversation_turns("claude-code", path)
    reply = turns[-1][1]
    assert "Recorded." not in reply                  # the app's conversion dropped Orbit's turn
    start, before = agents.get("claude-code").final_message(path, reply)
    assert reply[start:] == ("**Verdict**\n\nThe gate holds: 42 tests pass and the build is signed."
                             "\n\nNothing else changed.")
    assert reply[before:start].strip() == "Checking the review gate now."


def _cx_session(home):
    def say(at, text, phase=None):
        p = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}
        if phase:
            p["phase"] = phase
        return {"timestamp": at, "type": "response_item", "payload": p}
    path = codex_path(home, CX, "2026/11/30")
    _write(path, [
        cx_meta(CX, WS, "2026-11-30T10:00:00Z"),
        cx_user("2026-11-30T10:00:00Z", "Review spec 184"),
        say("2026-11-30T10:00:01Z", "I'll read the spec and the reader it changes first.", "commentary"),
        {"timestamp": "2026-11-30T10:00:02Z", "type": "response_item",
         "payload": {"type": "function_call", "name": "shell", "arguments": "{}"}},
        say("2026-11-30T10:00:05Z", "Reviewed against the spec. Verdict: ready once §4 is fixed.",
            "final_answer"),
        cx_user("2026-11-30T10:00:10Z", RECORD),
        say("2026-11-30T10:00:12Z", "nothing to record", "final_answer"),
    ])
    return path


def test_codex_by_its_final_answer_and_the_app_s_turns(tmp_path):
    path = _cx_session(str(tmp_path))
    turns, _ = search.conversation_turns("codex", path)
    reply = turns[-1][1]
    assert reply.startswith("I'll read the spec") and "nothing to record" not in reply
    start, before = agents.get("codex").final_message(path, reply)
    assert reply[start:] == "Reviewed against the spec. Verdict: ready once §4 is fixed."
    assert reply[before:start].strip() == "I'll read the spec and the reader it changes first."


def _wb_session(home):
    folder = os.path.join(home, ".workbuddy", "projects", "w-proj")
    path = os.path.join(folder, WB + ".jsonl")
    t0 = 1_794_740_400_000

    def rec(s, **kw):
        return {"timestamp": t0 + s * 1000, "sessionId": WB, "cwd": WS, **kw}
    _write(path, [
        rec(0, id="u1", type="message", role="user",
            content=[{"type": "input_text", "text": "<user_query>\n给命令行工具起个名字\n</user_query>"}]),
        rec(1, id="a1", type="message", role="assistant",
            content=[{"type": "output_text", "text": "先查一下哪些名字没人用。"}]),
        rec(2, id="f1", type="function_call", name="web_search", arguments="{}", callId="c1"),
        rec(3, type="function_call_result", callId="c1", status="completed"),
        rec(4, id="a2", type="message", role="assistant",
            content=[{"type": "output_text", "text": "这三个名字都还没人用：\n\n- tern\n- relay\n- kite\n\n我倾向 tern。"}]),
    ])
    return path


def test_workbuddy_in_order_as_claude_code(tmp_path):
    path = _wb_session(str(tmp_path))
    turns, _ = search.conversation_turns("workbuddy", path)
    reply = turns[-1][1]
    start, before = agents.get("workbuddy").final_message(path, reply)
    assert reply[start:].startswith("这三个名字都还没人用") and reply.endswith("我倾向 tern。")
    assert reply[before:start].strip() == "先查一下哪些名字没人用。"


def test_every_other_agent_keeps_the_whole_reply(tmp_path):
    finding = {a.slug for a in agents.known()
               if type(a).final_message is not base.AgentAdapter.final_message}
    assert finding == {"claude-code", "codex", "workbuddy"}
    assert search.final_of("pi", str(tmp_path / "none.jsonl"), "Some reply.") == (-1, None)
    assert search.final_of("claude-code", str(tmp_path / "gone.jsonl"), "Some reply.") == (-1, None)
    assert search.final_of("claude-code", str(tmp_path / "gone.jsonl"), None) == (-1, None)


# --------------------------------------------------------------------------
# The cleaning (REPORT.md §4 steps 1, 2, 3 and 5; step 4 left out)
# --------------------------------------------------------------------------


def test_the_markdown_is_cleaned_line_by_line():
    md = ("Reviewed against the spec. No files changed.\n\n"
          "## Findings\n\n**Findings**\n\n"
          "1. §4 cuts the line at 160.\n2) The fallback is unclear.\n3、第三条。\n"
          "- a [link](https://x.test) and <https://y.test>\n* `code` and __bold__\n① 圈一\n\n"
          "| a | b |\n|---|---|\n| 1 | 2 |\n\n"
          "```bash\nmake gate\n```\n\n---\n\n"
          "> Quoted line\nwrapped on.\n\n**Verdict: ready.**\n\nIt took 1.5 seconds.")
    assert feed_mod.clean(md) == [
        {"t": "Reviewed against the spec. No files changed."},
        {"t": "§4 cuts the line at 160.", "m": "1."},
        {"t": "The fallback is unclear.", "m": "2)"},
        {"t": "第三条。", "m": "3、"},
        {"t": "a link and", "m": "•"},
        {"t": "code and bold", "m": "•"},
        {"t": "圈一", "m": "①"},
        {"t": "Quoted line wrapped on."},
        {"t": "Verdict: ready."},                     # a bold line that ends a sentence stays
        {"t": "It took 1.5 seconds."},                # a number that is no list mark
    ]


def test_chinese_joins_without_a_space_and_the_line_is_cut_at_160():
    blocks = feed_mod.clean("整理好了，共 214 条条款。\n放在 refunds/compare.md。\n\nEnglish after.")
    assert feed_mod.flat(blocks) == "整理好了，共 214 条条款。放在 refunds/compare.md。English after."
    long = feed_mod.clean("word " * 80)
    line = feed_mod.line_of(long)
    assert len(line) == 160 and line.endswith("…")
    assert feed_mod.line_of([]) is None


def test_a_trivial_final_message_gives_way_to_the_block_before_it():
    text = "The test raced the cleanup; it now waits. Ran it 200 times.\n\nRecorded."
    start = text.index("Recorded.")
    got = feed_mod.result_of(text, start, 0)
    assert feed_mod.flat(got) == "The test raced the cleanup; it now waits. Ran it 200 times."
    # long enough: the final message stands
    text2 = "Earlier words.\n\nThe final message is long enough."
    assert feed_mod.flat(feed_mod.result_of(text2, text2.index("The final"), 0)) == \
        "The final message is long enough."
    # the agent cannot say (-1) or not looked for yet (None): the whole reply, cleaned
    assert feed_mod.flat(feed_mod.result_of("**A**\n\nWhole reply.", -1, None)) == "Whole reply."
    assert feed_mod.flat(feed_mod.result_of("Whole reply.", None, None)) == "Whole reply."
    # nothing left after cleaning and nothing before: the whole reply, cleaned
    code = "Here it is.\n\n```\nonly code\n```"
    assert feed_mod.flat(feed_mod.result_of(code, code.index("```"), None)) == "Here it is."


def test_the_list_cleans_only_the_start_of_a_long_message_and_its_line_is_the_same():
    long = "\n".join(f"Line {i} of a long answer." for i in range(4000))
    assert feed_mod.result_of(long, 0, None, head=feed_mod.LINE_SOURCE) != feed_mod.result_of(long, 0, None)
    assert feed_mod.line_of(feed_mod.result_of(long, 0, None, head=feed_mod.LINE_SOURCE)) == \
        feed_mod.line_of(feed_mod.result_of(long, 0, None))
    # its start cleans to less than a line (a long code block first): all of it is cleaned
    code = "```\n" + "x = 1\n" * 1000 + "```\n\nThe benchmark is done; simdjson is fastest."
    assert feed_mod.line_of(feed_mod.result_of(code, 0, None, head=feed_mod.LINE_SOURCE)) == \
        "The benchmark is done; simdjson is fastest."


def test_what_an_opened_row_is_sent_of_a_long_result():
    short = [{"t": "a" * 100}, {"t": "b" * 100, "m": "1."}]
    assert feed_mod.opened(short) == short
    many = [{"t": f"Paragraph {i}. " + "x" * 500} for i in range(30)]
    got = feed_mod.opened(many)
    gap = got.index({"gap": True})
    assert got[0] == many[0] and got[-1] == many[-1] and 0 < gap < len(got) - 1
    assert sum(len(b["t"]) for b in got if "t" in b) <= 2 * feed_mod.OPENED_CHARS + 1100
    one = [{"t": "First sentence. " + "y " * 4000 + "The last sentence."}]
    got = feed_mod.opened(one)
    assert got[0]["t"].startswith("First sentence.") and got[1] == {"gap": True}
    assert got[2]["t"].endswith("The last sentence.") and len(got[2]["t"]) <= feed_mod.OPENED_CHARS


# --------------------------------------------------------------------------
# The index keeps where it starts; the feed answers the line and the opened row
# --------------------------------------------------------------------------


class _Dash:
    def __init__(self, hidden=()):
        self._hidden = set(hidden)

    def hidden(self):
        return self._hidden

    def projects(self):
        return []


def _placed(agent, native_id, path, at):
    return search.Placed(agent=agent, native_id=native_id, path=path, title="Invented " + agent,
                         project="", workspace=WS, at=at, elsewhere=True)


@pytest.fixture
def indexed(tmp_path):
    home = str(tmp_path / "home")
    state = str(tmp_path / "state")
    sessions = [_placed("claude-code", CC, _cc_session(home), "2026-11-30T09:00:12Z"),
                _placed("codex", CX, _cx_session(home), "2026-11-30T10:00:12Z"),
                _placed("workbuddy", WB, _wb_session(home), "2026-11-30T11:00:12Z")]
    r = search.refresh(sessions=sessions, state=state, projects=[])
    assert r["indexed"] == 3 and r["complete"]
    return sessions, state


def test_the_rows_line_is_the_final_message_and_an_opened_row_gets_the_rest(indexed):
    sessions, state = indexed
    f = feed_mod.Feed(None, _Dash(), state=state)
    rows = {r["agent"]: r for r in f.sessions([], 50, 0)["sessions"]}
    assert rows["claude-code"]["reply"] == "The gate holds: 42 tests pass and the build is signed. " \
        "Nothing else changed."
    assert rows["codex"]["reply"] == "Reviewed against the spec. Verdict: ready once §4 is fixed."
    assert rows["workbuddy"]["reply"] == "这三个名字都还没人用：tern relay kite我倾向 tern。"
    assert not any(r["more"] for r in rows.values())
    got = f.result(f"workbuddy:{WB}")
    assert got == {"session": f"workbuddy:{WB}", "reply": rows["workbuddy"]["reply"], "blocks": [
        {"t": "这三个名字都还没人用："}, {"t": "tern", "m": "•"}, {"t": "relay", "m": "•"},
        {"t": "kite", "m": "•"}, {"t": "我倾向 tern。"}]}
    with pytest.raises(HTTPError) as e:
        f.result("codex:no-such-session")
    assert e.value.status == 404
    with pytest.raises(HTTPError) as e:
        feed_mod.Feed(None, _Dash(hidden={"codex"}), state=state).result(f"codex:{CX}")
    assert e.value.status == 404
    for bad in (None, "", "x" * 301):
        with pytest.raises(HTTPError) as e:
            f.result(bad)
        assert e.value.status == 400


def test_a_long_result_says_there_is_more(tmp_path):
    home, state = str(tmp_path / "home"), str(tmp_path / "state")
    path = cc_path(home, WS, CC)
    long = "The migration stopped at step 3. " * 10
    _write(path, [cc(CC, WS, "2026-11-30T09:00:00Z", "user", text="Migrate"),
                  cc(CC, WS, "2026-11-30T09:00:02Z", "assistant", text=long)])
    search.refresh(sessions=[_placed("claude-code", CC, path, "2026-11-30T09:00:02Z")], state=state,
                   projects=[])
    row = feed_mod.Feed(None, _Dash(), state=state).sessions([], 50, 0)["sessions"][0]
    assert row["more"] is True and len(row["reply"]) == 160


def _strip_final(state):
    """The index as a build before this one left it: no final columns' values,
    no rule in meta."""
    con = sqlite3.connect(search.index_path(state), isolation_level=None)
    con.execute("UPDATE sessions SET final_at=NULL, before_at=NULL")
    con.execute("DELETE FROM meta WHERE key='final'")
    con.close()


def test_an_index_from_before_is_filled_in_place_without_reading_the_words_again(indexed, monkeypatch):
    sessions, state = indexed
    _strip_final(state)
    f = feed_mod.Feed(None, _Dash(), state=state)
    # until the next refresh the list answers with the whole reply, cleaned
    before = {r["agent"]: r["reply"] for r in f.sessions([], 50, 0)["sessions"]}
    assert before["codex"].startswith("I'll read the spec")
    read = []
    real = search.conversation_turns
    monkeypatch.setattr(search, "conversation_turns", lambda *a, **k: read.append(a) or real(*a, **k))
    r = search.refresh(sessions=sessions, state=state, projects=[])
    assert (r["indexed"], r["refound"], read) == (0, 3, [])
    assert f.sessions([], 50, 0)["sessions"][1]["reply"].startswith("Reviewed against the spec.")
    # the next refresh has nothing to find
    assert search.refresh(sessions=sessions, state=state, projects=[])["refound"] == 0


def test_the_filling_keeps_to_the_budget(indexed):
    sessions, state = indexed
    _strip_final(state)
    r = search.refresh(sessions=sessions, state=state, projects=[], budget_seconds=-1)
    assert r["pending"] == 3 and not r["complete"]
    r = search.refresh(sessions=sessions, state=state, projects=[])
    assert r["refound"] == 3 and r["complete"]


def test_an_index_without_the_columns_gets_them_in_place(indexed):
    # the owner's index (schema 2, built before): no rebuild, only the columns
    sessions, state = indexed
    con = sqlite3.connect(search.index_path(state), isolation_level=None)
    con.execute("ALTER TABLE sessions DROP COLUMN final_at")
    con.execute("ALTER TABLE sessions DROP COLUMN before_at")
    con.execute("DELETE FROM meta WHERE key='final'")
    con.close()
    f = feed_mod.Feed(None, _Dash(), state=state)
    rows = {r["agent"]: r["reply"] for r in f.sessions([], 50, 0)["sessions"]}     # answers anyway
    assert rows["codex"].startswith("I'll read the spec")
    r = search.refresh(sessions=sessions, state=state, projects=[])
    assert (r["indexed"], r["refound"]) == (0, 3)
    cols = search._columns(sqlite3.connect(search.index_path(state)), "sessions")
    assert {"final_at", "before_at"} <= cols
    rows = {r["agent"]: r["reply"] for r in f.sessions([], 50, 0)["sessions"]}
    assert rows["codex"].startswith("Reviewed against the spec.")


def test_the_route(indexed, monkeypatch):
    _sessions, state = indexed
    from orbital_plugin.core import paths
    monkeypatch.setenv(paths.STATE_ENV, state)
    from orbital_plugin.server import LocalServer
    from test_server import Client
    srv = LocalServer(static_dir=None)

    class Live:
        def ready(self):
            return True
    monkeypatch.setattr("orbital_plugin.dashboard.context.Dashboard.hidden", lambda self: set())
    feed_mod.register(srv, Live())
    srv.start()
    try:
        c = Client(srv)
        got = c.get(f"/api/plugin/launcher/result?session=codex:{CX}")
        assert got["blocks"] == [{"t": "Reviewed against the spec. Verdict: ready once §4 is fixed."}]
        assert c.call("GET", "/api/plugin/launcher/result?session=codex:none")[0] == 404
        assert c.call("GET", "/api/plugin/launcher/result")[0] == 400
        body = json.dumps(c.get("/api/plugin/launcher/sessions"), ensure_ascii=False)
        assert '"more": false' in body and "blocks" not in body
    finally:
        srv.shutdown()
