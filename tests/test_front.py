# SPDX-License-Identifier: GPL-3.0-or-later
"""The front page's data: the token reader on invented transcripts in each
format found on a real machine (repeated lines, copied replies, sub-agents,
forks), its cache, per-project totals, learnings, unticked agents, the visit
log and the "since the last visit" rule, and the endpoint's shape."""

from __future__ import annotations

import json
import os
import time

import pytest

from orbital_plugin import app as plugin_app
from orbital_plugin.core import events, paths
from orbital_plugin.core.live import LiveHistory
from orbital_plugin.core.agents.claude_code import read_claude
from orbital_plugin.core.agents.codex import read_codex
from orbital_plugin.core.tokens import TokenIndex, totals
from orbital_plugin.dashboard.routes import FrontPage
from orbital_plugin.setup.store import FileRoute
from test_server import Client

# --------------------------------------------------------------------------
# Writing invented transcripts
# --------------------------------------------------------------------------


def _write(path: str, records: list[dict]) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


def _append(path: str, records: list[dict]) -> None:
    with open(path, "a", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def cc_user(sid, cwd, at, text):
    return {"type": "user", "sessionId": sid, "cwd": cwd, "timestamp": at, "entrypoint": "cli",
            "message": {"role": "user", "content": text}}


def cc_reply(sid, cwd, at, mid, inp, create, read, out, *, text="ok", side=False):
    rec = {"type": "assistant", "sessionId": sid, "cwd": cwd, "timestamp": at, "entrypoint": "cli",
           "message": {"id": mid, "role": "assistant", "model": "claude-test",
                       "content": [{"type": "text", "text": text}],
                       "usage": {"input_tokens": inp, "cache_creation_input_tokens": create,
                                 "cache_read_input_tokens": read, "output_tokens": out,
                                 "cache_creation": {}, "service_tier": "standard"}}}
    if side:
        rec["isSidechain"] = True
    return rec


def claude_session(home, folder, sid, at, replies, *, title="Fix the importer"):
    """``replies``: (message id, input, cache write, cache read, output)."""
    path = os.path.join(home, ".claude", "projects", "-" + folder.strip("/").replace("/", "-"), sid + ".jsonl")
    recs = [cc_user(sid, folder, at, title)]
    recs += [cc_reply(sid, folder, at, *r) for r in replies]
    return _write(path, recs)


def cx_meta(tid, cwd, at, **extra):
    return {"timestamp": at, "type": "session_meta",
            "payload": {"id": tid, "timestamp": at, "cwd": cwd, "originator": "codex_cli_rs",
                        "source": "cli", **extra}}


def cx_user(at, text):
    return {"timestamp": at, "type": "response_item",
            "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}


def cx_answer(at):
    return {"timestamp": at, "type": "response_item",
            "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Done."}]}}


def cx_record(at, tid, rid, total, thread_total, ordinal=None):
    usage = {"input_tokens": total - 10, "cached_input_tokens": total - 100, "cache_write_input_tokens": 0,
             "output_tokens": 10, "reasoning_output_tokens": 0, "total_tokens": total}
    rec = {"timestamp": at, "type": "token_usage_record",
           "payload": {"thread_id": tid, "response_id": rid, "usage": usage,
                       "thread_token_usage": dict(usage, total_tokens=thread_total)}}
    if ordinal is not None:
        rec["ordinal"] = ordinal
    return rec


def cx_count(at, total, last, ordinal=None):
    rec = {"timestamp": at, "type": "event_msg",
           "payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": total},
                                                       "last_token_usage": {"total_tokens": last}},
                       "rate_limits": {}}}
    if ordinal is not None:
        rec["ordinal"] = ordinal
    return rec


def codex_path(home, tid, day="2026/11/15"):
    return os.path.join(home, ".codex", "sessions", day, f"rollout-2026-11-15T09-00-00-{tid}.jsonl")


# --------------------------------------------------------------------------
# The token reader, per format
# --------------------------------------------------------------------------


def test_claude_one_reply_counts_once_with_its_final_figures(tmp_path):
    folder = str(tmp_path / "p")
    sid = "11111111-0000-4000-8000-000000000001"
    path = claude_session(str(tmp_path), folder, sid, "2026-11-15T09:00:00Z", [])
    # One reply written as three lines (one per block): the same id and input
    # figures, the output growing to its final value on the last line.
    _append(path, [cc_reply(sid, folder, "2026-11-15T09:00:05Z", "msg_a", 3, 1000, 20000, 8),
                   cc_reply(sid, folder, "2026-11-15T09:00:05Z", "msg_a", 3, 1000, 20000, 8),
                   cc_reply(sid, folder, "2026-11-15T09:00:06Z", "msg_a", 3, 1000, 20000, 450),
                   cc_reply(sid, folder, "2026-11-15T09:00:09Z", "msg_b", 2, 0, 21500, 120)])
    got = read_claude(path)
    assert got["ids"] == {"msg_a": 3 + 1000 + 20000 + 450, "msg_b": 2 + 21500 + 120}
    assert got["first_at"] == "2026-11-15T09:00:05Z"


def test_claude_sub_agents_count_toward_their_session_and_copies_count_once(tmp_path):
    home = str(tmp_path)
    folder = str(tmp_path / "p")
    sid = "11111111-0000-4000-8000-000000000002"
    main = claude_session(home, folder, sid, "2026-11-15T09:00:00Z",
                          [("msg_1", 1, 100, 1000, 10)])
    # Older versions: a sub-agent's lines in the session's own file.
    _append(main, [cc_reply(sid, folder, "2026-11-15T09:01:00Z", "msg_side", 1, 0, 500, 5, side=True)])
    # Newer: the sub-agent's own file beside the session.
    sub = _write(os.path.join(main[:-len(".jsonl")], "subagents", "agent-a1b2.jsonl"),
                 [cc_reply(sid, folder, "2026-11-15T09:02:00Z", "msg_sub", 2, 50, 300, 20, side=True)])
    # A resumed session that copied the first reply, then had one of its own.
    sid2 = "11111111-0000-4000-8000-000000000003"
    copy = claude_session(home, folder, sid2, "2026-11-15T10:00:00Z",
                          [("msg_1", 1, 100, 1000, 10), ("msg_2", 1, 0, 2000, 30)])
    # A transcript that recorded no usage at all.
    bare = _write(os.path.join(os.path.dirname(main), "11111111-0000-4000-8000-000000000004.jsonl"),
                  [cc_user("x", folder, "2026-11-15T11:00:00Z", "hello")])
    ix = TokenIndex(str(tmp_path / "state"), home)
    out = ix.collect()
    assert out[main] == (1 + 100 + 1000 + 10) + (1 + 500 + 5) + (2 + 50 + 300 + 20)
    assert out[copy] == 1 + 2000 + 30          # msg_1 is counted in the first file only
    assert out[bare] is None
    assert sub not in out                      # not a session of its own


def test_codex_records_count_per_response_and_their_token_count_lines_do_not(tmp_path):
    home = str(tmp_path)
    tid = "019a0000-0000-7000-8000-0000000000a1"
    path = _write(codex_path(home, tid), [
        cx_meta(tid, str(tmp_path / "p"), "2026-11-15T09:00:00Z"),
        cx_user("2026-11-15T09:00:00Z", "Port the job"),
        cx_record("2026-11-15T09:00:10Z", tid, "resp_1", 23016, 23016),
        cx_count("2026-11-15T09:00:10Z", 23016, 23016),
        cx_count("2026-11-15T09:00:11Z", 23016, 23016),            # repeated: nothing new
        cx_record("2026-11-15T09:00:20Z", tid, "resp_2", 26899, 49915),
        cx_count("2026-11-15T09:00:20Z", 49915, 26899),
        cx_answer("2026-11-15T09:00:21Z"),
    ])
    got = read_codex(path)
    assert (got["tokens"], got["has_usage"], got["thread"], got["parent"]) == (23016 + 26899, True, tid, None)


def test_codex_older_rollouts_count_a_line_only_when_the_running_total_moved(tmp_path):
    tid = "019a0000-0000-7000-8000-0000000000a2"
    path = _write(codex_path(str(tmp_path), tid), [
        cx_meta(tid, str(tmp_path / "p"), "2026-11-15T09:00:00Z"),
        {"timestamp": "2026-11-15T09:00:01Z", "type": "event_msg", "payload": {"type": "token_count", "info": None}},
        cx_count("2026-11-15T09:00:10Z", 26448, 26448),
        cx_count("2026-11-15T09:00:11Z", 26448, 26448),      # repeated
        cx_count("2026-11-15T09:00:20Z", 56229, 29781),
        cx_count("2026-11-15T09:00:21Z", 56229, 29781),      # repeated
        cx_count("2026-11-15T09:00:30Z", 87562, 31333),
    ])
    assert read_codex(path)["tokens"] == 26448 + 29781 + 31333


def test_codex_a_fork_counts_its_own_responses_not_its_parents_running_total(tmp_path):
    tid = "019a0000-0000-7000-8000-0000000000a3"
    path = _write(codex_path(str(tmp_path), tid), [
        cx_meta(tid, str(tmp_path / "p"), "2026-11-15T09:00:00Z", forked_from_id="019a-parent"),
        cx_count("2026-11-15T09:00:10Z", 89591763, 86922),   # the parent's total carried over
        cx_count("2026-11-15T09:00:20Z", 89679827, 88064),
    ])
    assert read_codex(path)["tokens"] == 86922 + 88064


def test_codex_sub_agent_threads_count_toward_the_root_session_without_the_copied_history(tmp_path):
    home = str(tmp_path)
    folder = str(tmp_path / "p")
    root = "019a0000-0000-7000-8000-0000000000b1"
    child = "019a0000-0000-7000-8000-0000000000b2"
    grandchild = "019a0000-0000-7000-8000-0000000000b3"
    root_path = _write(codex_path(home, root), [
        cx_meta(root, folder, "2026-11-15T09:00:00Z"), cx_user("2026-11-15T09:00:00Z", "Review it"),
        cx_record("2026-11-15T09:00:10Z", root, "resp_r1", 1000, 1000), cx_answer("2026-11-15T09:00:11Z")])
    child_path = _write(codex_path(home, child), [
        {**cx_meta(child, folder, "2026-11-15T09:01:00Z", parent_thread_id=root,
                   subagent_history_start_ordinal=3,
                   source={"subagent": {"thread_spawn": {"parent_thread_id": root, "depth": 1}}}),
         "ordinal": 0},
        {**cx_meta(root, folder, "2026-11-15T09:00:00Z"), "ordinal": 1},       # the parent's, copied
        cx_record("2026-11-15T09:00:10Z", root, "resp_r1", 1000, 1000, ordinal=2),   # copied
        cx_count("2026-11-15T09:00:10Z", 1000, 1000, ordinal=2),                     # copied
        cx_record("2026-11-15T09:01:10Z", child, "resp_c1", 300, 300, ordinal=4),
        cx_count("2026-11-15T09:01:10Z", 300, 300, ordinal=5),
    ])
    gc_path = _write(codex_path(home, grandchild), [
        cx_meta(grandchild, folder, "2026-11-15T09:02:00Z", source={"subagent": {"thread_spawn": {"parent_thread_id": child}}}),
        cx_count("2026-11-15T09:02:10Z", 40, 40),
    ])
    assert read_codex(child_path)["tokens"] == 300
    out = TokenIndex(str(tmp_path / "state"), home).collect()
    assert out[root_path] == 1000 + 300 + 40
    assert child_path not in out and gc_path not in out


def test_the_cache_rereads_only_what_changed(tmp_path):
    home = str(tmp_path)
    folder = str(tmp_path / "p")
    a = claude_session(home, folder, "11111111-0000-4000-8000-0000000000c1", "2026-11-15T09:00:00Z",
                       [("m1", 1, 0, 10, 1)])
    claude_session(home, folder, "11111111-0000-4000-8000-0000000000c2", "2026-11-15T09:00:00Z",
                   [("m2", 1, 0, 10, 1)])
    state = str(tmp_path / "state")
    first = TokenIndex(state, home)
    first.collect()
    assert first.parsed == 2
    assert os.path.isfile(os.path.join(state, "tokens", "tokens-cache.json"))
    again = TokenIndex(state, home)
    assert again.collect()[a] == 12 and again.parsed == 0
    _append(a, [cc_reply("x", folder, "2026-11-15T09:05:00Z", "m3", 1, 0, 20, 2)])
    later = TokenIndex(state, home)
    assert later.collect()[a] == 12 + 23 and later.parsed == 1
    # Deletable at any time.
    os.remove(os.path.join(state, "tokens", "tokens-cache.json"))
    assert TokenIndex(state, home).collect()[a] == 35


def test_totals_never_lower_an_older_session_when_a_copy_appears():
    files = {"/a.jsonl": {"agent": "claude-code", "ids": {"m1": 10, "m2": 5}, "first_at": "2026-01-01"},
             "/b.jsonl": {"agent": "claude-code", "ids": {"m1": 10, "m3": 7}, "first_at": "2026-02-01"}}
    assert totals(files) == {"/a.jsonl": 15, "/b.jsonl": 7}


# --------------------------------------------------------------------------
# A small invented home, every figure known
# --------------------------------------------------------------------------

NOW = "2026-11-17T14:00:00+08:00"


@pytest.fixture
def home3(tmp_path, monkeypatch):
    """Two projects with known tokens (``alpha``: Claude Code and Codex;
    ``beta``: Codex), one hand-added with no sessions, memory files in alpha."""
    home = str(tmp_path / "home")
    work = os.path.join(home, "work")
    for name in ("alpha", "beta", "空的项目"):
        os.makedirs(os.path.join(work, name))
        with open(os.path.join(work, name, "AGENTS.md"), "w") as fh:
            fh.write("# invented\n")
    alpha, beta = os.path.join(work, "alpha"), os.path.join(work, "beta")
    os.makedirs(os.path.join(alpha, "orbital"))
    with open(os.path.join(alpha, "orbital", "DECISIONS.md"), "w") as fh:
        fh.write("# DECISIONS\n\n## Topic\n- One decision.\n  <!--mem id:a-->\n- Two decision.\n  detail line\n")
    with open(os.path.join(alpha, "orbital", "LESSONS.md"), "w") as fh:
        fh.write("# LESSONS\n\n- A lesson.\n")
    for i in range(3):
        claude_session(home, alpha, f"22222222-0000-4000-8000-00000000000{i}", f"2026-11-1{i}T09:00:00Z",
                       [(f"m{i}a", 1, 100, 1000, 10), (f"m{i}b", 2, 0, 2000, 20)], title=f"Alpha task {i}")
    tid = "019a0000-0000-7000-8000-0000000000d1"
    _write(codex_path(home, tid), [cx_meta(tid, alpha, "2026-11-16T09:00:00Z"), cx_user("2026-11-16T09:00:00Z", "Alpha codex"),
                                   cx_record("2026-11-16T09:00:10Z", tid, "r1", 5000, 5000), cx_answer("2026-11-16T09:00:11Z")])
    for i in range(3):
        t = f"019a0000-0000-7000-8000-0000000000e{i}"
        _write(codex_path(home, t, f"2026/11/0{i + 1}"), [
            cx_meta(t, beta, f"2026-11-0{i + 1}T09:00:00Z"), cx_user(f"2026-11-0{i + 1}T09:00:00Z", f"Beta task {i}"),
            {"timestamp": f"2026-11-0{i + 1}T09:00:05Z", "type": "response_item",
             "payload": {"type": "custom_tool_call", "name": "apply_patch",
                         "input": f"*** Begin Patch\n*** Add File: {beta}/notes/n{i}.md\n+x\n*** End Patch"}},
            cx_count(f"2026-11-0{i + 1}T09:00:10Z", 700, 700), cx_answer(f"2026-11-0{i + 1}T09:00:11Z")])
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    monkeypatch.setenv(events.NOW_ENV, NOW)
    route = FileRoute(paths.app_data_dir())
    route.import_folders([alpha, beta, os.path.join(work, "空的项目")])
    return home, route


def _page(route, hidden=()):
    live = LiveHistory()
    live.start()
    assert live.wait(30) and live.wait_tokens(30)
    if hidden:
        route.set_hidden_agents(list(hidden))
    page = FrontPage(live, state=paths.state_dir())
    return page.data(route)


ALPHA_CC = 3 * ((1 + 100 + 1000 + 10) + (2 + 2000 + 20))


def test_per_project_totals_learnings_and_sessions(home3):
    _home, route = home3
    data = _page(route)
    by = {p["name"]: p for p in data["projects"]}
    assert set(by) == {"alpha", "beta", "空的项目"}
    assert by["alpha"]["tokens"] == {"claude-code": ALPHA_CC, "codex": 5000}
    assert by["alpha"]["sessions"] == {"claude-code": 3, "codex": 1}
    assert (by["alpha"]["decisions"], by["alpha"]["lessons"]) == (2, 1)
    assert by["beta"]["tokens"] == {"claude-code": 0, "codex": 3 * 700}
    assert by["空的项目"]["sessions"] == {"claude-code": 0, "codex": 0} and by["空的项目"]["last_at"] is None
    t = data["totals"]
    assert t["tokens"] == {"claude-code": ALPHA_CC, "codex": 5000 + 2100}
    assert t["sessions"] == {"claude-code": 3, "codex": 4}
    assert (t["decisions"], t["lessons"], t["projects"]) == (2, 1, 3)
    assert data["first_at"].startswith("2026-11-01")
    arts = {os.path.basename(a["path"]): a for a in data["artifacts"]}
    assert set(arts) == {"n0.md", "n1.md", "n2.md"}
    assert arts["n0.md"]["rel"] == "notes/n0.md" and arts["n0.md"]["agents"] == {"codex": 1}
    assert len(data["sessions"]) == 7
    assert {s["title"] for s in data["sessions"] if s["agent"] == "claude-code"} == {f"Alpha task {i}" for i in range(3)}


def test_an_artifact_carries_when_its_first_session_began(home3):
    # The Tree marks the files made since the last visit: first_at is the
    # earliest writing session's start, never after its latest write.
    _home, route = home3
    arts = {os.path.basename(a["path"]): a for a in _page(route)["artifacts"]}
    for i in range(3):
        a = arts[f"n{i}.md"]
        assert a["first_at"].startswith(f"2026-11-0{i + 1}T09:00")
        assert a["first_at"] <= a["at"]


def test_unticked_agents_are_left_out_everywhere(home3):
    _home, route = home3
    data = _page(route, hidden=["codex"])
    assert data["agents"] == ["claude-code"]
    assert data["totals"]["tokens"] == {"claude-code": ALPHA_CC}
    assert data["totals"]["sessions"] == {"claude-code": 3}
    assert all(s["agent"] == "claude-code" for s in data["sessions"])
    assert data["artifacts"] == []
    by = {p["name"]: p for p in data["projects"]}
    assert by["beta"]["tokens"] == {"claude-code": 0} and by["beta"]["sessions"] == {"claude-code": 0}
    last = events.read()[-1]
    assert last["agents"] == ["claude-code"]


def test_the_visit_log_and_the_since_rule(home3, monkeypatch):
    home, route = home3
    first = _page(route)
    assert first["since"] is None and all(p["growth"] is None for p in first["projects"])
    log = events.read()
    assert [e["event"] for e in log] == ["visit"] and log[0]["date"] == "2026-11-17"
    assert log[0]["projects"][next(iter(log[0]["projects"]))]["tokens"]
    # Later the same day: no visit before today, so still nothing to compare.
    monkeypatch.setenv(events.NOW_ENV, "2026-11-17T22:00:00+08:00")
    assert _page(route)["since"] is None
    # The next day, after one more reply in alpha and one more learning.
    alpha = os.path.join(home, "work", "alpha")
    path = claude_session(home, alpha, "22222222-0000-4000-8000-00000000000f", "2026-11-18T01:00:00Z",
                          [("mnew", 0, 0, 4000, 100)], title="Alpha later")
    assert os.path.isfile(path)
    with open(os.path.join(alpha, "orbital", "LESSONS.md"), "a") as fh:
        fh.write("- Another lesson.\n")
    monkeypatch.setenv(events.NOW_ENV, "2026-11-18T09:00:00+08:00")
    data = _page(route)
    assert data["since"] == {"date": "2026-11-17", "tokens": {"claude-code": 4100, "codex": 0},
                             "sessions": 1, "learnings": 1, "projects": 1}
    by = {p["name"]: p for p in data["projects"]}
    assert by["alpha"]["growth"] == {"claude-code": 4100, "codex": 0}
    assert by["alpha"]["new_sessions"] == 1 and by["beta"]["growth"] == {"claude-code": 0, "codex": 0}
    # The baseline is the latest visit before today, not today's.
    assert [e["date"] for e in events.read()] == ["2026-11-17", "2026-11-17", "2026-11-18"]
    assert events.last_visit_before("2026-11-19")["date"] == "2026-11-18"


def test_a_damaged_line_in_the_log_is_skipped():
    events.append({"event": "visit", "date": "2026-11-01", "at": "2026-11-01T00:00:00+00:00", "projects": {}})
    with open(events.events_path(), "a") as fh:
        fh.write("{not json\n")
    events.append({"event": "visit", "date": "2026-11-02", "at": "2026-11-02T00:00:00+00:00", "projects": {}})
    assert [e["date"] for e in events.read()] == ["2026-11-01", "2026-11-02"]
    assert events.last_visit_before("2026-11-02")["date"] == "2026-11-01"
    assert oct(os.stat(events.events_path()).st_mode & 0o777) == "0o600"


# --------------------------------------------------------------------------
# The endpoint
# --------------------------------------------------------------------------


def test_the_front_endpoint_shape(home3, tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    try:
        c = Client(srv)
        end = time.monotonic() + 30
        body = c.get("/api/plugin/front")
        while body["status"] != "ready" and time.monotonic() < end:
            # while the first read runs: the page so far (test_live_read.py), or nothing yet
            assert body["status"] == "scanning" and set(body) <= {"status", "partial", "read"}
            if "partial" in body:
                assert body["partial"]["status"] == "partial" and body["partial"]["sessions"] == []
                assert set(body["read"]) == {"h", "t"}
            time.sleep(0.05)
            body = c.get("/api/plugin/front")
        assert set(body) == {"status", "now", "home", "agents", "agents_info", "first_at",
                             "totals", "since", "projects", "sessions", "latest", "artifacts"}
        # Beside the slugs: each shown agent's name and capabilities, same order.
        assert [a["slug"] for a in body["agents_info"]] == body["agents"]
        assert all(set(a) == {"slug", "name", "capabilities"} for a in body["agents_info"])
        assert set(body["totals"]) == {"tokens", "sessions", "decisions", "lessons", "projects"}
        assert set(body["projects"][0]) == {"id", "key", "name", "workspace", "tokens", "sessions",
                                            "decisions", "lessons", "first_at", "last_at", "growth",
                                            "new_sessions", "new_learnings", "recent"}
        assert set(body["sessions"][0]) == {"id", "agent", "project", "title", "tokens", "at",
                                            "unfinished", "files", "by_agent", "parent", "sub"}
        assert all(set(r) == set(body["sessions"][0]) | {"file"} for r in body["latest"])
        assert set(body["artifacts"][0]) == {"path", "rel", "project", "agents", "sessions", "at", "first_at"}
        assert body["now"].startswith("2026-11-17T14:00:00")
        # One visit per run, however often the page asks.
        c.get("/api/plugin/front")
        assert len(events.read()) == 1
    finally:
        srv.shutdown()


# --------------------------------------------------------------------------
# Sessions the Orbital app started: counted here, not in setup or the scan
# --------------------------------------------------------------------------


def _cc_orbital(home, folder, sid, at, texts, replies=()):
    """A Claude Code session run through the SDK (as the Orbital app runs it):
    ``texts`` are its user turns, ``replies`` (id, input, cache write, cache
    read, output) its replies."""
    path = os.path.join(home, ".claude", "projects", "-" + folder.strip("/").replace("/", "-"),
                        sid + ".jsonl")
    recs = []
    for t in texts:
        recs.append(dict(cc_user(sid, folder, at, t), entrypoint="sdk-py"))
    for r in replies or [(f"{sid}-r", 1, 0, 10, 1)]:
        recs.append(dict(cc_reply(sid, folder, at, *r), entrypoint="sdk-py"))
    return _write(path, recs)


def _cx_orbital(home, folder, tid, at, text, tokens=0):
    """A Codex rollout whose originator is Orbital (its app-server worker)."""
    recs = [cx_meta(tid, folder, at, originator="orbital"), cx_user(at, text)]
    if tokens:
        recs.append(cx_record(at, tid, f"{tid}-r", tokens, tokens))
    recs.append(cx_answer(at))
    return _write(codex_path(home, tid), recs)


@pytest.fixture
def orbital_home(tmp_path, monkeypatch):
    """``gamma``: one ordinary Orbital-started session per agent, and one per
    other noise rule that must still drop an Orbital-started session."""
    home = str(tmp_path / "home")
    gamma = os.path.join(home, "work", "gamma")
    os.makedirs(gamma)
    with open(os.path.join(gamma, "AGENTS.md"), "w") as fh:
        fh.write("# invented\n")
    scratch = os.path.join(home, "Library", "Caches", "gamma-scratch")   # a temp root
    os.makedirs(scratch)
    at = "2026-11-16T09:00:00Z"
    cc = "33333333-0000-4000-8000-0000000000"
    cx = "019a0000-0000-7000-8000-0000000000f"
    kept = {
        "cc": _cc_orbital(home, gamma, cc + "01", at, ["Plan the release notes for gamma"],
                          [("g1", 1, 100, 1000, 10)]),
        "cx": _cx_orbital(home, gamma, cx + "1", at, "Write the changelog for gamma", tokens=4000),
    }
    dropped = {
        "automation": _cc_orbital(home, gamma, cc + "02", at,
                                  ["[Triggered by schedule 'nightly' (every day at 9)]\n\nTidy the notes"]),
        "automation-codex": _cx_orbital(home, gamma, cx + "2", at,
                                        "Automation: nightly\nAutomation ID: a1\nTidy the notes"),
        "temp": _cc_orbital(home, scratch, cc + "03", at, ["Try the release script here first"]),
        "temp-codex": _cx_orbital(home, scratch, cx + "3", at, "Try the changelog script here first"),
        "no user turn": _cc_orbital(home, gamma, cc + "04", at,
                                    ["[Orbital memory] Record what you learned this turn."]),
        "probe": _cc_orbital(home, gamma, cc + "05", at, ["PING"]),
        "probe-codex": _cx_orbital(home, gamma, cx + "4", at, "Reply with exactly OK"),
    }
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    monkeypatch.setenv(events.NOW_ENV, NOW)
    route = FileRoute(paths.app_data_dir())
    route.import_folders([gamma])
    return home, gamma, route, kept, dropped


def test_orbital_started_sessions_count_on_the_front_page(orbital_home):
    _home, gamma, route, kept, _dropped = orbital_home
    data = _page(route)
    (p,) = data["projects"]
    # One of each agent; the automation-only, temp-folder, no-user-turn and
    # probe sessions stay out although Orbital started them too.
    assert p["sessions"] == {"claude-code": 1, "codex": 1}
    assert p["tokens"] == {"claude-code": 1 + 100 + 1000 + 10, "codex": 4000}
    assert data["totals"]["sessions"] == {"claude-code": 1, "codex": 1}
    assert {s["title"] for s in data["sessions"]} == {"Plan the release notes for gamma",
                                                       "Write the changelog for gamma"}
    assert {s["tokens"] for s in data["sessions"]} == {1111, 4000}
    # The visit snapshot counts them too, under the new rule.
    last = events.read()[-1]
    assert last["counts"] == 2
    assert last["projects"][next(iter(last["projects"]))]["sessions"] == {"claude-code": 1,
                                                                         "codex": 1}


def test_orbital_started_sessions_stay_out_of_setup_and_the_scan(orbital_home):
    from orbital_plugin.core.scan import scan
    from agent_os.onboarding.import_scanner import candidates_from_analysis, path_key

    _home, gamma, _route, _kept, _dropped = orbital_home
    live = LiveHistory()
    live.start()
    assert live.wait(30)
    # The setup list (the app's analysis): gamma has only Orbital's sessions.
    assert path_key(gamma) not in {path_key(c.path)
                                   for c in candidates_from_analysis(live.analysis())}
    assert path_key(gamma) in {path_key(r) for r in live.dashboard_analysis().projects}
    # And the scan.
    result = scan()
    assert result["sessions"] == {"claude-code": {"found": 5, "kept": 0},
                                  "codex": {"found": 4, "kept": 0},
                                  "pi": {"found": 0, "kept": 0},
                                  "kimi-code": {"found": 0, "kept": 0},
                                  "minimax-code": {"found": 0, "kept": 0},
                                  "cursor": {"found": 0, "kept": 0},
                                  "antigravity": {"found": 0, "kept": 0},
                                  "dsh": {"found": 0, "kept": 0},
                                  "opencode": {"found": 0, "kept": 0},
                                  "kilo-code": {"found": 0, "kept": 0},
                                  "hermes": {"found": 0, "kept": 0},
                                  "workbuddy": {"found": 0, "kept": 0}}
    assert result["projects"] == []


def test_the_setup_endpoint_does_not_offer_a_folder_only_orbital_worked_in(orbital_home, tmp_path):
    _home, gamma, _route, _kept, _dropped = orbital_home
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    try:
        live.wait(30)
        c = Client(srv)
        body = c.get("/api/v2/onboarding/importable-projects")
        assert body["status"] == "ready"
        assert gamma not in {x["path"] for x in body["candidates"]}
        page = c.get("/api/plugin/front")
        end = time.monotonic() + 30
        while page["status"] != "ready" and time.monotonic() < end:
            time.sleep(0.2)
            page = c.get("/api/plugin/front")
        assert page["projects"][0]["sessions"] == {"claude-code": 1, "codex": 1}
    finally:
        srv.shutdown()


def test_a_visit_counted_by_the_old_rule_is_not_a_baseline(home3, monkeypatch):
    _home, route = home3
    # A visit from before Orbital-started sessions were counted (no "counts").
    events.append({"event": "visit", "at": "2026-11-16T01:00:00+00:00", "date": "2026-11-16",
                   "agents": ["claude-code", "codex"], "projects": {}})
    assert events.last_visit_before("2026-11-17")["date"] == "2026-11-16"
    assert events.last_visit_before("2026-11-17", counts=2) is None
    assert _page(route)["since"] is None


# --------------------------------------------------------------------------
# The page's number format (web/src/shared/format.ts, run by Node)
# --------------------------------------------------------------------------

FORMAT_TS = os.path.join(os.path.dirname(__file__), os.pardir, "web", "src",
                         "shared", "format.ts")


def _node(script: str) -> str:
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    out = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True,
                         text=True, timeout=30)
    if out.returncode != 0 and "Unknown file extension" in out.stderr:
        pytest.skip("this node cannot strip TypeScript types")
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_token_figures_read_the_same_in_chinese_as_in_english():
    url = "file://" + os.path.abspath(FORMAT_TS)
    got = json.loads(_node(
        f"import {{ fmtTok, fmtDay }} from {json.dumps(url)};"
        "const ns = [7143152696, 482000000, 505000, 55700000, 12000, 999];"
        "const now = new Date(2026, 10, 17, 12).getTime();"
        "console.log(JSON.stringify({"
        " zh: ns.map((n) => fmtTok(n, 'zh')), en: ns.map((n) => fmtTok(n, 'en')),"
        " day: [fmtDay(new Date(2026, 10, 4, 12).getTime(), now, 'zh'),"
        "       fmtDay(new Date(2026, 10, 4, 12).getTime(), now, 'en')] }));"))
    assert got["zh"] == ["7.14B", "482M", "505k", "55.7M", "12k", "999"]
    assert got["en"] == got["zh"]
    assert not any(ch in "".join(got["zh"]) for ch in "万亿")
    # Dates still follow the language.
    assert got["day"] == ["11月4日", "Nov 4"]
