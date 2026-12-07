# SPDX-License-Identifier: GPL-3.0-or-later
"""Search: the folding that makes Chinese work, the index and its
refresh, the results, the dashboard's route and the command. Invented
sessions only."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import urllib.error
import urllib.request

import pytest

from orbital_plugin import cli
from orbital_plugin.core import search
from orbital_plugin.core.search import Placed

from test_recap import _write, claude_session, codex_rollout


# --------------------------------------------------------------------------
# Folding and the query
# --------------------------------------------------------------------------


def test_cjk_runs_fold_into_overlapping_pairs():
    assert search.fold("我们讨论鲸鱼") .split() == ["我们", "们讨", "讨论", "论鲸", "鲸鱼"]
    assert search.fold("Orbital插件 v2").split() == ["Orbital", "插件", "v2"]
    assert search.fold("鲸").split() == ["鲸"]
    assert search.fold("front-page-report.md") == "front-page-report.md"


def test_the_query_is_one_phrase_per_group():
    assert search.parse("鲸鱼").expr == '"鲸鱼"'
    assert search.parse("迁徙路线").expr == '"迁徙 徙路 路线"'
    assert search.parse("front-page-report.md").expr == '"front page report md" *'
    assert search.parse('"dark mode" toggle').expr == '"dark mode" AND "toggle" *'
    assert search.parse("鲸").expr == '"鲸" *'
    assert not search.parse("  -- ... ")
    assert search.parse('say "hi').expr       # an unclosed quote is just a word


# --------------------------------------------------------------------------
# An index of invented sessions
# --------------------------------------------------------------------------

AT = "2026-11-1{}T09:00:00Z"


@pytest.fixture
def indexed(tmp_path):
    home = str(tmp_path / "home")
    a = os.path.join(home, "work", "alpha")
    b = os.path.join(home, "work", "鲸鱼笔记")
    os.makedirs(a)
    os.makedirs(b)
    p = {}
    p["cc1"] = claude_session(home, a, "aaaaaaaa-0000-4000-8000-000000000001", [
        ("2026-11-10T09:00:00Z", "我们讨论了鲸鱼的迁徙路线图，还有 Orbital 插件的设计",
         "好的。The migration notes are in docs/build/front-page-report.md now."),
        ("2026-11-10T09:10:00Z", "Thanks", "Updated the Orbital插件 page."),
    ], title="Whale routes")
    # A session whose tool output and Orbital's own turn hold words that
    # must not be found.
    tool_sid = "aaaaaaaa-0000-4000-8000-000000000002"
    slugdir = os.path.dirname(p["cc1"])
    p["cc2"] = _write(os.path.join(slugdir, f"{tool_sid}.jsonl"), [
        {"type": "user", "sessionId": tool_sid, "cwd": a, "timestamp": AT.format(1),
         "message": {"role": "user", "content": "Run the tests please"}},
        {"type": "assistant", "sessionId": tool_sid, "cwd": a, "timestamp": AT.format(1),
         "message": {"role": "assistant", "model": "m", "content": [
             {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "pytest"}}]}},
        {"type": "user", "sessionId": tool_sid, "cwd": a, "timestamp": AT.format(1),
         "message": {"role": "user", "content": [
             {"type": "tool_result", "tool_use_id": "t1", "content": "xylophonetooloutput"}]}},
        {"type": "assistant", "sessionId": tool_sid, "cwd": a, "timestamp": AT.format(1),
         "message": {"role": "assistant", "model": "m", "content": [
             {"type": "text", "text": "All tests pass."}]}},
        {"type": "user", "sessionId": tool_sid, "cwd": a, "timestamp": AT.format(1),
         "message": {"role": "user", "content": "[Orbital memory] zebrainjected record this"}},
        {"type": "assistant", "sessionId": tool_sid, "cwd": a, "timestamp": AT.format(1),
         "message": {"role": "assistant", "model": "m", "content": [
             {"type": "text", "text": "Nothing to record, quokkareply."}]}},
    ])
    p["cx1"] = codex_rollout(home, b, "019a0000-0000-7000-8000-0000000000d1", AT.format(2),
                             [("把标签页改成侧边栏", "已改好 migration 也记下了")])
    sessions = [
        Placed("claude-code", "aaaaaaaa-0000-4000-8000-000000000001", p["cc1"], "Whale routes",
               "proj_a", a, AT.format(0), files=[os.path.join(a, "docs", "build",
                                                              "front-page-report.md")]),
        Placed("claude-code", tool_sid, p["cc2"], "Run the tests please", "proj_a", a,
               AT.format(1), files=[os.path.join(a, "src", "migration.py"), os.path.join(a, "build.sh")]),
        Placed("codex", "019a0000-0000-7000-8000-0000000000d1", p["cx1"], "侧边栏 migration",
               "proj_b", b, AT.format(2)),
    ]
    projects = [{"id": "proj_a", "name": "alpha", "workspace": a},
                {"id": "proj_b", "name": "鲸鱼笔记", "workspace": b}]
    state = str(tmp_path / "state")
    r = search.refresh(sessions=sessions, projects=projects, state=state)
    assert r["indexed"] == 3 and r["complete"] and not r["failed"]
    return state, sessions, projects, p, (a, b)


def _refs(result):
    return [s["ref"].split(":")[1][-2:] for s in result["sessions"]]


def test_chinese_english_file_names_and_mixed_phrases_are_found(indexed):
    state = indexed[0]
    find = lambda q: search.search(q, state=state)   # noqa: E731
    two = find("鲸鱼")                                # a two-character word
    assert _refs(two) == ["01"] and two["sessions"][0]["where"] == {"in": "user", "turn": 1}
    assert "鲸鱼" in two["sessions"][0]["snippet"]
    assert _refs(find("迁徙路线图")) == ["01"]          # a longer phrase
    assert _refs(find("鲸迁")) == []                  # not adjacent in the text
    assert _refs(find("侧边栏")) == ["d1"]
    eng = find("MIGRATION")                           # an English word, any case
    assert set(_refs(eng)) == {"01", "d1"}
    assert eng["sessions"][0]["where"]["in"] == "title"   # title matches first
    fname = find("front-page-report.md")              # dots and dashes
    assert _refs(fname) == ["01"] and "front-page-report.md" in fname["sessions"][0]["snippet"]
    assert fname["sessions"][0]["where"] == {"in": "assistant", "turn": 2}
    assert _refs(find("Orbital 插件")) == ["01"]       # mixed, with a space
    assert _refs(find("Orbital插件")) == ["01"]        # mixed, without one
    assert _refs(find('"插件 page"')) == ["01"]
    assert _refs(find("migr")) != []                  # the last word as a prefix


def test_tool_output_and_orbitals_injected_turns_are_not_indexed(indexed):
    state = indexed[0]
    for word in ("xylophonetooloutput", "zebrainjected", "quokkareply", "pytest"):
        assert search.search(word, state=state)["sessions"] == [], word
    assert _refs(search.search("tests pass", state=state)) == ["02"]
    # the reply's "(tools: Bash ×1)" line is not words
    assert search.search("Bash", state=state)["sessions"] == []


def test_folder_and_agent_filters_and_hidden_agents(indexed, monkeypatch):
    state, _s, _p, _paths, (a, b) = indexed
    assert set(_refs(search.search("migration", workspace=a, state=state))) == {"01"}
    assert set(_refs(search.search("migration", agents=["codex"], state=state))) == {"d1"}
    data = os.environ["ORBITAL_PLUGIN_APP_DATA"]
    os.makedirs(data, exist_ok=True)
    with open(os.path.join(data, "settings.json"), "w") as fh:
        json.dump({"sub_agents_hidden": ["codex"]}, fh)
    assert set(_refs(search.search("migration", state=state))) == {"01"}


def test_artifacts_by_name_then_path_and_projects_by_name(indexed):
    state, _s, _p, _paths, (a, b) = indexed
    r = search.search("migration", state=state)
    # by name (a file found by words needs the write it came from:
    # test_find_and_recent.py)
    assert [(x["path"], x["match"]) for x in r["artifacts"]] == [
        (os.path.join(a, "src", "migration.py"), "name")]
    assert r["artifacts_total"] == 1
    art = r["artifacts"][0]
    assert art["project"] == "proj_a" and art["agents"] == ["claude-code"]
    assert art["sessions"] == ["claude-code:aaaaaaaa-0000-4000-8000-000000000002"]
    both = search.search("build", state=state)["artifacts"]  # name hits before path-only hits
    assert [os.path.basename(x["path"]) for x in both] == ["build.sh", "front-page-report.md"]
    assert search.search("鲸鱼", state=state)["projects"] == [
        {"id": "proj_b", "name": "鲸鱼笔记", "workspace": b}]
    assert search.project_workspace("proj_b", state=state) == b


def test_refresh_reads_only_what_changed_and_drops_what_left(indexed):
    state, sessions, projects, p, _ = indexed
    r = search.refresh(sessions=sessions, projects=projects, state=state)
    assert (r["indexed"], r["unchanged"], r["removed"]) == (0, 3, 0)
    with open(p["cx1"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"type": "response_item", "timestamp": AT.format(3), "payload": {
            "type": "message", "role": "user",
            "content": [{"type": "input_text", "text": "再加一个暗色主题"}]}}, ensure_ascii=False) + "\n")
    r = search.refresh(sessions=sessions, projects=projects, state=state)
    assert (r["indexed"], r["unchanged"]) == (1, 2)
    assert _refs(search.search("暗色主题", state=state)) == ["d1"]
    assert _refs(search.search("侧边栏", state=state)) == ["d1"]       # replaced, not doubled
    renamed = [sessions[0].__class__(**{**sessions[0].__dict__, "title": "鲸鱼路线"})]
    r = search.refresh(sessions=renamed, projects=projects, state=state)
    assert (r["updated"], r["removed"]) == (1, 2)
    assert search.search("Whale", state=state)["sessions"] == []
    assert search.search("鲸鱼路线", state=state)["sessions"][0]["where"]["in"] == "title"
    st = search.status(state)
    assert st["sessions"] == 1 and st["complete"]


def test_a_hit_names_the_message_the_session_page_shows(indexed):
    from orbital_plugin.core import agents
    from orbital_plugin.dashboard.session import shape
    state, sessions, *_ = indexed
    by_ref = {s.ref: s for s in sessions}
    for q in ("鲸鱼", "front-page-report.md", "Thanks", "侧边栏", "All tests pass"):
        for hit in search.search(q, state=state)["sessions"]:
            if hit["where"]["in"] == "title" and hit["message"] is None:
                continue
            s = by_ref[hit["ref"]]
            msgs = shape(agents.get(s.agent).conversation(s.path, native_id=s.native_id))["messages"]
            m = msgs[hit["message"]]
            assert m["index"] == hit["message"]
            assert (m["role"] == "user") == (hit["where"].get("role", hit["where"]["in"]) == "user")
            assert q.split()[0].lower() in m["text"].lower()
    title = search.search("Whale", state=state)["sessions"][0]
    assert title["where"] == {"in": "title"} and title["message"] is None


def test_an_index_from_before_the_message_is_read_once_more(indexed):
    state, sessions, projects, _p, _ = indexed
    con = sqlite3.connect(search.index_path(state))
    con.execute("UPDATE turns SET msg = NULL")
    con.commit()
    con.close()
    hit = search.search("鲸鱼", state=state)["sessions"][0]
    assert hit["where"] == {"in": "user", "turn": 1} and hit["message"] is None
    r = search.refresh(sessions=sessions, projects=projects, state=state)
    assert r["indexed"] == 3
    assert search.search("鲸鱼", state=state)["sessions"][0]["message"] == 0
    r = search.refresh(sessions=sessions, projects=projects, state=state)
    assert (r["indexed"], r["unchanged"]) == (0, 3)


def test_an_index_without_the_message_column_still_answers(indexed):
    state = indexed[0]
    con = sqlite3.connect(search.index_path(state))
    try:
        con.execute("ALTER TABLE turns DROP COLUMN msg")
    except sqlite3.OperationalError:
        pytest.skip("this SQLite cannot drop a column")
    con.commit()
    con.close()
    hit = search.search("鲸鱼", state=state)["sessions"][0]
    assert hit["where"] == {"in": "user", "turn": 1} and hit["message"] is None


def test_a_budget_does_the_newest_first_and_the_rest_later(indexed, tmp_path):
    _state, sessions, projects, _p, _ = indexed
    state = str(tmp_path / "state2")
    r = search.refresh(sessions=sessions, projects=projects, state=state, budget_seconds=0)
    assert r["pending"] == 3 and not r["complete"]
    assert search.search("migration", state=state)["complete"] is False
    r = search.refresh(sessions=sessions, projects=projects, state=state)
    assert r["indexed"] == 3 and r["complete"]


def test_the_index_is_owner_only_and_rebuilt_on_a_new_schema(indexed, monkeypatch):
    state, sessions, projects, _p, _ = indexed
    path = search.index_path(state)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    con = sqlite3.connect(path)
    con.execute("UPDATE meta SET value='0' WHERE key='schema'")
    con.commit()
    con.close()
    r = search.refresh(sessions=sessions, projects=projects, state=state)
    assert r["indexed"] == 3       # an index of another version is built again
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_one_refresher_at_a_time_and_readers_see_whole_sessions(indexed):
    state, sessions, projects, _p, _ = indexed
    lock = search._Lock(os.path.join(state, search.LOCK_FILE))
    assert lock.acquire()
    try:
        assert search.refresh(sessions=sessions, projects=projects, state=state)["busy"]
    finally:
        lock.release()
    # A writer holding an open transaction does not block a reader, who
    # sees the last committed state.
    con = sqlite3.connect(search.index_path(state), isolation_level=None)
    con.execute("BEGIN IMMEDIATE")
    con.execute("DELETE FROM turns")
    try:
        assert _refs(search.search("鲸鱼", state=state)) == ["01"]
    finally:
        con.execute("ROLLBACK")
        con.close()


def test_no_index_answers_empty(tmp_path):
    out = search.search("anything", state=str(tmp_path / "none"))
    assert out == {"sessions": [], "artifacts": [], "projects": [], "complete": False,
                   "sessions_total": 0, "artifacts_total": 0}


def test_refresh_works_out_the_setups_sessions_itself(world):
    """With no sessions handed in: the app's scan and the dashboard's
    analysis, the projects of the shared setup only, hidden agents out."""
    from orbital_plugin.setup.store import FileRoute
    home, state = world
    route = FileRoute(os.environ["ORBITAL_PLUGIN_APP_DATA"])
    route.import_folders([os.path.join(home, "work", "鲸鱼笔记")])
    r = search.refresh(state=state)
    assert r["complete"] and r["sessions"] >= 1
    found = search.search("侧边栏", state=state)
    assert found["sessions"] and all(s["agent"] == "codex" for s in found["sessions"])
    assert found["projects"] == [] and search.search("鲸鱼", state=state)["projects"]
    # atlas is not a project of the setup: none of its sessions is indexed.
    assert search.search("dark mode", state=state)["sessions"] == []
    route.set_hidden_agents(["codex"])
    r = search.refresh(state=state)
    assert r["removed"] >= 1 and search.recent(state=state) == []
    # The sessions in no project are indexed too (the launcher's), hidden
    # agents still left out.
    import sqlite3
    con = sqlite3.connect(search.index_path(state))
    rows = con.execute("SELECT agent, elsewhere, project FROM sessions").fetchall()
    con.close()
    assert r["sessions"] == len(rows) >= 1
    assert {a for a, _e, _p in rows} == {"claude-code"} and all(e == 1 and p == "" for _a, e, p in rows)


# --------------------------------------------------------------------------
# The route and the command
# --------------------------------------------------------------------------


def test_the_route_answers_with_project_ids_behind_the_servers_checks(indexed, monkeypatch):
    from orbital_plugin.core.live import LiveHistory
    from orbital_plugin.dashboard import search_routes
    from orbital_plugin.server import LocalServer
    state = indexed[0]
    monkeypatch.setenv("ORBITAL_PLUGIN_HOME", state)
    monkeypatch.setattr(search_routes.Indexer, "kick", lambda self, force=False: False)
    srv = LocalServer(None)
    search_routes.register(srv, LiveHistory(state=state))
    srv.start()
    try:
        base = f"http://127.0.0.1:{srv.port}/api/plugin/search"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def get(query, *, cookie=True, host=None):
            req = urllib.request.Request(base + query)
            if cookie:
                req.add_header("Cookie", f"{srv.cookie_name}={srv.token}")
            if host:
                req.add_header("Host", host)
            try:
                with opener.open(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

        status, body = get("?q=migration")
        assert status == 200 and set(body) == {"sessions", "artifacts", "projects", "complete",
                                                "sessions_total", "artifacts_total"}
        assert {s["project"] for s in body["sessions"]} == {"proj_a", "proj_b"}
        status, body = get("?q=migration&project=proj_b")
        assert status == 200 and {s["project"] for s in body["sessions"]} == {"proj_b"}
        status, body = get("?q=migration&agents=claude-code")
        assert {s["agent"] for s in body["sessions"]} == {"claude-code"}
        assert get("?q=migration&project=nope")[0] == 404
        assert get("?q=%E9%B2%B8%E9%B1%BC")[1]["sessions"]           # 鲸鱼, URL-encoded
        assert get("?q=migration", cookie=False)[0] == 403
        assert get("?q=migration", host="evil.example")[0] == 403
    finally:
        srv.shutdown()


def test_the_command_prints_and_prints_json(indexed, monkeypatch, capsys):
    state = indexed[0]
    monkeypatch.setenv("ORBITAL_PLUGIN_HOME", state)
    assert cli.main(["search", "鲸鱼", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["sessions"][0]["title"] == "Whale routes"
    assert cli.main(["search", "migration", "--agent", "codex"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Sessions") and "Codex" in out and "Claude Code" not in out
    assert cli.main(["search", "nothinglikethis"]) == 0
    assert "Nothing found." in capsys.readouterr().out
