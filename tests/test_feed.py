# SPDX-License-Identifier: GPL-3.0-or-later
"""The launcher's data feed (dashboard/feed.py): every session in the
index, in a project or not, without changing what the `/continue` list and
the dashboard's search see; one state per session (the agents' own status
files and task events, invented here); unread (core/seen.py); room left per
agent (core/room.py); and the actions for a folder that is in no project.
Invented sessions only; no agent is started."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

from orbital_plugin import app as plugin_app
from orbital_plugin.core import agents, events, hostos, paths, room, search, seen
from orbital_plugin.dashboard import feed as feed_mod
from orbital_plugin.dashboard import start as start_mod
from orbital_plugin.setup.store import FileRoute
from test_dash_pages import cc, cc_path
from test_front import _write, codex_path, cx_meta, cx_user
from test_server import Client

MACOS = hostos.for_platform("darwin")
NOW = "2026-11-17T06:00:00Z"
PROJ_CC = "44444444-0000-4000-8000-000000000001"
LOOSE_CC = "44444444-0000-4000-8000-000000000002"
OLD_CC = "44444444-0000-4000-8000-000000000003"
LOOSE_CX = "019a0000-0000-7000-8000-0000000000c1"
EXEC_CX = "019a0000-0000-7000-8000-0000000000c2"
CC_EDITS = ["--permission-mode", "acceptEdits"]
CX_EDITS = ["--sandbox", "workspace-write", "--ask-for-approval", "on-request"]


def cx_reply(at, text):
    return {"timestamp": at, "type": "response_item",
            "payload": {"type": "message", "role": "assistant",
                        "content": [{"type": "output_text", "text": text}]}}


def cx_event(at, kind, **payload):
    return {"timestamp": at, "type": "event_msg", "payload": {"type": kind, **payload}}


def rate_limits(at, limit_id, primary, secondary):
    return cx_event(at, "token_count", info=None, rate_limits={
        "limit_id": limit_id, "primary": primary, "secondary": secondary, "credits": None,
        "plan_type": "plus"})


def limit_stop(sid, cwd, at, kind, resets):
    return {"type": "assistant", "sessionId": sid, "cwd": cwd, "timestamp": at, "entrypoint": "cli",
            "message": {"role": "assistant", "model": "<synthetic>", "content": [
                {"type": "text", "text": "You've hit your session limit · resets 10pm"}]},
            "isApiErrorMessage": True, "error": "rate_limit", "apiError": "usage_limit_reached",
            "apiErrorParams": {"rate_limit_info": {"status": "rejected", "resetsAt": resets,
                                                   "rateLimitType": kind}}}


def epoch(iso):
    from datetime import datetime
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


@pytest.fixture
def feed_world(tmp_path, monkeypatch):
    """``(client, home, project id, project folder, loose folder, state)``:
    one project (a Claude Code session that wrote plan.md) and one folder in
    no project (a Claude Code session stopped by a usage limit, an older one,
    a Codex session that wrote notes.md and recorded its usage windows, and
    a headless Codex run), the host's routes on it, the index built."""
    home = str(tmp_path / "home")
    proj = os.path.join(home, "work", "proj")
    loose = os.path.join(home, "work", "loose")
    for d in (proj, loose):
        os.makedirs(os.path.join(d, "docs"))
    plan = os.path.join(proj, "docs", "plan.md")
    notes = os.path.join(loose, "notes.md")
    for f in (plan, notes):
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("# Invented\n")
    _write(cc_path(home, proj, PROJ_CC), [
        cc(PROJ_CC, proj, "2026-11-16T09:00:00Z", "user", text="Write the plan for the sync module"),
        cc(PROJ_CC, proj, "2026-11-16T09:00:05Z", "assistant",
           tools=[("Write", {"file_path": plan, "content": "x"})]),
        cc(PROJ_CC, proj, "2026-11-16T09:00:09Z", "assistant",
           text="The plan is written in docs/plan.md, with the three steps   we agreed."),
    ])
    _write(cc_path(home, loose, LOOSE_CC), [
        cc(LOOSE_CC, loose, "2026-11-16T10:00:00Z", "user", text="Rename the photos by the date taken"),
        limit_stop(LOOSE_CC, loose, "2026-11-16T10:00:04Z", "five_hour", epoch("2026-11-16T15:00:00Z")),
    ])
    _write(cc_path(home, loose, OLD_CC), [
        cc(OLD_CC, loose, "2026-10-01T10:00:00Z", "user", text="Sort the receipts into folders"),
        limit_stop(OLD_CC, loose, "2026-10-01T10:00:04Z", "five_hour", epoch("2026-10-01T15:00:00Z")),
    ])
    _write(codex_path(home, LOOSE_CX, "2026/11/16"), [
        cx_meta(LOOSE_CX, loose, "2026-11-16T11:00:00Z"),
        cx_event("2026-11-16T11:00:00Z", "task_started", turn_id="t1"),
        cx_user("2026-11-16T11:00:00Z", "Collect the open questions into notes"),
        {"timestamp": "2026-11-16T11:00:05Z", "type": "response_item",
         "payload": {"type": "custom_tool_call", "name": "apply_patch",
                     "input": f"*** Begin Patch\n*** Add File: {notes}\n+x\n*** End Patch"}},
        rate_limits("2026-11-16T11:00:06Z", "codex",
                    {"used_percent": 40.0, "window_minutes": 300, "resets_at": epoch("2026-11-17T09:00:00Z")},
                    {"used_percent": 100.0, "window_minutes": 10080,
                     "resets_at": epoch("2026-11-19T03:00:00Z")}),
        rate_limits("2026-11-16T11:00:07Z", "premium", None, None),
        cx_reply("2026-11-16T11:00:08Z", "The open questions are in notes.md."),
        cx_event("2026-11-16T11:00:09Z", "task_complete", turn_id="t1"),
    ])
    _write(codex_path(home, EXEC_CX, "2026/11/16"), [
        cx_meta(EXEC_CX, loose, "2026-11-16T12:00:00Z", originator="codex_exec", source="exec"),
        cx_user("2026-11-16T12:00:00Z", "Summarise the open questions for the release notes"),
        cx_reply("2026-11-16T12:00:30Z", "Three questions are still open."),
    ])
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    monkeypatch.setenv(events.NOW_ENV, NOW)
    route = FileRoute(paths.app_data_dir())
    pid = route.import_folders([proj])["created"][0]["project_id"]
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
            if st["complete"] and st["sessions"] == 5:
                break
            time.sleep(0.05)
        assert search.status(state)["sessions"] == 5
        yield Client(srv), home, pid, proj, loose, state
    finally:
        srv.shutdown()


def _refs(rows):
    return [r["ref"].split(":", 1)[1] for r in rows]


# --------------------------------------------------------------------------
# The index holds every session; the readers before the launcher do not change
# --------------------------------------------------------------------------


def test_the_index_holds_every_session_and_the_old_readers_see_only_projects(feed_world):
    c, _home, pid, proj, loose, state = feed_world
    got = c.get("/api/plugin/launcher/sessions")
    assert got["complete"] and got["total"] == 5
    assert _refs(got["sessions"]) == [EXEC_CX, LOOSE_CX, LOOSE_CC, PROJ_CC, OLD_CC]   # newest first
    by = {r["ref"].split(":", 1)[1]: r for r in got["sessions"]}
    assert by[PROJ_CC]["project"] == pid and by[PROJ_CC]["place"] == "proj"
    assert by[PROJ_CC]["folder"] == proj
    assert by[LOOSE_CX]["project"] is None and by[LOOSE_CX]["place"] == "loose"
    assert by[LOOSE_CX]["folder"] == loose and by[LOOSE_CX]["agent"] == "codex"
    # the second line: the agent's last reply, whitespace folded
    assert by[PROJ_CC]["reply"] == "The plan is written in docs/plan.md, with the three steps we agreed."
    assert by[EXEC_CX]["by_agent"] is True and by[LOOSE_CX]["by_agent"] is False
    # `/continue`'s list and the dashboard's search: the project's sessions only
    assert {r["ref"] for r in search.recent(state=state)} == {f"claude-code:{PROJ_CC}"}
    assert search.search("photos", state=state)["sessions"] == []
    assert search.search("plan", state=state)["sessions"][0]["ref"] == f"claude-code:{PROJ_CC}"
    assert search.search("notes", state=state)["artifacts"] == []
    status, found, _ = c.call("GET", "/api/plugin/search?q=photos")
    assert status == 200 and found["sessions"] == []
    # The other refresher (the tool server's, first run's) lists the same
    # sessions: nothing is removed and indexed again.
    r = search.refresh(state=state)
    assert (r["removed"], r["indexed"], r["sessions"]) == (0, 0, 5)


def test_the_lists_page_and_narrow_by_typed_words(feed_world):
    c, *_rest = feed_world
    page = c.get("/api/plugin/launcher/sessions?limit=2&offset=2")
    assert _refs(page["sessions"]) == [LOOSE_CC, PROJ_CC] and page["total"] == 5
    assert _refs(c.get("/api/plugin/launcher/sessions?q=loose")["sessions"]) == \
        [EXEC_CX, LOOSE_CX, LOOSE_CC, OLD_CC]                         # the folder's name
    assert _refs(c.get("/api/plugin/launcher/sessions?q=codex")["sessions"]) == [EXEC_CX, LOOSE_CX]
    assert _refs(c.get("/api/plugin/launcher/sessions?q=rename%20PHOTOS")["sessions"]) == [LOOSE_CC]
    assert c.get("/api/plugin/launcher/sessions?q=nothing-like-this")["sessions"] == []
    for bad in ("limit=0", "limit=201", "offset=-1", "limit=x"):
        assert c.call("GET", f"/api/plugin/launcher/sessions?{bad}")[0] == 400


def test_the_artifacts_and_projects_lists(feed_world):
    c, _home, pid, proj, loose, _state = feed_world
    arts = c.get("/api/plugin/launcher/artifacts")
    assert [a["name"] for a in arts["artifacts"]] == ["notes.md", "plan.md"] and arts["total"] == 2
    notes, plan = arts["artifacts"]
    assert notes["kind"] == "markdown" and notes["project"] is None and notes["place"] == "loose"
    assert notes["agents"] == ["codex"] and notes["session"] == f"codex:{LOOSE_CX}" and notes["exists"]
    assert notes["at"] == "2026-11-16T11:00:05+00:00"                  # when it was written
    assert plan["project"] == pid and plan["place"] == "proj" and plan["agents"] == ["claude-code"]
    assert [a["name"] for a in c.get("/api/plugin/launcher/artifacts?q=plan")["artifacts"]] == ["plan.md"]
    projects = c.get("/api/plugin/launcher/projects")["projects"]
    assert projects == [{"id": pid, "name": "proj", "folder": proj,
                         "parent": os.path.dirname(proj), "agents": ["claude-code"],
                         "at": "2026-11-16T09:00:09+00:00"}]
    assert c.get("/api/plugin/launcher/projects?q=zzz")["projects"] == []


def test_an_artifact_in_no_project_opens_by_its_path_and_nothing_else_does(feed_world, tmp_path):
    from urllib.parse import quote
    c, _home, pid, proj, loose, _state = feed_world
    notes = os.path.join(loose, "notes.md")
    q = lambda p: quote(p, safe="")                                        # noqa: E731
    page = c.get(f"/api/plugin/artifact?path={q(notes)}")
    assert page["status"] == "ready" and page["is_artifact"] and page["exists"]
    assert page["name"] == "notes.md" and page["project"] is None and page["rel"] is None
    assert page["lineage"] == [] and page["session"] == f"codex:{LOOSE_CX}"
    body = c.get(f"/api/plugin/artifact/content?path={q(notes)}")
    assert body["content"] == "# Invented\n" and body["type"] == "text" and body["path"] == notes
    assert body["truncated"] is False and body["revision"]
    # an artifact of a project is read the same way (the file page outside its folder)
    plan = os.path.join(proj, "docs", "plan.md")
    assert c.get(f"/api/plugin/artifact/content?path={q(plan)}")["content"] == "# Invented\n"
    # nothing else on disk: a Markdown file no session wrote, a file of another kind, a link to an artifact
    other = os.path.join(loose, "other.md")
    with open(other, "w") as fh:
        fh.write("private")
    link = os.path.join(loose, "link.md")
    os.symlink(notes, link)
    for p in (other, "/etc/hosts", link, os.path.join(loose, "docs", "..", "notes.md")):
        for route in ("/api/plugin/artifact", "/api/plugin/artifact/content"):
            status, got, _ = c.call("GET", f"{route}?path={q(p)}")
            assert status in (400, 404) and "private" not in json.dumps(got), (p, route)
    for bad in ("notes.md", "", "x" * 5000):
        assert c.call("GET", f"/api/plugin/artifact?path={q(bad)}")[0] == 400
    assert c.call("GET", "/api/plugin/artifact")[0] == 400
    # gone from disk: still the artifact it was, and it says so; no content
    os.remove(notes)
    page = c.get(f"/api/plugin/artifact?path={q(notes)}")
    assert page["is_artifact"] and page["exists"] is False
    assert c.call("GET", f"/api/plugin/artifact/content?path={q(notes)}")[0] == 404


def test_a_hidden_agent_is_left_out(feed_world, monkeypatch):
    c, *_rest = feed_world
    from orbital_plugin.dashboard import context
    monkeypatch.setattr(context, "REGISTRY_SECONDS", 0.0)
    FileRoute(paths.app_data_dir()).set_hidden_agents(["codex"])
    for what in ("sessions", "artifacts"):
        rows = c.get(f"/api/plugin/launcher/{what}")[what]
        assert rows and all(r.get("agent", "claude-code") == "claude-code"
                            and "codex" not in r.get("agents", []) for r in rows)
    assert [a["slug"] for a in c.get("/api/plugin/launcher/agents")["agents"]] == ["claude-code"]


# --------------------------------------------------------------------------
# States
# --------------------------------------------------------------------------


def _dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _status_file(home, pid, sid, status):
    folder = os.path.join(home, ".claude", "sessions")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"{pid}.json"), "w", encoding="utf-8") as fh:
        json.dump({"pid": pid, "sessionId": sid, "cwd": "/x", "status": status,
                   "statusUpdatedAt": 1, "name": "invented"}, fh)


def _states(c):
    return {r["ref"].split(":", 1)[1]: r["state"]
            for r in c.get("/api/plugin/launcher/sessions")["sessions"]}


def test_states_from_the_agents_own_files(feed_world, monkeypatch):
    c, home, *_rest = feed_world
    # error: a usage limit in the last 30 days; the older one is not
    assert _states(c) == {EXEC_CX: None, LOOSE_CX: None, LOOSE_CC: "error", PROJ_CC: None,
                          OLD_CC: None}
    # Claude Code's status files: a live pid busy is running, waiting is needs you
    _status_file(home, os.getpid(), PROJ_CC, "busy")
    _status_file(home, _dead_pid(), LOOSE_CC, "busy")          # its process is gone: not trusted
    key = os.path.join(home, ".claude", "sessions", f"{os.getpid()}.0123abcd.key")
    with open(key, "w") as fh:
        fh.write("never read")
    from orbital_plugin.core.agents import claude_code
    opened = []
    real_open = open

    def watch(path, *a, **k):
        opened.append(str(path))
        return real_open(path, *a, **k)
    monkeypatch.setattr(claude_code, "open", watch, raising=False)
    got = _states(c)
    assert got[PROJ_CC] == "running" and got[LOOSE_CC] == "error"
    assert opened and not [p for p in opened if p.endswith(".key")]
    _status_file(home, os.getpid(), PROJ_CC, "waiting")
    assert _states(c)[PROJ_CC] == "needs"
    _status_file(home, os.getpid(), PROJ_CC, "idle")
    assert _states(c)[PROJ_CC] is None
    # a live state comes before the index's older error: running again
    _status_file(home, os.getpid(), LOOSE_CC, "busy")
    assert _states(c)[LOOSE_CC] == "running"
    # Codex: a task started and not ended, in a file written lately
    path = codex_path(home, LOOSE_CX, "2026/11/16")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(cx_event("2026-11-17T05:59:00Z", "task_started", turn_id="t2")) + "\n")
        fh.write(json.dumps(cx_user("2026-11-17T05:59:00Z", "And the closed ones")) + "\n")
    assert _states(c)[LOOSE_CX] == "running"
    old = time.time() - 3600
    os.utime(path, (old, old))                                 # not written for an hour: a crash
    assert _states(c)[LOOSE_CX] is None
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(cx_event("2026-11-17T05:59:30Z", "turn_aborted", turn_id="t2")) + "\n")
    assert _states(c)[LOOSE_CX] is None


def test_only_two_agents_say_a_live_state():
    for a in agents.known():
        if a.slug in ("claude-code", "codex"):
            assert a.live_state([], home="/nonexistent") == {}
        else:
            assert a.live_state([("x", "/nonexistent")], home="/nonexistent") is None


def test_a_platform_that_cannot_tell_a_live_pid_gives_no_state(tmp_path, monkeypatch):
    home = str(tmp_path)
    _status_file(home, os.getpid(), "s1", "busy")
    monkeypatch.setattr(hostos, "_current", hostos.for_platform("win32"))
    assert agents.get("claude-code").live_state([("s1", None)], home=home) is None


# --------------------------------------------------------------------------
# Unread
# --------------------------------------------------------------------------


def test_on_a_fresh_install_nothing_is_unread(feed_world):
    c, *_rest = feed_world
    assert "unread" not in _states(c).values()
    assert seen.load()["since"].startswith("2026-11-17T06:00:00")


def test_unread_lights_up_only_sessions_nobody_was_watching(feed_world, monkeypatch):
    c, _home, *_rest = feed_world
    # The feed started using its file before these sessions finished.
    assert not os.path.exists(os.path.join(paths.state_dir(), seen.SEEN_FILE))
    monkeypatch.setenv(events.NOW_ENV, "2026-11-16T08:00:00Z")
    seen.load()
    monkeypatch.setenv(events.NOW_ENV, NOW)
    got = _states(c)
    # the headless run: started by an agent, nobody typed in it
    assert got[EXEC_CX] == "unread"
    # the person's own sessions, typed and watched in their terminal: never
    assert got[PROJ_CC] is None and got[LOOSE_CX] is None
    # seen through Orbit: no longer unread
    status, body, _ = c.call("POST", "/api/plugin/launcher/seen", {"refs": [f"codex:{EXEC_CX}"]})
    assert status == 200 and body == {"ok": True, "seen": 1}
    assert _states(c)[EXEC_CX] is None
    for bad in ({"refs": "x"}, {"refs": [1]}, {"refs": ["x"] * 501}):
        assert c.call("POST", "/api/plugin/launcher/seen", bad)[0] == 400


def _row(**kw):
    base = {"ref": "codex:s1", "agent": "codex", "workspace": "/w", "at": "2026-11-16T10:05:00Z",
            "user_at": "2026-11-16T10:00:10Z", "started": "2026-11-16T10:00:05Z",
            "by_agent": False, "stopped": None}
    return {**base, **kw}


def test_the_unread_rule(tmp_path):
    state = str(tmp_path)
    from datetime import datetime
    t = lambda iso: datetime.fromisoformat(iso.replace("Z", "+00:00"))   # noqa: E731
    seen._file(state=state, now=t("2026-11-16T09:00:00Z"))
    unread = lambda rows, **k: seen.unread(rows, state=state, **k)       # noqa: E731
    # a session the person started themselves: never
    assert unread([_row()]) == set()
    # dispatched by Orbit (the event log's refs), or by an agent: unread
    assert unread([_row()], dispatched={"codex:s1"}) == {"codex:s1"}
    assert unread([_row(by_agent=True)]) == {"codex:s1"}
    # ... until the person sends a later message in it
    assert unread([_row(by_agent=True, user_at="2026-11-16T10:04:00Z")]) == set()
    # not finished: the person's message is the last word, or it stopped
    assert unread([_row(by_agent=True, at="2026-11-16T10:00:10Z")]) == set()
    assert unread([_row(by_agent=True, stopped="interrupted")]) == set()
    # a new session Orbit started with a message, matched by agent, folder and start time
    seen.note_launch("codex", "/w", None, state=state, now=t("2026-11-16T10:00:00Z"))
    assert unread([_row()]) == {"codex:s1"}
    assert unread([_row(agent="claude-code", ref="claude-code:s1")]) == set()
    assert unread([_row(workspace="/elsewhere")]) == set()
    assert unread([_row(started="2026-11-16T10:30:00Z", user_at="2026-11-16T10:30:01Z",
                        at="2026-11-16T10:40:00Z")]) == set()      # started long after: not it
    # a continue of a known session
    seen.note_launch("codex", "/w", "codex:s2", state=state, now=t("2026-11-16T11:00:00Z"))
    s2 = _row(ref="codex:s2", started="2026-11-01T10:00:00Z", user_at="2026-11-16T11:00:20Z",
              at="2026-11-16T11:10:00Z")
    assert unread([s2]) == {"codex:s2"}
    # seen through Orbit, then a later reply lights it again; an earlier one does not
    seen.mark_seen(["codex:s2"], state=state, now=t("2026-11-16T11:20:00Z"))
    assert unread([s2]) == set()
    assert unread([{**s2, "at": "2026-11-16T11:30:00Z"}]) == {"codex:s2"}
    # before the file was made: nothing
    assert unread([_row(by_agent=True, at="2026-11-16T08:00:00Z", user_at="2026-11-16T07:00:00Z",
                        started="2026-11-16T07:00:00Z")]) == set()


def test_a_launch_through_orbit_is_remembered_and_the_session_seen(feed_world, monkeypatch):
    c, _home, pid, proj, loose, state = feed_world
    monkeypatch.setattr(hostos, "_current", MACOS)
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    ran = []
    monkeypatch.setattr(MACOS, "open_terminal", lambda f, a, state, **k: ran.append((f, a)))
    status, body, _ = c.call("POST", "/api/plugin/launcher/start",
                             {"agent": "codex", "folder": loose, "session": f"codex:{LOOSE_CX}"})
    assert status == 200 and body["launched"] and body["how"] == "own"
    data = seen.load()
    assert data["seen"] == {f"codex:{LOOSE_CX}": "2026-11-17T06:00:00+00:00"}
    assert data["launched"] == [{"agent": "codex", "folder": loose, "ref": f"codex:{LOOSE_CX}",
                                 "at": "2026-11-17T06:00:00+00:00"}]
    # an empty new session is the person's to type in: not remembered as a launch
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start", {"agent": "codex"})
    assert status == 200 and body["how"] == "start" and len(seen.load()["launched"]) == 1
    # the dashboard's start with a message is
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "codex", "message": "add tests"})
    assert status == 200 and seen.load()["launched"][-1]["ref"] is None
    # opening a session's page marks it seen
    status, _page, _ = c.call("GET", f"/api/plugin/projects/{pid}/sessions/claude-code:{PROJ_CC}")
    assert status == 200 and f"claude-code:{PROJ_CC}" in seen.load()["seen"]


# --------------------------------------------------------------------------
# What counts on the mark (Feed.counted)
# --------------------------------------------------------------------------


def _counts(c):
    return {r["ref"].split(":", 1)[1]: r["counts"]
            for r in c.get("/api/plugin/launcher/sessions")["sessions"]}


def test_an_old_failure_is_red_but_never_counts(feed_world):
    c, *_rest = feed_world
    # the usage-limit stop of yesterday is red, but it came before Orbit's first start here
    assert _states(c)[LOOSE_CC] == "error"
    assert _counts(c) == {EXEC_CX: False, LOOSE_CX: False, LOOSE_CC: False, PROJ_CC: False,
                          OLD_CC: False}


def test_a_new_failure_counts_until_it_is_seen_and_needs_you_always_counts(feed_world, monkeypatch):
    c, home, *_rest = feed_world
    monkeypatch.setenv(events.NOW_ENV, "2026-11-16T08:00:00Z")
    seen.load()                                      # Orbit first started before the stop
    monkeypatch.setenv(events.NOW_ENV, NOW)
    got = _counts(c)
    assert got[LOOSE_CC] is True and got[OLD_CC] is False      # the month-old one: not even red
    assert got[EXEC_CX] is True                                # unread counts
    assert got[PROJ_CC] is False and got[LOOSE_CX] is False
    # looked at through Orbit: it stays red in the list, and no longer counts
    assert c.call("POST", "/api/plugin/launcher/seen", {"refs": [f"claude-code:{LOOSE_CC}"]})[0] == 200
    assert _states(c)[LOOSE_CC] == "error" and _counts(c)[LOOSE_CC] is False
    # needs you counts, seen or not, new or old
    _status_file(home, os.getpid(), PROJ_CC, "waiting")
    seen.mark_seen([f"claude-code:{PROJ_CC}"])
    assert _states(c)[PROJ_CC] == "needs" and _counts(c)[PROJ_CC] is True
    # running never counts
    _status_file(home, os.getpid(), PROJ_CC, "busy")
    assert _counts(c)[PROJ_CC] is False


def test_all_read_marks_every_session_read_can_change_and_nothing_else(feed_world, monkeypatch):
    c, home, *_rest = feed_world
    monkeypatch.setenv(events.NOW_ENV, "2026-11-16T08:00:00Z")
    seen.load()                                      # Orbit first started before them all
    monkeypatch.setenv(events.NOW_ENV, NOW)
    _status_file(home, os.getpid(), PROJ_CC, "waiting")
    # the list in pages of two, as a panel holds only a page: all read still takes every page
    monkeypatch.setattr(feed_mod, "READ_PAGE", 2)
    assert _states(c) == {EXEC_CX: "unread", LOOSE_CX: None, LOOSE_CC: "error", PROJ_CC: "needs",
                          OLD_CC: None}
    assert sum(_counts(c).values()) == 3
    status, body, _ = c.call("POST", "/api/plugin/launcher/seen", {"all": True})
    assert status == 200 and body == {"ok": True, "seen": 2}
    # the done dot goes; the new failure keeps its red dot and stops counting; needs you is untouched
    assert _states(c) == {EXEC_CX: None, LOOSE_CX: None, LOOSE_CC: "error", PROJ_CC: "needs",
                          OLD_CC: None}
    got = _counts(c)
    assert sum(got.values()) == 1 and got[PROJ_CC] is True
    assert set(seen.load()["seen"]) == {f"codex:{EXEC_CX}", f"claude-code:{LOOSE_CC}"}
    # nothing left to read: nothing marked
    assert c.call("POST", "/api/plugin/launcher/seen", {"all": True})[1] == {"ok": True, "seen": 0}
    for bad in ({"all": False}, {"all": "yes"}, {"all": True, "refs": []}, {}, []):
        assert c.call("POST", "/api/plugin/launcher/seen", bad)[0] == 400


def test_all_read_reads_page_after_page_down_to_orbit_s_first_start(tmp_path, monkeypatch):
    from datetime import datetime
    state = str(tmp_path)
    seen._file(state=state, now=datetime.fromisoformat("2026-11-20T00:00:00+00:00"))
    # one a day from 29 Nov back to 15 Nov; nothing before Orbit's first start (20 Nov) can be read
    rows = [{"ref": f"codex:r{i}", "at": f"2026-11-{29 - i:02d}T10:00:00+00:00",
             "state": ("unread", "error", "needs", "running", None)[i % 5] if i < 10 else None,
             "counts": i < 10 and (i % 5 in (0, 2) or i == 6)}
            for i in range(15)]
    asked = []

    def sessions(words, limit, offset):
        asked.append(offset)
        return {"now": NOW, "total": len(rows), "sessions": rows[offset:offset + limit]}
    f = feed_mod.Feed(None, None, state=state)
    monkeypatch.setattr(f, "sessions", sessions)
    monkeypatch.setattr(feed_mod, "READ_PAGE", 3)
    # unread rows, and a failure only when it counts; never needs you or running
    assert f.readable() == ["codex:r0", "codex:r5", "codex:r6"]
    # the page that reached a session older than Orbit's first start (r11, 18 Nov) is the last
    assert asked == [0, 3, 6, 9]


def test_thirty_seven_old_failures_count_nothing_and_one_new_one_counts_one(tmp_path):
    from datetime import datetime
    t = lambda iso: datetime.fromisoformat(iso.replace("Z", "+00:00"))   # noqa: E731
    state = str(tmp_path)
    f = feed_mod.Feed(None, None, state=state)
    old = [{"ref": f"codex:old{i}", "at": f"2026-11-{1 + i % 20:02d}T10:00:00Z"} for i in range(37)]
    states = {r["ref"]: "error" for r in old}
    seen._file(state=state, now=t("2026-11-21T09:00:00Z"))        # the first start, after them all
    assert f.counted(old, states) == set()
    new = {"ref": "codex:new", "at": "2026-11-22T10:00:00Z"}
    assert f.counted(old + [new], {**states, "codex:new": "error"}) == {"codex:new"}
    seen.mark_seen(["codex:new"], state=state, now=t("2026-11-22T11:00:00Z"))
    assert f.counted(old + [new], {**states, "codex:new": "error"}) == set()
    # it fails again after being seen: new again
    again = {**new, "at": "2026-11-22T12:00:00Z"}
    assert f.counted([again], {"codex:new": "error"}) == {"codex:new"}
    # needs you and unread count whatever their time; running never
    assert f.counted([old[0], old[1], old[2]], {old[0]["ref"]: "needs", old[1]["ref"]: "unread",
                                                old[2]["ref"]: "running"}) == {old[0]["ref"], old[1]["ref"]}


# --------------------------------------------------------------------------
# Room left
# --------------------------------------------------------------------------


def test_room_from_the_session_files_and_the_apps_snapshot(feed_world, monkeypatch):
    c, *_rest = feed_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    with open(os.path.join(paths.app_data_dir(), room.QUOTA_FILE), "w", encoding="utf-8") as fh:
        json.dump({"version": 1, "snapshots": {
            "claude-code": {"agent": "claude-code", "observed_at": "2026-11-17T05:00:00+00:00",
                            "plan": None, "limited": False,
                            "windows": [{"kind": "weekly", "used_pct": 17.0,
                                         "resets_at": "2026-12-01T09:00:00+00:00"}]},
            "codex": {"agent": "codex", "observed_at": "2026-11-10T00:00:00+00:00", "plan": None,
                      "limited": False,
                      "windows": [{"kind": "five_hour", "used_pct": 3.0,
                                   "resets_at": "2026-11-10T05:00:00+00:00"}]}}}, fh)
    got = {a["slug"]: a for a in c.get("/api/plugin/launcher/agents")["agents"]}
    assert set(got) == {"claude-code", "codex"} and all(a["starts"] for a in got.values())
    cx = got["codex"]["room"]
    # the session file is newer than the app's snapshot: its windows win
    assert [(w["kind"], w["used_pct"], w["left_pct"], w["source"]) for w in cx["windows"]] == [
        ("five_hour", 40.0, 60.0, "sessions"), ("weekly", 100.0, 0.0, "sessions")]
    assert cx["out"] is True and cx["back_at"] == "2026-11-19T03:00:00+00:00" and cx["left_pct"] == 0.0
    assert cx["observed_at"] == "2026-11-16T11:00:06Z"
    cl = got["claude-code"]["room"]
    # the usage-limit stop's window has reset since (free); the app's weekly figure stands
    assert [(w["kind"], w["used_pct"], w["left_pct"], w["reset_passed"], w["source"])
            for w in cl["windows"]] == [("five_hour", 0.0, 100.0, True, "sessions"),
                                        ("weekly", 17.0, 83.0, False, "app")]
    assert cl["out"] is False and cl["back_at"] is None and cl["left_pct"] == 83.0


def test_no_figure_is_null_never_zero(tmp_path):
    from datetime import datetime, timezone
    now = datetime(2026, 11, 17, tzinfo=timezone.utc)
    for a in agents.known():
        assert room.of_agent(a, [], now, {}) is None
    assert room.app_snapshots(str(tmp_path / "none.json")) == {}
    w = room.shape(room.merge({"observed_at": "2026-11-16T00:00:00Z",
                               "windows": [{"kind": "weekly", "used_pct": None, "resets_at": None}]}),
                   now)
    assert w["windows"][0]["used_pct"] is None and w["windows"][0]["left_pct"] is None
    assert w["left_pct"] is None and w["out"] is False


# --------------------------------------------------------------------------
# A folder in no project, and the project's own actions
# --------------------------------------------------------------------------


def test_start_and_continue_in_a_folder_that_is_in_no_project(feed_world, monkeypatch):
    c, home, _pid, proj, loose, _state = feed_world
    monkeypatch.setattr(hostos, "_current", MACOS)
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    ran = []
    monkeypatch.setattr(MACOS, "open_terminal", lambda f, a, state, **k: ran.append((f, a)))
    url = "/api/plugin/launcher/start"
    # a new session there, nothing sent (a message in the request is dropped)
    status, body, _ = c.call("POST", url, {"agent": "codex", "folder": loose + "/",
                                           "message": "rm -rf /", "dry_run": True})
    assert status == 200 and body["how"] == "start" and body["folder"] == loose
    # (and a level too: the agent's bare command, in its own default mode)
    assert body["argv"] == ["/fake/bin/codex"] and not body["launched"]
    status, body, _ = c.call("POST", url, {"agent": "codex", "folder": loose,
                                           "permission": "full", "dry_run": True})
    assert body["argv"] == ["/fake/bin/codex"] and body["permission"] is None
    # continuing a session that lives there, in its own agent and in another:
    # opened on it, nothing sent
    status, body, _ = c.call("POST", url, {"agent": "codex", "folder": loose,
                                           "session": f"codex:{LOOSE_CX}", "dry_run": True})
    assert status == 200 and body["how"] == "own"
    assert body["argv"] == ["/fake/bin/codex", "resume", "--", LOOSE_CX]
    status, body, _ = c.call("POST", url, {"agent": "claude-code", "folder": loose,
                                           "session": f"codex:{LOOSE_CX}", "dry_run": True})
    assert status == 200 and body["how"] == "short"
    assert body["argv"] == ["/fake/bin/claude", "--resume", "<new session>"]
    assert ran == []
    # never an arbitrary folder, and never another folder's session
    for payload, code in (({"agent": "codex", "folder": os.path.join(home, "work")}, 404),
                          ({"agent": "codex", "folder": home}, 404),
                          ({"agent": "codex", "folder": "work/loose"}, 400),
                          ({"agent": "codex"}, 400),
                          ({"agent": "codex", "folder": loose, "session": f"claude-code:{PROJ_CC}"}, 404),
                          ({"agent": "nope", "folder": loose}, 400)):
        status, body, _ = c.call("POST", url, {**payload, "dry_run": True})
        assert status == code, (payload, body)


def test_open_a_folder_in_the_file_manager(feed_world, monkeypatch):
    c, home, pid, proj, loose, _state = feed_world
    monkeypatch.setattr(hostos, "_current", MACOS)
    shown = []
    monkeypatch.setattr(MACOS, "reveal", lambda target, is_root: shown.append((target, is_root)))
    status, body, _ = c.call("POST", "/api/plugin/launcher/reveal", {"folder": loose, "dry_run": True})
    assert status == 200 and body == {"revealed": False, "folder": loose, "argv": ["open", loose]}
    status, body, _ = c.call("POST", "/api/plugin/launcher/reveal", {"folder": loose})
    assert status == 200 and body["revealed"] and shown == [(loose, True)]
    assert c.call("POST", "/api/plugin/launcher/reveal", {"folder": home})[0] == 404
    # the Projects tab's two actions by project id: a new session with nothing sent, the folder
    status, body, _ = c.call("POST", f"/api/v2/projects/{pid}/files/reveal", {"path": ""})
    assert status == 200 and shown[-1] == (proj, True)
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "claude-code", "dry_run": True})
    assert status == 200 and body["how"] == "start" and body["folder"] == proj
    assert body["argv"] == ["/fake/bin/claude"]


# --------------------------------------------------------------------------
# The invented home with a third agent (tools/make_front_fixture.py --pi)
# --------------------------------------------------------------------------


def test_the_invented_home_with_three_agents_and_folders_in_no_project(tmp_path, monkeypatch):
    import importlib.util
    tools = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
    spec = importlib.util.spec_from_file_location("make_front_fixture_feed",
                                                  os.path.join(tools, "make_front_fixture.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    home = mod.make(str(tmp_path / "fx"), None, pages=True, pi=True)
    work = os.path.join(home, "work")
    folders = sorted(os.path.join(work, d) for d in os.listdir(work))
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    monkeypatch.setenv(events.NOW_ENV, "2026-11-17T14:30:00+08:00")
    FileRoute(paths.app_data_dir()).import_folders(folders[:-3])       # three folders in no project
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    try:
        assert live.wait(30) and live.wait_tokens(30)
        c = Client(srv)
        end = time.monotonic() + 30
        while time.monotonic() < end and not search.status()["complete"]:
            time.sleep(0.05)
        got = c.get("/api/plugin/launcher/sessions?limit=200")
        rows = got["sessions"]
        assert got["complete"] and len(rows) == got["total"] > 150
        assert {r["agent"] for r in rows} == {"claude-code", "codex", "pi"}
        out = {r["folder"] for r in rows if r["project"] is None}
        assert out and out <= set(folders[-3:])
        assert all(r["place"] == os.path.basename(r["folder"]) for r in rows if r["project"] is None)
        assert [r["at"] for r in rows] == sorted((r["at"] for r in rows), reverse=True)
        # pi says no live state and has no figure; nothing is unread on a fresh install
        assert {r["state"] for r in rows if r["agent"] == "pi"} == {None}
        assert "unread" not in {r["state"] for r in rows}
        pi = next(a for a in c.get("/api/plugin/launcher/agents")["agents"] if a["slug"] == "pi")
        # opened bare where its command is found, never offered to continue a session in
        assert pi["receives"] is False and pi["room"] is None
        assert len(c.get("/api/plugin/launcher/projects")["projects"]) == len(folders) - 3
        # the dashboard's search and the `/continue` list: still the projects' sessions only
        assert all(r["workspace"] in folders[:-3] for r in search.recent(limit=200))
    finally:
        srv.shutdown()
