# SPDX-License-Identifier: GPL-3.0-or-later
"""The dashboard window's way into Python (pywebview's ``jsBridge``) and the
launcher panel's (``orbit``) answer only their own page: a frame inside it
(an agent's HTML drawn by the file viewer, which may come from another
person) or a page at another origin reaches nothing."""

from __future__ import annotations

import json
import sys

import pytest

from orbital_plugin import app

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the window's WebKit bridge")

ORIGIN = "http://127.0.0.1:4711"


class _SecurityOrigin:
    def __init__(self, origin: str):
        scheme, _, rest = origin.partition("://")
        host, _, port = rest.partition(":")
        self._p, self._h, self._port = scheme, host, int(port or 0)

    def protocol(self): return self._p
    def host(self): return self._h
    def port(self): return self._port


class _FrameInfo:
    def __init__(self, main: bool, origin: str):
        self._main, self._origin = main, _SecurityOrigin(origin)

    def isMainFrame(self): return self._main
    def securityOrigin(self): return self._origin


class _Message:
    """A ``WKScriptMessage`` as pywebview's page posts it."""

    def __init__(self, func: str, params=None, *, main=True, origin=ORIGIN, body=None):
        self._info = _FrameInfo(main, origin)
        self._body = body if body is not None else json.dumps(
            {"funcName": func, "params": params, "id": "1"})

    def frameInfo(self): return self._info
    def body(self): return self._body


def test_only_the_window_s_own_page_reaches_its_python_side():
    from orbital_plugin.core.hostos.macos_window import from_page
    names = app.PAGE_CALLS
    assert from_page(_Message("front", ["com.example.x"]), ORIGIN, names)
    # a frame inside the page: an artifact's script in the viewer's sandboxed frame
    assert not from_page(_Message("front", ["HOSTILE"], main=False), ORIGIN, names)
    # the main frame at another origin (or before the host is known)
    assert not from_page(_Message("front", origin="http://127.0.0.1:9999"), ORIGIN, names)
    assert not from_page(_Message("front", origin="https://elsewhere.example"), ORIGIN, names)
    assert not from_page(_Message("front"), "", names)
    # a dotted path under what the window exposes, pywebview's own calls, nonsense
    for func in ("front.__func__.__globals__.clear", "front.mark", "pywebviewMoveWindow",
                 "pywebviewStateUpdate", "_pywebviewAlert", ""):
        assert not from_page(_Message(func), ORIGIN, names), func
    assert not from_page(_Message("", body="not json"), ORIGIN, names)
    assert not from_page(_Message("", body=json.dumps(["front"])), ORIGIN, names)


def test_the_window_exposes_only_what_its_page_calls():
    """Every public function of ``WindowApi`` is one the page calls, and the
    page calls nothing else (``web/src/shared/client.ts``: ``frontInWindow``,
    a post of ``funcName: 'front'``)."""
    public = {n for n in dir(app.WindowApi) if not n.startswith("_")}
    assert public == set(app.PAGE_CALLS) == {"front"}


def test_the_page_s_post_reaches_front_through_pywebview_s_own_call(monkeypatch):
    """What the page posts (``client.ts`` ``frontInWindow``; its shape is
    checked in ``web/tests/window-front.test.ts``) passes the guard and,
    through pywebview's own ``js_bridge_call`` (what its macOS bridge class
    does with a message), reaches ``WindowApi.front`` with the application's
    id. The page cannot use ``window.pywebview.api.front``: pywebview builds
    it with ``new Function``, which the pages' policy refuses."""
    import threading
    import types

    from webview.util import js_bridge_call

    from orbital_plugin.core.hostos.macos_window import from_page

    body = json.dumps({"funcName": "front", "params": ["com.mitchellh.ghostty"], "id": "1764200000000"})
    assert from_page(_Message("", body=body), ORIGIN, app.PAGE_CALLS)

    brought, done = [], threading.Event()
    system = types.SimpleNamespace(bring_app_forward=lambda a: (brought.append(a), done.set()))
    monkeypatch.setattr(app.hostos, "current", lambda: system)
    replies = []
    window = types.SimpleNamespace(_functions={}, _js_api=app.WindowApi(), evaluate_js=replies.append)
    msg = json.loads(body)
    js_bridge_call(window, msg["funcName"], msg["params"], msg["id"])
    assert done.wait(5)
    assert brought == ["com.mitchellh.ghostty"]


class _Window:
    """pywebview's window as its bridge holds it: the object the page may
    call (``_js_api``), and the way a reply is evaluated in the page."""

    def __init__(self):
        import threading
        self.calls, self.replies, self.called = [], [], threading.Event()
        window = self

        class Api:
            def front(self, app_id):
                window.calls.append(app_id)
                window.called.set()
                return True

            def mark(self, *a):
                window.calls.append(("mark", a))

        self._js_api = Api()
        self._functions = {}

    def evaluate_js(self, script, *a, **k):
        self.replies.append(script)


_PASSED: list = []     # what reached the stand-in for pywebview's handler
_BASE: list = []       # that stand-in class, made once (Objective-C class names are global)


def _base():
    if not _BASE:
        import AppKit
        import objc

        class OrbitTestBridgeBase(AppKit.NSObject):
            def initWithObject_(self, window):
                self = objc.super(OrbitTestBridgeBase, self).init()
                self.window = window
                return self

            def userContentController_didReceiveScriptMessage_(self, controller, message):
                _PASSED.append(json.loads(message.body())["params"])

        _BASE.append(OrbitTestBridgeBase)
    return _BASE[0]


def _guarded(monkeypatch, at):
    """A bridge of the class ``guard_bridge`` puts in place of a stand-in for
    pywebview's, as WebKit would call it, with what reached the class it
    replaces (``passed``)."""
    from orbital_plugin.core.hostos import macos_window as W

    OrbitTestBridgeBase = _base()
    _PASSED.clear()
    passed = _PASSED

    class View:
        JSBridge = OrbitTestBridgeBase

    W.guard_bridge(lambda: at["origin"], app.PAGE_CALLS, view=View)
    assert View.JSBridge is not OrbitTestBridgeBase and issubclass(View.JSBridge, OrbitTestBridgeBase)
    W.guard_bridge(lambda: at["origin"], app.PAGE_CALLS, view=View)      # twice: the same class
    assert View.JSBridge.__bases__ == (OrbitTestBridgeBase,)
    window = _Window()
    return View.JSBridge.alloc().initWithObject_(window), window, passed


def _settle(window, n, timeout=5.0):
    import time
    end = time.monotonic() + timeout
    while len(window.calls) < n and time.monotonic() < end:
        time.sleep(0.01)
    time.sleep(0.1)          # nothing more arrives


def test_the_page_s_front_runs_once_and_nothing_is_evaluated_back(monkeypatch):
    """An accepted ``front`` is called by the guard itself, once, with its
    argument; pywebview's handler never sees it, so no reply (an ``eval``,
    which the pages' policy refuses: a traceback in the window's process) is
    evaluated in the page."""
    bridge, window, passed = _guarded(monkeypatch, {"origin": ORIGIN})
    bridge.userContentController_didReceiveScriptMessage_(
        None, _Message("front", ["com.mitchellh.ghostty"]))
    assert window.called.wait(5)
    _settle(window, 1)
    assert window.calls == ["com.mitchellh.ghostty"]
    assert window.replies == [] and passed == []


def test_pywebview_s_bridge_passes_on_only_the_page_s_own_messages(monkeypatch):
    """A frame's message, a dotted name, or parameters that are not a list
    run nothing; the page's does; a host started again on another port moves
    the rule with it; a function that fails raises nothing out of the
    bridge."""
    at = {"origin": ORIGIN}
    bridge, window, passed = _guarded(monkeypatch, at)
    say = bridge.userContentController_didReceiveScriptMessage_
    say(None, _Message("front", ["HOSTILE"], main=False))
    say(None, _Message("front.mark", ["DOTTED"]))
    say(None, _Message("front", "NOT A LIST"))
    say(None, _Message("front", ["PAGE"]))
    _settle(window, 1)
    assert window.calls == ["PAGE"]
    at["origin"] = "http://127.0.0.1:5000"
    say(None, _Message("front", ["OLD PORT"]))
    say(None, _Message("front", ["NEW PORT"], origin="http://127.0.0.1:5000"))
    _settle(window, 2)
    assert window.calls == ["PAGE", "NEW PORT"]

    def broken(_app):
        window.calls.append("BROKEN")
        raise RuntimeError("no")
    window._js_api.front = broken
    say(None, _Message("front", ["X"], origin="http://127.0.0.1:5000"))
    _settle(window, 3)
    assert window.calls[-1] == "BROKEN"
    assert window.replies == [] and passed == []


def test_the_window_is_guarded_before_it_is_made_and_follows_a_new_host(monkeypatch, tmp_path):
    """``_serve_in_window`` puts the guard in place before pywebview makes the
    window, with the host's origin; ``_listen`` moves it to a host started
    again."""
    import types

    from orbital_plugin import host as orbit_host

    order = []

    class System:
        def hold_stop_signals(self): pass
        def watch_stop_signals(self, _f): pass

        def guard_window_bridge(self, origin, names):
            order.append(("guard", origin(), set(names)))
            self.origin = origin
            return True

    system = System()
    fake = types.ModuleType("webview")
    fake.create_window = lambda *a, **k: order.append(("create",)) or types.SimpleNamespace(destroy=None)
    fake.start = lambda **k: order.append(("start",))
    monkeypatch.setitem(sys.modules, "webview", fake)
    monkeypatch.setattr(app.hostos, "current", lambda: system)
    monkeypatch.setattr(app.threading, "Thread", lambda **k: types.SimpleNamespace(start=lambda: None))
    host = orbit_host.Host(4711, "tok", {})
    app._serve_in_window(host, "/", str(tmp_path))
    assert order[0] == ("guard", ORIGIN, {"front"}) and order[1] == ("create",)

    # the host vanishes; the one started again listens on another port
    page_at = {"origin": ORIGIN}
    new = orbit_host.Host(5000, "tok2", {})
    calls = iter([OSError("gone")])

    class Old:
        origin = ORIGIN

        def call(self, *_a, **_k):
            raise next(calls, OSError("gone again"))

    class Win:
        loads = []

        def load_url(self, url):
            self.loads.append(url)

    started = iter([new])
    monkeypatch.setattr(orbit_host, "ensure_running", lambda _s: (next(started), True))
    # the new host is lost at once too: _listen gives up
    new.call = lambda *_a, **_k: (_ for _ in ()).throw(OSError("gone"))
    app._listen(Old(), Win(), str(tmp_path), page_at=page_at)
    assert page_at["origin"] == "http://127.0.0.1:5000"
    assert Win.loads[0].startswith("http://127.0.0.1:5000/")


def test_the_launcher_panel_answers_only_its_own_page():
    """The panel's handler (``_Target``, name ``orbit``): the panel's page,
    at the host's origin, in the main frame; nothing from a frame inside it
    or a page elsewhere."""
    from orbital_plugin.core.hostos import macos_launcher as M

    seen = []

    class Controller:
        host = type("H", (), {"origin": ORIGIN})()

        def page_message(self, msg):
            seen.append(msg)

    class Msg(_Message):
        def __init__(self, body, **k):
            super().__init__("", **k)
            self._body = body

    target = M._Target.alloc().init()
    target.shell = type("S", (), {"controller": Controller()})()
    target.userContentController_didReceiveScriptMessage_(None, Msg({"do": "close"}, main=False))
    target.userContentController_didReceiveScriptMessage_(
        None, Msg({"do": "close"}, origin="http://127.0.0.1:1"))
    target.userContentController_didReceiveScriptMessage_(None, Msg({"do": "ready"}))
    assert seen == [{"do": "ready"}]
