# SPDX-License-Identifier: GPL-3.0-or-later
"""The launcher's lists found by typed words (dashboard/feed.py): a session
by its title, project, folder and agent, or by anything said in it (the
index's words, matched as the dashboard's search matches them, Chinese in
pairs); an artifact by its path and project, or by what was said in the
round that wrote it or the one before; with the sentence the words were
found in (``said``). With no words typed the answers are exactly what they
were. Invented sessions only; no agent is started."""

from __future__ import annotations

import json
import os
import time

import pytest

from orbital_plugin import app as plugin_app
from orbital_plugin.core import events, paths, search
from orbital_plugin.dashboard import feed as feed_mod
from orbital_plugin.setup.store import FileRoute
from test_dash_pages import cc, cc_path
from test_feed import NOW, cx_event, cx_reply, feed_world  # noqa: F401  (a fixture)
from test_front import _write, codex_path, cx_meta, cx_user
from test_server import Client

GOLDEN = os.path.join(os.path.dirname(__file__), "fixtures", "launcher_no_words.json")

PLAN = "55555555-0000-4000-8000-000000000001"      # atlas: two rounds, two files
LOGS = "55555555-0000-4000-8000-000000000002"      # atlas: one long reply
PHOTOS = "55555555-0000-4000-8000-000000000003"    # loose: the word is in its title
NOTES = "019b0000-0000-7000-8000-0000000000d1"     # loose, Codex: Chinese, two rounds
LONG_REPLY = ("I read through all of the gateway logs from the last three days and the only thing that"
              " stands out is a burst of timeouts from the billing webhook at night, always just after"
              " the nightly export starts. Nothing else looks wrong.")


# --------------------------------------------------------------------------
# With no words typed: what it was, byte for byte
# --------------------------------------------------------------------------


def test_with_no_words_typed_the_answers_are_what_they_were(feed_world):
    """The three lists' answers with no words, as the build before typed
    words could find what was said gave them (tests/fixtures/
    launcher_no_words.json, written by that build on this fixture)."""
    c, home, pid, _proj, _loose, _state = feed_world
    got = {}
    for what in ("sessions", "artifacts", "projects"):
        for qs in ("", "?limit=2&offset=1", "?limit=200", "?q="):
            got[what + qs] = c.get(f"/api/plugin/launcher/{what}{qs}")
    # added since (nothing else changed): whether a session counts on the mark,
    # and whether its own agent reopens it (Claude Code's and Codex's all do);
    # whether its result is longer than its line (§41: none here is)
    for k, v in got.items():
        for r in v.get("sessions", []):
            assert isinstance(r.pop("counts"), bool)
            assert r.pop("reopens") is True
            assert r.pop("more") is False
    text = json.dumps(got, sort_keys=True, ensure_ascii=False, indent=1).replace(home, "<home>") \
        .replace(pid, "<pid>")
    with open(GOLDEN, encoding="utf-8") as fh:
        assert text + "\n" == fh.read()
    assert all("said" not in r for k, v in got.items() for r in v.get(k.split("?")[0], []))


# --------------------------------------------------------------------------
# A home where words are found in what was said
# --------------------------------------------------------------------------


@pytest.fixture
def said_world(tmp_path, monkeypatch):
    """``(client, home, project id, state)``: a project (atlas) with a session
    in two rounds, each writing a file, and one with a long reply; a folder
    in no project (loose) with a session whose title holds its word and a
    Codex session in Chinese in two rounds, the first writing todo.md."""
    home = str(tmp_path / "home")
    atlas = os.path.join(home, "work", "atlas")
    loose = os.path.join(home, "work", "loose")
    for d in (atlas, loose):
        os.makedirs(os.path.join(d, "docs"))
    plan, retry = os.path.join(atlas, "docs", "plan.md"), os.path.join(atlas, "docs", "retry.md")
    todo = os.path.join(loose, "todo.md")
    for f in (plan, retry, todo):
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("# Invented\n")
    _write(cc_path(home, atlas, PLAN), [
        cc(PLAN, atlas, "2026-11-16T09:00:00Z", "user", text="Write the plan for the sync module"),
        cc(PLAN, atlas, "2026-11-16T09:00:05Z", "assistant",
           tools=[("Write", {"file_path": plan, "content": "x"})]),
        cc(PLAN, atlas, "2026-11-16T09:00:09Z", "assistant",
           text="The plan is written in docs/plan.md, with the three steps we agreed."),
        cc(PLAN, atlas, "2026-11-16T09:05:00Z", "user",
           text="Now add a section on the retry budget for the uploader, keep it short."),
        cc(PLAN, atlas, "2026-11-16T09:05:05Z", "assistant",
           tools=[("Write", {"file_path": retry, "content": "x"})]),
        cc(PLAN, atlas, "2026-11-16T09:05:09Z", "assistant",
           text="Done. The uploader gives up after three attempts and waits ten seconds between them."),
    ])
    _write(cc_path(home, atlas, LOGS), [
        cc(LOGS, atlas, "2026-11-16T08:00:00Z", "user", text="Check the gateway logs"),
        cc(LOGS, atlas, "2026-11-16T08:00:09Z", "assistant", text=LONG_REPLY),
    ])
    _write(cc_path(home, loose, PHOTOS), [
        cc(PHOTOS, loose, "2026-11-16T10:00:00Z", "user", text="Rename the photos by the date taken"),
        cc(PHOTOS, loose, "2026-11-16T10:00:09Z", "assistant",
           text="Renamed 42 photos; the oldest is from 2019."),
    ])
    _write(codex_path(home, NOTES, "2026/11/16"), [
        cx_meta(NOTES, loose, "2026-11-16T11:00:00Z"),
        cx_event("2026-11-16T11:00:00Z", "task_started", turn_id="t1"),
        cx_user("2026-11-16T11:00:00Z", "把鲸鱼笔记里的待办事项整理一下"),
        {"timestamp": "2026-11-16T11:00:05Z", "type": "response_item",
         "payload": {"type": "custom_tool_call", "name": "apply_patch",
                     "input": f"*** Begin Patch\n*** Add File: {todo}\n+x\n*** End Patch"}},
        cx_reply("2026-11-16T11:00:08Z", "待办事项已经整理好，放在 todo.md 里。"),
        cx_event("2026-11-16T11:00:09Z", "task_complete", turn_id="t1"),
        cx_event("2026-11-16T11:10:00Z", "task_started", turn_id="t2"),
        cx_user("2026-11-16T11:10:00Z", "再加上周末的采购清单"),
        cx_reply("2026-11-16T11:10:08Z", "好的。采购清单加在最后一节。"),
        cx_event("2026-11-16T11:10:09Z", "task_complete", turn_id="t2"),
    ])
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    monkeypatch.setenv(events.NOW_ENV, NOW)
    pid = FileRoute(paths.app_data_dir()).import_folders([atlas])["created"][0]["project_id"]
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    state = paths.state_dir()
    try:
        assert live.wait(30) and live.wait_tokens(30)
        end = time.monotonic() + 30
        while time.monotonic() < end:
            st = search.status(state)
            if st["complete"] and st["sessions"] == 4:
                break
            time.sleep(0.05)
        assert search.status(state)["sessions"] == 4
        yield Client(srv), home, pid, state
    finally:
        srv.shutdown()


def _found(c, what, q):
    from urllib.parse import quote
    got = c.get(f"/api/plugin/launcher/{what}?q={quote(q)}")
    return got, {(r["ref"].split(":", 1)[1] if "ref" in r else r["name"]): r for r in got[what]}


def test_a_session_is_found_by_anything_said_in_it(said_world):
    c, *_rest = said_world
    got, by = _found(c, "sessions", "uploader")
    assert list(by) == [PLAN] and got["total"] == 1
    # the newest turn holding it, the sentence it is in
    assert by[PLAN]["said"] == "The uploader gives up after three attempts and waits ten seconds between them."
    assert by[PLAN]["reply"].startswith("Done. The uploader")          # the second line it replaces
    # every word must match somewhere in the session: one in the title, one said
    _got, by = _found(c, "sessions", "sync budget")
    assert list(by) == [PLAN]
    # "budget" is more than 30 characters in: the line starts 12 before it
    assert by[PLAN]["said"] == "…n the retry budget for the uploader, keep it short."
    assert _found(c, "sessions", "photos uploader")[1] == {}           # in two different sessions
    # the last word typed also matches as a prefix, as in the dashboard's search
    assert list(_found(c, "sessions", "upload")[1]) == [PLAN]


def test_a_title_hit_keeps_the_reply_and_a_place_hit_finds_by_place(said_world):
    c, *_rest = said_world
    _got, by = _found(c, "sessions", "photos")
    assert list(by) == [PHOTOS] and by[PHOTOS]["said"] is None         # the title holds every word
    assert by[PHOTOS]["reply"] == "Renamed 42 photos; the oldest is from 2019."
    _got, by = _found(c, "sessions", "loose")                          # the folder's name
    assert list(by) == [NOTES, PHOTOS] and all(r["said"] is None for r in by.values())
    _got, by = _found(c, "sessions", "atlas")                          # the project's name
    assert list(by) == [PLAN, LOGS]


def test_chinese_is_found_in_what_was_said_as_the_dashboard_finds_it(said_world):
    c, _home, _pid, state = said_world
    _got, by = _found(c, "sessions", "采购清单")
    assert list(by) == [NOTES] and by[NOTES]["said"] == "采购清单加在最后一节。"
    _got, by = _found(c, "sessions", "鲸")                              # one character: in the title
    assert list(by) == [NOTES] and by[NOTES]["said"] is None
    _got, by = _found(c, "sessions", "整理好")                          # a phrase of pairs, said only
    assert list(by) == [NOTES] and by[NOTES]["said"] == "待办事项已经整理好，放在 todo.md 里。"
    assert _found(c, "sessions", "清单采购")[1] == {}                   # pairs in order, not any order


def test_the_sentence_is_cut_so_the_match_is_in_view(said_world):
    c, *_rest = said_world
    _got, by = _found(c, "sessions", "billing")
    said = by[LOGS]["said"]
    # the first sentence (it ends at "starts."), from 12 characters before the
    # match, cut at SAID_CHARS
    first = LONG_REPLY[:LONG_REPLY.index("starts.") + len("starts.")]
    at = first.index("billing")
    assert said == "…" + first[at - 12:]
    assert len(said) <= feed_mod.SAID_CHARS and said.index("billing") == 13
    far = "x " * 200 + "billing"
    assert feed_mod._said_line(far, ["billing"]) == "…" + far[far.index("billing") - 12:]
    long = feed_mod._said_line("billing " + "y" * 400, ["billing"])
    assert len(long) == feed_mod.SAID_CHARS and long.endswith("…") and long.startswith("billing")


def test_an_artifact_is_found_by_what_was_said_when_it_was_written(said_world):
    c, *_rest = said_world
    # said in the round that wrote retry.md: the person's message first
    got, by = _found(c, "artifacts", "budget")
    assert list(by) == ["retry.md"] and got["total"] == 1
    assert by["retry.md"]["said"] == "…n the retry budget for the uploader, keep it short."
    # one word in its path, the other said in its round: that sentence
    _got, by = _found(c, "artifacts", "plan three")
    assert list(by) == ["retry.md", "plan.md"]       # retry.md: both said the round before
    assert by["plan.md"]["said"] == by["retry.md"]["said"] == \
        "The plan is written in docs/plan.md, with the three steps we agreed."
    # said the round before (search.WORDS_WINDOW): retry.md too; plan.md by its own round
    _got, by = _found(c, "artifacts", "sync")
    assert list(by) == ["retry.md", "plan.md"]
    assert by["plan.md"]["said"] == by["retry.md"]["said"] == "Write the plan for the sync module"
    # never a round after the one that wrote it
    assert "plan.md" not in _found(c, "artifacts", "uploader")[1]
    # Chinese, in a folder in no project
    _got, by = _found(c, "artifacts", "待办")
    assert list(by) == ["todo.md"] and by["todo.md"]["said"] == "把鲸鱼笔记里的待办事项整理一下"
    assert by["todo.md"]["project"] is None and by["todo.md"]["place"] == "loose"
    # found by its name: no sentence
    _got, by = _found(c, "artifacts", "retry")
    assert list(by) == ["retry.md"] and by["retry.md"]["said"] is None


def test_a_word_found_nowhere_finds_nothing(said_world):
    c, *_rest = said_world
    for what in ("sessions", "artifacts", "projects"):
        got = c.get(f"/api/plugin/launcher/{what}?q=zzqxwv")
        assert got[what] == [] and got["total"] == 0


def test_a_hidden_agents_words_are_not_searched(said_world, monkeypatch):
    c, *_rest = said_world
    from orbital_plugin.dashboard import context
    monkeypatch.setattr(context, "REGISTRY_SECONDS", 0.0)
    FileRoute(paths.app_data_dir()).set_hidden_agents(["codex"])
    assert _found(c, "sessions", "采购清单")[1] == {}
    assert _found(c, "artifacts", "待办")[1] == {}


def test_the_dashboards_search_and_the_continue_list_are_unchanged(said_world):
    """The launcher's sessions in no project stay the launcher's own."""
    c, _home, pid, state = said_world
    assert search.search("采购清单", state=state)["sessions"] == []
    assert [s["ref"] for s in search.search("uploader", state=state)["sessions"]] == [f"claude-code:{PLAN}"]
    assert {r["ref"] for r in search.recent(state=state)} == {f"claude-code:{PLAN}", f"claude-code:{LOGS}"}


def test_the_sentence_rule():
    line = feed_mod._said_line
    assert line("Short and to the point.", ["point"]) == "Short and to the point."
    # the sentence the first word is in, not the whole turn; a file name's dot is no end
    assert line("First things first. Then read docs/plan.md twice! Done.", ["plan"]) == \
        "Then read docs/plan.md twice!"
    assert line("第一句话。第二句里有鲸鱼。第三句。", ["鲸鱼"]) == "第二句里有鲸鱼。"
    # whitespace folded, the line break ends a sentence
    assert line("a heading\n\n  the   word is here", ["word"]) == "the word is here"
    # matched by the index's folding only (a split file name): by its tokens
    assert line("see the front page report", ["front-page"]) == "see the front page report"
    # no hit at all: the start, never an empty "…"
    assert line("nothing here", ["zz"]) == "nothing here"
