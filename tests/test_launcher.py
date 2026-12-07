# SPDX-License-Identifier: GPL-3.0-or-later
"""The launcher (``launcher.py``): one per state folder, a client of the host,
what it remembers, where its windows go, start at login, Orbit.app, and that
the agent side never touches it. No window opens here: the shell is a
stand-in, and the macOS pieces that need no screen are called directly."""

from __future__ import annotations

import json
import os
import plistlib
import re
import subprocess
import sys
import threading
import time

import pytest

from orbital_plugin import host as orbit_host
from orbital_plugin import launcher as L
from orbital_plugin.core import hostos, paths
from orbital_plugin.core.hostos.linux import Linux
from orbital_plugin.core.hostos.macos import MacOS
from orbital_plugin.core.hostos.windows import Windows

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAC = sys.platform == "darwin"
SCREEN = {"frame": (0, 0, 1728, 1117), "visible": (0, 38, 1728, 1009)}   # menu bar 38, Dock 70


@pytest.fixture
def state(monkeypatch, tmp_path):
    s = paths.state_dir()
    os.makedirs(s, exist_ok=True)
    monkeypatch.setenv(L.LOGIN_FOLDER_ENV, str(tmp_path / "LaunchAgents"))
    monkeypatch.setenv(L.LOGIN_LABEL_ENV, "dev.orbit.launcher.test")
    yield s
    orbit_host.stop(state=s)
    assert not orbit_host.held(s)


# --------------------------------------------------------------------------
# What it remembers
# --------------------------------------------------------------------------


def test_the_place_file_round_trips_and_defaults(state):
    assert L.read_place(state) == {"form": "float", "x": None, "y": None, "login_set": False,
                                   "bar_note": False}
    L.write_place(state, {"form": "menubar", "x": 18, "y": 666, "login_set": True, "other": 1})
    assert json.load(open(os.path.join(state, "launcher.json"))) == {
        "form": "menubar", "x": 18, "y": 666, "login_set": True, "bar_note": False}
    assert L.read_place(state) == {"form": "menubar", "x": 18, "y": 666, "login_set": True,
                                   "bar_note": False}
    L.write_place(state, {**L.read_place(state), "bar_note": True})
    assert L.read_place(state)["bar_note"] is True


@pytest.mark.parametrize("text", ["not json", "[1, 2]", '{"form": "tab", "x": true, "y": "3"}'])
def test_a_place_file_of_another_shape_gives_the_defaults(state, text):
    with open(os.path.join(state, "launcher.json"), "w") as fh:
        fh.write(text)
    assert L.read_place(state) == {"form": "float", "x": None, "y": None, "login_set": False,
                                   "bar_note": False}


# --------------------------------------------------------------------------
# Where things go (the prototype's placeRest, the drop, placePanel)
# --------------------------------------------------------------------------


def test_the_mark_rests_on_the_right_edge_at_first_and_where_it_was_put_after():
    assert L.rest_point({"x": None, "y": None}, [SCREEN]) == (1728 - 46 - 18, round(1117 * .56))
    assert L.rest_point({"x": 18, "y": 500}, [SCREEN]) == (18, 500)
    # put somewhere a screen no longer has: kept inside the screen it is on
    assert L.rest_point({"x": 5000, "y": -40}, [SCREEN]) == (1728 - 46 - 10, 38 + 10)


def test_a_drop_lands_on_the_nearer_edge_or_in_the_menu_bar():
    assert L.drop_point(300, 600, [SCREEN]) == (18, 600)
    assert L.drop_point(1200, 600, [SCREEN]) == (1728 - 46 - 18, 600)
    assert L.drop_point(400, 4, [SCREEN]) is None              # on the menu bar: it goes in
    assert L.near_bar(11, [SCREEN], 400) and not L.near_bar(12, [SCREEN], 400)


def test_the_panel_opens_beside_the_mark_away_from_its_edge():
    x, y, w, h = L.place_panel("float", [SCREEN], mark=(1664, 400))
    assert (w, h) == (580, 48 + 8 * 52 + 8)
    assert x == 1664 - 14 - 580 and y == 400 + 23 - 60       # left of a mark on the right
    x, y, _w, _h = L.place_panel("float", [SCREEN], mark=(18, 625))
    assert x == 18 + 46 + 14                                    # right of a mark on the left
    _x, y, _w, h = L.place_panel("float", [SCREEN], mark=(18, 1000))
    assert y + h == 38 + 1009 - 16                              # kept above the Dock
    _x, y, _w, _h = L.place_panel("float", [SCREEN], mark=(18, 40))
    assert y == 38 + 10                                         # and under the menu bar


def test_the_panel_opens_under_the_menu_bar_item():
    x, y, w, _h = L.place_panel("menubar", [SCREEN], item=(1022, 7.5, 34, 22))
    assert y == 38 + 6 and x == round(1039 - 580 + 64)
    x, _y, w, _h = L.place_panel("menubar", [SCREEN], item=(1700, 7.5, 24, 22))
    assert x + w == 1728 - 8                                    # never past the screen's edge


# --------------------------------------------------------------------------
# The logo is the prototype's, unchanged
# --------------------------------------------------------------------------


# The prototype's logo (``logoSvg`` in prototypes/launcher/index.html), held
# here so the check also runs where the prototypes are not (the public source).
LOGO_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="26 29 136 136"><circle cx="95.5" '
    'cy="95.5" r="51" fill="#F4A38C"/><path d="M142.5 60C138 97 117 129 62 140" fill="none" '
    'stroke="${ink}" stroke-width="4.6" stroke-linecap="round"/><path d="M30 122Q53 122 70 '
    '141.5V161H45Q30 161 30 146Z" fill="${ink}"/><circle cx="144" cy="47.5" r="14.5" '
    'fill="#C1292E"/></svg>')
PROTOTYPE = os.path.join(REPO, "prototypes", "launcher", "index.html")


@pytest.mark.skipif(not os.path.isfile(PROTOTYPE), reason="no prototypes/ in this tree")
def test_the_held_logo_is_the_prototype_s():
    with open(PROTOTYPE, encoding="utf-8") as fh:
        page = fh.read()
    assert re.search(r"const logoSvg = \(ink\) => `([^`]*)`", page).group(1) == LOGO_TEMPLATE


def test_the_mark_draws_the_prototype_s_logo_exactly():
    for ink in ("#1A1A2E", "#E8EAED"):
        assert L.logo_svg(ink) == LOGO_TEMPLATE.replace("${ink}", ink)
    mark = L.mark_page()
    assert L._svg_uri(L.logo_svg("#1A1A2E")) in mark and L._svg_uri(L.logo_svg("#E8EAED")) in mark


# --------------------------------------------------------------------------
# One per state folder, a client of the host
# --------------------------------------------------------------------------


class FakeShell:
    """The shell as a test sees it: no window. ``run`` waits until the
    launcher waits on the host, then plays ``script``."""

    def __init__(self, controller, script):
        self.controller = controller
        self.script = script
        self.stopped = threading.Event()
        self.calls = []

    def on_main(self, fn):
        fn()

    def screens(self):
        return [SCREEN]

    def show_mark(self, x, y):
        self.calls.append(("mark", x, y))

    item_visible = True

    def place_item(self, done, reveal=False):
        self.calls.append(("item",))
        done(self.item_visible)

    def hide_item(self):
        self.calls.append(("no item",))

    def fly_in(self, note=None):
        self.calls.append(("fly", note))

    def notice(self, text):
        self.calls.append(("notice", text))

    def mark_point(self):
        return (1664, 625)

    def open_panel(self, rect, origin, plate):
        self.calls.append(("panel", rect, plate))

    def close_panel(self, animate=True):
        self.calls.append(("close",))

    def move_mark(self, x, y):
        self.calls.append(("move", x, y))

    def load_panel(self, url):
        self.calls.append(("load", url))

    def set_count(self, n):
        self.calls.append(("count", n))

    def page_ready(self, on):
        self.calls.append(("ready", on))

    def pulse(self):
        self.calls.append(("pulse",))

    def resize_panel(self, h):
        self.calls.append(("resize", h))

    def set_panel_room(self, h):
        self.calls.append(("room", h))

    def stop(self):
        self.stopped.set()

    def run(self):
        self.controller.started()
        state = self.controller.state
        assert orbit_host.held(state, L.LAUNCHER_LOCK)
        until = time.monotonic() + 20
        while time.monotonic() < until:
            facts = orbit_host.running(state)
            if facts and facts.facts["clients"]["launcher"] == 1:
                break
            time.sleep(0.05)
        self.script(self)
        assert self.stopped.wait(20)


def run_with(monkeypatch, script):
    shells = []

    def make(controller):
        shells.append(FakeShell(controller, script))
        return shells[-1]
    monkeypatch.setattr(type(hostos.current()), "launcher_shell", lambda self, c: make(c))
    monkeypatch.setattr(L, "system_lang", lambda: "en")
    for name in ("hold_stop_signals", "watch_stop_signals"):
        monkeypatch.setattr(type(hostos.current()), name, lambda self, *a: None)
    assert L.run() == 0
    return shells[0]


def test_the_launcher_starts_the_host_and_ends_with_orbit_quit(state, monkeypatch, capsys):
    assert orbit_host.running(state) is None

    def script(shell):
        host = orbit_host.running(state)
        assert host is not None and host.facts["client_pids"]["launcher"] == os.getpid()
        assert host.call("POST", "/api/plugin/launcher/panel")[0] == 200
        until = time.monotonic() + 5
        while not any(c[0] == "panel" for c in shell.calls) and time.monotonic() < until:
            time.sleep(0.05)
        assert cli_quit() == 0                       # orbit quit: the host, and with it the launcher
    shell = run_with(monkeypatch, script)
    assert ("mark", 1728 - 46 - 18, round(1117 * .56)) in shell.calls
    assert any(c[0] == "panel" and c[2] is True for c in shell.calls)
    assert not orbit_host.held(state, L.LAUNCHER_LOCK)
    assert orbit_host.running(state) is None


def cli_quit():
    from orbital_plugin import cli
    return cli.main(["quit"])


def test_one_launcher_per_state_folder(state, capsys):
    host, _ = orbit_host.ensure_running(state)
    got = []

    def wait():
        got.append(host.call("GET", "/api/plugin/clients/launcher/next?timeout=10&client=0",
                             timeout=20))
    t = threading.Thread(target=wait)
    t.start()
    lock = orbit_host.InstanceLock(state, L.LAUNCHER_LOCK)
    assert lock.acquire()
    try:
        time.sleep(0.2)
        assert L.run() == 0                       # a second launcher: asks the first for its panel
        assert "already running" in capsys.readouterr().out
        t.join(20)
        assert got == [(200, {"do": "panel"})]
    finally:
        lock.release()


def test_the_menu_s_quit_ends_the_launcher_and_leaves_the_host(state, monkeypatch):
    def script(shell):
        assert [k for k, *_rest in shell.controller.menu_items()] == [
            "dashboard", "login", "listed", "terminal", "form", "quit"]
        shell.controller.menu("quit")
    run_with(monkeypatch, script)
    assert not orbit_host.held(state, L.LAUNCHER_LOCK)
    assert orbit_host.running(state) is not None


def test_the_form_and_the_place_are_remembered(state, monkeypatch):
    def script(shell):
        c = shell.controller
        c.mark_dropped(300, 600)                  # dragged to the left half
        c.put_away = lambda: shell.calls.append(("away",))
        c.mark_dropped(400, 3)                    # dropped on the menu bar
        shell.controller.menu("quit")
    shell = run_with(monkeypatch, script)
    assert L.read_place(state)["x"] == 18 and L.read_place(state)["y"] == 600
    assert ("away",) in shell.calls

    L.write_place(state, {**L.read_place(state), "form": "menubar"})
    shell = run_with(monkeypatch, lambda s: s.controller.menu("quit"))
    assert shell.calls[0] == ("item",)            # starts in the menu bar, as it was left


def test_a_host_replaced_by_another_build_restarts_the_launcher(monkeypatch):
    clients = orbit_host.Clients()
    clients.close_all(wait=0, restart=True)
    assert clients.next("launcher", 1) == {"do": "close", "restart": True}
    plain = orbit_host.Clients()
    plain.close_all(wait=0)
    assert plain.next("window", 1) == {"do": "close"}


# --------------------------------------------------------------------------
# Start at login
# --------------------------------------------------------------------------


def test_the_launch_agent_s_content(tmp_path):
    item = MacOS().login_item(["/x/python", "-I", "-m", "orbital_plugin.cli", "launcher"],
                              "dev.orbit.launcher", {"ORBITAL_PLUGIN_HOME": "/s"})
    assert item == {"Label": "dev.orbit.launcher",
                    "ProgramArguments": ["/x/python", "-I", "-m", "orbital_plugin.cli", "launcher"],
                    "RunAtLoad": True, "ProcessType": "Interactive",
                    "LimitLoadToSessionType": "Aqua",
                    "EnvironmentVariables": {"ORBITAL_PLUGIN_HOME": "/s"}}
    assert "KeepAlive" not in item               # launchd never restarts a launcher that quit
    assert "EnvironmentVariables" not in MacOS().login_item(["/x"], "l")


def test_start_at_login_on_off_and_is_it_on(tmp_path):
    mac, folder = MacOS(), str(tmp_path / "LaunchAgents")
    assert mac.starts_at_login(label="dev.t", folder=folder) is False
    mac.start_at_login(["/x/python", "launcher"], label="dev.t", folder=folder)
    path = os.path.join(folder, "dev.t.plist")
    with open(path, "rb") as fh:
        assert plistlib.load(fh)["ProgramArguments"] == ["/x/python", "launcher"]
    assert mac.starts_at_login(label="dev.t", folder=folder) is True
    assert mac.starts_at_login(label="dev.other", folder=folder) is False
    mac.start_at_login(None, label="dev.t", folder=folder)
    assert not os.path.exists(path) and mac.starts_at_login(label="dev.t", folder=folder) is False
    mac.start_at_login(None, label="dev.t", folder=folder)          # off twice: nothing to remove
    assert mac.login_item_path("dev.orbit.launcher") == os.path.expanduser(
        "~/Library/LaunchAgents/dev.orbit.launcher.plist")


@pytest.mark.skipif(not MAC, reason="the LaunchAgent is macOS's")
def test_the_switch_carries_the_overrides_and_its_own_name(state, tmp_path, monkeypatch):
    monkeypatch.setenv(L.PAGE_ENV, "/proto")
    orbit_host.start_at_login(True)
    path = os.path.join(str(tmp_path / "LaunchAgents"), "dev.orbit.launcher.test.plist")
    with open(path, "rb") as fh:
        item = plistlib.load(fh)
    assert item["ProgramArguments"][1:] == ["-I", "-m", "orbital_plugin.cli", "launcher"]
    assert os.path.isabs(item["ProgramArguments"][0])
    env = item["EnvironmentVariables"]
    assert env[paths.STATE_ENV] == state and env[L.PAGE_ENV] == "/proto"
    assert L.starts_at_login() is True
    orbit_host.start_at_login(False)
    assert not os.path.exists(path) and L.starts_at_login() is False
    assert not os.path.exists(os.path.expanduser("~/Library/LaunchAgents/dev.orbit.launcher.test.plist"))


@pytest.mark.skipif(not MAC, reason="the LaunchAgent is macOS's")
def test_start_at_login_is_set_once_on_the_first_run(state, monkeypatch, tmp_path):
    place = L.read_place(state)
    L._first_run_login(state, place)
    assert L.starts_at_login() and L.read_place(state)["login_set"] is True
    L.set_start_at_login(False)                  # the person turns it off
    L._first_run_login(state, L.read_place(state))
    assert not L.starts_at_login()               # and it stays off


def test_a_scratch_run_never_registers_under_the_real_name(state, monkeypatch):
    """Overridden state with no folder and name of its own: start at login is
    not touched (so a test or a scratch run never writes the person's
    ~/Library/LaunchAgents)."""
    monkeypatch.delenv(L.LOGIN_FOLDER_ENV)
    monkeypatch.delenv(L.LOGIN_LABEL_ENV)
    called = []
    monkeypatch.setattr(L, "set_start_at_login", lambda on: called.append(on))
    place = L.read_place(state)
    L._first_run_login(state, place)
    assert called == [] and place["login_set"] is False


def test_a_scratch_run_s_menu_never_writes_the_person_s_launch_agent(state, monkeypatch):
    """The menu's tick and ``host.start_at_login`` on overridden state with
    no folder and name of its own: refused before the system is asked, so
    no scratch run can write (or remove) ~/Library/LaunchAgents."""
    monkeypatch.delenv(L.LOGIN_FOLDER_ENV)
    monkeypatch.delenv(L.LOGIN_LABEL_ENV)
    asked = []
    monkeypatch.setattr(type(hostos.current()), "start_at_login",
                        lambda self, argv, **kw: asked.append((argv, kw)))
    c = L.Launcher(state, None, L.read_place(state))
    c.menu("login")
    for on in (True, False):
        with pytest.raises(OSError):
            L.set_start_at_login(on)
        with pytest.raises(OSError):
            orbit_host.start_at_login(on)
    monkeypatch.setenv(L.LOGIN_LABEL_ENV, "dev.orbit.launcher.test")     # a name, no folder
    with pytest.raises(OSError):
        L.set_start_at_login(True)
    assert asked == []


# --------------------------------------------------------------------------
# Windows and Linux: named stubs
# --------------------------------------------------------------------------


@pytest.mark.parametrize("system", [Windows, Linux])
@pytest.mark.parametrize("method,args", [("launcher_shell", (None,)),
                                         ("make_launcher_app", ("/a", ["orbit"])),
                                         ("pass_focus_to", (1,)), ("starts_at_login", ()),
                                         ("start_at_login", (["orbit", "launcher"],))])
def test_other_systems_have_named_stubs(system, method, args):
    with pytest.raises(hostos.NotBuiltForPlatform) as e:
        getattr(system(), method)(*args)
    assert e.value.platform == system.name
    assert getattr(system, method).__doc__.startswith("Stub.")


# --------------------------------------------------------------------------
# The panel's scratch page
# --------------------------------------------------------------------------


def test_the_prototype_page_is_served_only_on_a_scratch_run(state, monkeypatch, tmp_path):
    monkeypatch.delenv(L.PAGE_ENV, raising=False)
    from orbital_plugin.server import LocalServer
    srv = LocalServer(None)
    L.register_routes(srv)
    srv.start()
    try:
        def get(name):
            return orbit_host.call(srv.port, srv.token, "GET", f"/scratch/launcher/{name}")[0]
        assert get("index.html") == 404
        (tmp_path / "proto").mkdir()
        (tmp_path / "proto" / "index.html").write_text("<p>prototype</p>")
        (tmp_path / "secret.txt").write_text("no")
        monkeypatch.setenv(L.PAGE_ENV, str(tmp_path / "proto"))
        assert get("index.html") == 200
        assert get("..%2Fsecret.txt") == 404 and get(".hidden") == 404
    finally:
        srv.shutdown()


# --------------------------------------------------------------------------
# Orbit.app
# --------------------------------------------------------------------------


@pytest.mark.skipif(not MAC, reason="the application bundle is macOS's")
def test_orbit_app_is_a_minimal_bundle_that_runs_the_launcher(tmp_path):
    argv = ["/x/python", "-I", "-m", "orbital_plugin.cli", "launcher"]
    path = MacOS().make_launcher_app(str(tmp_path), argv, env={"ORBITAL_PLUGIN_HOME": "/s p"})
    assert path == str(tmp_path / "Orbit.app")
    with open(os.path.join(path, "Contents", "Info.plist"), "rb") as fh:
        info = plistlib.load(fh)
    assert info["CFBundleExecutable"] == "orbit-launcher" and info["LSUIElement"] is True
    assert info["CFBundleIdentifier"] == "dev.orbit.app" and info["CFBundlePackageType"] == "APPL"
    exe = os.path.join(path, "Contents", "MacOS", "orbit-launcher")
    assert os.access(exe, os.X_OK)
    assert open(exe).read() == ("#!/bin/sh\nexport ORBITAL_PLUGIN_HOME='/s p'\n"
                                "exec /x/python -I -m orbital_plugin.cli launcher\n")
    if "CFBundleIconFile" in info:
        assert os.path.getsize(os.path.join(path, "Contents", "Resources", "Orbit.icns")) > 1000
    # made again: replaced; another app of that name: never
    assert MacOS().make_launcher_app(str(tmp_path), argv) == path
    other = tmp_path / "x" / "Orbit.app" / "Contents"
    other.mkdir(parents=True)
    with open(other / "Info.plist", "wb") as fh:
        plistlib.dump({"CFBundleIdentifier": "com.someone.else"}, fh)
    with pytest.raises(FileExistsError):
        MacOS().make_launcher_app(str(tmp_path / "x"), argv)


# --------------------------------------------------------------------------
# The motion's numbers (the prototype's paintMorph)
# --------------------------------------------------------------------------


@pytest.mark.skipif(not MAC, reason="the shell is macOS's")
def test_the_grow_starts_as_the_plate_and_ends_as_the_panel():
    from orbital_plugin.core.hostos.macos_launcher import morph_frame
    r0, p = (600, 100, 44, 44, 22), (0, 40, 580, 472)
    a = morph_frame(True, 0, r0, p, True)
    assert a["rect"] == (600, 100, 44, 44) and a["radius"] == 22
    assert (a["plate"], a["material"], a["content"]) == (1, 0, 0)
    b = morph_frame(True, 1, r0, p, True)
    assert b["rect"] == p and b["radius"] == 14 and (b["plate"], b["material"], b["content"]) == (0, 1, 1)
    c = morph_frame(False, 1, r0, p, True)
    assert c["rect"] == (600, 100, 44, 44) and c["plate"] == 1 and c["content"] == 0
    assert morph_frame(True, .5, r0, p, False)["plate"] == 0      # from the menu bar: no plate


# --------------------------------------------------------------------------
# Nothing an agent runs touches it
# --------------------------------------------------------------------------


def test_the_agent_side_never_imports_the_launcher():
    code = ("import sys, json\n"
            "import orbital_plugin.cli, orbital_plugin.hooks, orbital_plugin.mcp_server\n"
            "print(json.dumps(sorted(m for m in sys.modules if m.startswith("
            "('orbital_plugin.launcher', 'orbital_plugin.core.hostos.macos_launcher', 'AppKit', "
            "'WebKit', 'objc')))))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []


def test_the_agent_side_never_names_the_launcher():
    for name in ("hooks.py", "mcp_server.py"):
        with open(os.path.join(REPO, "src", "orbital_plugin", name), encoding="utf-8") as fh:
            text = fh.read()
        assert "launcher" not in text, name
