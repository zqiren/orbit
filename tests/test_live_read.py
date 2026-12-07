# SPDX-License-Identifier: GPL-3.0-or-later
"""The first read in processes of its own, and the front page drawn while it
runs (core/firstread.py, dashboard/routes.py ``FrontPage.partial``):

* the read in processes ends exactly as the read in one process (caches,
  sessions, tokens, the complete page);
* the partial answers' figures never fall between answers or to the
  complete page; a session attached by the files it touched waits for the
  complete page; the visit is taken once, from the complete page;
* the token rule as far as it is certain, in any order of reading;
* a reading process ends with the window's process;
* the setup's quick folder list runs one at a time.
"""

from __future__ import annotations

import itertools
import json
import os
import random
import signal
import subprocess
import sys
import threading
import time

import pytest

from orbital_plugin.core import events, firstread, paths
from orbital_plugin.core.agents.claude_code import partial_claude, rollup_claude
from orbital_plugin.core.live import LiveHistory
from orbital_plugin.dashboard import front
from orbital_plugin.dashboard.routes import FrontPage
from test_front import _append, _write, cc_reply, cc_user, claude_session, home3  # noqa: F401


def _cache(state: str, rel: str, key: str) -> dict:
    with open(os.path.join(state, rel), encoding="utf-8") as fh:
        return json.load(fh)[key]


@pytest.fixture
def grown(home3, monkeypatch):
    """home3, with what makes the token rule and the placement order matter:
    a resumed session that copies a reply of an older one, a sub-agent's
    file, and a session run from the home folder that wrote alpha's files
    (placed by the files it touched, the analysis' second pass)."""
    home, route = home3
    alpha = os.path.join(home, "work", "alpha")
    old = "22222222-0000-4000-8000-000000000000"
    resumed = claude_session(home, alpha, "22222222-0000-4000-8000-0000000000a9", "2026-11-14T09:00:00Z",
                             [("m0a", 1, 100, 1000, 10), ("m9", 5, 0, 500, 5)], title="Alpha resumed")
    assert resumed
    sub = os.path.join(home, ".claude", "projects", "-" + alpha.strip("/").replace("/", "-"), old,
                       "subagents", "agent-s1.jsonl")
    _write(sub, [cc_reply(old, alpha, "2026-11-10T09:05:00Z", "msub", 1, 0, 300, 3, side=True)])
    sid = "22222222-0000-4000-8000-0000000000f1"
    path = os.path.join(home, ".claude", "projects", "-" + home.strip("/").replace("/", "-"), sid + ".jsonl")
    write = {"type": "assistant", "sessionId": sid, "cwd": home, "timestamp": "2026-11-15T10:00:01Z",
             "message": {"id": "mw", "role": "assistant", "model": "claude-test",
                         "content": [{"type": "tool_use", "id": "t1", "name": "Edit",
                                      "input": {"file_path": os.path.join(alpha, "src", "a.py"),
                                                "old_string": "a", "new_string": "b"}}],
                         "usage": {"input_tokens": 1, "output_tokens": 1}}}
    _write(path, [cc_user(sid, home, "2026-11-15T10:00:00Z", "Tidy the alpha module please")]
           + [dict(write, message=dict(write["message"], id=f"mw{i}")) for i in range(6)])
    return home, route


def _figures(data: dict) -> dict:
    out = {}
    for p in data["projects"]:
        for a, v in p["tokens"].items():
            out[("tokens", p["key"], a)] = v
        for a, v in p["sessions"].items():
            out[("sessions", p["key"], a)] = v
        for a, v in (p["growth"] or {}).items():
            out[("growth", p["key"], a)] = v
    for a, v in data["totals"]["tokens"].items():
        out[("total tokens", a)] = v
    for a, v in data["totals"]["sessions"].items():
        out[("total sessions", a)] = v
    for a in data["artifacts"]:
        for ag, n in a["agents"].items():
            out[("edits", a["path"], ag)] = n
    return out


def _complete(state: str, route, monkeypatch, *, inline: bool) -> tuple[dict, LiveHistory]:
    monkeypatch.setenv(paths.STATE_ENV, state)
    if inline:
        monkeypatch.setenv(firstread.DISABLE_ENV, "1")
    else:
        monkeypatch.delenv(firstread.DISABLE_ENV, raising=False)
    live = LiveHistory()
    live.start()
    assert live.wait(60) and live.wait_tokens(60)
    return FrontPage(live, state=state).data(route), live


def test_the_read_in_processes_ends_as_the_read_in_one(grown, tmp_path, monkeypatch):
    _home, route = grown
    one, l1 = _complete(str(tmp_path / "one"), route, monkeypatch, inline=True)
    many, l2 = _complete(str(tmp_path / "many"), route, monkeypatch, inline=False)
    assert l1._first is None and l2._first is not None and l2._first.workers >= 1
    assert many == one
    for rel, key in (("history/sessions-cache.json", "entries"), ("tokens/tokens-cache.json", "files")):
        assert _cache(str(tmp_path / "many"), rel, key) == _cache(str(tmp_path / "one"), rel, key)
    # the second launch, from those caches: nothing to read, the same page
    again, l3 = _complete(str(tmp_path / "many"), route, monkeypatch, inline=False)
    assert l3._first.workers == 0 and again["projects"] == one["projects"]


def test_partial_answers_only_grow_and_end_as_the_complete_page(grown, tmp_path, monkeypatch):
    _home, route = grown
    want, _l = _complete(str(tmp_path / "inline"), route, monkeypatch, inline=True)
    state = str(tmp_path / "live")
    monkeypatch.setenv(paths.STATE_ENV, state)
    monkeypatch.delenv(firstread.DISABLE_ENV, raising=False)
    monkeypatch.setenv("ORBITAL_PLUGIN_READ_DELAY", "0.08")
    monkeypatch.setattr(firstread, "MAX_WORKERS", 2)
    live = LiveHistory()
    page = FrontPage(live, state=state)
    answers = []
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        got = page.data(route, artifacts=True)
        answers.append(got)
        if got["status"] == "ready":
            break
        time.sleep(0.02)
    final = answers[-1]
    partials = [a["partial"] for a in answers if a.get("partial")]
    assert final["status"] == "ready" and len(partials) >= 5
    assert final == want                      # the complete page is today's, unchanged
    sizes = {k for p in partials for k in _figures(p)}
    assert any(_figures(p) != _figures(partials[0]) for p in partials)   # it did grow
    for before, after in itertools.pairwise(partials + [final]):
        b, a = _figures(before), _figures(after)
        fell = {k: (v, a.get(k, 0)) for k, v in b.items() if a.get(k, 0) < v}
        assert not fell, fell
    assert sizes
    for p in partials:
        assert p["status"] == "partial" and p["sessions"] == []
    # the session run from the home folder is attached by the files it touched:
    # held back until the complete page
    alpha = next(p for p in final["projects"] if p["name"] == "alpha")
    assert alpha["sessions"]["claude-code"] == 5
    assert max(next(p for p in x["projects"] if p["name"] == "alpha")["sessions"]["claude-code"]
               for x in partials) == 4
    # one visit, from the complete page
    page.data(route)
    visits = [e for e in events.read(state) if e.get("event") == "visit"]
    assert len(visits) == 1 and visits[0]["projects"] == front.snapshot(final)
    # the files only when the Tree asks
    live2 = LiveHistory(state=str(tmp_path / "x"))
    assert FrontPage(live2, state=str(tmp_path / "x")).partial(route.projects(), set(), False) \
        == {"status": "scanning"}


def test_a_window_closed_mid_read_starts_from_what_was_read(grown, tmp_path, monkeypatch):
    _home, route = grown
    state = str(tmp_path / "cut")
    monkeypatch.setenv(paths.STATE_ENV, state)
    monkeypatch.setattr(firstread, "MAX_WORKERS", 1)
    monkeypatch.setattr("orbital_plugin.core.live.CHECKPOINT_SECONDS", 0.0)
    monkeypatch.setattr("orbital_plugin.core.tokens.CHECKPOINT_SECONDS", 0.0)
    # the window's process, closed once a few files are read
    code = ("import os, time\n"
            "from orbital_plugin.core import live, tokens\n"
            "live.CHECKPOINT_SECONDS = tokens.CHECKPOINT_SECONDS = 0.0\n"
            "from orbital_plugin.core import firstread\n"
            "firstread.MAX_WORKERS = 1\n"
            "lh = live.LiveHistory(); lh.start()\n"
            "while lh._first is None or lh._first.snapshot()[0] < 4: time.sleep(0.01)\n"
            "print('cut', flush=True)\n"
            "os.kill(os.getpid(), 9)\n")
    env = dict(os.environ, ORBITAL_PLUGIN_READ_DELAY="0.15")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
    assert "cut" in out.stdout
    live = LiveHistory()
    live.start()
    assert live._first.started.wait(10)
    known = len(live._first.snapshot()[1])
    assert known >= 1                          # the picture starts from what was read
    assert live.wait(60) and live.wait_tokens(60)
    full = FrontPage(live, state=state).data(route)
    want, _l = _complete(str(tmp_path / "clean"), route, monkeypatch, inline=True)
    assert full["projects"] == want["projects"] and full["totals"] == want["totals"]


def _claude_world():
    """Invented token entries: copies inside one folder, sub-agents, an
    orphan sub-agent (its session's file is gone), a file with no usage."""
    e = {}
    def f(path, first_at, ids, parent=None):
        e[path] = {"agent": "claude-code", "ids": ids, "first_at": first_at, "parent": parent}
    f("/p/A/s1.jsonl", "2026-01-01T00:00:00Z", {"a": 10, "b": 5})
    f("/p/A/s2.jsonl", "2026-01-02T00:00:00Z", {"a": 10, "b": 5, "c": 7})        # resumed: copies a and b
    f("/p/A/s3.jsonl", "2026-01-02T00:00:00Z", {"b": 5, "d": 1})                 # same time: path decides
    f("/p/A/s1/subagents/x.jsonl", "2026-01-01T00:10:00Z", {"s": 3}, "/p/A/s1.jsonl")
    f("/p/A/gone/subagents/y.jsonl", "2026-01-01T00:20:00Z", {"g": 2}, "/p/A/gone.jsonl")
    f("/p/B/t1.jsonl", "2025-12-01T00:00:00Z", {"e": 4})
    f("/p/B/t2.jsonl", None, {})
    return e


def test_the_claude_rule_as_far_as_it_is_certain_only_grows():
    files = _claude_world()
    want = rollup_claude(files)
    rng = random.Random(7)
    for _ in range(200):
        order = list(files)
        rng.shuffle(order)
        prev: dict = {}
        for i in range(len(order) + 1):
            read = {p: files[p] for p in order[:i]}
            pending = {p: {"key": files[p]["first_at"], "parent": files[p]["parent"]} for p in order[i:]}
            got = partial_claude(read, pending)
            for s, v in got.items():
                assert s in want and (v or 0) <= (want[s] or 0), (s, v, want[s])
                assert (v or 0) >= (prev.get(s) or 0)
            prev = got
        assert prev == want


def test_token_order_keeps_each_folder_in_its_order_and_paces_them_together():
    class R:
        def order_key(self, p): return None
        def group(self, p, parent): return os.path.dirname(parent or p)

    class St:
        def __init__(self, n): self.st_size = n

    r = R()
    stale = [("claude-code", r, f"/p/A/{i}.jsonl", None, St(100)) for i in range(6)] + \
            [("claude-code", r, f"/p/B/{i}.jsonl", None, St(300)) for i in range(2)]
    keys = {f"/p/A/{i}.jsonl": f"2026-01-0{9 - i}" for i in range(6)}
    keys.update({f"/p/B/{i}.jsonl": f"2026-02-0{i + 1}" for i in range(2)})
    got = [x[2] for x in firstread.token_order(stale, keys)]
    a = [p for p in got if "/A/" in p]
    assert a == sorted(a, key=lambda p: keys[p])          # oldest first inside a folder
    assert got.index("/p/B/0.jsonl") < got.index("/p/A/2.jsonl")   # B is not left to the end


def test_a_reading_process_ends_with_the_window(tmp_path):
    pids = tmp_path / "pids"
    code = ("import os, sys, time\n"
            "from orbital_plugin.core import firstread\n"
            "pool = firstread.Pool(2, lambda *a: None, lambda t: (False, None))\n"
            "pool.submit([firstread.Task(i, 'h', 'claude-code', '/nonexistent', None) for i in range(1000)])\n"
            "while len(pool.procs) < 2: time.sleep(0.01)\n"
            f"open({str(pids)!r}, 'w').write(' '.join(str(p.pid) for p in pool.procs))\n"
            "time.sleep(60)\n")
    env = dict(os.environ, ORBITAL_PLUGIN_READ_DELAY="0.2")
    p = subprocess.Popen([sys.executable, "-c", code], env=env)
    try:
        deadline = time.monotonic() + 20
        while not (pids.exists() and pids.read_text().strip()) and time.monotonic() < deadline:
            time.sleep(0.05)
        children = [int(x) for x in pids.read_text().split()]
        for c in children:
            os.kill(c, 0)                      # reading
    finally:
        p.send_signal(signal.SIGKILL)
        p.wait()
    deadline = time.monotonic() + 5
    alive = children
    while alive and time.monotonic() < deadline:
        alive = [c for c in alive if _alive(c)]
        time.sleep(0.05)
    assert alive == []


def _alive(pid: int) -> bool:
    try:
        os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_the_quick_folder_list_runs_one_at_a_time(monkeypatch):
    from orbital_plugin.setup import routes as setup_routes
    running, most = [0], [0]
    lock = threading.Lock()

    def slow(**_k):
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
        time.sleep(0.05)
        with lock:
            running[0] -= 1
        return []

    monkeypatch.setattr(setup_routes, "scan_importable_projects", slow)
    monkeypatch.setattr(setup_routes, "_warm", lambda home: None)
    q = setup_routes._QuickList()
    ts = [threading.Thread(target=q.get, args=("/nowhere", [])) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert most[0] == 1
