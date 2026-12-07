# SPDX-License-Identifier: GPL-3.0-or-later
"""The setup shared with the Orbital app: the file route, the API route and
the choice between them."""

from __future__ import annotations

import copy
import glob
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from orbital_plugin.core import paths
from orbital_plugin.core.live import folder_members
from orbital_plugin.setup import agents, store
from orbital_plugin.setup.store import (
    AppRoute, FileRoute, StoreError, choose_route, unique_agent_name,
)


def _folders(root, *names):
    out = []
    for n in names:
        p = os.path.join(str(root), n)
        os.makedirs(p, exist_ok=True)
        out.append(p)
    return out


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# --------------------------------------------------------------------------
# The file route
# --------------------------------------------------------------------------


def test_fresh_data_folder_gets_the_apps_entry_shape(tmp_path):
    atlas, notes = _folders(tmp_path / "w", "atlas", "鲸鱼笔记")
    route = FileRoute(paths.app_data_dir())
    route.set_hidden_agents(["codex"])
    result = route.import_folders([atlas, notes], members_for=lambda f: (
        [{"agent": "claude-code", "native_id": "s1"}] if f == atlas else []))

    assert [c["name"] for c in result["created"]] == ["atlas", "鲸鱼笔记"]
    assert all(c["from"] == "folder" for c in result["created"])
    registry = _read(os.path.join(paths.app_data_dir(), "projects.json"))
    assert list(registry) == [c["project_id"] for c in result["created"]]
    entry = registry[result["created"][0]["project_id"]]
    # Field for field what the app's import writes, in its order.
    assert list(entry) == ["project_id", "name", "workspace", "card_id", "migration_note",
                           "autonomy", "instructions", "is_scratch", "safe_mode",
                           "unsandboxed_executables", "pending_unsandboxed_runs",
                           "disabled_sub_agents", "imported", "imported_sessions",
                           "deferred_seed", "agent_name"]
    assert entry["project_id"].startswith("proj_") and len(entry["project_id"]) == 17
    assert int(entry["project_id"][5:], 16) >= 0
    assert entry["workspace"] == atlas
    assert entry["safe_mode"] is False and entry["is_scratch"] is False
    assert entry["deferred_seed"] is True and entry["imported"] is True
    assert entry["disabled_sub_agents"] == ["codex"]
    assert entry["imported_sessions"] == [{"agent": "claude-code", "native_id": "s1"}]
    assert entry["autonomy"] == "hands_off" and entry["card_id"] is None
    second = registry[result["created"][1]["project_id"]]
    assert "imported_sessions" not in second  # none to add, as in the app
    # Nothing existed, so nothing was backed up.
    assert glob.glob(os.path.join(paths.app_data_dir(), "*.bak")) == []


def test_existing_registry_is_kept_entry_for_entry_and_backed_up(tmp_path):
    data = paths.app_data_dir()
    os.makedirs(data)
    old_path = os.path.join(tmp_path, "old")
    existing = {
        "proj_aaaaaaaaaaaa": {"project_id": "proj_aaaaaaaaaaaa", "name": "Quick Tasks",
                              "agent_name": "Assistant", "workspace": str(tmp_path),
                              "is_scratch": True, "runtime": {"budget_spent_usd": 1.5}},
        "proj_bbbbbbbbbbbb": {"project_id": "proj_bbbbbbbbbbbb", "name": "atlas",
                              "agent_name": "atlas", "workspace": old_path,
                              "safe_mode": True, "custom_field": {"kept": [1, 2]}},
    }
    with open(os.path.join(data, "projects.json"), "w", encoding="utf-8") as fh:
        json.dump(existing, fh, indent=2, ensure_ascii=False)
    with open(os.path.join(data, "projects.json"), "rb") as fh:
        original_bytes = fh.read()

    atlas, = _folders(tmp_path / "elsewhere", "atlas")
    result = FileRoute(data).import_folders([atlas, old_path])

    registry = _read(os.path.join(data, "projects.json"))
    for pid, entry in existing.items():
        assert registry[pid] == entry
    assert len(registry) == 3
    assert result["skipped"] == [{"path": old_path, "reason": "missing"}]
    new = registry[result["created"][0]["project_id"]]
    assert (new["name"], new["agent_name"]) == ("atlas-2", "atlas-2")
    backups = glob.glob(os.path.join(data, "projects.json.orbital-plugin-*.bak"))
    assert len(backups) == 1
    with open(backups[0], "rb") as fh:
        assert fh.read() == original_bytes


def test_already_imported_and_invalid_folders_are_skipped(tmp_path):
    atlas, = _folders(tmp_path, "atlas")
    route = FileRoute(paths.app_data_dir())
    route.import_folders([atlas])
    again = route.import_folders([atlas + "/", "relative/path", ""])
    assert again["created"] == []
    assert [s["reason"] for s in again["skipped"]] == ["already_imported", "invalid", "invalid"]


def test_one_backup_per_run_even_over_several_writes(tmp_path):
    a, b = _folders(tmp_path, "a", "b")
    data = paths.app_data_dir()
    route = FileRoute(data)
    route.import_folders([a])           # creates the file: nothing to back up
    store._reset_backups()              # a new run
    route.import_folders([b])
    c, = _folders(tmp_path, "c")
    route.import_folders([c])
    assert len(glob.glob(os.path.join(data, "projects.json.*.bak"))) == 1


def test_unique_names_follow_the_app_and_keep_the_scratch_name_free():
    registry = {"p1": {"agent_name": "atlas", "name": "atlas"},
                "p2": {"agent_name": "atlas-2", "name": "atlas-2"}}
    assert unique_agent_name(registry, "atlas") == ("atlas-3", "atlas-3")
    assert unique_agent_name(registry, "sketch") == ("sketch", "sketch")
    # No scratch project yet: the app creates "Assistant" at its first start
    # and would refuse to start if an imported project held the name.
    assert unique_agent_name({}, "Assistant") == ("Assistant-2", "Assistant-2")
    scratch = {"s": {"agent_name": "Assistant", "is_scratch": True}}
    assert unique_agent_name(scratch, "Assistant") == ("Assistant-2", "Assistant-2")
    named = {"s": {"agent_name": "Helper", "is_scratch": True}}
    assert unique_agent_name(named, "Assistant") == ("Assistant", "Assistant")
    # A record without agent_name is matched by its name, as in the app.
    assert unique_agent_name({"x": {"name": "notes"}}, "notes") == ("notes-2", "notes-2")


def test_settings_keys_are_preserved(tmp_path):
    data = paths.app_data_dir()
    os.makedirs(data)
    original = {"llm": {"fallback_models": []}, "credential_cards": [],
                "default_card_id": None, "telemetry_enabled": False,
                "fx_rates": {"CNY_per_USD": 7.2}, "sub_agents_hidden": ["pi", "codex"],
                "ui_language": "zh", "unknown_future_key": {"nested": [1, "二"]}}
    with open(os.path.join(data, "settings.json"), "w") as fh:
        json.dump(original, fh, indent=2)
    route = FileRoute(data)
    route.set_hidden_agents(["pi", "claude-code"])
    assert route.mark_wizard_done() is True
    after = _read(os.path.join(data, "settings.json"))
    assert after["sub_agents_hidden"] == ["claude-code", "pi"]
    assert after["setup_api_key_skipped"] is True
    rest = {k: v for k, v in after.items() if k not in ("sub_agents_hidden",
                                                         "setup_api_key_skipped")}
    assert rest == {k: v for k, v in original.items() if k != "sub_agents_hidden"}
    assert len(glob.glob(os.path.join(data, "settings.json.orbital-plugin-*.bak"))) == 1
    assert route.mark_wizard_done() is False  # already true: not written again


def test_wizard_skip_is_not_set_over_credential_cards():
    data = paths.app_data_dir()
    os.makedirs(data)
    with open(os.path.join(data, "settings.json"), "w") as fh:
        json.dump({"credential_cards": [{"id": "c1"}]}, fh)
    route = FileRoute(data)
    assert route.wizard_done() is True
    assert route.mark_wizard_done() is False
    assert "setup_api_key_skipped" not in _read(os.path.join(data, "settings.json"))


def test_empty_hidden_list_writes_nothing_on_a_fresh_folder():
    route = FileRoute(paths.app_data_dir())
    route.set_hidden_agents([])
    assert not os.path.exists(os.path.join(paths.app_data_dir(), "settings.json"))


def test_unreadable_files_are_never_overwritten(tmp_path):
    data = paths.app_data_dir()
    os.makedirs(data)
    for name in ("projects.json", "settings.json"):
        with open(os.path.join(data, name), "w") as fh:
            fh.write("{not json")
    atlas, = _folders(tmp_path, "atlas")
    route = FileRoute(data)
    with pytest.raises(StoreError):
        route.import_folders([atlas])
    with pytest.raises(StoreError):
        route.set_hidden_agents(["codex"])
    with pytest.raises(StoreError):
        route.mark_wizard_done()
    for name in ("projects.json", "settings.json"):
        with open(os.path.join(data, name)) as fh:
            assert fh.read() == "{not json"


def test_hidden_list_keeps_agents_setup_does_not_show():
    # pi and kimi-code were hidden in the app; setup shows only these two.
    before = ["kimi-code", "pi", "codex"]
    assert agents.merged_hidden(before, ["claude-code", "codex"], []) == ["kimi-code", "pi"]
    assert agents.merged_hidden(before, ["claude-code", "codex"], ["claude-code"]) == \
        ["claude-code", "kimi-code", "pi"]
    # An unticked slug setup did not show is ignored.
    assert agents.merged_hidden([], ["codex"], ["claude-code"]) == []


def test_folder_members_are_the_sessions_its_folder_match_misses(tmp_path):
    root = str(tmp_path / "atlas")
    os.makedirs(root)
    sessions = [SimpleNamespace(agent="codex", native_id="a", cwd=root),
                SimpleNamespace(agent="claude-code", native_id="b", cwd=root + "-wt"),
                SimpleNamespace(agent="codex", native_id="c", cwd=None)]
    analysis = SimpleNamespace(projects={root: SimpleNamespace(sessions=sessions)})
    assert folder_members(analysis, root) == [{"agent": "claude-code", "native_id": "b"},
                                              {"agent": "codex", "native_id": "c"}]
    assert folder_members(analysis, str(tmp_path)) == []
    assert folder_members(None, root) == []


# --------------------------------------------------------------------------
# The app's API, and the choice
# --------------------------------------------------------------------------


class FakeApp:
    """A stand-in for the app's daemon: the four routes setup uses."""

    def __init__(self, *, settings=None, projects=None, orbital=True):
        self.settings = settings if settings is not None else {
            "llm": {"api_key_set": False}, "setup": {"api_key_skipped": False},
            "credential_cards": [], "sub_agents_hidden": []}
        self.projects = projects or []
        self.orbital = orbital
        self.calls: list[tuple[str, str, object]] = []
        app = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, status, payload):
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n)) if n else None

            def do_GET(self):
                app.calls.append(("GET", self.path, None))
                if self.path == "/api/v2/settings":
                    self._send(200, app.settings if app.orbital else {"hello": 1})
                elif self.path == "/api/v2/projects":
                    self._send(200, app.projects)
                else:
                    self._send(404, {"detail": "nf"})

            def do_PUT(self):
                body = self._body()
                app.calls.append(("PUT", self.path, body))
                if "sub_agents_hidden" in body:
                    app.settings["sub_agents_hidden"] = sorted(set(body["sub_agents_hidden"]))
                if "setup_api_key_skipped" in body:
                    app.settings["setup"]["api_key_skipped"] = body["setup_api_key_skipped"]
                self._send(200, app.settings)

            def do_POST(self):
                body = self._body()
                app.calls.append(("POST", self.path, body))
                created = []
                for f in body["folders"]:
                    pid = f"proj_{len(app.projects):012x}"
                    app.projects.append({"project_id": pid, "name": os.path.basename(f),
                                         "workspace": f, "is_scratch": False})
                    created.append({"project_id": pid, "name": os.path.basename(f),
                                    "workspace": f, "from": "folder"})
                self._send(200, {"created": created, "skipped": []})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def record_in_pid_dir(self, *, port=None):
        pid_dir = paths.app_pid_dir()
        os.makedirs(pid_dir, exist_ok=True)
        with open(os.path.join(pid_dir, "daemon.pid"), "w") as fh:
            fh.write("12345")
        with open(os.path.join(pid_dir, "daemon.pid.meta"), "w") as fh:
            json.dump({"pid": 12345, "port": port or self.port}, fh)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def fake_app():
    app = FakeApp()
    yield app
    app.close()


def test_no_daemon_recorded_means_the_files():
    route = choose_route()
    assert isinstance(route, FileRoute) and route.data_dir == paths.app_data_dir()


def test_a_running_app_means_its_api(fake_app):
    fake_app.record_in_pid_dir()
    route = choose_route()
    assert isinstance(route, AppRoute) and route.port == fake_app.port


def test_a_recorded_daemon_that_does_not_answer_means_the_files(fake_app):
    port = fake_app.port
    fake_app.close()
    fake_app.record_in_pid_dir(port=port)
    assert isinstance(choose_route(), FileRoute)


def test_something_else_on_the_port_is_not_the_app():
    other = FakeApp(orbital=False)
    try:
        other.record_in_pid_dir()
        assert isinstance(choose_route(), FileRoute)
    finally:
        other.close()


def test_api_route_writes_through_the_apps_endpoints(fake_app, tmp_path):
    fake_app.settings["sub_agents_hidden"] = ["pi"]
    fake_app.record_in_pid_dir()
    route = choose_route()
    atlas, = _folders(tmp_path, "atlas")

    assert route.hidden_agents() == ["pi"]
    route.set_hidden_agents(["codex", "pi"])
    assert route.mark_wizard_done() is True
    assert route.mark_wizard_done() is False
    result = route.import_folders([atlas])
    assert result["created"][0]["workspace"] == atlas
    assert [p["workspace"] for p in route.projects()] == [atlas]

    writes = [(m, p, b) for m, p, b in fake_app.calls if m != "GET"]
    assert writes == [
        ("PUT", "/api/v2/settings", {"sub_agents_hidden": ["codex", "pi"]}),
        ("PUT", "/api/v2/settings", {"setup_api_key_skipped": True}),
        ("POST", "/api/v2/onboarding/import", {"folders": [atlas], "groups": []}),
    ]
    # No file was written on this route.
    assert not os.path.exists(paths.app_data_dir())


def test_api_route_leaves_the_key_step_alone_with_cards(fake_app):
    fake_app.settings["credential_cards"] = [{"id": "c1"}]
    fake_app.record_in_pid_dir()
    assert choose_route().mark_wizard_done() is False
    assert all(m == "GET" for m, _p, _b in fake_app.calls)


def test_the_app_folders_resolve_to_the_overrides_only():
    # The guard: the defaults are never resolved in a test.
    with pytest.raises(AssertionError):
        paths.default_app_data_dir()
    assert paths.app_data_dir().endswith("app-data")
    assert paths.app_pid_dir().endswith("app-pid")
    assert copy.deepcopy(paths.app_overrides_mismatched()) is False
