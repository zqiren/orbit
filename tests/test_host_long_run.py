# SPDX-License-Identifier: GPL-3.0-or-later
"""The host and the launcher over a weeks-long run on a laptop: a host that
vanishes and cannot be started again, a state folder that cannot be
written, a saved place from another screen or a damaged file, a lock held by
a host that does not answer while ``host.json`` names another process. No
window opens: the shell is a stand-in."""

from __future__ import annotations

import errno
import json
import logging
import os
import signal
import subprocess
import sys
import time

import pytest

from orbital_plugin import host as orbit_host
from orbital_plugin import launcher as L
from orbital_plugin.core import paths

MAIN = {"frame": (0, 0, 1728, 1117), "visible": (0, 38, 1728, 1009)}       # notch, Dock
SMALL = {"frame": (0, 0, 1280, 800), "visible": (0, 25, 1280, 775)}       # a smaller resolution
LEFT = {"frame": (-1920, -200, 1920, 1080), "visible": (-1920, -175, 1920, 1055)}


@pytest.fixture
def state():
    s = paths.state_dir()
    os.makedirs(s, exist_ok=True)
    yield s
    orbit_host.stop(state=s)


class Shell:
    """The calls a launcher makes, recorded; ``on_main`` runs at once."""

    def __init__(self):
        self.calls = []

    def on_main(self, fn):
        fn()

    def screens(self):
        return [MAIN]

    def __getattr__(self, name):
        return lambda *a, **k: self.calls.append((name, *a))


class DeadHost:
    facts = {}

    def call(self, *a, **k):
        raise ConnectionRefusedError("nothing answers")


# --------------------------------------------------------------------------
# The host vanished and cannot be started again
# --------------------------------------------------------------------------


def test_a_launcher_whose_host_cannot_be_started_again_ends(state, monkeypatch):
    """The host was killed and starting another fails on the system's side
    (no process could be made, the folder became unwritable): the launcher
    ends, as its listen says ("if that fails the launcher ends"), rather than
    its listening thread dying and leaving a mark that nothing answers."""
    c = L.Launcher(state, DeadHost(), L.read_place(state))
    c.shell = Shell()

    def cannot(*_a, **_k):
        raise OSError(errno.EAGAIN, "Resource temporarily unavailable")
    monkeypatch.setattr(orbit_host, "start_detached", cannot)
    c.listen()                                      # returns; never raises
    assert ("stop",) in c.shell.calls


class Lost:
    """A host whose wait fails as a killed host's does."""
    facts = {}

    def url(self, page="/"):
        return "http://127.0.0.1:1" + page

    def __init__(self, n):
        self.n = n

    def call(self, *a, **k):
        raise ConnectionResetError(f"host {self.n} was killed")


class Closing(Lost):
    def __init__(self):
        pass

    def call(self, *a, **k):
        return 200, {"do": "close"}


def test_a_host_killed_again_later_is_started_again(state, monkeypatch, caplog):
    """Killed, started again, killed again minutes later with no message
    between (a long wait that never returned): started again each time.
    Only a host that vanishes again right after it was started again ends
    the launcher, so a host that cannot stay up is not started forever."""
    c = L.Launcher(state, Lost(0), L.read_place(state))
    c.shell = Shell()
    started = []
    hosts = [Lost(1), Closing()]

    def ensure_running(_state):
        started.append(1)
        return hosts.pop(0), False
    monkeypatch.setattr(orbit_host, "ensure_running", ensure_running)
    monkeypatch.setattr(orbit_host, "stamp", lambda: {})
    monkeypatch.setattr(L, "RESTART_QUIET", 0.0)     # the second loss came later
    c.code_stamp = None
    with caplog.at_level(logging.WARNING):
        c.listen()
    assert len(started) == 2 and ("stop",) in c.shell.calls
    # each loss is in the launcher's trail (the killed host's own cannot say)
    assert caplog.text.count("the host stopped answering; started again") == 2

    c = L.Launcher(state, Lost(0), L.read_place(state))
    c.shell = Shell()
    started.clear()
    hosts[:] = [Lost(1), Lost(2), Closing()]
    c.code_stamp = None
    monkeypatch.setattr(L, "RESTART_QUIET", 60.0)     # it vanished again at once
    c.listen()
    assert len(started) == 1 and ("stop",) in c.shell.calls


def test_a_launcher_started_detached_keeps_its_error_stream(state, monkeypatch):
    """The first run starts the launcher detached: what it writes before its
    trail starts (an import that fails after a broken upgrade) goes to
    ``launcher.log``, as a detached host's goes to ``host.log``, not nowhere."""
    got = []

    def popen_new_session(self, argv, **kw):
        got.append(kw)
        kw["stderr"].write(b"an error before the trail\n")
    monkeypatch.setattr(type(L.hostos.current()), "popen_new_session", popen_new_session)
    assert L.start_detached() is True
    assert got[0]["stdout"] == subprocess.DEVNULL
    with open(os.path.join(state, "launcher.log"), "rb") as fh:
        assert fh.read() == b"an error before the trail\n"


# --------------------------------------------------------------------------
# A state file that cannot be written (a full disk)
# --------------------------------------------------------------------------


def test_a_place_that_cannot_be_saved_still_moves_the_mark(state, monkeypatch, caplog):
    c = L.Launcher(state, DeadHost(), L.read_place(state))
    c.shell = Shell()

    def full(*_a, **_k):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(L, "write_place", full)
    with caplog.at_level(logging.WARNING):
        c.mark_dropped(300, 600)                    # dragged to the left half
        assert ("move_mark", 18, 600) in c.shell.calls and c.place["x"] == 18
        c._placed(True)                             # the menu-bar item can be seen
        assert ("fly_in", L.WORDS["en"]["barNote"]) in c.shell.calls
        c.bring_back()
        assert any(x[0] == "bring_back" for x in c.shell.calls)
        c._placed_at_start(False)
        assert ("notice", L.WORDS["en"]["noRoom"]) in c.shell.calls
    assert "No space left on device" in caplog.text


# --------------------------------------------------------------------------
# The saved place
# --------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    '{"form": "float", "x": NaN, "y": 400}',
    '{"form": "float", "x": Infinity, "y": -Infinity}',
    '{"form": "float", "x": 1e400, "y": 300}',
    "", '{"form": "float", "x": 12', "null", '{"x": "12", "y": [1], "form": 3}',
])
def test_a_damaged_place_file_gives_a_visible_mark(state, text):
    with open(os.path.join(state, "launcher.json"), "w") as fh:
        fh.write(text)
    place = L.read_place(state)
    x, y = L.rest_point(place, [MAIN])
    assert _visible((x, y), [MAIN])


def _visible(at, screens) -> bool:
    x, y = at
    for s in screens:
        vx, vy, vw, vh = s["visible"]
        if vx <= x and x + L.MARK <= vx + vw and vy <= y and y + L.MARK <= vy + vh:
            return True
    return False


@pytest.mark.parametrize("saved,screens", [
    ((-1500, 300), [MAIN]),                 # on a display that is no longer attached
    ((-1500, 300), [MAIN, LEFT]),           # on it while it is
    ((1700, 1100), [SMALL]),                # from a larger resolution
    ((1700, 500), [MAIN]),                  # half off the right side
    ((600, 0), [MAIN]),                     # under the menu bar and the notch
    ((600, -30), [MAIN]),                   # above the screen
    ((-40, -40), [MAIN]),                   # negative, off the main screen's corner
    ((10 ** 9, 10 ** 9), [MAIN, LEFT]),     # nowhere
])
def test_a_saved_place_always_ends_visible(saved, screens):
    at = L.rest_point({"x": saved[0], "y": saved[1]}, screens)
    assert _visible(at, screens), at


# --------------------------------------------------------------------------
# A lock held by a host that does not answer; host.json names another pid
# --------------------------------------------------------------------------


HOLD = ("import sys, time\n"
        "from orbital_plugin import host\n"
        "lock = host.InstanceLock(sys.argv[1])\n"
        "try:\n"
        "    assert lock.acquire(own=True)\n"     # a host: its pid in the lock
        "except TypeError:\n"
        "    assert lock.acquire()\n"             # (the build before it did that)

        "print('held', flush=True)\n"
        "time.sleep(60)\n")


def test_stopping_a_silent_host_never_signals_the_pid_a_stale_host_json_names(state, monkeypatch):
    """A host that holds the lock and has not written ``host.json`` yet (it
    hangs while starting), with the file a crashed host left naming a pid
    that now belongs to an unrelated process: ``orbit quit`` ends the host
    that holds the lock, and never signals the unrelated process."""
    monkeypatch.setattr(orbit_host, "STOP_SECONDS", 0.5)
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    holder = subprocess.Popen([sys.executable, "-c", HOLD, state], stdout=subprocess.PIPE,
                              text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        orbit_host.write_instance(state, {"pid": unrelated.pid, "port": 1, "token": "x"})
        stopped = orbit_host.stop(state=state)
        time.sleep(0.2)
        assert unrelated.poll() is None, "the unrelated process was signalled"
        assert stopped is True
        assert holder.wait(10) == -signal.SIGTERM
    finally:
        for p in (unrelated, holder):
            if p.poll() is None:
                p.kill()
                p.wait(10)


def test_a_host_from_before_its_pid_was_in_the_lock_is_still_stopped(state, monkeypatch):
    """A lock with no pid in it (a host of an older build): the pid its
    ``host.json`` names, as before."""
    monkeypatch.setattr(orbit_host, "STOP_SECONDS", 0.5)
    old = ("import sys, time\nfrom orbital_plugin import host\n"
           "lock = host.InstanceLock(sys.argv[1])\nassert lock.acquire()\n"
           "print('held', flush=True)\ntime.sleep(60)\n")
    holder = subprocess.Popen([sys.executable, "-c", old, state], stdout=subprocess.PIPE,
                              text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        orbit_host.write_instance(state, {"pid": holder.pid, "port": 1, "token": "x"})
        assert orbit_host.stop(state=state) is True
        assert holder.wait(10) == -signal.SIGTERM
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(10)


def test_the_host_s_lock_names_it_while_it_runs(state):
    host, _ = orbit_host.ensure_running(state)
    with open(os.path.join(state, orbit_host.HOST_LOCK), encoding="utf-8") as fh:
        assert fh.read().strip() == str(host.pid)
    # a client that only looks never writes it
    assert orbit_host.held(state)
    with open(os.path.join(state, orbit_host.HOST_LOCK), encoding="utf-8") as fh:
        assert fh.read().strip() == str(host.pid)
    assert json.load(open(os.path.join(state, "host.json")))["pid"] == host.pid
