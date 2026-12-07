# SPDX-License-Identifier: GPL-3.0-or-later
"""The files a session's sub-agents wrote, the files found by a session's
words, the sessions an agent started, and the front page's latest three.
Invented sessions only."""

from __future__ import annotations

import json
import os

from orbital_plugin.core import agents, origin, scan, search
from orbital_plugin.core.search import Placed

from test_front import _page, home3  # noqa: F401  (the fixture)
from test_recap import _write, claude_session, codex_rollout

AT = "2026-11-1{}T09:00:00Z"


def _subagent(parent_path: str, name: str, writes: list[tuple[str, str]]) -> str:
    """A sub-agent transcript beside a Claude Code session: ``writes`` are
    (tool, file path)."""
    folder = os.path.join(parent_path[:-len(".jsonl")], "subagents")
    recs = [{"type": "user", "isSidechain": True, "agentId": name, "timestamp": AT.format(0),
             "message": {"role": "user", "content": "Build the launcher prototype"}}]
    for i, (tool, fp) in enumerate(writes):
        recs.append({"type": "assistant", "isSidechain": True, "agentId": name,
                     "timestamp": AT.format(0), "message": {
                         "role": "assistant", "model": "m", "id": f"s{i}", "content": [
                             {"type": "tool_use", "id": f"t{i}", "name": tool,
                              "input": {"file_path": fp, "content": "x"}}]}})
    return _write(os.path.join(folder, f"agent-{name}.jsonl"), recs)


# --------------------------------------------------------------------------
# Fix 1: a session's sub-agents' files are the session's
# --------------------------------------------------------------------------


def test_the_reader_counts_the_files_a_sessions_sub_agents_wrote(tmp_path):
    home, work = str(tmp_path / "home"), str(tmp_path / "home" / "work" / "alpha")
    os.makedirs(work)
    path = claude_session(home, work, "aaaaaaaa-0000-4000-8000-000000000001",
                          [(AT.format(0), "Make the launcher", "Done.")])
    _subagent(path, "a1", [("Write", f"{work}/prototypes/launcher/index.html"),
                           ("Edit", f"{work}/docs/install-prompt.md")])
    _subagent(path, "a2", [("Edit", f"{work}/prototypes/launcher/index.html")])
    s = agents.get("claude-code").reader().read(path)
    assert s.creates == {f"{work}/prototypes/launcher/index.html": 1}
    assert s.edits == {f"{work}/docs/install-prompt.md": 1,
                       f"{work}/prototypes/launcher/index.html": 1}
    # the session's own words are its own: the sub-agent's prompt is not its title
    assert s.first_user_text == "Make the launcher"
    # the app's reader alone sees none of them
    from agent_os.onboarding.sources.claude_code import SOURCE
    assert SOURCE.read(path).creates == {} and SOURCE.read(path).edits == {}


def test_the_front_and_project_pages_list_the_sub_agents_files(home3):  # noqa: F811
    home, route = home3
    alpha = os.path.join(home, "work", "alpha")
    parent = os.path.join(home, ".claude", "projects", "-" + alpha.strip("/").replace("/", "-"),
                          "22222222-0000-4000-8000-000000000001.jsonl")
    made = os.path.join(alpha, "prototypes", "launcher", "index.html")
    _subagent(parent, "b1", [("Write", made)])
    data = _page(route)
    art = [a for a in data["artifacts"] if a["path"] == made]
    assert art and art[0]["sessions"] == 1 and art[0]["agents"] == {"claude-code": 1}
    row = next(s for s in data["sessions"] if s["id"].endswith("000000000001"))
    assert row["files"] == 1


def test_cached_sessions_with_sub_agents_are_read_again_once(tmp_path):
    state = str(tmp_path / "state")
    work = str(tmp_path / "w")
    with_sub = claude_session(str(tmp_path), work, "aaaaaaaa-0000-4000-8000-000000000002",
                              [(AT.format(0), "hi", "ok")])
    _subagent(with_sub, "c1", [("Write", f"{work}/x.md")])
    plain = claude_session(str(tmp_path), work, "aaaaaaaa-0000-4000-8000-000000000003",
                           [(AT.format(0), "hi", "ok")])
    cache = os.path.join(state, "history", "sessions-cache.json")
    entry = {"mtime_ns": 1, "size": 1, "agent": "claude-code", "session": None}
    _write(cache, [{"version": 1, "home": "h", "entries": {
        with_sub: entry, plain: entry, "/x/rollout.jsonl": {**entry, "agent": "codex"}}}])
    scan.prepare_cache(state)
    with open(cache, encoding="utf-8") as fh:
        assert set(json.load(fh)["entries"]) == {plain, "/x/rollout.jsonl"}
    # once: a later entry for it stays
    _write(cache, [{"version": 1, "home": "h", "entries": {with_sub: entry}}])
    scan.prepare_cache(state)
    with open(cache, encoding="utf-8") as fh:
        assert set(json.load(fh)["entries"]) == {with_sub}


# --------------------------------------------------------------------------
# Fix 3: sessions an agent started
# --------------------------------------------------------------------------


class _S:
    def __init__(self, agent, native_id, path, at=None):
        self.agent, self.native_id, self.path, self.ended_at = agent, native_id, path, at


def _app_session(workspace, name, rows):
    return _write(os.path.join(workspace, "orbital", "sessions", f"{name}.jsonl"), rows)


def _thread(handle, sid, at):
    return {"role": "meta", "event": "sub_agent_thread", "timestamp": at, "handle": handle,
            "thread": {"session_id": sid}}


def test_headless_runs_and_the_apps_dispatches_are_started_by_an_agent(tmp_path):
    home, work = str(tmp_path / "home"), str(tmp_path / "home" / "work" / "alpha")
    os.makedirs(work)
    cli = claude_session(home, work, "aaaaaaaa-0000-4000-8000-0000000000c1",
                         [(AT.format(0), "hi", "ok")])
    printed = claude_session(home, work, "aaaaaaaa-0000-4000-8000-0000000000c2",
                             [(AT.format(0), "Reply OK", "OK")], entrypoint="sdk-cli")
    chat = claude_session(home, work, "aaaaaaaa-0000-4000-8000-0000000000c3",
                          [(AT.format(0), "let us plan", "ok")], entrypoint="sdk-py")
    worker = claude_session(home, work, "aaaaaaaa-0000-4000-8000-0000000000c4",
                            [(AT.format(1), "Investigation task (READ-ONLY)", "ok")],
                            entrypoint="sdk-py")
    exec_run = codex_rollout(home, work, "019a0000-0000-7000-8000-0000000000d1", AT.format(1),
                             [("Reviewer only, no edits", "ok")], originator="codex_exec")
    dispatched = codex_rollout(home, work, "019a0000-0000-7000-8000-0000000000d2", AT.format(2),
                               [("Review the spec", "ok")], originator="orbital")
    addressed = codex_rollout(home, work, "019a0000-0000-7000-8000-0000000000d3", AT.format(3),
                              [("看一下这个", "好")], originator="orbital")
    # A chat pinned to Claude Code that handed Codex a task.
    _app_session(work, "app_1", [
        {"role": "meta", "event": "session_start", "pinned_target": "claude-code"},
        {"role": "user", "content": "let us plan", "source": "user"},
        _thread("claude-code", "aaaaaaaa-0000-4000-8000-0000000000c3", AT.format(0)),
        _thread("codex", "019a0000-0000-7000-8000-0000000000d2", AT.format(2)),
    ])
    # The app's manager (no pinned agent) handed Claude Code a task; the
    # person addressed Codex by name in the same chat. The app's own rows do
    # not count as the person's.
    _app_session(work, "app_2", [
        {"role": "meta", "event": "session_start", "pinned_target": None},
        {"role": "user", "content": "record", "source": "daemon", "target": "claude-code"},
        {"role": "user", "content": "看一下这个", "source": "user", "target": "codex"},
        _thread("claude-code", "aaaaaaaa-0000-4000-8000-0000000000c4", AT.format(1)),
        _thread("codex", "019a0000-0000-7000-8000-0000000000d3", AT.format(3)),
    ])
    sessions = [_S("claude-code", "aaaaaaaa-0000-4000-8000-0000000000c1", cli),
                _S("claude-code", "aaaaaaaa-0000-4000-8000-0000000000c2", printed),
                _S("claude-code", "aaaaaaaa-0000-4000-8000-0000000000c3", chat),
                _S("claude-code", "aaaaaaaa-0000-4000-8000-0000000000c4", worker),
                _S("codex", "019a0000-0000-7000-8000-0000000000d1", exec_run),
                _S("codex", "019a0000-0000-7000-8000-0000000000d2", dispatched),
                _S("codex", "019a0000-0000-7000-8000-0000000000d3", addressed)]
    got = origin.started_by(sessions, work)
    assert got == {
        ("claude-code", "aaaaaaaa-0000-4000-8000-0000000000c2"): None,
        ("claude-code", "aaaaaaaa-0000-4000-8000-0000000000c4"): None,
        ("codex", "019a0000-0000-7000-8000-0000000000d1"): None,
        ("codex", "019a0000-0000-7000-8000-0000000000d2"):
            "claude-code:aaaaaaaa-0000-4000-8000-0000000000c3",
    }
    # an app session file that grew is read on from where it stopped
    with open(os.path.join(work, "orbital", "sessions", "app_2.jsonl"), "a") as fh:
        fh.write(json.dumps({"role": "user", "content": "go", "source": "user",
                             "target": "claude-code"}) + "\n")
    assert ("claude-code", "aaaaaaaa-0000-4000-8000-0000000000c4") \
        not in origin.started_by(sessions, work)


def test_the_persons_sessions_come_first_each_with_what_it_started_under_it():
    rows = [{"id": "a", "at": "1", "by_agent": False, "parent": None},
            {"id": "b", "at": "5", "by_agent": True, "parent": None},
            {"id": "c", "at": "4", "by_agent": True, "parent": "a"},
            {"id": "d", "at": "3", "by_agent": False, "parent": None},
            {"id": "e", "at": "6", "by_agent": True, "parent": "gone"}]
    got = origin.order(rows)
    assert [(r["id"], r["sub"]) for r in got] == [
        ("d", False), ("a", False), ("c", True), ("e", False), ("b", False)]


def _rounds_session(home, folder, sid, rounds, *, entrypoint="cli"):
    """A Claude Code session of ``rounds``: (minute, user words, reply, files
    the round wrote)."""
    import re
    slug = re.sub(r"[^A-Za-z0-9-]", "-", os.path.realpath(folder))
    recs = []
    for i, (minute, user, reply, files) in enumerate(rounds):
        at = f"2026-11-15T09:{minute:02d}:00Z"
        base = {"sessionId": sid, "cwd": folder, "entrypoint": entrypoint}
        recs.append({**base, "type": "user", "timestamp": at,
                     "message": {"role": "user", "content": user}})
        for k, f in enumerate(files):
            recs.append({**base, "type": "assistant", "timestamp": f"2026-11-15T09:{minute:02d}:{10 + k:02d}Z",
                         "message": {"role": "assistant", "model": "m", "id": f"w{i}{k}", "content": [
                             {"type": "tool_use", "id": f"t{i}{k}", "name": "Write",
                              "input": {"file_path": f, "content": "x"}}]}})
            recs.append({**base, "type": "user", "timestamp": f"2026-11-15T09:{minute:02d}:{10 + k:02d}Z",
                         "message": {"role": "user", "content": [
                             {"type": "tool_result", "tool_use_id": f"t{i}{k}", "content": "ok"}]}})
        recs.append({**base, "type": "assistant", "timestamp": f"2026-11-15T09:{minute:02d}:50Z",
                     "message": {"role": "assistant", "model": "m", "id": f"r{i}",
                                 "content": [{"type": "text", "text": reply}]}})
    return _write(os.path.join(home, ".claude", "projects", slug, f"{sid}.jsonl"), recs)


def _searchable(tmp_path):
    home = str(tmp_path / "home")
    a = os.path.join(home, "work", "alpha")
    os.makedirs(a)
    proto = os.path.join(a, "prototypes", "door", "index.html")
    notes, late = os.path.join(a, "docs", "notes.md"), os.path.join(a, "docs", "far.md")
    mine = _rounds_session(home, a, "aaaaaaaa-0000-4000-8000-000000000011", [
        (1, "Let us think about the launcher prototype", "Here are three forms.", []),
        (2, "Go with the second one", "Built it.", [proto]),
        (3, "Write down what we decided", "Noted.", [notes]),
        (4, "Something else entirely", "Done.", []),
        (5, "And one more page", "Written.", [late]),
    ])
    run = _rounds_session(home, a, "aaaaaaaa-0000-4000-8000-000000000012", [
        (6, "Review the launcher prototype", "Looks fine.", [os.path.join(a, "docs", "review.md")])])
    child = _rounds_session(home, a, "aaaaaaaa-0000-4000-8000-000000000013", [
        (7, "Shoot the launcher prototype", "Shots taken.", [os.path.join(a, "shots", "one.html")])])
    sessions = [
        Placed("claude-code", "aaaaaaaa-0000-4000-8000-000000000011", mine, "Doors", "proj_a", a,
               AT.format(1), files=[proto, notes, late]),
        Placed("claude-code", "aaaaaaaa-0000-4000-8000-000000000012", run, "Review", "proj_a", a,
               AT.format(3), files=[os.path.join(a, "docs", "review.md")], by_agent=True),
        Placed("claude-code", "aaaaaaaa-0000-4000-8000-000000000013", child, "Shots", "proj_a", a,
               AT.format(2), files=[os.path.join(a, "shots", "one.html")], by_agent=True,
               parent="claude-code:aaaaaaaa-0000-4000-8000-000000000011"),
    ]
    state = str(tmp_path / "state")
    search.refresh(sessions=sessions, projects=[{"id": "proj_a", "name": "alpha", "workspace": a}],
                   state=state)
    return state, a, sessions


def test_search_puts_the_persons_sessions_first_and_finds_files_by_their_words(tmp_path):
    state, a, _ = _searchable(tmp_path)
    r = search.search("launcher prototype", state=state)
    assert [(s["ref"][-2:], s["by_agent"], s["sub"]) for s in r["sessions"]] == [
        ("11", False, False), ("13", True, True), ("12", True, False)]
    arts = [(os.path.relpath(x["path"], a), x["match"]) for x in r["artifacts"]]
    # Written in the round after the words were said: found. Two rounds after,
    # or later: not. The agents' files after the person's.
    assert arts == [("prototypes/door/index.html", "words"), ("shots/one.html", "words"),
                    ("docs/review.md", "words")]
    assert r["artifacts_total"] == 3 and r["sessions_total"] == 3
    door = r["artifacts"][0]
    assert "launcher prototype" in door["snippet"] and door["session"].endswith("11")
    # the words of the round that wrote it
    notes = search.search("what we decided", state=state)["artifacts"]
    assert [os.path.basename(x["path"]) for x in notes] == ["notes.md"]
    assert [os.path.basename(x["path"]) for x in
            search.search("three forms", state=state)["artifacts"]] == ["index.html"]


def test_a_refresh_picks_up_new_files_and_origin_without_reading_the_words_again(tmp_path):
    state, a, sessions = _searchable(tmp_path)
    sessions[0].files.append(os.path.join(a, "docs", "late.md"))
    sessions[1].by_agent = False
    r = search.refresh(sessions=sessions, state=state)
    assert (r["indexed"], r["updated"]) == (0, 2)
    found = search.search("late", state=state)["artifacts"]
    assert [os.path.basename(x["path"]) for x in found] == ["late.md"]
    # the writes' rounds are worked out again without the words: still found by them
    assert [os.path.basename(x["path"]) for x in
            search.search("one more page", state=state)["artifacts"]] == ["far.md"]
    assert [s["ref"][-2:] for s in search.recent(state=state)] == ["12", "11", "13"]


def test_recent_lists_the_persons_sessions_before_an_agents(tmp_path):
    state, _a, _ = _searchable(tmp_path)
    assert [s["ref"][-2:] for s in search.recent(state=state)] == ["11", "12", "13"]


# --------------------------------------------------------------------------
# Fix 4: the front page's latest three
# --------------------------------------------------------------------------


def test_the_front_page_names_the_last_three_sessions_with_their_newest_file(home3):  # noqa: F811
    home, route = home3
    alpha = os.path.join(home, "work", "alpha")
    parent = os.path.join(home, ".claude", "projects", "-" + alpha.strip("/").replace("/", "-"),
                          "22222222-0000-4000-8000-000000000002.jsonl")
    old, new = os.path.join(alpha, "a.md"), os.path.join(alpha, "docs", "b.md")
    _subagent(parent, "d1", [("Write", old), ("Write", new), ("Write", os.path.join(alpha, "gone.md"))])
    os.makedirs(os.path.dirname(new))
    for f, t in ((old, 1_700_000_000), (new, 1_700_000_100)):
        with open(f, "w") as fh:
            fh.write("x")
        os.utime(f, (t, t))
    data = _page(route)
    latest = data["latest"]
    assert [r["id"] for r in latest] == [s["id"] for s in data["sessions"][:3]]
    assert [r["title"] for r in latest] == ["Alpha codex", "Alpha task 2", "Alpha task 1"]
    assert latest[0]["file"] is None
    assert latest[1]["file"] == {"path": new, "rel": "docs/b.md"}


# --------------------------------------------------------------------------
# What an artifact is
# --------------------------------------------------------------------------


def test_an_artifact_is_markdown_or_html_for_people_never_the_agents_notes():
    from orbital_plugin.core.artifacts import is_artifact
    w = "/home/u/work/alpha"
    for yes in ("docs/install-prompt.md", "prototypes/launcher/index.html", "a/b.HTM",
                "notes.markdown", "docs/orbital-guide.md"):
        assert is_artifact(f"{w}/{yes}"), yes
    for no in ("src/app.py", "shots/one.png", "data.json", "run.log", "notes.txt",
               "orbital/PROJECT_STATE.md", "orbital/DECISIONS_ARCHIVE.md", "orbital/INDEX.md",
               "orbital/ASKS.md", "orbital/instructions/project_goals.md",
               "orbital/sub_agents/codex/MEMORY.md", "AGENTS.md", "sub/CLAUDE.md",
               "skills/x/SKILL.md", ".claude/agents/a.md", ".codex/prompts/p.md"):
        assert not is_artifact(f"{w}/{no}"), no
    assert not is_artifact("/home/u/.claude/projects/x/memory/note.md")


def test_the_pages_count_artifacts_and_the_session_page_keeps_its_other_files(home3):  # noqa: F811
    home, route = home3
    alpha = os.path.join(home, "work", "alpha")
    parent = os.path.join(home, ".claude", "projects", "-" + alpha.strip("/").replace("/", "-"),
                          "22222222-0000-4000-8000-000000000001.jsonl")
    _subagent(parent, "e1", [("Write", os.path.join(alpha, "docs", "plan.md")),
                             ("Write", os.path.join(alpha, "src", "app.py")),
                             ("Write", os.path.join(alpha, "CLAUDE.md"))])
    data = _page(route)
    names = {os.path.basename(a["path"]) for a in data["artifacts"]}
    assert "plan.md" in names and not names & {"app.py", "CLAUDE.md"}
    row = next(s for s in data["sessions"] if s["id"].endswith("000000000001"))
    assert row["files"] == 1
