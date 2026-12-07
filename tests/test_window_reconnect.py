# SPDX-License-Identifier: GPL-3.0-or-later
"""The dashboard window's reconnect (``app._listen``) follows the launcher's
rule (``launcher.RESTART_QUIET``): a host lost is started again each time,
and the window gives up only when a host it just started is lost again
within that many seconds."""

from __future__ import annotations

from orbital_plugin import app
from orbital_plugin import host as orbit_host
from orbital_plugin import launcher as L


class Lost:
    origin = "http://127.0.0.1:1"

    def __init__(self, n):
        self.n = n

    def url(self, page="/"):
        return f"http://127.0.0.1:{self.n}{page}"

    def call(self, *a, **k):
        raise ConnectionResetError(f"host {self.n} was killed")


class Closing(Lost):
    def call(self, *a, **k):
        return 200, {"do": "close"}


class Win:
    def __init__(self):
        self.loads, self.destroyed = [], False

    def load_url(self, url):
        self.loads.append(url)

    def destroy(self):
        self.destroyed = True


def _run(monkeypatch, tmp_path, hosts, quiet):
    started = []

    def ensure_running(_state):
        started.append(1)
        return hosts.pop(0), True
    monkeypatch.setattr(orbit_host, "ensure_running", ensure_running)
    monkeypatch.setattr(L, "RESTART_QUIET", quiet)
    win = Win()
    app._listen(Lost(0), win, str(tmp_path))
    return started, win


def test_the_window_starts_a_host_killed_again_later_again(monkeypatch, tmp_path):
    # killed, started again, killed again later with no message between (a long
    # wait that never returned): started again each time, then closed by the host
    started, win = _run(monkeypatch, tmp_path, [Lost(1), Lost(2), Closing(3)], 0.0)
    assert len(started) == 3 and win.destroyed
    assert win.loads == ["http://127.0.0.1:1/", "http://127.0.0.1:2/", "http://127.0.0.1:3/"]


def test_the_window_gives_up_on_a_host_lost_again_at_once(monkeypatch, tmp_path):
    started, win = _run(monkeypatch, tmp_path, [Lost(1), Lost(2), Closing(3)], 60.0)
    assert len(started) == 1 and not win.destroyed

