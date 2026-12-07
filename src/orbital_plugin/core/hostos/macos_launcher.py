# SPDX-License-Identifier: GPL-3.0-or-later
"""macOS: the launcher's native shell, in AppKit and WebKit through PyObjC
(``launcher.py`` decides what it does; this draws it).

* **The mark** is a borderless, transparent, non-activating panel at the
  status level, on every Space and over full-screen apps, never key, out of
  the window cycle: showing it, clicking it or dragging it never takes the
  focus from the person's app. It holds the mark's page (``launcher.
  mark_page``) under a native view that takes the mouse on the disc (and
  the "move to menu bar" sign), so dragging moves the window itself.
* **The panel** is one non-activating panel that becomes key when it opens,
  so typing goes to it while the person's app stays the active one (its
  menus stay in the menu bar); Esc, or a click anywhere else, closes it.
  It grows out of the mark as the prototype's ``morph`` does: the window
  covers the mark and the panel, and a native mask (an oval at the mark's
  plate to the panel's 14 pt rounded rectangle) moves over 250 ms on a
  120 Hz timer, on the system material, the plate and the page alike
  (``prototypes/launcher/probe/grow-probe-report.md``, route B with the
  page clipped natively, so the clip never trails the material).
* **The menu-bar item** is an ``NSStatusItem`` with the mark as a template
  image (and the count beside it, as the prototype's ``.bd``); a click
  opens the panel under it, a right click the menu. It is placed and looked
  at before the mark goes in (``place_item``, ``launcher.item_hidden``):
  macOS puts an item a full menu bar has no room for behind the notch, or
  past the menu bar's left part, where it is not drawn. The mark then flies
  into it and the item lights once as it lands (``fly_in``).
* **Notes** (``_Bubble``): the prototype's tooltip, a small panel that
  takes no focus and lets the mouse through, shown a few seconds by the
  mark (``notice``) or under the item (``item_note``).
* **The panel's page** (``web/src/launcher``) takes Esc itself once it says
  it is ready, is told when the panel opens and closes, and reports its
  height (``resize_panel``). The pointer's movement over it reaches the
  page from a tracking area that is always active (``pointer_moved``).
* **Dragging**: the mark from the first press (a press that moves less
  than ``DRAG_START`` is a click), and the open panel by its top bar (the
  page says where the press was, ``drag_panel``): the mark and the panel
  move together and land as a dropped mark does.
* **No Dock icon and no entry in the app switcher**: the accessory policy.
"""

from __future__ import annotations

import math
import os
import plistlib
import shutil
import threading
import time

import AppKit
import Foundation
import objc
import Quartz
import WebKit
from PyObjCTools import AppHelper

from orbital_plugin import launcher as L
from orbital_plugin.core.hostos.macos_window import main_frame_at

MARGIN = 10                # around the 46 pt mark: its hover and drag scale, shadow, the sign
SIGN = 18                  # the "move to menu bar" sign
DRAG_START = 4             # points the pointer moves before a press is a drag, not a click
PRESS_QUIET = 0.15         # s with no event during a press before the button is read instead
STEP = 1 / 120
OPEN_S, CLOSE_S = 0.25, 0.20
RADIUS = 14
BEHAVIOUR = (AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
             | AppKit.NSWindowCollectionBehaviorStationary
             | AppKit.NSWindowCollectionBehaviorIgnoresCycle
             | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
STYLE = AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel


# --------------------------------------------------------------------------
# Coordinates: AppKit's origin is the main screen's bottom left; the
# launcher's is its top left.
# --------------------------------------------------------------------------


def _main_h() -> float:
    return AppKit.NSScreen.screens()[0].frame().size.height


def _tl(r) -> tuple[float, float, float, float]:
    return (r.origin.x, _main_h() - r.origin.y - r.size.height, r.size.width, r.size.height)


def _bl(x, y, w, h):
    return AppKit.NSMakeRect(x, _main_h() - y - h, w, h)


# --------------------------------------------------------------------------
# The motion (the prototype's easeOpen, easeClose, sstep)
# --------------------------------------------------------------------------


def _c01(x):
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def _sstep(x):
    x = _c01(x)
    return x * x * (3 - 2 * x)


def ease_open(u):
    w = 6 * u
    return (1 - (1 + .4 * w) * math.exp(-w)) / (1 - 3.4 * math.exp(-6))


def _cbez(x1, y1, x2, y2):
    def X(t):
        return 3 * x1 * t * (1 - t) ** 2 + 3 * x2 * t * t * (1 - t) + t ** 3

    def Y(t):
        return 3 * y1 * t * (1 - t) ** 2 + 3 * y2 * t * t * (1 - t) + t ** 3

    def f(x):
        if x <= 0:
            return 0.0
        if x >= 1:
            return 1.0
        lo, hi, t = 0.0, 1.0, x
        for _ in range(30):
            v = X(t)
            if abs(v - x) < 1e-6:
                break
            lo, hi = (t, hi) if v < x else (lo, t)
            t = (lo + hi) / 2
        return Y(t)
    return f


ease_close = _cbez(.42, 0, .62, 1)


def morph_frame(opening: bool, u: float, r0, p, plate: bool) -> dict:
    """The prototype's ``paintMorph`` at ``u`` (0..1): the moving surface's
    rectangle and radius, the plate's, the material's and the content's
    opacity. ``r0``: (x, y, w, h, radius) of the rest form; ``p``: the
    panel's (x, y, w, h)."""
    k = ease_open(u) if opening else 1 - ease_close(u)
    x, y, w, h = (a + (b - a) * k for a, b in zip(r0[:4], p))
    rad = min(r0[4] + (RADIUS - r0[4]) * k, w / 2, h / 2)
    return {
        "rect": (x, y, w, h), "radius": rad,
        "plate": 0.0 if not plate else (1 - _sstep(u / .5) if opening else _sstep((u - .55) / .45)),
        "material": _sstep(u / .35) if opening else 1 - _sstep((u - .55) / .45),
        "content": _sstep((u - .3) / .6) if opening else 1 - _sstep(u / .32),
    }


def report_exceptions() -> None:
    """An exception in Python that AppKit called (a menu's choice, a timer,
    the page's message, ``on_main``) is turned into an Objective-C one, which
    the run loop drops without a word; PyObjC then also writes its
    traceback to the error stream, which the trail keeps (``trail.py``)."""
    objc.options.verbose = True


# --------------------------------------------------------------------------
# AppKit classes
# --------------------------------------------------------------------------


class _MarkWindow(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return False

    def canBecomeMainWindow(self):
        return False


class _PanelWindow(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return True

    def canBecomeMainWindow(self):
        return False


class _Flipped(AppKit.NSView):
    def isFlipped(self):
        return True

    def mouseDown_(self, event):
        # The window's transparent part (between the mark and the panel).
        shell = getattr(self, "shell", None)
        if shell is not None:
            shell.controller.close_panel()


class _MarkView(AppKit.NSView):
    """Over the mark's page: takes the mouse on the disc and on the sign
    (when shown), so a drag moves the window and a click opens the panel."""

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, _event):
        return True

    @objc.python_method
    def region(self, point) -> str | None:
        c = MARGIN + L.MARK / 2
        if math.hypot(point.x - c, point.y - c) <= L.MARK / 2:
            return "disc"
        if self.shell.sign_shown:
            sx, sy = self.shell.sign_center()
            if math.hypot(point.x - sx, point.y - sy) <= SIGN / 2:
                return "sign"
        return None

    def hitTest_(self, point):
        local = self.convertPoint_fromView_(point, self.superview())
        return self if self.region(local) else None

    def updateTrackingAreas(self):
        for a in list(self.trackingAreas()):
            self.removeTrackingArea_(a)
        opts = (AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingMouseMoved
                | AppKit.NSTrackingActiveAlways | AppKit.NSTrackingInVisibleRect)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), opts, self, None))
        objc.super(_MarkView, self).updateTrackingAreas()

    @objc.python_method
    def _at(self, event):
        return self.region(self.convertPoint_fromView_(event.locationInWindow(), None))

    def mouseMoved_(self, event):
        self.shell.hover(self._at(event))

    def mouseEntered_(self, event):
        self.shell.hover(self._at(event))

    def mouseExited_(self, _event):
        self.shell.hover(None)

    def mouseDown_(self, event):
        if event.modifierFlags() & AppKit.NSEventModifierFlagControl:
            self.shell.popup_menu(event, self)
            return
        self.shell.drag_begin(self._at(event), _screen_point(event))

    def mouseDragged_(self, event):
        self.shell.drag_move(_screen_point(event))

    def mouseUp_(self, event):
        self.shell.drag_end(_screen_point(event))

    def rightMouseDown_(self, event):
        self.shell.popup_menu(event, self)


class _PanelPointer(AppKit.NSObject):
    """The owner of the panel's own tracking area: always active, so the
    pointer's movement reaches the page whether or not macOS counts the
    panel as the key window of an active app (WebKit's own tracking is only
    active in the key window, ``NSTrackingActiveInKeyWindow``)."""

    def mouseMoved_(self, event):
        self.shell.pointer_moved(event)


def _screen_point(event) -> tuple[float, float]:
    """Where an event happened, in screen points with the origin at the
    main screen's top left (the launcher's), from the event itself."""
    w = event.window()
    p = w.convertPointToScreen_(event.locationInWindow()) if w is not None \
        else AppKit.NSEvent.mouseLocation()
    return (p.x, _main_h() - p.y)


class _Target(AppKit.NSObject, protocols=[objc.protocolNamed("WKScriptMessageHandler")]):
    """Menu items, the menu-bar item, timers, the panel's delegate, the
    page's messages and the app's reopen event, all to the shell."""

    def menuChose_(self, item):
        key = item.representedObject()
        self.shell.controller.menu(str(key))

    def statusClicked_(self, _sender):
        self.shell.status_clicked()

    def tick_(self, timer):
        self.shell.tick(timer)

    def pressTick_(self, _timer):
        self.shell.press_tick()

    def windowDidResignKey_(self, _note):
        self.shell.panel_resigned()

    def applicationDidBecomeActive_(self, _note):
        self.shell.became_active()

    def applicationShouldHandleReopen_hasVisibleWindows_(self, _app, _visible):
        self.shell.controller.reopen()
        return False

    def userContentController_didReceiveScriptMessage_(self, _ucc, message):
        # the panel's own page only: never a frame inside it, nor a page
        # that is not the host's (macos_window.main_frame_at)
        host = getattr(self.shell.controller, "host", None)
        if not main_frame_at(message, getattr(host, "origin", "")):
            return
        body = message.body()
        try:
            msg = {str(k): (str(v) if v is not None else None) for k, v in dict(body).items()}
        except (TypeError, ValueError):
            msg = None
        self.shell.controller.page_message(msg)


def _webview(frame, *, bridge=None):
    config = WebKit.WKWebViewConfiguration.alloc().init()
    config.setWebsiteDataStore_(WebKit.WKWebsiteDataStore.nonPersistentDataStore())
    if bridge is not None:
        config.userContentController().addScriptMessageHandler_name_(bridge, "orbit")
    web = WebKit.WKWebView.alloc().initWithFrame_configuration_(frame, config)
    web.setValue_forKey_(False, "drawsBackground")
    web.setWantsLayer_(True)
    return web


def _dark() -> bool:
    match = AppKit.NSApp.effectiveAppearance().bestMatchFromAppearancesWithNames_(
        [AppKit.NSAppearanceNameAqua, AppKit.NSAppearanceNameDarkAqua])
    return match == AppKit.NSAppearanceNameDarkAqua


def _cg(hexcolor: str):
    v = int(hexcolor.lstrip("#"), 16)
    return Quartz.CGColorCreateGenericRGB(((v >> 16) & 255) / 255, ((v >> 8) & 255) / 255,
                                          (v & 255) / 255, 1.0)


def _calm() -> bool:
    """Reduce Motion is on."""
    return bool(AppKit.NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion())


def _notch(screen) -> tuple[float, float] | None:
    """The camera housing's (x0, x1) across the top of ``screen``, from the
    areas the system says are clear left and right of it (macOS 12 and
    later); None on a screen without one."""
    if not screen.respondsToSelector_("auxiliaryTopLeftArea"):
        return None
    left, right = screen.auxiliaryTopLeftArea(), screen.auxiliaryTopRightArea()
    if left.size.width <= 0 or right.size.width <= 0:
        return None
    f = screen.frame()
    x0, x1 = f.origin.x + left.size.width, f.origin.x + f.size.width - right.size.width
    return (x0, x1) if x1 > x0 else None


class _Bubble:
    """A small quiet note: the prototype's tooltip (``.tt``: 12 pt words,
    5 by 9 pt in, 8 pt corners, the light surface or the dark one, a faint
    line, a soft shadow), in a borderless panel at the status level that
    never takes the focus and lets the mouse through. Shown for a while,
    then it fades (with Reduce Motion it just goes)."""

    PAD_X, PAD_Y, RADIUS = 9, 5, 8

    def __init__(self):
        self.win = None
        self.text = None
        self.shown_at = None
        self._gen = 0

    def _build(self) -> None:
        win = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, 10, 10), STYLE, AppKit.NSBackingStoreBuffered, False)
        win.setOpaque_(False)
        win.setBackgroundColor_(AppKit.NSColor.clearColor())
        win.setHasShadow_(True)
        win.setLevel_(AppKit.NSStatusWindowLevel)
        win.setCollectionBehavior_(BEHAVIOUR)
        win.setHidesOnDeactivate_(False)
        win.setReleasedWhenClosed_(False)
        win.setIgnoresMouseEvents_(True)
        box = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 10, 10))
        box.setWantsLayer_(True)
        box.layer().setCornerRadius_(self.RADIUS)
        box.layer().setMasksToBounds_(True)
        box.layer().setBorderWidth_(0.5)
        label = AppKit.NSTextField.labelWithString_("")
        label.setFont_(AppKit.NSFont.systemFontOfSize_(12))
        box.addSubview_(label)
        win.setContentView_(box)
        self.win, self.box, self.label = win, box, label

    def show(self, text: str, at, seconds: float) -> None:
        """``at(w, h)``: the note's top-left point for its size."""
        if self.win is None:
            self._build()
        dark = _dark()
        layer = self.box.layer()
        layer.setBackgroundColor_(_cg("#2A2D33" if dark else "#FFFFFF"))
        layer.setBorderColor_(Quartz.CGColorCreateGenericRGB(*((1, 1, 1, .08) if dark
                                                               else (0, 0, 0, .08))))
        self.label.setStringValue_(text)
        ink = (232, 234, 237) if dark else (24, 24, 27)
        self.label.setTextColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(
            ink[0] / 255, ink[1] / 255, ink[2] / 255, 1.0))
        self.label.sizeToFit()
        tw, th = self.label.frame().size.width, self.label.frame().size.height
        w, h = math.ceil(tw + 2 * self.PAD_X), math.ceil(max(th, 16) + 2 * self.PAD_Y)
        x, y = at(w, h)
        self.win.setFrame_display_(_bl(x, y, w, h), False)
        self.box.setFrame_(AppKit.NSMakeRect(0, 0, w, h))
        self.label.setFrameOrigin_(AppKit.NSMakePoint(self.PAD_X, (h - th) / 2))
        self.text, self.shown_at = text, time.monotonic()
        self._gen += 1
        gen = self._gen
        calm = _calm()
        self.win.setAlphaValue_(1.0 if calm else 0.0)
        self.win.orderFrontRegardless()
        self.win.invalidateShadow()
        if not calm:
            def group(ctx):
                ctx.setDuration_(0.12)
                self.win.animator().setAlphaValue_(1.0)
            AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(group, None)
        AppHelper.callLater(seconds, lambda: gen == self._gen and self.hide())

    def hide(self) -> None:
        if self.win is None or not self.win.isVisible():
            return
        self._gen += 1
        self.text = None
        if _calm():
            self.win.orderOut_(None)
            return
        gen = self._gen

        def group(ctx):
            ctx.setDuration_(0.2)
            self.win.animator().setAlphaValue_(0.0)
        AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(
            group, lambda: gen == self._gen and self.win.orderOut_(None))


def _svg_image(svg: str):
    data = svg.encode("utf-8")
    return AppKit.NSImage.alloc().initWithData_(Foundation.NSData.dataWithBytes_length_(data, len(data)))


# --------------------------------------------------------------------------
# The shell
# --------------------------------------------------------------------------


class MacLauncherShell:
    def __init__(self, controller):
        self.controller = controller
        self.mark = None
        self.mark_web = None
        self.mark_view = None
        self.panel = None
        self.web = None
        self.effect = None
        self.plate = None
        self.item = None
        self.sign_shown = False
        self.side = "right"
        self._drag = None
        self._pdrag = None
        self._pmonitor = None
        self._press_timer = None
        self._pointer_owner = None
        self._hover_gen = 0
        self._morph = None
        self._geom = None
        self._timer = None
        self._resigned_at = 0.0
        self._target = None
        self._monitor = None
        self._started = time.monotonic()
        self._forwarding = False
        self.forward_log: list = []
        self._page_ready = False
        self._count = 0
        self._pending_h = None

    # ---- threads -----------------------------------------------------------

    def on_main(self, fn) -> None:
        AppHelper.callAfter(fn)

    # ---- the run -----------------------------------------------------------

    def run(self) -> None:
        report_exceptions()
        app = AppKit.NSApplication.sharedApplication()
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
        self._target = _Target.alloc().init()
        self._target.shell = self
        app.setDelegate_(self._target)
        self._build_mark()
        self._build_panel()
        self._monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            AppKit.NSEventMaskKeyDown, self._key)
        self.load_panel(self.controller.panel_url())
        self.controller.started()
        app.run()
        self._teardown()

    def became_active(self) -> None:
        """Started by the app in front (a terminal), macOS makes the
        launcher the active app as it starts: it hands that straight back,
        so its appearing takes nobody's focus."""
        if (time.monotonic() - self._started < 5 and not self.controller.panel_open
                and not self._forwarding):
            AppKit.NSApp.deactivate()

    def stop(self) -> None:
        if self.panel is not None:
            self.panel.orderOut_(None)
        if self.mark is not None:
            self.mark.orderOut_(None)
        self.hide_item()
        app = AppKit.NSApp
        app.stop_(None)
        # ``stop:`` takes effect after the next event: post one.
        app.postEvent_atStart_(AppKit.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(  # noqa: E501
            AppKit.NSEventTypeApplicationDefined, (0, 0), 0, 0, 0, None, 0, 0, 0), True)

    def _teardown(self) -> None:
        for name in ("_monitor", "_pmonitor"):
            if getattr(self, name) is not None:
                AppKit.NSEvent.removeMonitor_(getattr(self, name))
                setattr(self, name, None)
        if self._press_timer is not None:
            self._press_timer.invalidate()
            self._press_timer = None
        for w in (self.panel, self.mark):
            if w is not None:
                w.orderOut_(None)
        self.hide_item()

    # ---- screens -----------------------------------------------------------

    def screens(self) -> list[dict]:
        return [{"frame": _tl(s.frame()), "visible": _tl(s.visibleFrame()), "notch": _notch(s)}
                for s in AppKit.NSScreen.screens()]

    # ---- the mark ----------------------------------------------------------

    def _build_mark(self) -> None:
        side = L.MARK + 2 * MARGIN
        win = _MarkWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, side, side), STYLE, AppKit.NSBackingStoreBuffered, False)
        win.setOpaque_(False)
        win.setBackgroundColor_(AppKit.NSColor.clearColor())
        win.setHasShadow_(False)             # the page draws the plate's own light shadow
        win.setLevel_(AppKit.NSStatusWindowLevel)
        win.setCollectionBehavior_(BEHAVIOUR)
        win.setHidesOnDeactivate_(False)
        win.setReleasedWhenClosed_(False)
        root = _Flipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, side, side))
        web = _webview(AppKit.NSMakeRect(0, 0, side, side))
        web.loadHTMLString_baseURL_(L.mark_page(), None)
        view = _MarkView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, side, side))
        view.shell = self
        root.addSubview_(web)
        root.addSubview_(view)
        win.setContentView_(root)
        self.mark, self.mark_web, self.mark_view = win, web, view

    def _js(self, web, code: str) -> None:
        web.evaluateJavaScript_completionHandler_(code, None)

    def _mark_set(self, **flags) -> None:
        import json
        self._js(self.mark_web, f"window.orbit && orbit.set({json.dumps(flags)})")

    def show_mark(self, x: float, y: float) -> None:
        self._mark_to = (x, y)
        self.mark.setFrame_display_(self._mark_frame(x, y), True)
        self._side_for(x)
        self.mark.orderFrontRegardless()

    def _mark_frame(self, x, y):
        side = L.MARK + 2 * MARGIN
        return _bl(x - MARGIN, y - MARGIN, side, side)

    def mark_point(self) -> tuple[float, float]:
        x, y, _w, _h = _tl(self.mark.frame())
        return x + MARGIN, y + MARGIN

    def _side_for(self, x: float) -> None:
        s = L.screen_at(self.screens(), x + L.MARK / 2, 0)
        fx, _fy, fw, _fh = s["frame"]
        self.side = "left" if x + L.MARK / 2 < fx + fw / 2 else "right"
        self._mark_set(side=self.side)

    def sign_center(self) -> tuple[float, float]:
        # The prototype's placeHide: beside the mark's top corner on the inner side.
        x = MARGIN + L.MARK - 10 if self.side == "left" else MARGIN - 8
        return x + SIGN / 2, MARGIN - 8 + SIGN / 2

    def move_mark(self, x: float, y: float) -> None:
        self._mark_to = (x, y)
        self._mark_set(near=False)
        frame = self._mark_frame(x, y)
        if _calm():
            self.mark.setFrame_display_(frame, True)
            self._side_for(x)
            return

        def group(ctx):
            ctx.setDuration_(0.34)
            ctx.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithControlPoints____(
                .2, .8, .3, 1))
            self.mark.animator().setFrame_display_(frame, True)
        AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(group, None)
        self._side_for(x)

    def hover(self, region) -> None:
        if self._drag is not None:
            return
        self._mark_set(hover=region == "disc")
        self._hover_gen += 1
        gen = self._hover_gen
        want = region is not None and not self.controller.panel_open
        if want == self.sign_shown:
            return

        def apply():
            if gen == self._hover_gen:
                self.sign_shown = want and not self.controller.panel_open
                self._mark_set(sign=self.sign_shown)
        AppHelper.callLater(0.26 if want else 0.22, apply)

    def _hide_sign(self) -> None:
        self._hover_gen += 1
        self.sign_shown = False
        self._mark_set(sign=False, hover=False)

    # ---- dragging (the mark, or the open panel by its top) -------------------
    #
    # Positions are the events' own (top-left screen points), so a drag
    # follows exactly what the window was sent. While the press lasts, a
    # 60 Hz check of the button and the pointer (``_press_tick``) takes over
    # when no event has come for ``PRESS_QUIET`` s: a drag or a release the
    # system did not deliver to this background app still moves and lands.

    def _pressed(self) -> bool:
        return bool(AppKit.NSEvent.pressedMouseButtons() & 1)

    def _pointer(self) -> tuple[float, float]:
        p = AppKit.NSEvent.mouseLocation()
        return (p.x, _main_h() - p.y)

    def drag_begin(self, region, at=None) -> None:
        at = at or self._pointer()
        self._drag = {"region": region, "from": at, "origin": self.mark.frame().origin,
                      "moved": False, "last": time.monotonic()}
        self._start_press()

    def drag_move(self, at=None, *, polled: bool = False) -> None:
        d = self._drag
        if d is None:
            return
        if not polled:
            d["last"] = time.monotonic()
        if d["region"] != "disc":
            return
        at = at or self._pointer()
        dx, dy = at[0] - d["from"][0], at[1] - d["from"][1]
        if not d["moved"] and math.hypot(dx, dy) > DRAG_START:
            d["moved"] = True
            self._hide_sign()
            self._hide_notes()
            self._mark_set(drag=True)
            self.controller.mark_dragging()
        if d["moved"]:
            self.mark.setFrameOrigin_(AppKit.NSMakePoint(d["origin"].x + dx, d["origin"].y - dy))
            x, y = self.mark_point()
            self._mark_set(near=L.near_bar(y, self.screens(), x))

    def drag_end(self, at=None, *, polled: bool = False) -> None:
        d = self._drag
        if d is None:
            return
        if at is not None:
            self.drag_move(at, polled=polled)
        self._drag = None
        self._stop_press()
        if d["moved"]:
            # let go in the drop zone, it stays small while its item is placed
            x, y = self.mark_point()
            self._mark_set(drag=False, near=L.near_bar(y, self.screens(), x))
            self.controller.mark_dropped(x, y)
        elif d["region"] == "sign":
            self.controller.put_away()
        else:
            self.controller.toggle()

    def drag_panel(self, x: float, y: float) -> None:
        """The page saw a press on the panel's top bar at (x, y): the mark
        and the panel follow the pointer together until the release."""
        if self._pdrag is not None or self._morph is not None or not self.panel.isVisible() \
                or not self._pressed():
            return
        self._pdrag = {"from": (x, y), "mark": self.mark.frame().origin,
                       "panel": self.panel.frame().origin, "moved": False,
                       "last": time.monotonic()}
        self._hide_sign()
        mask = AppKit.NSEventMaskLeftMouseDragged | AppKit.NSEventMaskLeftMouseUp

        def seen(event):
            if self._pdrag is not None:
                if event.type() == AppKit.NSEventTypeLeftMouseUp:
                    self._panel_drag_end(_screen_point(event))
                else:
                    self._panel_drag_move(_screen_point(event))
            return event
        self._pmonitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(mask, seen)
        self._start_press()

    def _panel_drag_move(self, at, *, polled: bool = False) -> None:
        d = self._pdrag
        if not polled:
            d["last"] = time.monotonic()
        dx, dy = at[0] - d["from"][0], at[1] - d["from"][1]
        if not d["moved"] and math.hypot(dx, dy) <= DRAG_START:
            return
        d["moved"] = True
        self.mark.setFrameOrigin_(AppKit.NSMakePoint(d["mark"].x + dx, d["mark"].y - dy))
        self.panel.setFrameOrigin_(AppKit.NSMakePoint(d["panel"].x + dx, d["panel"].y - dy))
        x, y = self.mark_point()
        self._mark_set(near=L.near_bar(y, self.screens(), x))

    def _panel_drag_end(self, at=None, *, polled: bool = False) -> None:
        d = self._pdrag
        if at is not None:
            self._panel_drag_move(at, polled=polled)
        self._pdrag = None
        if self._pmonitor is not None:
            AppKit.NSEvent.removeMonitor_(self._pmonitor)
            self._pmonitor = None
        self._stop_press()
        if d["moved"]:
            x, y = self.mark_point()
            self._mark_set(near=L.near_bar(y, self.screens(), x))
            self.controller.panel_dropped(x, y)

    def _start_press(self) -> None:
        if self._press_timer is None:
            self._press_timer = Foundation.NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
                1 / 60, self._target, "pressTick:", None, True)
            Foundation.NSRunLoop.mainRunLoop().addTimer_forMode_(self._press_timer,
                                                                 Foundation.NSRunLoopCommonModes)

    def _stop_press(self) -> None:
        if self._press_timer is not None and self._drag is None and self._pdrag is None:
            self._press_timer.invalidate()
            self._press_timer = None

    def press_tick(self) -> None:
        d = self._drag or self._pdrag
        if d is None:
            self._stop_press()
            return
        if time.monotonic() - d["last"] < PRESS_QUIET:
            return                      # the events are arriving
        at = self._pointer()
        held = self._pressed()
        if self._drag is not None:
            if held:
                self.drag_move(at, polled=True)
            else:
                self.drag_end(at, polled=True)
        elif held:
            self._panel_drag_move(at, polled=True)
        else:
            self._panel_drag_end(at, polled=True)

    def popup_menu(self, event, view) -> None:
        self.controller.close_panel(animate=False)
        self._hide_sign()
        AppKit.NSMenu.popUpContextMenu_withEvent_forView_(self._menu(), event, view)

    def _menu(self, items=None):
        """The menu of ``items`` (``controller.menu_items``): ``(key, title,
        ticked)``, or ``(key, title, None, [items])`` for a submenu."""
        menu = AppKit.NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        for key, title, ticked, *sub in (items if items is not None
                                         else self.controller.menu_items()):
            if sub:
                mi = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, "")
                mi.setSubmenu_(self._menu(sub[0]))
            else:
                mi = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                    title, "menuChose:", "")
                mi.setTarget_(self._target)
                mi.setRepresentedObject_(key)
            if ticked is not None:
                mi.setState_(AppKit.NSControlStateValueOn if ticked else AppKit.NSControlStateValueOff)
            if key == "quit":
                menu.addItem_(AppKit.NSMenuItem.separatorItem())
            menu.addItem_(mi)
        return menu

    # ---- the menu-bar item -------------------------------------------------

    def show_item(self) -> None:
        if self.item is not None:
            return
        self.item = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(
            AppKit.NSVariableStatusItemLength)
        btn = self.item.button()
        btn.setImage_(_item_image(self._count))
        btn.setToolTip_("Orbit")
        btn.setTarget_(self._target)
        btn.setAction_("statusClicked:")
        btn.sendActionOn_(AppKit.NSEventMaskLeftMouseDown | AppKit.NSEventMaskRightMouseDown)

    def hide_item(self) -> None:
        if self.item is not None:
            AppKit.NSStatusBar.systemStatusBar().removeStatusItem_(self.item)
            self.item = None

    def item_rect(self) -> tuple[float, float, float, float]:
        btn = self.item.button()
        r = btn.window().convertRectToScreen_(btn.convertRect_toView_(btn.bounds(), None))
        return _tl(r)

    def status_clicked(self) -> None:
        event = AppKit.NSApp.currentEvent()
        right = event is not None and (event.type() == AppKit.NSEventTypeRightMouseDown or (
            event.modifierFlags() & AppKit.NSEventModifierFlagControl))
        if right:
            self.controller.close_panel(animate=False)
            self._hide_notes()
            btn = self.item.button()
            self._menu().popUpMenuPositioningItem_atLocation_inView_(
                None, AppKit.NSMakePoint(0, btn.bounds().size.height + 5), btn)
            return
        if time.monotonic() - self._resigned_at < 0.3:
            return              # the press that just closed it
        self._hide_notes()
        self.controller.toggle()
        btn = self.item.button()
        btn.highlight_(self.controller.panel_open)

    def place_item(self, done, reveal: bool = False) -> None:
        """Put the item in the menu bar (``reveal``: drawn at once, else
        hidden until the mark lands in it) and, once macOS has placed it,
        call ``done(visible)``. A new item starts in a window off the menu
        bar, moved into it a moment later (about 0.2 s here); an item the
        window server has off screen is given 0.5 s more to come on."""
        self.show_item()
        if not reveal:
            self.item.button().setAlphaValue_(0.0)
        self._hide_sign()
        self.item_log = []
        self._settle_item(done, time.monotonic(), None)

    def _settle_item(self, done, t0: float, settled_at) -> None:
        if self.item is None:
            return
        now = time.monotonic()
        rect = self.item_rect()
        screens = self.screens()
        top = L.screen_at(screens, rect[0] + rect[2] / 2, rect[1] + rect[3] / 2)["frame"][1]
        if settled_at is None and rect[1] <= top + 40:
            settled_at = now
        onscreen = self._item_onscreen()
        why = L.item_hidden(rect, screens, onscreen=onscreen,
                            bar_shown=bool(AppKit.NSMenu.menuBarVisible()))
        self.item_log.append({"t": round(now - t0, 3), "rect": rect, "onscreen": onscreen,
                              "hidden": why})
        if (settled_at is None and now - t0 < 1.0) or (
                why == "hidden" and settled_at is not None and now - settled_at < 0.5):
            AppHelper.callLater(0.03, self._settle_item, done, t0, settled_at)
            return
        done(why is None and settled_at is not None)

    def _item_onscreen(self) -> bool | None:
        """Whether the window server draws the item's window (its
        ``kCGWindowIsOnscreen``); None when it cannot be told."""
        win = self.item.button().window() if self.item is not None else None
        if win is None:
            return None
        num = win.windowNumber()
        info = Quartz.CGWindowListCreateDescriptionFromArray([num]) or []
        for w in info:
            if int(w.get(Quartz.kCGWindowNumber, -1)) == num:
                return bool(w.get(Quartz.kCGWindowIsOnscreen, False))
        return None

    def fly_in(self, note: str | None = None) -> None:
        """The mark flies into the item, which can be seen (the prototype's
        ``toBar``): it shrinks and fades in the last part of the way, so the
        eye follows it there, and the item lights once as it lands
        (``_arrive``). A longer way takes a little longer (0.38 s, up to
        0.56 s across 1000 pt). With Reduce Motion nothing travels: the mark
        goes and the item lights."""
        if self.item is None:
            return
        self._hide_sign()
        self._hide_notes()
        ix, iy, iw, ih = self.item_rect()
        tx, ty = ix + iw / 2 - L.MARK / 2, iy + ih / 2 - L.MARK / 2
        if _calm() or not self.mark.isVisible():
            self.mark.orderOut_(None)
            self._mark_set(near=False)
            self._arrive(note)
            return
        x0, y0 = self.mark_point()
        T = round(0.38 + 0.18 * min(math.hypot(tx - x0, ty - y0), 1000) / 1000, 3)
        self.fly_log = {"from": (x0, y0), "to": (tx, ty), "T": T, "t0": time.monotonic()}
        self._mark_set(fly=T, away=True)
        frame = self._mark_frame(tx, ty)

        def group(ctx):
            ctx.setDuration_(T)
            ctx.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithControlPoints____(
                .5, 0, .3, 1))
            self.mark.animator().setFrame_display_(frame, True)

        def arrived():
            self.mark.orderOut_(None)
            self._mark_set(away=False, near=False)
            self._arrive(note)
        AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(group, arrived)

    def _arrive(self, note: str | None) -> None:
        """The item lands: it comes in over 0.18 s with the menu bar's own
        highlight, which goes again at 0.5 s (the prototype's ``arrive``),
        and, the first time ever, the note under it."""
        if self.item is None:
            return
        btn = self.item.button()
        btn.highlight_(True)
        self.arrived_at = time.monotonic()
        if _calm():
            btn.setAlphaValue_(1.0)
        else:
            def group(ctx):
                ctx.setDuration_(0.18)
                btn.animator().setAlphaValue_(1.0)
            AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(group, None)

        def settle():
            if self.item is not None and not self.controller.panel_open:
                self.item.button().highlight_(False)
        AppHelper.callLater(0.5, settle)
        if note:
            AppHelper.callLater(0.5, lambda: self.item_note(note))

    # ---- notes ---------------------------------------------------------------

    def notice(self, text: str) -> None:
        """A small quiet note by the mark, on its inner side, once it has come
        to rest (``move_mark`` takes 0.34 s), for 4 s."""
        def show():
            if not self.mark.isVisible():
                return
            mx, my = getattr(self, "_mark_to", None) or self.mark_point()

            def at(w, h):
                x = mx - 10 - w if self.side == "right" else mx + L.MARK + 10
                return x, my + L.MARK / 2 - h / 2
            self._bubble().show(text, at, 4.0)
        AppHelper.callLater(0.36, show)

    def item_note(self, text: str) -> None:
        """The one-time note under the item, 6 pt below the menu bar, for 6 s."""
        if self.item is None:
            return
        ix, iy, iw, ih = self.item_rect()
        s = L.screen_at(self.screens(), ix + iw / 2, iy + ih / 2)
        vx, vy, vw, _vh = s["visible"]

        def at(w, h):
            return max(vx + 8, min(ix + iw / 2 - w / 2, vx + vw - w - 8)), vy + 6
        self._bubble().show(text, at, 6.0)

    def _bubble(self):
        if getattr(self, "_note", None) is None:
            self._note = _Bubble()
        return self._note

    def _hide_notes(self) -> None:
        if getattr(self, "_note", None) is not None:
            self._note.hide()

    def bring_back(self, x: float, y: float) -> None:
        """The mark comes out of the menu-bar item to where it rests (``toDesk``)."""
        if self.item is not None:
            ix, iy, iw, ih = self.item_rect()
            self.mark.setFrame_display_(
                self._mark_frame(ix + iw / 2 - L.MARK / 2, iy + ih / 2 - L.MARK / 2), True)
        self._hide_notes()
        self._mark_set(away=True, coming=True)
        self.hide_item()
        self.mark.orderFrontRegardless()
        frame = self._mark_frame(x, y)

        def group(ctx):
            ctx.setDuration_(0.42)
            ctx.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithControlPoints____(
                .2, .8, .3, 1))
            self.mark.animator().setFrame_display_(frame, True)
        AppHelper.callLater(0.02, lambda: self._mark_set(away=False))
        AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(
            group, lambda: self._mark_set(coming=False))
        self._side_for(x)

    # ---- the panel ---------------------------------------------------------

    def _build_panel(self) -> None:
        win = _PanelWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, L.PANEL_W, L.PANEL_H), STYLE, AppKit.NSBackingStoreBuffered,
            False)
        win.setOpaque_(False)
        win.setBackgroundColor_(AppKit.NSColor.clearColor())
        win.setHasShadow_(True)
        win.setLevel_(AppKit.NSStatusWindowLevel)
        win.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                   | AppKit.NSWindowCollectionBehaviorIgnoresCycle
                                   | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
        win.setHidesOnDeactivate_(False)
        win.setReleasedWhenClosed_(False)
        win.setBecomesKeyOnlyIfNeeded_(False)
        win.setDelegate_(self._target)
        root = _Flipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, L.PANEL_W, L.PANEL_H))
        root.shell = self
        root.setWantsLayer_(True)
        effect = AppKit.NSVisualEffectView.alloc().initWithFrame_(root.bounds())
        effect.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
        effect.setState_(AppKit.NSVisualEffectStateActive)
        effect.setMaterial_(AppKit.NSVisualEffectMaterialPopover)
        effect.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        plate = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 44, 44))
        plate.setLayer_(Quartz.CAGradientLayer.layer())
        plate.setWantsLayer_(True)
        web = _webview(AppKit.NSMakeRect(0, 0, L.PANEL_W, L.PANEL_H), bridge=self._target)
        mask = Quartz.CAShapeLayer.layer()
        web.layer().setMask_(mask)
        for v in (effect, plate, web):
            root.addSubview_(v)
        win.setContentView_(root)
        # The pointer's movement over the panel, always (see _PanelPointer).
        self._pointer_owner = _PanelPointer.alloc().init()
        self._pointer_owner.shell = self
        root.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            root.bounds(), AppKit.NSTrackingMouseMoved | AppKit.NSTrackingActiveAlways
            | AppKit.NSTrackingInVisibleRect, self._pointer_owner, None))
        self.panel, self.effect, self.plate, self.web, self._web_mask = win, effect, plate, web, mask

    def pointer_moved(self, event) -> None:
        """The pointer moved over the open panel: WebKit's own tracking (the
        owner of its tracking areas that follow movement) is given the event,
        so the page sees real pointer movement (its rows follow it,
        ``web/src/launcher/Panel.tsx``) and its hover, whatever macOS says
        about the key window. When WebKit's tracking is also active it sees
        the same position twice; the page acts on movement only."""
        if not self.panel.isVisible() or self._pdrag is not None:
            return
        p = self.web.convertPoint_fromView_(event.locationInWindow(), None)
        if not AppKit.NSPointInRect(p, self.web.bounds()):
            return
        for area in self.web.trackingAreas():
            owner = area.owner()
            if int(area.options()) & AppKit.NSTrackingMouseMoved and owner is not None \
                    and owner is not self._pointer_owner and owner.respondsToSelector_("mouseMoved:"):
                owner.mouseMoved_(event)

    def place_open_panel(self, rect, origin) -> None:
        """The open panel at a new place (after it was dragged by its top),
        drawn whole, with no grow and nothing told to the page; it moves with
        the mark when its shape beside the mark is the same, else it takes
        the new place when the mark arrives."""
        ux0, uy0 = min(rect[0], origin[0]), min(rect[1], origin[1])
        ux1 = max(rect[0] + rect[2], origin[0] + origin[2])
        uy1 = max(rect[1] + rect[3], origin[1] + origin[3])
        w, h = ux1 - ux0, uy1 - uy0
        p = (rect[0] - ux0, rect[1] - uy0, rect[2], rect[3])
        r0 = (origin[0] - ux0, origin[1] - uy0, origin[2], origin[3], origin[4])
        geom = {"r0": r0, "p": p, "plate": self._geom["plate"] if self._geom else True, "size": (w, h)}
        frame = _bl(ux0, uy0, w, h)
        if self._geom is not None and geom["r0"] == self._geom["r0"] and geom["p"] == self._geom["p"]:
            def group(ctx):
                ctx.setDuration_(0.34)
                ctx.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithControlPoints____(
                    .2, .8, .3, 1))
                self.panel.animator().setFrame_display_(frame, True)
            AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(group, None)
            return

        def take():
            self.panel.setFrame_display_(frame, False)
            self.web.setFrame_(AppKit.NSMakeRect(*p))
            self.effect.setFrame_(AppKit.NSMakeRect(0, 0, w, h))
            self._geom = geom
            self._morph = {**geom, "open": True}
            self._paint(1.0)
            self._morph = None
        AppHelper.callLater(0.34, take)

    def load_panel(self, url: str) -> None:
        self._page_ready = False
        self.web.loadRequest_(Foundation.NSURLRequest.requestWithURL_(
            Foundation.NSURL.URLWithString_(url)))

    def open_panel(self, rect, origin, plate: bool) -> None:
        """``rect``: the panel (x, y, w, h); ``origin``: the rest form it
        grows from (x, y, w, h, radius); ``plate``: it starts as the mark's
        plate."""
        self._end_morph(False)
        self._hide_notes()
        ux0, uy0 = min(rect[0], origin[0]), min(rect[1], origin[1])
        ux1 = max(rect[0] + rect[2], origin[0] + origin[2])
        uy1 = max(rect[1] + rect[3], origin[1] + origin[3])
        w, h = ux1 - ux0, uy1 - uy0
        self.panel.setFrame_display_(_bl(ux0, uy0, w, h), False)
        p = (rect[0] - ux0, rect[1] - uy0, rect[2], rect[3])
        r0 = (origin[0] - ux0, origin[1] - uy0, origin[2], origin[3], origin[4])
        self.web.setFrame_(AppKit.NSMakeRect(*p))
        self.effect.setFrame_(AppKit.NSMakeRect(0, 0, w, h))
        dark = _dark()
        self.plate.layer().setColors_([_cg("#312F32" if dark else "#F8F3F0"),
                                       _cg("#29272A" if dark else "#F3EDEA")])
        self._geom = {"r0": r0, "p": p, "plate": plate, "size": (w, h)}
        self._morph = {**self._geom, "open": True, "t0": time.perf_counter(), "T": OPEN_S,
                       "frames": 0}
        calm = _calm()
        self._paint(1.0 if calm else 0.0)
        self.panel.makeKeyAndOrderFront_(None)
        self.panel.makeFirstResponder_(self.web)
        self._js(self.web, "window.orbitPanel && orbitPanel.opened()")
        if self.mark.isVisible():
            self.mark.orderFrontRegardless()     # the mark stays over the panel
        self._hide_sign()
        self._mark_set(open=True)
        if self.item is not None:
            self.item.button().highlight_(True)
        if calm:
            self._end_morph(True)
        else:
            self._start_timer()

    def close_panel(self, animate: bool = True) -> None:
        self._mark_set(open=False)
        self._js(self.web, "window.orbitPanel && orbitPanel.closed()")
        if self.item is not None:
            self.item.button().highlight_(False)
        if not self.panel.isVisible():
            return
        calm = _calm()
        self._end_morph(False)
        if not animate or calm or self._geom is None:
            self.panel.orderOut_(None)
            return
        self._morph = {**self._geom, "open": False, "t0": time.perf_counter(), "T": CLOSE_S,
                       "frames": 0}
        self._start_timer()

    def panel_resigned(self) -> None:
        """A click elsewhere (or another app's window) took the keyboard."""
        if self.controller.panel_open and (self._morph is None or self._morph["open"]):
            self._resigned_at = time.monotonic()
            self.controller.panel_closed()
            self.close_panel(True)

    def _key(self, event):
        # Esc: the page's own (the picker, the typed words, the filter, then
        # it asks to close), once it is drawn; else the panel closes here.
        if event.keyCode() == 53 and self.panel.isKeyWindow() and not self._page_ready:
            self.controller.close_panel()
            return None
        return event

    # ---- what the page asks ------------------------------------------------

    def page_ready(self, on: bool) -> None:
        self._page_ready = bool(on)

    def pulse(self) -> None:
        """Something was started: the mark pulses once (the prototype's ``.pulse``)."""
        if self.mark is not None and self.mark.isVisible():
            self._mark_set(pulse=True)

    def set_count(self, n: int) -> None:
        """The count on the mark and beside the menu-bar item."""
        self._count = int(n)
        self._mark_set(count=self._count)
        # once more a moment later, in case the mark's page was still loading
        AppHelper.callLater(1.5, lambda: self._mark_set(count=self._count))
        if self.item is not None:
            self.item.button().setImage_(_item_image(self._count))

    def set_panel_room(self, h: int) -> None:
        """Tell the page how tall the panel can grow under its top
        (``launcher.panel_room``): an agent picker opened in a short panel
        grows it that far at most (``web/src/launcher/logic.ts``
        ``fitPicker``), and the panel follows (``resize_panel``)."""
        self._js(self.web, f"window.orbitPanel && orbitPanel.room && orbitPanel.room({int(h)})")

    def resize_panel(self, h: float) -> None:
        """The page's height changed: the panel keeps its top and takes it
        (after the grow, if it is growing)."""
        if self._geom is None or not self.panel.isVisible():
            return
        if self._morph is not None:
            self._pending_h = h
            return
        px, py, pw, ph = self._geom["p"]
        if ph == h:
            return
        r0 = self._geom["r0"]
        x, y, w, _h = _tl(self.panel.frame())
        H = max(py + h, r0[1] + r0[3])
        self.panel.setFrame_display_(_bl(x, y, w, H), False)
        self._geom = {**self._geom, "p": (px, py, pw, h), "size": (w, H)}
        self.web.setFrame_(AppKit.NSMakeRect(px, py, pw, h))
        self.effect.setFrame_(AppKit.NSMakeRect(0, 0, w, H))
        self._morph = {**self._geom, "open": True}
        self._paint(1.0)
        self._morph = None

    # ---- the motion --------------------------------------------------------

    def _start_timer(self) -> None:
        if self._timer is None:
            self._timer = Foundation.NSTimer.timerWithTimeInterval_target_selector_userInfo_repeats_(
                STEP, self._target, "tick:", None, True)
            Foundation.NSRunLoop.mainRunLoop().addTimer_forMode_(self._timer,
                                                                 Foundation.NSRunLoopCommonModes)

    def tick(self, _timer) -> None:
        m = self._morph
        if m is None:
            self._stop_timer()
            return
        u = _c01((time.perf_counter() - m["t0"]) / m["T"])
        self._paint(u)
        m["frames"] += 1
        if u >= 1:
            self._end_morph(True)

    def _stop_timer(self) -> None:
        if self._timer is not None:
            self._timer.invalidate()
            self._timer = None

    def _paint(self, u: float) -> None:
        m = self._morph
        f = morph_frame(m["open"], u, m["r0"], m["p"], m["plate"])
        x, y, w, h = f["rect"]
        rad = f["radius"]
        W, H = m["size"]
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)

        def draw(_rect):
            AppKit.NSColor.blackColor().set()
            AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                AppKit.NSMakeRect(x, y, w, h), rad, rad).fill()
            return True
        self.effect.setMaskImage_(AppKit.NSImage.imageWithSize_flipped_drawingHandler_(
            (W, H), True, draw))
        self.effect.setAlphaValue_(f["material"])
        self.plate.setFrame_(AppKit.NSMakeRect(x, y, w, h))
        self.plate.layer().setCornerRadius_(rad)
        self.plate.setAlphaValue_(f["plate"])
        self.plate.setHidden_(f["plate"] <= 0)
        px, py, pw, ph = m["p"]
        cx, cy = x - px, y - py
        if not self.web.layer().contentsAreFlipped():
            cy = ph - cy - h
        self._web_mask.setFrame_(self.web.layer().bounds())
        self._web_mask.setPath_(Quartz.CGPathCreateWithRoundedRect(
            Quartz.CGRectMake(cx, cy, w, h), min(rad, w / 2), min(rad, h / 2), None))
        self.web.setAlphaValue_(f["content"])
        Quartz.CATransaction.commit()
        self.panel.invalidateShadow()

    def _end_morph(self, finished: bool) -> None:
        m, self._morph = self._morph, None
        self._stop_timer()
        if m is None:
            return
        if finished and not m["open"]:
            self.panel.orderOut_(None)
        elif finished:
            self._morph = m
            self._paint(1.0)
            self._morph = None
            pending, self._pending_h = self._pending_h, None
            if pending is not None:
                self.resize_panel(pending)

    # ---- the dashboard in front --------------------------------------------

    def bring_forward(self, pid: int, timeout: float = 20.0) -> None:
        """When the app ``pid`` has a window on screen, make it the active
        app: this app takes the activation the person's click allows it and
        yields it to that app (``pass_focus``)."""
        def wait():
            until = time.monotonic() + timeout
            while time.monotonic() < until:
                if _has_window(pid):
                    def give():
                        self._forwarding = True
                        self.forward_log.append(pass_focus(pid, own=True))
                        self._forwarding = False
                    self.on_main(give)
                    return
                time.sleep(0.1)
        threading.Thread(target=wait, name="bring-forward", daemon=True).start()

    def bring_app_forward(self, app_id: str, timeout: float = 20.0) -> None:
        """A start's app in front (the desktop app it opened, or the
        terminal its command line opened in; ``app_id`` its bundle id, as
        the host answered): its newest running copy once that has a window
        on screen, the focus handed on as for the dashboard."""
        def give(pid):
            self._forwarding = True
            self.forward_log.append(pass_focus(pid, own=True))
            self._forwarding = False
        bring_app_forward(app_id, self.on_main, timeout=timeout, give=give)


def _item_image(count: int):
    """The menu-bar item's image: the mark's glyph, and with a count the
    prototype's pill beside it (4 apart, 15 high, its digits cut out), one
    template image so macOS draws it right in light and dark menu bars."""
    glyph = _svg_image(L.MENUBAR_SVG)
    glyph.setSize_((18, 18))
    if not count:
        glyph.setTemplate_(True)
        return glyph
    font = AppKit.NSFont.systemFontOfSize_weight_(10, AppKit.NSFontWeightSemibold)
    text = AppKit.NSAttributedString.alloc().initWithString_attributes_(
        str(count), {AppKit.NSFontAttributeName: font,
                     AppKit.NSForegroundColorAttributeName: AppKit.NSColor.blackColor()})
    tw, th = text.size().width, text.size().height
    pw = max(15.0, math.ceil(tw) + 8)
    width = 18 + 4 + pw

    def draw(_rect):
        glyph.drawInRect_(AppKit.NSMakeRect(0, 0, 18, 18))
        y0 = (18 - 15) / 2
        AppKit.NSColor.blackColor().set()
        AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            AppKit.NSMakeRect(22, y0, pw, 15), 7.5, 7.5).fill()
        cg = AppKit.NSGraphicsContext.currentContext().CGContext()
        Quartz.CGContextSaveGState(cg)
        Quartz.CGContextSetBlendMode(cg, Quartz.kCGBlendModeDestinationOut)
        text.drawAtPoint_(AppKit.NSMakePoint(22 + (pw - tw) / 2, y0 + (15 - th) / 2))
        Quartz.CGContextRestoreGState(cg)
        return True
    img = AppKit.NSImage.imageWithSize_flipped_drawingHandler_((width, 18), False, draw)
    img.setTemplate_(True)
    return img


def _has_window(pid: int) -> bool:
    info = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID) or []
    return any(int(w.get("kCGWindowOwnerPID", -1)) == pid and int(w.get("kCGWindowLayer", 1)) == 0
               for w in info)


def front_pid(app_id: str):
    """The pid of the newest running app with the bundle id ``app_id`` (a
    start that opened a new copy, as Ghostty's ``open -na`` does, made the
    newest; a start that reused one has only that one), once it has a window
    on screen; None until then."""
    apps = list(AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(app_id) or [])
    apps = [a for a in apps if not a.isTerminated()]
    if not apps:
        return None
    newest = max(apps, key=lambda a: a.launchDate().timeIntervalSince1970() if a.launchDate() else 0.0)
    pid = int(newest.processIdentifier())
    return pid if _has_window(pid) else None


def bring_app_forward(app_id: str, on_main, *, timeout: float = 20.0, give=None) -> None:
    """On a thread of its own, wait for ``front_pid(app_id)`` (at most
    ``timeout`` seconds), then hand it the focus on the main thread
    (``on_main``): ``give(pid)``, else ``pass_focus(pid)`` from a program
    that is the active one (the dashboard window)."""
    def wait():
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            pid = front_pid(app_id)
            if pid is not None:
                on_main(lambda: give(pid) if give else pass_focus(pid))
                return
            time.sleep(0.1)
    threading.Thread(target=wait, name="bring-app-forward", daemon=True).start()


def pass_focus(pid: int, own: bool = False) -> dict:
    """Make the app ``pid`` the active one. ``own``: this app first takes
    the activation it is allowed (the person just used it), so it has one
    to yield (macOS 14 and later only let the active app hand it on)."""
    app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is None:
        return {"pid": pid, "found": False}
    me = AppKit.NSApplication.sharedApplication()
    if own:
        me.activateIgnoringOtherApps_(True)
    if me.respondsToSelector_("yieldActivationToApplication:"):
        me.yieldActivationToApplication_(app)
    ok = app.activateWithOptions_(AppKit.NSApplicationActivateAllWindows)
    return {"pid": pid, "found": True, "asked": bool(ok), "at": time.time()}


# --------------------------------------------------------------------------
# Orbit.app
# --------------------------------------------------------------------------


def _png(svg: str, px: int) -> bytes:
    img = _svg_image(svg)
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(  # noqa: E501
        None, px, px, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
    rep.setSize_((px, px))
    AppKit.NSGraphicsContext.saveGraphicsState()
    AppKit.NSGraphicsContext.setCurrentContext_(
        AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    img.drawInRect_(AppKit.NSMakeRect(0, 0, px, px))
    AppKit.NSGraphicsContext.restoreGraphicsState()
    return bytes(rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {}))


def _icon(resources: str, name: str) -> bool:
    """``<name>.icns`` from the mark on its plate (``iconutil``); False when
    it could not be made (the bundle then has the system's plain icon)."""
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        iconset = os.path.join(tmp, f"{name}.iconset")
        os.makedirs(iconset)
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                suffix = "" if scale == 1 else "@2x"
                with open(os.path.join(iconset, f"icon_{size}x{size}{suffix}.png"), "wb") as fh:
                    fh.write(_png(L.APP_ICON_SVG, size * scale))
        done = subprocess.run(["iconutil", "-c", "icns", iconset, "-o",
                               os.path.join(resources, f"{name}.icns")],
                              capture_output=True, timeout=30)
        return done.returncode == 0


def make_app(folder: str, argv: list[str], *, name: str, bundle_id: str,
             env: dict | None = None) -> str:
    import shlex
    from orbital_plugin import __version__
    path = os.path.join(folder, f"{name}.app")
    info_path = os.path.join(path, "Contents", "Info.plist")
    if os.path.exists(path):
        try:
            with open(info_path, "rb") as fh:
                mine = plistlib.load(fh).get("CFBundleIdentifier") == bundle_id
        except (OSError, ValueError, plistlib.InvalidFileException):
            mine = False
        if not mine:
            raise FileExistsError(f"{path} exists and is not Orbit's")
        shutil.rmtree(path)
    macos = os.path.join(path, "Contents", "MacOS")
    resources = os.path.join(path, "Contents", "Resources")
    os.makedirs(macos)
    os.makedirs(resources)
    exe = "orbit-launcher"
    lines = ["#!/bin/sh"]
    lines += [f"export {k}={shlex.quote(str(v))}" for k, v in (env or {}).items()]
    lines.append(f"exec {shlex.join(argv)}")
    with open(os.path.join(macos, exe), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.chmod(os.path.join(macos, exe), 0o755)
    has_icon = _icon(resources, "Orbit")
    info = {"CFBundleName": name, "CFBundleDisplayName": name, "CFBundleIdentifier": bundle_id,
            "CFBundleExecutable": exe, "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": __version__, "CFBundleVersion": __version__,
            "LSUIElement": True, "LSMinimumSystemVersion": "12.0",
            "NSHighResolutionCapable": True}
    if has_icon:
        info["CFBundleIconFile"] = "Orbit"
    with open(info_path, "wb") as fh:
        plistlib.dump(info, fh)
    return path
