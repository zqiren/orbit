# SPDX-License-Identifier: GPL-3.0-or-later
"""The project page's record switch through the HTTP API: read, switched
off and on again, seen by the hook's own read (``core/settings.py``), and
the rules every project route keeps (unknown project, cookie, body)."""

from __future__ import annotations

from orbital_plugin.core import settings
from test_dash_pages import dash_world  # noqa: F401  (fixture)
from test_server import Client


def test_the_record_switch_is_read_and_changed_and_the_hook_sees_it(dash_world):
    _srv, c, _home, pid, ws = dash_world
    url = f"/api/plugin/projects/{pid}/settings"
    assert c.get(url) == {"record": True}                       # on unless switched off
    assert settings.record_on(ws) is True

    status, body, _ = c.call("PUT", url, {"record": False})
    assert (status, body) == (200, {"record": False})
    assert c.get(url) == {"record": False}
    assert settings.record_on(ws) is False                      # what the end-of-round hook reads
    assert settings.record_on(ws + "/") is False                # the same folder, written another way

    status, body, _ = c.call("PUT", url, {"record": True})
    assert (status, body) == (200, {"record": True})
    assert settings.record_on(ws) is True
    assert settings.read()["record"] == {}                      # on is the default, not stored


def test_a_switch_changed_elsewhere_is_what_the_page_reads(dash_world):
    _srv, c, _home, pid, ws = dash_world
    settings.set_record(ws, False)
    assert c.get(f"/api/plugin/projects/{pid}/settings") == {"record": False}


def test_the_settings_routes_keep_the_project_routes_rules(dash_world):
    srv, c, _home, pid, ws = dash_world
    url = f"/api/plugin/projects/{pid}/settings"
    for method, body in (("GET", None), ("PUT", {"record": False})):
        status, payload, _ = c.call(method, "/api/plugin/projects/nope/settings", body)
        assert (status, payload) == (404, {"detail": "Project not found"})
        status, _p, _ = Client(srv, cookie=False).call(method, url, body)
        assert status == 403
    for bad in ({}, {"record": "false"}, {"record": 0}, {"record": None}, {"other": True}):
        status, payload, _ = c.call("PUT", url, bad)
        assert status == 422 and isinstance(payload["detail"], str), bad
    status, _p, _ = c.call("PUT", url, headers={"Content-Type": "application/json"})
    assert status == 422                                        # no body at all
    assert settings.record_on(ws) is True                       # nothing refused was stored
