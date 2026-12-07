# SPDX-License-Identifier: GPL-3.0-or-later
"""The launcher's lists catch up after a send (host.py, ``LiveHistory.
look_soon``): the lists are read from the search index, which the host
refreshed only on its own schedule, so a task sent from the launcher was
not in ``GET /api/plugin/launcher/sessions`` for minutes (seen live on
2026-11-30). Now a start or a send asks for a look a few seconds later and
again a little later, and the panel opening (its fresh read of the agents)
asks for one now; each look re-reads what changed and refreshes the index
at once. No list request waits on it; one look at a time; no thread runs
while nothing waits.

A stand-in agent (a small process, no real agent) writes its session file
two seconds after it is launched and says it is busy while it works."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time

import pytest

from orbital_plugin import app as plugin_app
from orbital_plugin.core import agents, hostos, live as live_mod, paths, search
from orbital_plugin.dashboard import start as start_mod
from test_dash_pages import cc, cc_path
from test_front import _write
from test_server import Client

OLD_ID = "77777777-0000-4000-8000-000000000001"
NEW_ID = "77777777-0000-4000-8000-000000000002"

# The stand-in: after two seconds its session file (the person's words and a
# first reply), and its status file saying busy with its own pid, as Claude
# Code keeps them; busy for ``busy`` seconds, then idle, and gone.
STAND_IN = r"""
import json, os, sys, time
home, folder, sid, busy = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
time.sleep(2.0)
status = os.path.join(home, ".claude", "sessions", f"{os.getpid()}.json")
os.makedirs(os.path.dirname(status), exist_ok=True)
with open(status, "w") as fh:
    json.dump({"pid": os.getpid(), "sessionId": sid, "cwd": folder, "status": "busy"}, fh)
path = os.path.join(home, ".claude", "projects", "-" + folder.strip("/").replace("/", "-"),
                    sid + ".jsonl")
os.makedirs(os.path.dirname(path), exist_ok=True)
base = {"sessionId": sid, "cwd": folder, "entrypoint": "cli"}
with open(path, "w") as fh:
    fh.write(json.dumps({**base, "type": "user", "timestamp": "2026-11-30T10:00:00Z",
                         "message": {"role": "user", "content": "Write the invented release notes"}}) + "\n")
    fh.write(json.dumps({**base, "type": "assistant", "timestamp": "2026-11-30T10:00:03Z",
                         "message": {"id": "m1", "role": "assistant", "model": "stand-in",
                                     "content": [{"type": "text", "text": "Writing the notes now."}],
                                     "usage": {"input_tokens": 1, "output_tokens": 1}}}) + "\n")
time.sleep(busy)
with open(status, "w") as fh:
    json.dump({"pid": os.getpid(), "sessionId": sid, "cwd": folder, "status": "idle"}, fh)
"""


@pytest.fixture
def host_world(tmp_path, monkeypatch):
    """``(client, live, home, folder, spawned)``: a scratch home with one
    Claude Code session in a folder in no project, the host's routes on it
    with its index built; a terminal that runs the stand-in instead of the
    command it is given."""
    home = str(tmp_path / "home")
    loose = os.path.join(home, "work", "loose")
    os.makedirs(loose)
    _write(cc_path(home, loose, OLD_ID), [
        cc(OLD_ID, loose, "2026-11-29T10:00:00Z", "user", text="Plan the invented trip"),
        cc(OLD_ID, loose, "2026-11-29T10:00:09Z", "assistant", text="The plan is ready.")])
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd, path=None: f"/fake/bin/{cmd}")
    cc_adapter = agents.get("claude-code")
    monkeypatch.setattr(type(cc_adapter), "find_command", lambda self: "/fake/bin/claude")
    script = tmp_path / "stand_in.py"
    script.write_text(STAND_IN)
    spawned: list = []
    host = hostos.current()

    def open_terminal(folder, argv, state=None, **kw):
        spawned.append(subprocess.Popen(
            [sys.executable, "-I", str(script), home, folder, NEW_ID, "6"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        return "terminal"
    monkeypatch.setattr(host, "opens_terminal", True)
    monkeypatch.setattr(host, "open_terminal", open_terminal)
    monkeypatch.setattr(host, "terminal_app_id", lambda t: "com.apple.Terminal")
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    state = paths.state_dir()
    try:
        assert live.wait(30) and live.wait_tokens(30)
        end = time.monotonic() + 30
        while time.monotonic() < end and not (search.status(state)["complete"]
                                              and search.status(state)["sessions"] == 1):
            time.sleep(0.05)
        assert search.status(state)["sessions"] == 1
        yield Client(srv), live, home, loose, spawned
    finally:
        srv.shutdown()
        for p in spawned:
            p.kill()
            p.wait()


def _rows(c) -> dict:
    return {r["ref"]: r for r in c.get("/api/plugin/launcher/sessions?limit=50")["sessions"]}


def test_a_sent_task_is_in_the_list_within_seconds_and_running(host_world):
    c, live, _home, loose, spawned = host_world
    ref = f"claude-code:{NEW_ID}"
    sent_at = time.monotonic()
    status, body, _ = c.call("POST", "/api/plugin/launcher/new",
                             {"agent": "claude-code", "message": "Write the invented release notes"})
    assert status == 200 and body["launched"], body
    assert len(spawned) == 1
    # Only the list the panel reads, over and over: no fresh read, no refresh.
    seen_at, row = None, None
    while time.monotonic() - sent_at < 10:
        row = _rows(c).get(ref)
        if row is not None:
            seen_at = time.monotonic() - sent_at
            break
        time.sleep(0.25)
    assert row is not None, "the sent task's row never reached the list"
    assert seen_at < 10 and seen_at >= 2         # its file appears only after two seconds
    # The stand-in says it is busy: the row says running.
    assert row["state"] == "running", row
    # No project: it ran in the home folder, where a terminal opens.
    assert row["folder"] == os.path.normpath(_home) and row["reply"] == "Writing the notes now."
    # Once the stand-in is idle and gone, the row is no longer running.
    spawned[0].wait(20)
    assert _rows(c)[ref]["state"] != "running"
    # No look waits, and none runs: the looking thread is gone.
    end = time.monotonic() + 15
    while time.monotonic() < end and live._looker is not None:
        time.sleep(0.1)
    assert live._looker is None and live._looks == []


def test_the_panel_opening_looks_again_now(host_world):
    c, live, home, loose, _spawned = host_world
    # A session started outside Orbit since the host's last read.
    other = "77777777-0000-4000-8000-000000000003"
    _write(cc_path(home, loose, other), [
        cc(other, loose, "2026-11-30T11:00:00Z", "user", text="Draft the invented changelog"),
        cc(other, loose, "2026-11-30T11:00:05Z", "assistant", text="Drafted.")])
    assert f"claude-code:{other}" not in _rows(c)
    t0 = time.monotonic()
    got = c.get("/api/plugin/launcher/agents?fresh=1")        # the panel opening
    assert "agents" in got
    while time.monotonic() - t0 < 10 and f"claude-code:{other}" not in _rows(c):
        time.sleep(0.1)
    assert f"claude-code:{other}" in _rows(c)


def test_looks_are_merged_bounded_and_one_at_a_time(monkeypatch):
    """``look_soon`` never waits, runs one look at a time, merges looks due
    together, keeps at most ``LOOKS_MAX`` waiting, and its thread ends when
    none waits."""
    lh = live_mod.LiveHistory.__new__(live_mod.LiveHistory)
    lh._looks, lh._looks_cv, lh._looker = [], threading.Condition(), None
    running, most, ran = [0], [0], []
    gate = threading.Lock()

    def look():
        with gate:
            running[0] += 1
            most[0] = max(most[0], running[0])
        time.sleep(0.2)
        ran.append(time.monotonic())
        with gate:
            running[0] -= 1
        return True
    lh.look = look
    t0 = time.monotonic()
    lh.look_soon((0.0, 0.3, 0.5, 2.0, 3.0, 4.0, 5.0))      # 0.3 and 0.5 merge into 0.0's
    lh.look_soon((0.0,))                                     # due with the first: merged
    assert time.monotonic() - t0 < 0.1                       # never waits
    assert len(lh._looks) <= live_mod.LOOKS_MAX
    end = time.monotonic() + 10
    while time.monotonic() < end and lh._looker is not None:
        time.sleep(0.05)
    assert lh._looker is None and lh._looks == []
    assert most[0] == 1 and 1 <= len(ran) <= live_mod.LOOKS_MAX
    # Asked again later: a thread again, then gone again.
    lh.look_soon((0.0,))
    end = time.monotonic() + 5
    while time.monotonic() < end and lh._looker is not None:
        time.sleep(0.05)
    assert lh._looker is None and len(ran) >= 2


def test_a_dry_run_asks_for_no_look(host_world, monkeypatch):
    c, live, _home, _loose, spawned = host_world
    asked = []
    monkeypatch.setattr(live, "look_soon", lambda delays: asked.append(delays))
    status, body, _ = c.call("POST", "/api/plugin/launcher/new",
                             {"agent": "claude-code", "message": "x y z", "dry_run": True})
    assert status == 200 and not body["launched"] and asked == [] and spawned == []
    status, body, _ = c.call("POST", "/api/plugin/launcher/new",
                             {"agent": "claude-code", "message": "Write it"})
    assert status == 200 and asked == [live_mod.LOOKS_AFTER_LAUNCH]


def test_nothing_runs_while_nothing_is_asked(host_world):
    _c, live, _home, _loose, _spawned = host_world
    # A host that was only read from has started no looking thread, and looked never.
    time.sleep(0.5)
    assert live._looker is None and live._looks == []
    assert json.dumps(live.last_look) == "null"
