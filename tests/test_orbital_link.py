# SPDX-License-Identifier: GPL-3.0-or-later
"""The dashboard's one link to the Orbital app (docs/architecture.md §42):
whether the app is installed (its bundle, never the person's own in a run on
scratch app data), what the link does in each case through the host's route
(the app opened, else its site in the browser; dry runs, and the opener
stubbed: nothing is opened here), and that the link is drawn only by code the
app does not copy, on the project page, once Orbit's own host answers."""

from __future__ import annotations

import os
import plistlib

from orbital_plugin.core import hostos, orbital_app, paths
from orbital_plugin.core.app_session import APP_BUNDLE_ID
from test_dash_pages import dash_world  # noqa: F401  (fixture)
from test_server import Client

MACOS = hostos.for_platform("darwin")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def bundle(folder, name="Orbital.app", bundle_id=APP_BUNDLE_ID) -> str:
    """An invented app bundle: its Info.plist only (nothing in it can run)."""
    path = os.path.join(str(folder), name)
    os.makedirs(os.path.join(path, "Contents"))
    with open(os.path.join(path, "Contents", "Info.plist"), "wb") as fh:
        plistlib.dump({"CFBundleIdentifier": bundle_id, "CFBundleName": "Orbital"}, fh)
    return path


def test_installed_is_the_app_s_bundle_by_its_id(tmp_path, monkeypatch):
    apps, user_apps = tmp_path / "Applications", tmp_path / "user-Applications"
    apps.mkdir()
    user_apps.mkdir()
    monkeypatch.setattr(orbital_app, "APP_DIRS", (str(apps), str(user_apps)))
    # a run on scratch app data (the suite's) never finds the person's own app, wherever it is
    bundle(apps)
    assert orbital_app.app() is None
    assert orbital_app.plan() == {"to": "site", "url": "https://orbital.top/?from=orbit"}
    # the person's own run (no app overrides): found in the applications folders
    monkeypatch.delenv(paths.APP_DATA_ENV)
    monkeypatch.delenv(paths.APP_PID_DIR_ENV)
    assert orbital_app.app() == str(apps / "Orbital.app")
    assert orbital_app.plan() == {"to": "app", "app": str(apps / "Orbital.app"), "on_project": False}
    # in ~/Applications too
    os.rename(apps / "Orbital.app", user_apps / "Orbital.app")
    assert orbital_app.app() == str(user_apps / "Orbital.app")
    # a bundle of that name that is another app's is not it; nor a folder with no Info.plist
    os.rename(user_apps / "Orbital.app", tmp_path / "gone.app")
    bundle(apps, bundle_id="com.example.other")
    os.makedirs(user_apps / "Orbital.app")
    assert orbital_app.app() is None
    # the data folder alone (left after an uninstall) is not the app
    os.makedirs(tmp_path / "data" / "Orbital")
    assert orbital_app.app() is None


def test_a_scratch_run_names_its_bundle(tmp_path, monkeypatch):
    fake = bundle(tmp_path)
    monkeypatch.setenv(orbital_app.APP_BUNDLE_ENV, fake)
    assert orbital_app.app() == fake
    monkeypatch.setenv(orbital_app.APP_BUNDLE_ENV, bundle(tmp_path / "x", bundle_id="com.example.other"))
    assert orbital_app.app() is None
    monkeypatch.setenv(orbital_app.APP_BUNDLE_ENV, "")
    assert orbital_app.app() is None
    monkeypatch.setenv(orbital_app.APP_BUNDLE_ENV, str(tmp_path / "missing.app"))
    assert orbital_app.app() is None


def test_the_route_says_the_link_is_here_and_whether_the_app_is(dash_world, tmp_path, monkeypatch):
    srv, c, _home, _pid, _ws = dash_world
    assert c.get("/api/plugin/orbital") == {"link": True, "installed": False}
    monkeypatch.setenv(orbital_app.APP_BUNDLE_ENV, bundle(tmp_path))
    assert c.get("/api/plugin/orbital") == {"link": True, "installed": True}
    # not through a relay (what opens is on the computer running Orbit), not without the run's cookie
    assert c.call("GET", "/api/plugin/orbital", headers={"x-via-relay": "true"})[0] == 403
    assert Client(srv, cookie=False).call("GET", "/api/plugin/orbital")[0] == 403


def test_following_the_link_dry(dash_world, tmp_path, monkeypatch):
    _srv, c, _home, pid, _ws = dash_world
    monkeypatch.setattr(hostos, "_current", MACOS)
    status, body, _ = c.call("POST", "/api/plugin/orbital/open", {"project": pid, "dry_run": True})
    assert status == 200 and body == {"to": "site", "url": orbital_app.SITE, "project": pid,
                                      "argv": ["open", "https://orbital.top/?from=orbit"], "opened": False}
    app = bundle(tmp_path)
    monkeypatch.setenv(orbital_app.APP_BUNDLE_ENV, app)
    status, body, _ = c.call("POST", "/api/plugin/orbital/open", {"project": pid, "dry_run": True})
    # the app as from the Dock: nothing handed to it (it takes no project from outside), and no front on a dry run
    assert status == 200 and body == {"to": "app", "app": app, "on_project": False, "project": pid,
                                      "argv": ["open", "-a", app], "opened": False}


def test_following_the_link_opens_the_app_or_the_site(dash_world, tmp_path, monkeypatch):
    _srv, c, _home, pid, _ws = dash_world
    monkeypatch.setattr(hostos, "_current", MACOS)
    opened = []
    monkeypatch.setattr(MACOS, "open_link", lambda url, app=None, run=None: opened.append(("link", url)))
    monkeypatch.setattr(MACOS, "open_app", lambda app, run=None: opened.append(("app", app)))
    status, body, _ = c.call("POST", "/api/plugin/orbital/open", {"project": pid})
    assert status == 200 and body["opened"] is True and "front" not in body
    assert opened == [("link", "https://orbital.top/?from=orbit")]
    app = bundle(tmp_path)
    monkeypatch.setenv(orbital_app.APP_BUNDLE_ENV, app)
    status, body, _ = c.call("POST", "/api/plugin/orbital/open", {"project": pid})
    # the dashboard's window brings it forward (the host cannot): its bundle id
    assert status == 200 and body["to"] == "app" and body["front"] == "com.orbital.desktop"
    assert opened[-1] == ("app", app)


def test_the_open_command_is_the_app_s_with_no_argument(tmp_path, monkeypatch):
    """A stray argument makes the app refuse to start (its ``main.py``
    ``_unrecognized_args``): ``open -a <bundle>`` and nothing after it."""
    app = bundle(tmp_path)
    monkeypatch.setenv(orbital_app.APP_BUNDLE_ENV, app)
    monkeypatch.setattr(hostos, "_current", MACOS)
    ran = []

    class Done:
        returncode = 0

    out = orbital_app.open_link("proj_x", run=lambda argv, **kw: ran.append(argv) or Done())
    assert ran == [["open", "-a", app]] and out["front"] == APP_BUNDLE_ID


def test_the_open_route_refuses_what_it_does_not_take(dash_world, tmp_path, monkeypatch):
    _srv, c, _home, pid, _ws = dash_world
    monkeypatch.setattr(hostos, "_current", MACOS)
    url = "/api/plugin/orbital/open"
    assert c.call("POST", url, {"project": pid, "path": "/etc"})[0] == 400
    assert c.call("POST", url, {"project": 3, "dry_run": True})[0] == 422
    assert c.call("POST", url, {"project": "proj_nope", "dry_run": True})[0] == 404
    assert c.call("POST", url, {"project": pid, "dry_run": True}, headers={"x-via-relay": "true"})[0] == 403

    def fails(*_a, **_k):
        raise hostos.AppDidNotOpen("the app did not open")
    monkeypatch.setattr(MACOS, "open_link", fails)
    status, body, _ = c.call("POST", url, {"project": pid})
    assert status == 500 and body["detail"] == "the app did not open"


def _read(rel: str) -> str:
    with open(os.path.join(REPO, rel), encoding="utf-8") as fh:
        return fh.read()


def test_the_link_is_drawn_only_by_code_the_app_does_not_copy():
    """The app copies ``web/src/project-page/`` (its ``scripts/sync_project_
    page.py``). Nothing there draws the link or calls its routes; the top
    bar draws it on the project page only, and the link shows only once
    Orbit's own host answers ``GET /api/plugin/orbital``."""
    shared = os.path.join(REPO, "web", "src", "project-page")
    for root, _dirs, names in os.walk(shared):
        for name in names:
            with open(os.path.join(root, name), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            assert "OrbitalLink" not in text and "/api/plugin/orbital" not in text, name
    users = []
    for root, _dirs, names in os.walk(os.path.join(REPO, "web", "src")):
        for name in names:
            if name.endswith((".ts", ".tsx")):
                rel = os.path.relpath(os.path.join(root, name), REPO)
                if "<OrbitalLink" in _read(rel):
                    users.append(rel)
    assert users == [os.path.join("web", "src", "shared", "TopBar.tsx")]
    top = _read("web/src/shared/TopBar.tsx")
    assert "route.page === 'project'" in top
    link = _read("web/src/shared/OrbitalLink.tsx")
    assert "client.orbital()" in link and "link === true" in link
