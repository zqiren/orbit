# SPDX-License-Identifier: GPL-3.0-or-later
"""The local server: who may talk to it, the shapes of the endpoints the
app's components call, and when setup shows."""

from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import time

import pytest

from orbital_plugin import app as plugin_app
from orbital_plugin import cli
from orbital_plugin.core import paths
from orbital_plugin.setup import has_marker, needs_setup
from test_store import FakeApp


class Client:
    def __init__(self, server, *, cookie=True, host=None):
        self.server = server
        self.cookie = cookie
        self.host = host or f"127.0.0.1:{server.port}"

    def call(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=30)
        h = {"Host": self.host}
        if self.cookie is True:
            h["Cookie"] = f"{self.server.cookie_name}={self.server.token}"
        elif self.cookie:
            h["Cookie"] = self.cookie
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        conn.request(method, path, body=data, headers=h)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        payload = json.loads(raw) if raw and "json" in (resp.getheader("Content-Type") or "") else raw
        return resp.status, payload, resp

    def get(self, path):
        status, payload, _ = self.call("GET", path)
        assert status == 200, (path, status, payload)
        return payload


@pytest.fixture
def server(world, tmp_path, no_agent_commands):
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<!doctype html><title>Orbital</title>")
    (static / "assets" / "app.js").write_text("console.log(1)")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    live.wait(30)
    yield srv
    srv.shutdown()


def _wait_ready(client, path, timeout=60):
    end = time.monotonic() + timeout
    while True:
        body = client.get(path)
        if body.get("status") == "ready" or time.monotonic() > end:
            return body
        time.sleep(0.2)


# --------------------------------------------------------------------------
# Token and Host
# --------------------------------------------------------------------------


def test_every_request_needs_the_token(server):
    for path in ("/", "/setup", "/assets/app.js", "/api/plugin/setup",
                 "/api/v2/onboarding/history"):
        status, payload, _ = Client(server, cookie=False).call("GET", path)
        assert status == 403, path
    status, _, _ = Client(server, cookie=f"{server.cookie_name}=wrong").call("GET", "/")
    assert status == 403
    status, _, _ = Client(server, cookie=False).call("POST", "/api/plugin/setup/finish", {})
    assert status == 403
    assert not has_marker()


def test_the_wrong_host_is_refused_even_with_the_token(server):
    for host in ("evil.example", f"evil.example:{server.port}", "127.0.0.1:1"):
        status, _, _ = Client(server, host=host).call("GET", "/api/plugin/setup")
        assert status == 403, host
        status, _, _ = Client(server, host=host, cookie=False).call(
            "GET", f"/?token={server.token}")
        assert status == 403, host
    status, _, _ = Client(server, host=f"localhost:{server.port}").call("GET", "/api/plugin/setup")
    assert status == 200


def test_the_url_token_becomes_a_cookie_and_leaves_the_address(server):
    status, _, resp = Client(server, cookie=False).call("GET", f"/setup?token={server.token}")
    assert status == 302
    assert resp.getheader("Location") == "/setup"
    cookie = resp.getheader("Set-Cookie")
    assert cookie.startswith(f"{server.cookie_name}={server.token};")
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
    # A wrong token in the address earns nothing.
    status, _, _ = Client(server, cookie=False).call("GET", "/setup?token=nope")
    assert status == 403
    # A token in the address does not authorise a write.
    status, _, _ = Client(server, cookie=False).call(
        "POST", f"/api/plugin/setup/finish?token={server.token}", {})
    assert status == 403


def test_pages_and_static_files(server):
    c = Client(server)
    for path in ("/", "/setup"):
        status, body, resp = c.call("GET", path)
        assert status == 200 and b"<title>Orbital</title>" in body
        assert resp.getheader("Cache-Control") == "no-store"
        assert "default-src 'self'" in resp.getheader("Content-Security-Policy")
    status, _, resp = c.call("GET", "/assets/app.js")
    assert status == 200 and resp.getheader("Content-Type").startswith("text/javascript")
    # Never a file outside the build folder.
    assert c.call("GET", "/assets/../../../../../../etc/passwd")[0] == 404
    assert c.call("GET", "/../../../../../../etc/hosts")[0] == 404
    assert c.call("GET", "/api/nothing")[0] == 404
    assert c.call("DELETE", "/api/plugin/setup")[0] == 405


# --------------------------------------------------------------------------
# The app's endpoints, as its components call them
# --------------------------------------------------------------------------


def test_history_shape(server):
    body = Client(server).get("/api/v2/onboarding/history")
    assert set(body) == {"status", "sessions_total", "by_agent", "notes_by_agent",
                         "notes_by_folder"}
    assert body["status"] == "ready"
    # The app's count per read agent, zero included.
    assert body["by_agent"] == {"claude-code": 6, "codex": 6, "pi": 0, "kimi-code": 0,
                                "minimax-code": 0, "cursor": 0, "antigravity": 0, "dsh": 0,
                                "opencode": 0, "kilo-code": 0,
                                "hermes": 0, "workbuddy": 0}


CANDIDATE_KEYS = {"source", "name", "path", "session_count", "last_activity",
                  "already_imported", "kind", "minor", "is_git", "by_agent", "notes"}


def test_importable_shape_and_already_imported(server, world):
    home, _state = world
    c = Client(server)
    body = _wait_ready(c, "/api/v2/onboarding/importable-projects")
    assert set(body) == {"status", "candidates", "groups"}
    assert body["groups"] == []
    names = {x["name"]: x for x in body["candidates"]}
    assert {"atlas", "鲸鱼笔记", "sketch"} <= set(names)
    for cand in body["candidates"]:
        assert set(cand) == CANDIDATE_KEYS
    assert names["sketch"]["minor"] is True
    atlas = names["atlas"]["path"]

    status, result, _ = c.call("POST", "/api/v2/onboarding/import",
                               {"folders": [atlas], "groups": [{"id": "g1", "workspace": None}]})
    assert status == 200
    assert set(result) == {"created", "skipped"}
    assert set(result["created"][0]) == {"project_id", "name", "workspace", "from"}
    assert result["skipped"] == [{"path": "g1", "reason": "invalid"}]

    after = {x["name"]: x for x in c.get("/api/v2/onboarding/importable-projects")["candidates"]}
    assert after["atlas"]["already_imported"] is True
    assert after["鲸鱼笔记"]["already_imported"] is False


def test_hidden_agents_leave_the_list_and_the_front_page(server, world):
    c = Client(server)
    state = c.get("/api/plugin/setup")
    # Every agent Orbit reads, and whether it is on this machine (the page
    # offers only those that are).
    assert state == {"agents": [{"slug": "claude-code", "name": "Claude Code", "installed": True},
                                {"slug": "codex", "name": "Codex", "installed": True},
                                {"slug": "pi", "name": "Pi", "installed": False},
                                {"slug": "kimi-code", "name": "Kimi Code", "installed": False},
                                {"slug": "minimax-code", "name": "MiniMax Code",
                                 "installed": False},
                                {"slug": "cursor", "name": "Cursor", "installed": False},
                                {"slug": "antigravity", "name": "Antigravity",
                                 "installed": False},
                                {"slug": "dsh", "name": "DeepSeek Harness", "installed": False},
                                {"slug": "opencode", "name": "OpenCode", "installed": False},
                                {"slug": "kilo-code", "name": "Kilo Code", "installed": False},
                                {"slug": "hermes", "name": "Hermes Agent", "installed": False},
                                {"slug": "workbuddy", "name": "WorkBuddy", "installed": False}],
                     "hidden": [], "route": "file"}
    status, body, _ = c.call("POST", "/api/plugin/setup/agents", {"unticked": ["codex"]})
    assert (status, body) == (200, {"hidden": ["codex"]})
    cands = _wait_ready(c, "/api/v2/onboarding/importable-projects")["candidates"]
    by_name = {x["name"]: x for x in cands}
    assert "鲸鱼笔记" not in by_name           # only Codex worked there
    assert by_name["atlas"]["by_agent"] == {"claude-code": 2}
    status, result, _ = c.call("POST", "/api/v2/onboarding/import",
                               {"folders": [by_name["atlas"]["path"]]})
    with open(os.path.join(paths.app_data_dir(), "projects.json")) as fh:
        entry = json.load(fh)[result["created"][0]["project_id"]]
    assert entry["disabled_sub_agents"] == ["codex"]
    page = _wait_ready(c, "/api/plugin/front")
    assert page["agents"] == ["claude-code"]
    # The page also counts the session Orbital started there (the sdk-py one),
    # which the setup list leaves out.
    assert page["projects"][0]["sessions"] == {"claude-code": 3}


def test_the_list_offers_no_folder_an_agent_never_opened(world, tmp_path, monkeypatch):
    """No git repo found on disk and no Obsidian vault without sessions, while
    the scan runs or after; and the walk for repos never starts."""
    import subprocess

    from agent_os.onboarding import import_scanner

    home, _state = world
    repo = os.path.join(home, "work", "untouched-repo")
    os.makedirs(repo)
    subprocess.run(["git", "init", "-q", repo], check=True)
    vault = os.path.join(home, "work", "vault")
    os.makedirs(os.path.join(vault, ".obsidian"))
    config = import_scanner._default_obsidian_config_path(home)
    os.makedirs(os.path.dirname(config), exist_ok=True)
    with open(config, "w") as fh:
        json.dump({"vaults": {"v1": {"path": vault, "ts": 1763200000000, "open": True}}}, fh)
    # The app's own quick scan does offer the vault: the plugin leaves it out.
    assert vault in {c.path for c in import_scanner.scan_importable_projects(home=home)}
    walks = []
    monkeypatch.setattr(import_scanner.RepoWalk, "start",
                        lambda self: walks.append(self) or self)

    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    try:
        c = Client(srv)
        real_ready = live.ready
        live.ready = lambda: False          # the first, quick list
        scanning = c.get("/api/v2/onboarding/importable-projects")
        live.ready = real_ready
        assert scanning["status"] == "scanning" and scanning["candidates"]
        live.wait(30)
        ready = c.get("/api/v2/onboarding/importable-projects")
        assert ready["status"] == "ready"
        for body in (scanning, ready):
            paths_offered = {x["path"] for x in body["candidates"]}
            assert repo not in paths_offered and vault not in paths_offered
            assert all(x["source"] in ("claude-code", "codex") for x in body["candidates"])
            assert all(x["session_count"] > 0 for x in body["candidates"])
        assert walks == []
    finally:
        srv.shutdown()


def test_platform_routes(server, world):
    home, _ = world
    c = Client(server)
    browse = c.get("/api/v2/platform/browse")
    assert set(browse) == {"path", "parent", "display_name", "entries"}
    assert browse["path"] == home
    assert [e["name"] for e in browse["entries"]] == ["work"]   # dot folders left out
    assert set(browse["entries"][0]) == {"name", "path", "has_children"}
    folders = c.get("/api/v2/platform/folders")
    assert folders["status"] == "ok"
    assert folders["folders"][0] == {"path": home, "display_name": "Home", "accessible": True,
                                     "access_note": None}
    status, made, _ = c.call("POST", "/api/v2/platform/mkdir",
                             {"parent": os.path.join(home, "work"), "name": "新项目"})
    assert status == 200 and made == {"status": "ok", "path": os.path.join(home, "work", "新项目")}
    assert os.path.isdir(made["path"])
    assert c.call("POST", "/api/v2/platform/mkdir", {"parent": home, "name": "a/b"})[0] == 400
    assert c.call("POST", "/api/v2/platform/mkdir", {"parent": "rel", "name": "x"})[0] == 400
    status, body, _ = c.call("POST", "/api/v2/platform/mkdir",
                             {"parent": os.path.join(home, "work"), "name": "新项目"})
    assert status == 409 and "detail" in body
    assert c.call("GET", "/api/v2/platform/browse?path=/no/such/folder")[0] == 404


def test_telemetry_and_language_are_accepted_and_dropped(server):
    c = Client(server)
    status, _, _ = c.call("POST", "/api/v2/telemetry/event",
                          {"event": "projects_unchecked", "fields": {"n": 1}})
    assert status == 204
    status, body, _ = c.call("PUT", "/api/v2/settings/ui-language",
                             {"ui_language": "zh", "ui_languages": ["zh-CN", "en"]})
    assert (status, body) == (200, {"ui_language": "zh", "ui_languages": ["zh-CN", "en"]})
    assert not os.path.exists(os.path.join(paths.app_data_dir(), "settings.json"))


def test_finish_marks_both_products_done(server):
    c = Client(server)
    assert needs_setup() is True
    status, body, _ = c.call("POST", "/api/plugin/setup/finish", {})
    assert (status, body) == (200, {"ok": True})
    assert has_marker()
    with open(os.path.join(paths.app_data_dir(), "settings.json")) as fh:
        assert json.load(fh) == {"setup_api_key_skipped": True}
    assert needs_setup() is False


def test_the_api_route_when_the_app_runs(server, world):
    """With the app answering, setup reads and writes through it and never
    touches the files."""
    app = FakeApp(settings={"llm": {"api_key_set": False}, "setup": {"api_key_skipped": False},
                            "credential_cards": [], "sub_agents_hidden": ["pi"]})
    try:
        app.record_in_pid_dir()
        c = Client(server)
        assert c.get("/api/plugin/setup")["route"] == "app"
        assert c.get("/api/plugin/setup")["hidden"] == ["pi"]
        assert c.call("POST", "/api/plugin/setup/agents", {"unticked": ["codex"]})[1] == \
            {"hidden": ["codex", "pi"]}
        atlas = os.path.join(world[0], "work", "atlas")
        status, result, _ = c.call("POST", "/api/v2/onboarding/import", {"folders": [atlas]})
        assert status == 200 and result["created"][0]["workspace"] == atlas
        assert c.call("POST", "/api/plugin/setup/finish", {})[0] == 200
        page = _wait_ready(c, "/api/plugin/front")
        assert [p["workspace"] for p in page["projects"]] == [atlas]
        writes = [(m, p) for m, p, _b in app.calls if m != "GET"]
        assert writes == [("PUT", "/api/v2/settings"), ("POST", "/api/v2/onboarding/import"),
                          ("PUT", "/api/v2/settings")]
        assert not os.path.exists(paths.app_data_dir())
    finally:
        app.close()


# --------------------------------------------------------------------------
# When setup shows
# --------------------------------------------------------------------------


def _settings(data):
    os.makedirs(paths.app_data_dir(), exist_ok=True)
    with open(os.path.join(paths.app_data_dir(), "settings.json"), "w") as fh:
        json.dump(data, fh)


def test_view_runs_setup_on_a_fresh_machine():
    assert plugin_app.start_page("view") == "/setup?first=1"


def test_setup_command_always_opens_setup():
    _settings({"setup_api_key_skipped": True})
    assert plugin_app.start_page("setup") == "/setup"


def test_view_skips_setup_for_an_app_user():
    _settings({"setup_api_key_skipped": True})
    assert plugin_app.start_page("view") == "/"
    _settings({"credential_cards": [{"id": "c1"}]})
    assert plugin_app.start_page("view") == "/"
    _settings({"credential_cards": [], "setup_api_key_skipped": False})
    assert plugin_app.start_page("view") == "/setup?first=1"


def test_view_skips_setup_after_the_plugins_own():
    os.makedirs(paths.state_dir(), exist_ok=True)
    with open(os.path.join(paths.state_dir(), "setup.json"), "w") as fh:
        fh.write("{}")
    assert plugin_app.start_page("view") == "/"


def test_view_asks_a_running_app_for_its_wizard_state():
    app = FakeApp(settings={"llm": {"api_key_set": True}, "setup": {}, "credential_cards": [{}]})
    try:
        app.record_in_pid_dir()
        assert plugin_app.start_page("view") == "/"
        app.settings = {"llm": {"api_key_set": False}, "setup": {"api_key_skipped": False},
                        "credential_cards": []}
        assert plugin_app.start_page("view") == "/setup?first=1"
    finally:
        app.close()


# --------------------------------------------------------------------------
# The command
# --------------------------------------------------------------------------


def test_half_set_overrides_are_refused(monkeypatch, capsys):
    monkeypatch.delenv(paths.APP_PID_DIR_ENV)
    assert cli.main(["view", "--browser"]) == 2
    assert "both" in capsys.readouterr().err


def test_a_second_launch_reuses_a_window_from_before_the_host(capsys):
    """A window of the build before the host (its own server inside, its
    ``window.json``) is still reused while it is open; the host's own reuse is
    in ``tests/test_host.py``."""
    state = paths.state_dir()
    lock = plugin_app.InstanceLock(state, plugin_app.WINDOW_LOCK)
    assert lock.acquire()
    try:
        with open(os.path.join(state, "window.json"), "w") as fh:
            json.dump({"pid": os.getpid(), "port": 4242, "token": "tok"}, fh)
        assert cli.main(["setup", "--browser"]) == 0
        assert capsys.readouterr().out.strip() == "http://127.0.0.1:4242/setup?token=tok"
        assert not os.path.exists(os.path.join(state, "host.json"))   # no host was started
    finally:
        lock.release()
    # Once that window is gone its file is stale and is removed.
    assert plugin_app._old_window(state) is None
    assert not os.path.exists(os.path.join(state, "window.json"))


def test_scan_and_hook_paths_never_load_the_server_or_the_window():
    code = ("import orbital_plugin.cli, orbital_plugin.core.scan, sys, json\n"
            "print(json.dumps(sorted(m for m in sys.modules if m.startswith("
            "('webview', 'orbital_plugin.server', 'orbital_plugin.app', 'orbital_plugin.host', 'orbital_plugin.setup',"
            " 'orbital_plugin.dashboard', 'orbital_plugin.core.live', 'orbital_plugin.core.tokens',"
            " 'orbital_plugin.core.events', 'orbital_plugin.core.firstread',"
            " 'orbital_plugin.core.readworker', 'http.server', 'AppKit')))))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                         env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []
