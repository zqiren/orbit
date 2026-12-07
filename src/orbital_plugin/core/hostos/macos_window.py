# SPDX-License-Identifier: GPL-3.0-or-later
"""macOS: the dashboard window's way into Python kept to the window's own
page.

pywebview's window (``webview/platforms/cocoa.py``) answers every message
posted to ``window.webkit.messageHandlers.jsBridge``, from any frame of the
page, by calling whatever it names under the object the window exposes
(``js_api``), dotted names included (``front.__func__…``). The file viewer
draws an agent's HTML in a sandboxed frame, and such a page, which may come
from another person, can post there too. WebKit says which frame a message
came from (``WKScriptMessage.frameInfo``); a message is passed on only when
it comes from the main frame, at the page's own origin (the host's
``http://127.0.0.1:<port>``), and names one of the functions the page uses.
Everything else is dropped without an answer. An accepted message is run
here (``call_page_function``), not by pywebview's handler, whose reply is an
``eval`` the pages' policy refuses; the page waits for no answer.

pywebview's files are not changed: before the window is made, its bridge
class (``BrowserView.JSBridge``, looked up each time a window is made) is
replaced with a subclass that checks first (``guard_bridge``).
"""

from __future__ import annotations

import json
import logging
import threading

# The rule the bridge applies: the page's origin (a function: a host
# started again has another port) and the names it may call.
_rule: dict = {"origin": lambda: "", "names": frozenset()}
_classes: dict = {}


def origin_of(frame_info) -> str:
    """``scheme://host[:port]`` of a ``WKFrameInfo``'s security origin."""
    so = frame_info.securityOrigin()
    port = int(so.port() or 0)
    return f"{so.protocol()}://{so.host()}" + (f":{port}" if port else "")


def main_frame_at(message, origin: str) -> bool:
    """Whether ``message`` (a ``WKScriptMessage``) was posted by the main
    frame of its page while it was at ``origin``; never a frame inside it."""
    try:
        info = message.frameInfo()
        return info is not None and bool(info.isMainFrame()) and bool(origin) \
            and origin_of(info) == origin
    except Exception:
        return False


def from_page(message, origin: str, names) -> bool:
    """Whether ``message`` (a ``WKScriptMessage`` to ``jsBridge``) comes from
    the main frame at ``origin`` and calls one of ``names`` (a name exactly,
    never a dotted path under it)."""
    if not main_frame_at(message, origin):
        return False
    try:
        body = json.loads(str(message.body()))
    except Exception:
        return False
    return isinstance(body, dict) and isinstance(body.get("funcName"), str) \
        and body["funcName"] in names


def call_page_function(window, message) -> None:
    """Run what an accepted ``message`` names on the window's ``js_api``
    (``window._js_api``, the object pywebview's bridge holds), with its
    ``params`` as the arguments, on a thread of its own (it may wait, and
    WebKit calls the bridge on the main thread). Nothing is evaluated back
    into the page: pywebview's handler would answer with an ``eval``, which
    the pages' policy refuses (a traceback in this process each time), and
    the page waits for no answer. A failure is logged, never raised."""
    try:
        body = json.loads(str(message.body()))
        params = body.get("params")
        func = getattr(getattr(window, "_js_api", None), body["funcName"], None)
    except Exception:
        return
    if not isinstance(params, list) or not callable(func):
        return

    def run():
        try:
            func(*params)
        except Exception:
            logging.getLogger(__name__).exception("the window's %s failed", body["funcName"])

    threading.Thread(target=run, name="page-call", daemon=True).start()


def bridge_class(base):
    """A subclass of pywebview's bridge class ``base``: a message that passes
    ``from_page`` (with the rule ``guard_bridge`` set) is run by
    ``call_page_function``; nothing reaches pywebview's own handler."""
    if base in _classes:
        return _classes[base]

    def userContentController_didReceiveScriptMessage_(self, controller, message):
        if from_page(message, _rule["origin"](), _rule["names"]):
            call_page_function(getattr(self, "window", None), message)

    cls = type(f"OrbitPage{base.__name__}", (base,), {
        "userContentController_didReceiveScriptMessage_":
            userContentController_didReceiveScriptMessage_})
    _classes[base] = cls
    _classes[cls] = cls
    return cls


def guard_bridge(origin, names, view=None) -> None:
    """Every pywebview window made from now on answers only its own page:
    ``origin()`` is the page's origin, ``names`` what it may call. ``view``:
    pywebview's ``BrowserView`` (a test's stand-in), else the installed
    one's."""
    if view is None:
        from webview.platforms.cocoa import BrowserView as view
    _rule["origin"], _rule["names"] = origin, frozenset(names)
    view.JSBridge = bridge_class(view.JSBridge)
