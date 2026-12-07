# SPDX-License-Identifier: GPL-3.0-or-later
"""The launcher's real panel: the page the launcher loads, the bridge the page
uses (close, the dashboard at an address, the panel's height, Esc), the
count on the mark, a host that sends a window to a dashboard address, the
first run that ends with the launcher, and the page's own rules (run by
node). No window opens and no agent starts here."""

from __future__ import annotations

import os
import shutil
import subprocess
from urllib.parse import parse_qs, urlsplit

import pytest

from orbital_plugin import firstrun
from orbital_plugin import host as orbit_host
from orbital_plugin import launcher as L
from orbital_plugin.core import hostos, paths
from orbital_plugin.core.hostos.linux import Linux
from orbital_plugin.core.hostos.macos import MacOS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCREEN = {"frame": (0, 0, 1728, 1117), "visible": (0, 38, 1728, 1009)}


class Shell:
    """The shell as the controller sees it, no window."""

    def __init__(self):
        self.calls = []

    def on_main(self, fn):
        fn()

    def screens(self):
        return [SCREEN]

    def mark_point(self):
        return (1664, 625)

    def __getattr__(self, name):
        def record(*a, **k):
            self.calls.append((name, *a))
        return record


class FakeHost:
    def __init__(self, answers=None):
        self.sent = []
        self.answers = answers or {}

    def url(self, page="/"):
        sep = "&" if "?" in page else "?"
        return f"http://127.0.0.1:1{page}{sep}token=t"

    def call(self, method, path, body=None, timeout=None):
        self.sent.append((method, path, body))
        for prefix, answer in self.answers.items():
            if path.startswith(prefix):
                return answer(path) if callable(answer) else answer
        return 200, {"ok": True}


def make(state, host=None):
    c = L.Launcher(state, host or FakeHost(), L.read_place(state), lang="zh")
    c.shell = Shell()
    return c


@pytest.fixture
def state():
    s = paths.state_dir()
    os.makedirs(s, exist_ok=True)
    return s


# --------------------------------------------------------------------------
# The page it loads
# --------------------------------------------------------------------------


def test_the_panel_loads_the_built_page_in_the_system_s_language(state, monkeypatch):
    monkeypatch.delenv(L.PAGE_ENV, raising=False)
    url = make(state).panel_url()
    parts = urlsplit(url)
    assert parts.path == "/launcher.html"
    q = parse_qs(parts.query)
    assert q["lang"] == ["zh"] and q["home"] == [paths.home()] and q["token"] == ["t"]


def test_a_scratch_run_still_loads_its_own_page(state, monkeypatch, tmp_path):
    monkeypatch.setenv(L.PAGE_ENV, str(tmp_path))
    assert urlsplit(make(state).panel_url()).path == L.PANEL_PAGE


def test_the_page_is_built_and_the_system_has_a_launcher(monkeypatch, tmp_path):
    monkeypatch.setenv(paths.STATIC_ENV, str(tmp_path))
    monkeypatch.setattr(L.hostos, "current", lambda: MacOS())
    assert not L.page_built() and not L.available()
    (tmp_path / "launcher.html").write_text("<p>panel</p>")
    assert L.page_built() and L.available()
    monkeypatch.setattr(L.hostos, "current", lambda: Linux())       # a named stub: no launcher there
    assert not L.available()


# --------------------------------------------------------------------------
# The bridge: what the page asks
# --------------------------------------------------------------------------


def test_the_page_takes_esc_once_it_is_ready(state):
    c = make(state)
    c.page_message({"do": "ready"})
    assert ("page_ready", True) in c.shell.calls


def test_close_closes_and_a_start_pulses_the_mark(state):
    c = make(state)
    c.panel_open = True
    c.page_message({"do": "close"})
    assert c.shell.calls == [("close_panel", True)] and not c.panel_open
    c.panel_open = True
    c.page_message({"do": "close", "pulse": "1"})
    assert c.shell.calls[-2:] == [("close_panel", True), ("pulse",)]


def test_a_start_s_application_comes_to_the_front_after_the_panel_closes(state):
    """The host opened it and cannot give it the focus (a background
    program); the launcher, which has the person's click, does, once its
    panel has closed. Only an application's id is taken."""
    c = make(state)
    c.panel_open = True
    c.page_message({"do": "close", "pulse": "1", "front": "com.openai.codex"})
    assert c.shell.calls == [("close_panel", True), ("pulse",), ("bring_app_forward", "com.openai.codex")]
    for bad in ("", "../x", "a b", "com.x;rm", "x" * 300, None):
        c.shell.calls.clear()
        c.panel_open = True
        c.page_message({"do": "close", "pulse": "1", "front": bad})
        assert c.shell.calls == [("close_panel", True), ("pulse",)], bad


def test_the_dashboard_window_brings_a_start_s_application_forward(monkeypatch):
    """The dashboard's page asks its own window (``js_api``): the same hand-
    over, on systems where it is built; an id that is not one is refused."""
    from orbital_plugin import app
    asked = []
    monkeypatch.setattr(hostos.current(), "bring_app_forward", lambda a, **k: asked.append(a))
    api = app.WindowApi()
    assert api.front("com.mitchellh.ghostty") is True and asked == ["com.mitchellh.ghostty"]
    assert api.front("a b") is False and api.front(7) is False and asked == ["com.mitchellh.ghostty"]
    assert Linux().app_id("/x.app") is None and Linux().terminal_app_id("ghostty") is None
    with pytest.raises(hostos.NotBuiltForPlatform):
        Linux().bring_app_forward("x")


def test_the_panel_takes_the_height_the_page_reports_and_opens_at_it(state):
    c = make(state)
    c.page_message({"do": "size", "h": "504"})
    assert c.panel_h == 504 and ("resize_panel", 504) in c.shell.calls
    c.page_message({"do": "size", "h": "504"})                          # the same: nothing more
    assert c.shell.calls.count(("resize_panel", 504)) == 1
    c.page_message({"do": "size", "h": "9999"})
    assert c.panel_h == L.PANEL_H_MAX
    c.page_message({"do": "size", "h": "nope"})
    assert c.panel_h == L.PANEL_H_MAX
    c.page_message({"do": "size", "h": "56"})
    c.open_panel()
    (name, rect, _origin, plate), = [x for x in c.shell.calls if x[0] == "open_panel"]
    assert rect[3] == 56 and plate is True
    # placed as the full list is: the top does not move as the list narrows
    assert rect[1] == L.place_panel("float", [SCREEN], mark=(1664, 625))[1]


def test_the_dashboard_opens_at_the_address_the_page_gives(state, monkeypatch):
    host = FakeHost({"/api/plugin/host": (200, {"client_pids": {"window": 4242}})})
    c = make(state, host)
    monkeypatch.setattr(orbit_host, "held", lambda s, name="host.lock": name == "window.lock")
    page = "/#project=p1&file=docs%2Fa.md"
    c.page_message({"do": "dashboard", "page": page})
    assert ("POST", "/api/plugin/window/front", {"page": page}) in host.sent
    assert ("bring_forward", 4242) in c.shell.calls
    c.page_message({"do": "dashboard", "page": "https://elsewhere.example/"})   # not a page of ours
    assert host.sent[-2] == ("POST", "/api/plugin/window/front", {"page": "/"})


def test_a_window_just_started_is_sent_only_once_that_window_waits(state, monkeypatch):
    # a window closed a moment ago still counts as waiting (pid 11); the new one is 22
    answers = iter([{"clients": {"window": 1}, "client_pids": {"window": 11}},
                    {"clients": {"window": 1}, "client_pids": {"window": 11}},
                    {"clients": {"window": 1}, "client_pids": {"window": 22}}])
    host = FakeHost({"/api/plugin/host": lambda _p: (200, next(answers))})
    c = make(state, host)
    monkeypatch.setattr(L.time, "sleep", lambda _s: None)
    c._send_when_open("/#file=%2Fw%2Fa.md", 22)
    fronts = [x for x in host.sent if x[1] == "/api/plugin/window/front"]
    assert fronts == [("POST", "/api/plugin/window/front", {"page": "/#file=%2Fw%2Fa.md"})]
    assert len([x for x in host.sent if x[1] == "/api/plugin/host"]) == 3


def test_a_window_just_started_is_sent_to_the_address_once_it_waits(state, monkeypatch):
    waits = iter([0, 0, 1])
    host = FakeHost({"/api/plugin/host": lambda _p: (200, {"clients": {"window": next(waits)}})})
    c = make(state, host)
    monkeypatch.setattr(L.time, "sleep", lambda _s: None)
    c._send_when_open("/#project=p1&file=a.md")
    assert host.sent[-1] == ("POST", "/api/plugin/window/front", {"page": "/#project=p1&file=a.md"})


def test_a_window_waits_for_its_first_load_before_it_goes_to_a_page(state, monkeypatch):
    """The cause of "this page was not opened by orbit": a window just
    opened was sent elsewhere while its first load (the address with the
    token that sets its cookie) was still running, which cancelled it."""
    import threading

    from orbital_plugin import app as plugin_app

    class Win:
        def __init__(self):
            self.events = type("E", (), {"loaded": threading.Event()})()
            self.loads = []

        def load_url(self, url):
            self.loads.append((url, self.events.loaded.is_set()))

        def restore(self): pass
        def show(self): pass
        def destroy(self): pass

    msgs = iter([(200, {"do": "front", "page": "/#file=%2Fw%2Fa.md"}),
                 (200, {"do": "front", "page": "/#project=p&file=b.md"}), (200, {"do": "close"})])

    class H:
        origin = "http://127.0.0.1:9"

        def call(self, *_a, **_k):
            return next(msgs)
    monkeypatch.setattr(plugin_app.hostos, "current", lambda: type("S", (), {"bring_to_front": lambda self: None})())
    win = Win()
    t = threading.Thread(target=plugin_app._listen, args=(H(), win, state), daemon=True)
    t.start()
    t.join(0.3)
    assert win.loads == []                       # still waiting for the first load
    win.events.loaded.set()
    t.join(0.3)
    win.events.loaded.clear()                    # a move within the page never says it finished
    t.join(5)
    assert not t.is_alive()                      # the second is not held up waiting for that
    assert [u for u, _ in win.loads] == ["http://127.0.0.1:9/#file=%2Fw%2Fa.md",
                                         "http://127.0.0.1:9/#project=p&file=b.md"]
    assert win.loads[0][1] is True


def test_the_token_goes_before_an_address_s_fragment():
    h = orbit_host.Host(9, "tok", {})
    assert h.url("/#project=p&file=a.md") == "http://127.0.0.1:9/?token=tok#project=p&file=a.md"
    assert h.url("/setup?first=1") == "http://127.0.0.1:9/setup?first=1&token=tok"


def test_the_panel_drags_by_its_top_in_the_floating_form_only(state):
    c = make(state)
    c.page_message({"do": "drag", "x": "900", "y": "400"})
    assert not [x for x in c.shell.calls if x[0] == "drag_panel"]          # not open: nothing
    c.panel_open = True
    c.page_message({"do": "drag", "x": "900", "y": "400.5"})
    assert ("drag_panel", 900.0, 400.5) in c.shell.calls
    c.page_message({"do": "drag", "x": "nope", "y": "1"})
    assert len([x for x in c.shell.calls if x[0] == "drag_panel"]) == 1
    c.place["form"] = "menubar"
    c.page_message({"do": "drag", "x": "1", "y": "1"})
    assert len([x for x in c.shell.calls if x[0] == "drag_panel"]) == 1


def test_the_page_is_told_how_tall_the_panel_can_grow_where_it_opens(state):
    # an agent picker opened in a short panel grows it (web/src/launcher/logic.ts fitPicker) as far as
    # the screen's visible frame allows under the panel's top, the Dock's margin kept
    c = make(state)
    c.open_panel()
    rect = [x for x in c.shell.calls if x[0] == "open_panel"][-1][1]
    vy, vh = SCREEN["visible"][1], SCREEN["visible"][3]
    assert ("set_panel_room", min(L.PANEL_H_MAX, vy + vh - 16 - rect[1])) in c.shell.calls
    assert L.panel_room(rect, [SCREEN]) >= L.PANEL_H                      # place_panel keeps a full list's room
    assert L.panel_room((0, 1000, 580, 108), [SCREEN]) == L.PANEL_H_MIN   # never less than the page's least
    c.place["form"] = "menubar"
    c.shell.item_rect = lambda: (1500, 8, 24, 22)
    c.open_panel()
    rect = [x for x in c.shell.calls if x[0] == "open_panel"][-1][1]
    assert c.shell.calls[-1] == ("set_panel_room", L.panel_room(rect, [SCREEN])) and rect[1] == vy + 6
    c.panel_open = True
    c.place["form"] = "float"
    c.panel_dropped(300, 500)                   # dragged and let go: told again where it lands
    assert c.shell.calls[-1][0] == "set_panel_room"


def test_a_dragged_panel_lands_with_the_mark_and_is_placed_beside_it_again(state):
    c = make(state)
    c.panel_open = True
    c.panel_dropped(300, 500)                    # let go on the left half: the left edge
    to = L.drop_point(300, 500, [SCREEN])
    assert ("move_mark", *to) in c.shell.calls and L.read_place(state)["x"] == to[0]
    placed = [x for x in c.shell.calls if x[0] == "place_open_panel"][-1]
    assert placed[1] == L.place_panel("float", [SCREEN], mark=to)
    assert placed[1][0] > to[0]                  # the side away from the nearer edge: to its right
    assert placed[2] == (to[0] + 1, to[1] + 1, L.MARK - 2, L.MARK - 2, (L.MARK - 2) / 2)
    c.panel_dropped(800, 4)                      # on the menu bar: it goes in there
    placed = [x for x in c.shell.calls if x[0] == "place_item"][-1]
    placed[1](True)                              # once its item can be seen
    assert c.place["form"] == "menubar" and c.shell.calls[-1][0] == "fly_in"


# --------------------------------------------------------------------------
# Into the menu bar only where its item can be seen
# --------------------------------------------------------------------------

# The owner's 16-inch MacBook: a 38 pt menu bar and the notch from 771 to 956.
NOTCHED = {**SCREEN, "notch": (771, 956)}


def test_an_item_is_seen_only_on_the_menu_bar_out_of_the_notch_and_on_screen():
    def hidden(rect, onscreen=True, bar_shown=True, screens=(NOTCHED,)):
        return L.item_hidden(rect, list(screens), onscreen=onscreen, bar_shown=bar_shown)
    assert hidden((1200, 0, 34, 37)) is None                    # right of the notch, drawn
    assert hidden((500, 0, 34, 37)) is None                     # left of it: room there too
    assert hidden((886, 0, 34, 37)) == "notch"                  # where the owner's item went
    assert hidden((760, 0, 34, 37)) == "notch"                  # half behind it
    assert hidden((900, 0, 34, 37), screens=(SCREEN,)) is None  # no notch on that screen
    assert hidden((1200, 0, 0, 37)) == "size"
    assert hidden((0, 1117, 38, 37)) == "off"                   # a new item, not yet moved in
    assert hidden((1200, 300, 34, 37)) == "off"                 # not on the menu bar
    assert hidden((-50, 0, 34, 37)) == "off" and hidden((1720, 0, 34, 37)) == "off"
    assert hidden((1200, 0, 34, 37), onscreen=False) == "hidden"   # the window server has it off
    assert hidden((1200, 0, 34, 37), onscreen=None) is None        # cannot be told: where it is
    # the menu bar hides itself (or an app is full screen): only its place counts
    assert hidden((1200, -37, 34, 37), onscreen=False, bar_shown=False) is None
    assert hidden((886, -37, 34, 37), onscreen=False, bar_shown=False) == "notch"


class Placing(Shell):
    """A shell whose item is placed when the test says (``placed(visible)``)."""

    def place_item(self, done, reveal=False):
        self.calls.append(("place_item", reveal))
        self.done = done


def test_the_form_is_saved_only_once_the_item_can_be_seen(state):
    c = make(state)
    c.shell = Placing()
    c.mark_dropped(400, 4)                       # dropped on the menu bar
    assert ("place_item", False) in c.shell.calls
    assert L.read_place(state)["form"] == "float" and c.place["form"] == "float"
    c.menu("form")                               # asked again while it is being placed: once
    assert [x[0] for x in c.shell.calls].count("place_item") == 1
    c.shell.done(True)
    assert L.read_place(state)["form"] == "menubar"
    assert c.shell.calls[-1] == ("fly_in", "Orbit 在这里。右键可放回桌面。")


def test_the_note_under_the_item_shows_the_first_time_ever_only(state):
    c = make(state)
    c.shell = Placing()
    c.put_away()
    c.shell.done(True)
    assert c.shell.calls[-1][1] and L.read_place(state)["bar_note"] is True
    c.bring_back()
    c.put_away()
    c.shell.done(True)
    assert c.shell.calls[-1] == ("fly_in", None)
    again = make(state)                          # a launcher started later reads it
    again.shell = Placing()
    again.bring_back()
    again.put_away()
    again.shell.done(True)
    assert again.shell.calls[-1] == ("fly_in", None)


def test_no_room_in_the_menu_bar_keeps_the_mark_where_it_last_rested(state):
    c = make(state)
    c.mark_dropped(1200, 600)                    # rests on the right edge at 600
    rest = (1728 - 46 - 18, 600)
    c.shell = Placing()
    c.mark_dropped(1500, 3)                      # then dropped on the menu bar
    c.shell.done(False)                          # its item is behind the notch
    assert c.shell.calls[-3:] == [("hide_item",), ("move_mark", *rest),
                                  ("notice", "菜单栏没有空位")]
    assert L.read_place(state) == {**L.read_place(state), "form": "float", "x": rest[0],
                                   "y": rest[1], "bar_note": False}
    c.put_away()                                 # by the menu: the same, and it can be tried again
    assert [x[0] for x in c.shell.calls].count("place_item") == 2
    c.shell.done(False)
    assert c.shell.calls[-1] == ("notice", "菜单栏没有空位") and c.place["form"] == "float"


def test_a_launcher_left_in_a_menu_bar_with_no_room_starts_on_the_desktop(state):
    L.write_place(state, {"form": "menubar", "x": 1664, "y": 258, "login_set": True})
    c = make(state)
    c.shell = Placing()
    c.started()
    assert ("place_item", True) in c.shell.calls      # drawn at once: nothing flies at start
    c.shell.done(False)
    assert c.shell.calls[-3:] == [("hide_item",), ("show_mark", 1664, 258),
                                  ("notice", "菜单栏没有空位")]
    assert L.read_place(state)["form"] == "float"
    L.write_place(state, {**L.read_place(state), "form": "menubar"})
    c = make(state)
    c.shell = Placing()
    c.started()
    c.shell.done(True)                                 # it can be seen: it stays there
    assert c.shell.calls == [("place_item", True)] and L.read_place(state)["form"] == "menubar"


def test_the_notes_have_both_languages():
    for key in ("noRoom", "barNote"):
        assert L.words("en")[key] and L.words("zh")[key] and L.words("en")[key] != L.words("zh")[key]


def test_a_mark_let_go_just_under_the_menu_bar_rests_there():
    """The drop zone is the prototype's: the mark's top within 12 pt of the
    screen's top (its middle over a 38 pt menu bar). Let go lower, over the
    menu bar's lower part or just under it, it rests 10 pt under the menu
    bar."""
    assert L.drop_point(1500, 11, [SCREEN]) is None
    assert L.drop_point(1500, 12, [SCREEN]) == (1728 - 46 - 18, 38 + 10)
    assert L.drop_point(1500, 40, [SCREEN]) == (1728 - 46 - 18, 38 + 10)
    assert L.drop_point(1500, 60, [SCREEN]) == (1728 - 46 - 18, 60)


def test_the_host_sends_a_window_to_a_dashboard_address_and_nothing_else():
    assert "/" in orbit_host.PAGES and "/setup" in orbit_host.PAGES
    assert "/#project=p1&file=docs%2Fa.md" in orbit_host.PAGES
    for bad in ("/elsewhere", "https://x/", "/#a b", "/#a\nb", None, 3, "/#" + "x" * 5000):
        assert bad not in orbit_host.PAGES


# --------------------------------------------------------------------------
# The count on the mark
# --------------------------------------------------------------------------


def _pages(rows, now="2026-11-17T06:30:00+00:00"):
    def answer(path):
        q = parse_qs(urlsplit(path).query)
        off, lim = int(q["offset"][0]), int(q["limit"][0])
        return 200, {"now": now, "total": len(rows), "sessions": rows[off:off + lim]}
    return answer


def test_the_count_is_the_rows_the_feed_says_count():
    # the feed decides (Feed.counted); a red row that does not count is not counted here
    rows = [{"state": s, "counts": n, "at": "2026-11-17T06:00:00+00:00"}
            for s, n in (("needs", True), ("running", False), ("error", False), ("error", True),
                         ("unread", True), (None, False))]
    assert L.attention_count(FakeHost({"/api/plugin/launcher/sessions": _pages(rows)})) == 3


def test_the_count_reads_page_after_page_and_stops_at_a_month():
    recent = [{"state": "unread", "counts": True, "at": "2026-11-16T00:00:00+00:00"}] * 200
    old = [{"state": "unread", "counts": True, "at": "2026-09-01T00:00:00+00:00"}] * 200
    host = FakeHost({"/api/plugin/launcher/sessions": _pages(recent + old + old)})
    assert L.attention_count(host) == 400          # the page that reached a month old is the last
    assert len(host.sent) == 2
    assert L.attention_count(FakeHost({"/api/plugin/launcher/sessions": (503, None)})) == 0


def test_a_read_in_the_panel_reads_the_count_again_at_once(state):
    # the page marked a session read (POST /api/plugin/launcher/seen) and says so: the count's
    # thread is woken now instead of at its next COUNT_SECONDS, the panel still open
    c = make(state)
    c.panel_open = True
    assert not c._count_kick.is_set()
    c.page_message({"do": "count"})
    assert c._count_kick.is_set() and c.panel_open and c.shell.calls == []
    # with the count's own thread running: the new count is on the mark well before COUNT_SECONDS
    import threading
    import time
    rows = [{"state": "unread", "counts": True, "at": "2026-11-17T06:00:00+00:00"},
            {"state": "needs", "counts": True, "at": "2026-11-17T05:00:00+00:00"}]
    c = make(state, FakeHost({"/api/plugin/launcher/sessions": _pages(rows)}))
    t = threading.Thread(target=c.watch_count, daemon=True)
    t.start()
    try:
        end = time.monotonic() + 5
        while ("set_count", 2) not in c.shell.calls and time.monotonic() < end:
            time.sleep(0.01)
        assert ("set_count", 2) in c.shell.calls
        rows[0] = {**rows[0], "state": None, "counts": False}        # read
        began = time.monotonic()
        c.page_message({"do": "count"})
        while ("set_count", 1) not in c.shell.calls and time.monotonic() - began < 5:
            time.sleep(0.01)
        assert ("set_count", 1) in c.shell.calls and time.monotonic() - began < 1.0
    finally:
        c._stopping.set()
        c._count_kick.set()
        t.join(5)


def test_the_mark_carries_the_count_and_the_pulse(monkeypatch, tmp_path):
    page = L.mark_page()
    assert '<span class="bd" hidden></span>' in page and "k === 'count'" in page and "k === 'pulse'" in page
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    (fonts / "geist-600.woff2").write_bytes(b"wOF2font")
    monkeypatch.setenv(paths.STATIC_ENV, str(tmp_path))
    assert "data:font/woff2;base64,d09GMmZvbnQ=" in L.mark_page()


# --------------------------------------------------------------------------
# The first run ends with the launcher
# --------------------------------------------------------------------------


def test_the_front_door_is_the_launcher_where_there_is_one(monkeypatch):
    opened = []
    monkeypatch.setattr(L, "available", lambda: True)
    monkeypatch.setattr(firstrun, "open_launcher", lambda: opened.append("launcher") or True)
    monkeypatch.setattr(firstrun, "open_dashboard", lambda: opened.append("dashboard") or True)
    assert firstrun.open_front_door() == "launcher" and opened == ["launcher"]
    monkeypatch.setattr(L, "available", lambda: False)
    assert firstrun.open_front_door() == "dashboard" and opened[-1] == "dashboard"
    monkeypatch.setattr(L, "available", lambda: True)
    monkeypatch.setattr(firstrun, "open_launcher", lambda: False)        # it would not start
    assert firstrun.open_front_door() == "dashboard"
    monkeypatch.setattr(firstrun, "open_dashboard", lambda: False)
    assert firstrun.open_front_door() is None


def test_starting_the_launcher_runs_orbit_launcher_on_its_own(monkeypatch):
    got = []

    class System:
        def popen_new_session(self, argv, **kw):
            got.append(argv)
    monkeypatch.setattr(L.hostos, "current", lambda: System())
    assert L.start_detached() is True
    assert got == [L.launcher_argv()] and got[0][-2:] == ["orbital_plugin.cli", "launcher"]


def test_what_the_first_run_says_appeared():
    base = {"name": "Claude Code", "agent": "claude-code", "program": "orbit", "install": None,
            "known": True, "reads": True, "import": {"created": []}, "scan": {}}
    text = firstrun.render({**base, "front_door": "launcher", "dashboard": False})
    assert "Orbit's launcher appeared" in text and "dashboard is opening" not in text
    text = firstrun.render({**base, "front_door": "dashboard", "dashboard": True})
    assert "The dashboard is opening" in text and "launcher appeared" not in text


# --------------------------------------------------------------------------
# The page's own rules, and that it is a page of the build
# --------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("node") is None, reason="node runs the page's own tests")
def test_the_page_s_rules():
    # the panel's rules (launcher-logic) and the marks' one system (marks)
    files = sorted(os.path.join("web", "tests", f) for f in os.listdir(os.path.join(REPO, "web", "tests"))
                   if f.endswith(".test.ts"))
    assert os.path.join("web", "tests", "marks.test.ts") in files
    out = subprocess.run(["node", "--test", *files], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr


def test_the_build_has_the_panel_as_its_second_page():
    with open(os.path.join(REPO, "web", "vite.config.ts"), encoding="utf-8") as fh:
        config = fh.read()
    assert "launcher: here('launcher.html')" in config and "index: here('index.html')" in config
    with open(os.path.join(REPO, "web", "launcher.html"), encoding="utf-8") as fh:
        assert "/src/launcher/main.tsx" in fh.read()


def test_the_page_names_no_agent_outside_the_agents_file():
    """The launcher's page reads every agent's look from shared/agents.ts."""
    from orbital_plugin.core import agents
    words = {a.slug for a in agents.ALL} | {a.name for a in agents.ALL}
    folder = os.path.join(REPO, "web", "src", "launcher")
    for name in os.listdir(folder):
        with open(os.path.join(folder, name), encoding="utf-8") as fh:
            text = fh.read()
        for w in words:
            assert f"'{w}'" not in text and f'"{w}"' not in text, (name, w)
