# SPDX-License-Identifier: GPL-3.0-or-later
"""The host (``host.py``): one long-lived process per state folder that the
dashboard window is a client of. Real host processes on scratch state; the
window itself is a stand-in (no native window opens in a test)."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest

from orbital_plugin import app as plugin_app
from orbital_plugin import cli
from orbital_plugin import host as orbit_host
from orbital_plugin.core import paths
from agent_side import PROGRAM, event, make_project


@pytest.fixture
def state():
    """The test's state folder; any host left in it is stopped afterwards,
    and none may be left running."""
    s = paths.state_dir()
    os.makedirs(s, exist_ok=True)
    yield s
    orbit_host.stop(state=s)
    assert not orbit_host.held(s)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A zombie of this process (the test started it) counts as gone.
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
        return done == 0
    except ChildProcessError:
        return True


def _wait(cond, seconds=10.0):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


class FakeWindow:
    """``app._serve_in_window`` as a test sees it: records the host and the
    page, checks the host serves, and closes at once."""

    def __init__(self, state):
        self.state = state
        self.opened = []

    def __call__(self, host, page, state):
        assert orbit_host.held(self.state, plugin_app.WINDOW_LOCK)   # held while open
        status, data = host.call("GET", "/api/plugin/front", timeout=30)
        assert status == 200 and data is not None
        self.opened.append((host.pid, page))
        return 0


# --------------------------------------------------------------------------
# The host outlives the window
# --------------------------------------------------------------------------


def test_the_host_outlives_the_window(state, monkeypatch, capsys):
    window = FakeWindow(state)
    monkeypatch.setattr(plugin_app, "_serve_in_window", window)
    assert cli.main(["view"]) == 0
    first = orbit_host.running(state)
    assert first is not None and first.current()
    assert window.opened == [(first.pid, "/setup?first=1")]     # nothing set up yet
    assert not orbit_host.held(state, plugin_app.WINDOW_LOCK)     # the window is gone
    # The next open uses the same host: no new process, no second first read.
    assert cli.main(["setup"]) == 0
    assert window.opened[-1] == (first.pid, "/setup")
    assert orbit_host.running(state).pid == first.pid
    info = json.load(open(os.path.join(state, "host.json")))
    assert info["pid"] == first.pid and info["token"] == first.token
    assert oct(os.stat(os.path.join(state, "host.json")).st_mode & 0o777) == "0o600"
    # Quit ends it and removes its file.
    assert cli.main(["quit"]) == 0
    assert "Orbit stopped." in capsys.readouterr().out
    assert _wait(lambda: not _pid_alive(first.pid))
    assert not os.path.exists(os.path.join(state, "host.json"))
    assert cli.main(["quit"]) == 0
    assert "Orbit is not running." in capsys.readouterr().out


def test_a_second_view_brings_the_open_window_to_the_front(state, capsys):
    host, _ = orbit_host.ensure_running(state)
    window = plugin_app.InstanceLock(state, plugin_app.WINDOW_LOCK)
    assert window.acquire()      # a window is open
    got = []
    poll = threading.Thread(target=lambda: got.append(
        host.call("GET", "/api/plugin/clients/window/next?timeout=20", timeout=30)))
    poll.start()
    try:
        assert _wait(lambda: host.call("GET", "/api/plugin/host")[1]["clients"]["window"] == 1)
        assert cli.main(["setup"]) == 0
        assert "Orbit is already open." in capsys.readouterr().out
        poll.join(10)
        assert got == [(200, {"do": "front", "page": "/setup"})]
    finally:
        window.release()


def test_browser_prints_the_running_host_s_address(state, capsys):
    host, _ = orbit_host.ensure_running(state)
    assert cli.main(["setup", "--browser"]) == 0
    assert capsys.readouterr().out.strip() == host.url("/setup")


def test_browser_serves_in_the_foreground_when_nothing_runs(state):
    env = dict(os.environ)
    proc = subprocess.Popen([sys.executable, "-m", "orbital_plugin.cli", "view", "--browser"],
                            env=env, stdout=subprocess.PIPE, text=True)
    try:
        line = proc.stdout.readline().strip()
        assert line.startswith("http://127.0.0.1:") and "token=" in line
        host = orbit_host.running(state)
        assert host is not None and host.pid == proc.pid
    finally:
        proc.terminate()
        assert proc.wait(10) == 0
    assert not os.path.exists(os.path.join(state, "host.json"))


# --------------------------------------------------------------------------
# One host per state folder
# --------------------------------------------------------------------------


def test_one_host_per_state_folder(state, tmp_path):
    procs = [subprocess.Popen([sys.executable, "-m", "orbital_plugin.cli", "serve"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for _ in range(3)]
    try:
        assert _wait(lambda: orbit_host.running(state) is not None)
        # Two of the three find the lock taken and end.
        assert _wait(lambda: sum(p.poll() is None for p in procs) == 1)
        survivor = next(p for p in procs if p.poll() is None)
        assert orbit_host.running(state).pid == survivor.pid
        losers = [p for p in procs if p is not survivor]
        for p in losers:
            out, _err = p.communicate(timeout=5)
            assert p.returncode == 0 and "already running" in out
        # Another state folder has a host of its own.
        other = str(tmp_path / "other-state")
        env = {**os.environ, paths.STATE_ENV: other}
        second = subprocess.Popen([sys.executable, "-m", "orbital_plugin.cli", "serve"], env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            assert _wait(lambda: orbit_host.running(other) is not None)
            assert orbit_host.running(other).port != orbit_host.running(state).port
        finally:
            second.terminate()
            assert second.wait(10) == 0
        assert orbit_host.running(other) is None
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
                p.wait(10)


# --------------------------------------------------------------------------
# A stale instance file after a crash
# --------------------------------------------------------------------------


def test_a_stale_instance_file_after_a_crash(state, capsys):
    host, _ = orbit_host.ensure_running(state)
    os.kill(host.pid, signal.SIGKILL)
    assert _wait(lambda: not orbit_host.held(state))
    assert os.path.exists(os.path.join(state, "host.json"))      # left behind
    assert orbit_host.running(state) is None
    assert orbit_host.describe(state) == {"running": False}
    # A file naming a port nobody answers on, with a made-up token, too.
    orbit_host.write_instance(state, {"pid": 999999, "port": 1, "token": "x"})
    assert orbit_host.running(state) is None
    again, restarted = orbit_host.ensure_running(state)
    assert again.pid != host.pid and restarted is False
    assert json.load(open(os.path.join(state, "host.json")))["pid"] == again.pid


def test_a_host_that_holds_the_lock_and_does_not_answer_is_stopped_by_quit(state, capsys,
                                                                          monkeypatch):
    monkeypatch.setattr(orbit_host, "STOP_SECONDS", 0.5)
    # A stand-in for a hung host: holds the lock, writes its pid, answers nothing.
    code = ("import os, sys, time\n"
            "from orbital_plugin import host\n"
            "lock = host.InstanceLock(sys.argv[1]); assert lock.acquire()\n"
            "host.write_instance(sys.argv[1], {'pid': os.getpid(), 'port': 1, 'token': 'x'})\n"
            "print('ready', flush=True)\n"
            "time.sleep(60)\n")
    hung = subprocess.Popen([sys.executable, "-c", code, state], stdout=subprocess.PIPE, text=True)
    try:
        assert hung.stdout.readline().strip() == "ready"
        assert orbit_host.running(state) is None and orbit_host.held(state)
        assert cli.main(["quit"]) == 0
        assert "Orbit stopped." in capsys.readouterr().out
        assert hung.wait(10) == -signal.SIGTERM
    finally:
        if hung.poll() is None:
            hung.kill()
            hung.wait()


# --------------------------------------------------------------------------
# Upgrades
# --------------------------------------------------------------------------


def test_the_next_view_restarts_a_host_of_an_older_build(state, monkeypatch):
    old, _ = orbit_host.ensure_running(state)
    got = []
    poll = threading.Thread(target=lambda: got.append(
        old.call("GET", "/api/plugin/clients/window/next?timeout=20", timeout=30)))
    poll.start()      # a window attached to the old host
    assert _wait(lambda: old.call("GET", "/api/plugin/host")[1]["clients"]["window"] == 1)
    real = orbit_host.stamp()
    newer = {**real, "version": real["version"] + ".1"}
    monkeypatch.setattr(orbit_host, "stamp", lambda: newer)
    assert not old.current()
    assert orbit_host.describe(state)["current"] is False
    new, restarted = orbit_host.ensure_running(state)
    assert restarted and new.pid != old.pid and _wait(lambda: not _pid_alive(old.pid))
    poll.join(10)
    # the old window was told to close, and that another build takes over
    # (the launcher then starts again instead of quitting)
    assert got == [(200, {"do": "close", "restart": True})]


def test_the_stamp_follows_the_code_and_the_data_overrides(tmp_path, monkeypatch):
    pkg = tmp_path / "pkg"
    (pkg / "static").mkdir(parents=True)
    (pkg / "__pycache__").mkdir()
    (pkg / "a.py").write_text("x = 1\n")
    os.utime(pkg / "a.py", ns=(1_000_000_000, 1_000_000_000))
    (pkg / "static" / "b.py").write_text("")
    (pkg / "__pycache__" / "c.py").write_text("")
    assert orbit_host.code_mtime([str(pkg)]) == 1_000_000_000      # static/ and caches ignored
    os.utime(pkg / "a.py", ns=(2_000_000_000, 2_000_000_000))
    assert orbit_host.code_mtime([str(pkg)]) == 2_000_000_000
    # The real roots: this package and the vendored app.
    roots = orbit_host._code_roots()
    assert any(r.endswith("orbital_plugin") for r in roots) and any(r.endswith("agent_os") for r in roots)
    before = orbit_host.stamp()
    monkeypatch.setenv("ORBITAL_PLUGIN_NOW", "2026-01-01T00:00:00+00:00")
    assert orbit_host.stamp() != before


# --------------------------------------------------------------------------
# Hooks and the tool server never touch the host
# --------------------------------------------------------------------------


def test_hooks_and_the_tool_server_never_touch_the_host(state, tmp_path):
    """A host is "running" (the lock held, ``host.json`` naming a port that
    records every connection): a hook and the tool server run as their own
    processes, and neither connects, starts a host or waits for one."""
    lock = orbit_host.InstanceLock(state)
    assert lock.acquire()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    listener.settimeout(0.2)
    port = listener.getsockname()[1]
    orbit_host.write_instance(state, {"pid": os.getpid(), "port": port, "token": "t"})
    before = open(os.path.join(state, "host.json")).read()
    try:
        ws = make_project(str(tmp_path))
        t = time.perf_counter()
        for kind in ("start", "prompt", "stop"):
            out = subprocess.run([PROGRAM, "hook", "claude-code"],
                                 input=event(kind, ws, prompt="continue").encode(),
                                 capture_output=True, env=dict(os.environ), timeout=30)
            assert out.returncode == 0
        hooks_took = time.perf_counter() - t
        lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                  "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                             "clientInfo": {"name": "t", "version": "0"}}},
                 {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                 {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                  "params": {"name": "search", "arguments": {"query": "anything"}}}]
        mcp = subprocess.Popen([PROGRAM, "mcp", "claude-code"], cwd=ws, env=dict(os.environ),
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
        mcp.stdin.write("".join(json.dumps(m) + "\n" for m in lines))
        mcp.stdin.flush()
        ids = set()
        while 3 not in ids:          # the tool call answers in its own thread
            line = mcp.stdout.readline()
            assert line, "the tool server ended before answering"
            ids.add(json.loads(line).get("id"))
        mcp.stdin.close()
        assert mcp.wait(30) == 0 and ids >= {1, 2, 3}
        try:
            conn, _ = listener.accept()
            conn.close()
            raise AssertionError("an agent-side process connected to the host")
        except socket.timeout:
            pass
        assert open(os.path.join(state, "host.json")).read() == before   # no host started
        assert hooks_took < 3.0                                        # nobody waited for one
    finally:
        listener.close()
        lock.release()
        orbit_host.remove_instance(state)


def test_the_agent_side_never_imports_the_host():
    code = ("import sys, json\n"
            "import orbital_plugin.cli, orbital_plugin.hooks, orbital_plugin.mcp_server\n"
            "print(json.dumps(sorted(m for m in sys.modules if m.startswith("
            "('orbital_plugin.host', 'orbital_plugin.app', 'orbital_plugin.server', 'webview')))))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []


# --------------------------------------------------------------------------
# Status, clients, freshness, visits
# --------------------------------------------------------------------------


def test_status_says_whether_the_host_runs(state, capsys, monkeypatch):
    from orbital_plugin.core import install
    assert orbit_host.describe_text(orbit_host.describe(state)) == "Host: not running"
    host, _ = orbit_host.ensure_running(state)
    d = orbit_host.describe(state)
    assert d["running"] and d["pid"] == host.pid and d["current"] and "token" not in d
    assert orbit_host.describe_text(d) == f"Host: running (pid {host.pid})"
    monkeypatch.setattr(install, "on_login_path", lambda: (False, None))
    assert install.status()["host"]["pid"] == host.pid


def test_clients_wait_receive_and_are_closed(monkeypatch):
    c = orbit_host.Clients()
    assert c.next("window", 0.05) is None
    c.send("window", {"do": "front", "page": "/"})
    assert c.next("window", 0.05) == {"do": "front", "page": "/"}
    monkeypatch.setattr(orbit_host.Clients, "KEEP_SECONDS", 0.0)
    c.send("window", {"do": "front", "page": "/"})
    time.sleep(0.01)
    assert c.next("window", 0.05) is None          # nobody took it in time: dropped
    got = []
    t = threading.Thread(target=lambda: got.append(c.next("launcher", 10)))
    t.start()
    assert _wait(lambda: c.waiting()["launcher"] == 1)
    c.close_all()
    t.join(5)
    assert got == [{"do": "close"}] and c.next("window", 0) == {"do": "close"}


def test_a_newer_client_of_a_kind_ends_the_older_wait():
    """A window that closed while it waited must not take the next window's
    message."""
    c = orbit_host.Clients()
    old = []
    t = threading.Thread(target=lambda: old.append(c.next("window", 10, "111")))
    t.start()
    assert _wait(lambda: c.waiting()["window"] == 1)
    new = []
    t2 = threading.Thread(target=lambda: new.append(c.next("window", 10, "222")))
    t2.start()
    t.join(5)
    assert old == [None]                       # ended with nothing
    c.send("window", {"do": "front", "page": "/"})
    t2.join(5)
    assert new == [{"do": "front", "page": "/"}]


def test_freshen_rereads_only_when_old_enough_and_then_the_index(world):
    from orbital_plugin.core.live import LiveHistory
    live = LiveHistory()
    kicked = []
    live.after_refresh(lambda: kicked.append(1))
    assert live.freshen(0) is False           # the first read has not run
    assert live.wait(60) and live.wait_tokens(60)
    assert live.freshen(3600) is False and kicked == []
    assert live.freshen(0) is True and kicked == [1]


def test_the_host_keeps_fresh_between_loads(monkeypatch):
    asked = []

    class Live:
        def freshen(self, max_age):
            asked.append(max_age)
            if len(asked) == 3:
                stopping.set()
            return True

    monkeypatch.setattr(orbit_host, "TICK_SECONDS", 0.01)
    stopping = threading.Event()
    orbit_host._keep_fresh(Live(), stopping)
    assert asked == [orbit_host.IDLE_REFRESH_SECONDS] * 3


def test_each_open_is_a_visit(world):
    from orbital_plugin.core import events
    from orbital_plugin.server import LocalServer  # noqa: F401
    from test_server import Client
    srv, _live = plugin_app.build_server(static_dir=None)
    srv.start()
    try:
        c = Client(srv)

        def complete():
            status, body, _resp = c.call("GET", "/api/plugin/front")
            return status == 200 and body.get("status") != "scanning"

        def visits():
            return [e for e in events.read() if e.get("event") == "visit"]

        assert _wait(complete, 60)
        assert len(visits()) == 1
        assert complete() and len(visits()) == 1          # a later answer is no visit
        assert c.call("GET", f"/?token={srv.token}")[0] == 302   # the pages opened again
        assert complete() and len(visits()) == 2
    finally:
        srv.shutdown()


def test_start_at_login_is_built_on_macos_and_a_named_stub_elsewhere(tmp_path, monkeypatch):
    """The seam is the launcher's switch now (tests/test_launcher.py has the
    LaunchAgent itself); Windows and Linux keep named stubs."""
    from orbital_plugin import launcher
    from orbital_plugin.core import hostos
    for system in ("win32", "linux"):
        with pytest.raises(hostos.NotBuiltForPlatform):
            hostos.for_platform(system).start_at_login(["orbit", "launcher"])
    monkeypatch.setenv(launcher.LOGIN_FOLDER_ENV, str(tmp_path / "agents"))
    monkeypatch.setenv(launcher.LOGIN_LABEL_ENV, "dev.orbit.launcher.test")
    monkeypatch.setattr(hostos, "_current", hostos.for_platform("darwin"))
    orbit_host.start_at_login(True)
    assert os.path.exists(tmp_path / "agents" / "dev.orbit.launcher.test.plist")
    orbit_host.start_at_login(False)
    assert not os.listdir(tmp_path / "agents")
