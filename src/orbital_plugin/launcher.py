# SPDX-License-Identifier: GPL-3.0-or-later
"""``orbit launcher``: the launcher, a small program of its own that rests on
the desktop as the Orbit mark (or in the menu bar) and opens one panel. It
only launches: it never hosts a conversation, and no agent session waits on
it (hooks and the tool server never import or call it).

* **A client of the host** (``host.py``), as the dashboard window is: it
  starts the host detached when none runs, and waits on it for messages
  (``GET /api/plugin/clients/launcher/next``): ``panel`` opens the panel
  (a second ``orbit launcher``, or opening Orbit.app, sends it), ``close``
  ends the launcher (``orbit quit``), ``close`` with ``restart`` starts it
  again on the new build (an upgrade).
* **One per user and state folder**: ``launcher.lock`` is held while it runs.
* **What it remembers**: ``launcher.json`` in the state folder: the form
  (``float``, the mark on the desktop, or ``menubar``), where the mark was
  put, whether start at login was set on the first run (so that turning
  it off stays off), and whether the one-time note under the menu-bar item
  was shown (``bar_note``).
* **The menu bar only when its item can be seen**: the item is placed
  first and looked at (``item_hidden``: behind the notch, off the screen,
  no width, or not on screen as the window server says, which is what
  macOS does with an item a full menu bar has no room for); only then is
  the form saved and the mark flown into it. Else the mark stays on the
  desktop and says why once (``notice``), at start as well.
* **Starts at login after the first run** (``set_start_at_login``, through
  ``core/hostos``), with a tick in its menu to turn that off.
* **Other agents' sessions in each agent's own list** (``core/listed.py``):
  one tick for every agent that can have them ("会话互通", "Cross-Agent
  Sessions"), off until the person turns it on; the host does the work.
* **Its windows** are the operating system's (``core/hostos``
  ``launcher_shell``); this module decides what they do and where they go
  (``place_panel`` is the prototype's ``placePanel``), in screen points with
  the origin at the top left of the main screen.
* **The panel's page** is ``launcher.html`` of the built pages
  (``web/src/launcher``), in the system's language, with the bridge it
  needs (``page_message``): close the panel, open the dashboard at an
  address, the panel's height. ``ORBITAL_PLUGIN_LAUNCHER_PAGE`` (a scratch
  run) loads that folder's page instead (``PANEL_PAGE``, the design
  prototype while it was built).
* **The count on the resting mark** and the menu-bar item: the sessions
  that are new and want the person (``attention_count``: the rows the feed
  says ``counts``, its one rule, ``Feed.counted``), read from the feed
  every ``COUNT_SECONDS``, when the panel closes, and when the panel marks
  sessions read (``count``).
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import subprocess
import sys
import threading
import time

from orbital_plugin import host as orbit_host
from orbital_plugin.core import hostos, paths

logger = logging.getLogger(__name__)

LAUNCHER_LOCK = "launcher.lock"
PLACE_FILE = "launcher.json"
FORMS = ("float", "menubar")
# The scratch-only page of the panel: the folder whose files the host serves
# under ``/scratch/launcher/`` (the design prototype, until the real panel).
PAGE_ENV = "ORBITAL_PLUGIN_LAUNCHER_PAGE"
# What a start's ``front`` may be: an application's id (a bundle id).
APP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,254}")
PAGE_ROUTE = "/scratch/launcher/{name}"
PANEL_PAGE = "/scratch/launcher/index.html"
# The real panel: a page of the built pages (web/launcher.html).
LAUNCHER_PAGE = "/launcher.html"
# Where start at login is registered, when not the system's own place, and
# under which name (a scratch run uses its own).
LOGIN_FOLDER_ENV = "ORBITAL_PLUGIN_LOGIN_FOLDER"
LOGIN_LABEL_ENV = "ORBITAL_PLUGIN_LOGIN_LABEL"
LOGIN_LABEL = "dev.orbit.launcher"
# The overrides a launcher started at login carries, so it serves the same
# data as the one that turned the switch on (none on a person's machine).
CARRIED_ENV = (paths.STATE_ENV, *orbit_host.STAMP_ENV, LOGIN_FOLDER_ENV, LOGIN_LABEL_ENV)

# The prototype's numbers (prototypes/launcher/index.html): the mark's round
# target, its gap to the screen's side, the panel and its gap to the mark.
MARK = 46
EDGE = 18
PANEL_W = 580
PANEL_H = 48 + 8 * 52 + 8      # the top, eight rows, the bottom margin
GAP = 14
# A mark dropped with its top this close to the screen's top goes into the
# menu bar (the prototype's ``POS.a.y < 12``).
NEAR_BAR = 12
POLL_SECONDS = 300.0
# A host started again that vanishes again within this is not started a
# third time: the launcher ends (``Launcher.listen``).
RESTART_QUIET = 60.0
# The count on the mark: how often it is read, and how much of the feed.
COUNT_SECONDS = 30.0
COUNT_PAGE = 200
COUNT_PAGES = 5
COUNT_DAYS = 30
# The panel's height as the page reports it (the top, the filter's line, the
# rows it has), kept within these.
PANEL_H_MIN, PANEL_H_MAX = 56, 720
# The menu's key of the "other agents' sessions in each agent's list" tick.
LISTED_KEY = "listed"
# The Terminal submenu (core/places.py): its items' keys are this and a
# terminal's id, or ``auto``.
TERMINAL_KEY = "terminal"
AUTO = "auto"

WORDS = {
    "en": {"dashboard": "Open Dashboard", "login": "Open at Login", "toBar": "Move to Menu Bar",
           "toDesk": "Back on the Desktop", "quit": "Quit", "hide": "Move to menu bar",
           "listed": "Cross-Agent Sessions", "terminal": "Terminal", "auto": "Automatic",
           "noRoom": "No room in the menu bar",
           "barNote": "Orbit is here. Right-click to put it back on the desktop."},
    "zh": {"dashboard": "打开面板", "login": "登录时打开", "toBar": "收进菜单栏",
           "toDesk": "放回桌面", "quit": "退出", "hide": "收进菜单栏",
           "listed": "会话互通", "terminal": "终端", "auto": "自动",
           "noRoom": "菜单栏没有空位",
           "barNote": "Orbit 在这里。右键可放回桌面。"},
}


# --------------------------------------------------------------------------
# What it remembers
# --------------------------------------------------------------------------


def place_path(state: str) -> str:
    return os.path.join(state, PLACE_FILE)


PLACE_KEYS = ("form", "x", "y", "login_set", "bar_note")


def read_place(state: str) -> dict:
    """``{"form", "x", "y", "login_set", "bar_note"}``; the defaults when the
    file is missing or not this shape."""
    out = {"form": "float", "x": None, "y": None, "login_set": False, "bar_note": False}
    try:
        with open(place_path(state), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return out
    if not isinstance(data, dict):
        return out
    if data.get("form") in FORMS:
        out["form"] = data["form"]
    for k in ("x", "y"):
        v = data.get(k)
        # a number, and a finite one: JSON as Python reads it has NaN and Infinity
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            out[k] = round(v)
    out["login_set"] = data.get("login_set") is True
    out["bar_note"] = data.get("bar_note") is True
    return out


def write_place(state: str, place: dict) -> None:
    os.makedirs(state, exist_ok=True)
    path = place_path(state)
    keep = {k: place.get(k) for k in PLACE_KEYS}
    keep["bar_note"] = keep["bar_note"] is True
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(keep, fh)
    os.replace(path + ".tmp", path)


# --------------------------------------------------------------------------
# Where things go (screen points, origin at the main screen's top left)
# --------------------------------------------------------------------------
#
# A screen is ``{"frame": (x, y, w, h), "visible": (x, y, w, h)}``: the whole
# screen, and the part the menu bar and the Dock leave.


def _clamp(v, lo, hi):
    return max(lo, min(v, hi))


def screen_at(screens: list[dict], x: float, y: float) -> dict:
    """The screen holding the point, else the first (the main one)."""
    for s in screens:
        fx, fy, fw, fh = s["frame"]
        if fx <= x < fx + fw and fy <= y < fy + fh:
            return s
    return screens[0]


def rest_point(place: dict, screens: list[dict]) -> tuple[int, int]:
    """Where the mark rests: where it was put, kept inside its screen; at
    first on the right edge, a little below the middle (``placeRest``)."""
    if place.get("x") is None or place.get("y") is None:
        s = screens[0]
        fx, fy, fw, fh = s["frame"]
        vx, vy, vw, vh = s["visible"]
        x, y = vx + vw - MARK - EDGE, fy + round(fh * .56)
    else:
        x, y = place["x"], place["y"]
        s = screen_at(screens, x + MARK / 2, y + MARK / 2)
        vx, vy, vw, vh = s["visible"]
    x = _clamp(x, vx + 10, vx + vw - MARK - 10)
    y = _clamp(y, vy + 10, vy + vh - MARK - 14)
    return round(x), round(y)


def drop_point(x: float, y: float, screens: list[dict]) -> tuple[int, int] | None:
    """Where a dragged mark lands: on the nearer side edge of its screen at
    the height it was dropped; None when it was dropped on the menu bar
    (it goes in there)."""
    s = screen_at(screens, x + MARK / 2, y + MARK / 2)
    fx, fy, fw, fh = s["frame"]
    if y < fy + NEAR_BAR:
        return None
    vx, vy, vw, vh = s["visible"]
    left = x + MARK / 2 < fx + fw / 2
    nx = vx + EDGE if left else vx + vw - MARK - EDGE
    return rest_point({"x": nx, "y": y}, [s])


def near_bar(y: float, screens: list[dict], x: float) -> bool:
    fy = screen_at(screens, x + MARK / 2, y + MARK / 2)["frame"][1]
    return y < fy + NEAR_BAR


def item_hidden(rect: tuple[float, float, float, float], screens: list[dict], *,
                onscreen: bool | None, bar_shown: bool = True) -> str | None:
    """Why the menu-bar item at ``rect`` cannot be seen, or None when it can:
    ``"size"`` (no width or height), ``"off"`` (not on a screen's menu bar),
    ``"notch"`` (behind the camera housing: a screen's ``notch`` is its
    ``(x0, x1)``, from the system's areas left and right of it), ``"hidden"``
    (the window server has it off screen: macOS keeps an item a full menu
    bar has no room for at its place, behind the notch or past the menu
    bar's left part, and does not draw it; AppKit's own occlusion state
    still says it is visible). ``bar_shown``: False while the menu bar
    itself is hidden (it hides itself, or an app is full screen); its items
    are then off screen with it, and only their side-to-side place counts."""
    x, y, w, h = rect
    if w <= 0 or h <= 0:
        return "size"
    on = [s for s in screens
          if s["frame"][0] <= x and x + w <= s["frame"][0] + s["frame"][2]
          and (not bar_shown or s["frame"][1] - h < y < s["frame"][1] + s["frame"][3])]
    if not on:
        return "off"
    s = on[0]
    fy = s["frame"][1]
    if bar_shown and y > fy + max(s["visible"][1] - fy, 24):
        return "off"
    notch = s.get("notch")
    if notch and x < notch[1] and x + w > notch[0]:
        return "notch"
    if bar_shown and onscreen is False:
        return "hidden"
    return None


def place_panel(form: str, screens: list[dict], *, mark: tuple[float, float] | None = None,
                item: tuple[float, float, float, float] | None = None,
                h: int | None = None) -> tuple[int, int, int, int]:
    """The panel's rectangle (``placePanel``). Floating: beside the mark,
    on the side away from the screen's nearer edge, 14 from it, its top 60
    above the mark's centre, kept inside the screen. In the menu bar: under
    the item, 6 below the menu bar, its right part under the item. ``h``:
    the height the page last reported (the full list's when none); it is
    placed as the full list is, so the top stays put as the list narrows."""
    if form == "float":
        mx, my = mark
        s = screen_at(screens, mx + MARK / 2, my + MARK / 2)
    else:
        ix, iy, iw, ih = item
        s = screen_at(screens, ix + iw / 2, iy + ih / 2)
    fx, fy, fw, fh = s["frame"]
    vx, vy, vw, vh = s["visible"]
    pw, ph = min(PANEL_W, vw - 32), h or PANEL_H
    if form == "float":
        cx, cy = mx + MARK / 2, my + MARK / 2
        x = mx - GAP - pw if cx > fx + fw / 2 else mx + MARK + GAP
        y = _clamp(cy - 60, vy + 10, vy + vh - max(ph, PANEL_H) - 16)
    else:
        cx = ix + iw / 2
        x = _clamp(cx - pw + 64, vx + 8, vx + vw - pw - 8)
        y = vy + 6
    return round(x), round(y), pw, ph


def panel_room(rect: tuple[int, int, int, int], screens: list[dict]) -> int:
    """How tall the panel at ``rect`` can grow, keeping its top: down to
    16 above the bottom of its screen's visible frame (the Dock's margin
    of ``place_panel``), within the page's own limits. The page grows the
    panel to it only while an agent picker that does not fit is open."""
    x, y, w, _h = rect
    vx, vy, vw, vh = screen_at(screens, x + w / 2, y + 1)["visible"]
    return int(_clamp(vy + vh - 16 - y, PANEL_H_MIN, PANEL_H_MAX))


def words(lang: str) -> dict:
    return WORDS["zh" if lang == "zh" else "en"]


# --------------------------------------------------------------------------
# What the windows draw (the prototype's floating form, surface D)
# --------------------------------------------------------------------------

# The Orbital logo exactly as the prototype draws it (``logoSvg``), in each
# theme's ink; it is never re-formed, added to or animated.
def logo_svg(ink: str) -> str:
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="26 29 136 136">'
            '<circle cx="95.5" cy="95.5" r="51" fill="#F4A38C"/>'
            f'<path d="M142.5 60C138 97 117 129 62 140" fill="none" stroke="{ink}" '
            'stroke-width="4.6" stroke-linecap="round"/>'
            f'<path d="M30 122Q53 122 70 141.5V161H45Q30 161 30 146Z" fill="{ink}"/>'
            '<circle cx="144" cy="47.5" r="14.5" fill="#C1292E"/></svg>')


# The menu-bar item's glyph (the prototype's ``#mbItem``), one colour: macOS
# draws it as a template, right in light and dark menu bars.
MENUBAR_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18" '
               'fill="none"><circle cx="8.6" cy="9.4" r="5.4" fill="#000" opacity=".38"/>'
               '<path d="M3.6 14.6C8 13.4 12.2 8.6 13.8 4.2" stroke="#000" stroke-width="1.5" '
               'stroke-linecap="round"/><circle cx="14" cy="3.9" r="2.1" fill="#000"/>'
               '<path d="M1.3 13.6c1.4-1.6 3.6-1.5 4.4.2-1.4 1.4-3.4 1.6-4.4-.2z" fill="#000"/></svg>')

# Orbit.app's icon: the mark on its tonal plate, as it rests on the desktop.
APP_ICON_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" '
                'viewBox="0 0 1024 1024"><defs><linearGradient id="p" x1="0" y1="0" x2="0" y2="1">'
                '<stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="#FBF6F3"/>'
                '</linearGradient></defs><circle cx="512" cy="512" r="420" fill="url(#p)" '
                'stroke="rgb(70,36,24)" stroke-opacity=".15" stroke-width="4"/>'
                '<svg x="252" y="252" width="520" height="520" viewBox="26 29 136 136">'
                + logo_svg("#1A1A2E").split(">", 1)[1] + "</svg>")


def _svg_uri(svg: str) -> str:
    from urllib.parse import quote
    return "data:image/svg+xml;charset=utf-8," + quote(svg)


# The prototype's ``.fmark``, its count (``.bd``) and ``.fhide`` (index.html,
# the resting forms and the tonal plate D), in a window MARGIN larger than the
# 46 pt target on each side; the shell sets the state classes (hover, drag,
# open, near, sign, away, coming), the side the sign sits on, the count, and
# the pulse when something was started.
MARK_PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
__FONT__
:root { color-scheme: light dark; --card: #FFFFFF;
  --td-bg: linear-gradient(180deg, #FFFFFF 0%, #FBF6F3 100%); --td-hover: linear-gradient(180deg, #FFFFFF 0%, #FDF9F7 100%);
  --td-open: linear-gradient(180deg, #F8F3F0 0%, #F3EDEA 100%);
  --td-edge: 0 0 0 .5px rgb(70 36 24 / .15), inset 0 -.5px 0 rgb(70 36 24 / .04), 0 1px 1.5px rgb(40 22 16 / .09), 0 4px 10px -4px rgb(40 22 16 / .20);
  --td-edge-sm: 0 0 0 .5px rgb(70 36 24 / .16), 0 1px 1.5px rgb(40 22 16 / .10), 0 2px 6px -2px rgb(40 22 16 / .18);
  --ink: #18181B; --ink-2: #52525B; }
@media (prefers-color-scheme: dark) { :root {
  --td-bg: linear-gradient(180deg, #3B393C 0%, #2E2C2F 100%); --td-hover: linear-gradient(180deg, #424043 0%, #343235 100%);
  --td-open: linear-gradient(180deg, #312F32 0%, #29272A 100%);
  --td-edge: 0 0 0 .5px rgb(0 0 0 / .6), inset 0 0 0 .5px rgb(255 255 255 / .07), inset 0 1px 0 rgb(255 255 255 / .12), 0 1px 2px rgb(0 0 0 / .35), 0 5px 12px -5px rgb(0 0 0 / .6);
  --td-edge-sm: 0 0 0 .5px rgb(0 0 0 / .6), inset 0 0 0 .5px rgb(255 255 255 / .07), inset 0 1px 0 rgb(255 255 255 / .10), 0 2px 6px -2px rgb(0 0 0 / .5);
  --ink: #E8EAED; --ink-2: #A1A1AA; --card: #1E2126; } }
html, body { margin: 0; height: 100%; background: transparent; overflow: hidden; -webkit-user-select: none; }
.fmark { position: absolute; left: __M__px; top: __M__px; width: 46px; height: 46px; border-radius: 50%; display: grid; place-items: center;
  transition: scale .16s, opacity .2s; }
.fmark::before { content: ''; position: absolute; inset: 1px; z-index: -1; border-radius: 50%; background: var(--td-bg); box-shadow: var(--td-edge); }
.fmark img { width: 28px; height: 28px; pointer-events: none; }
.fmark .dk { display: none; }
@media (prefers-color-scheme: dark) { .fmark .lt { display: none; } .fmark .dk { display: block; } }
.hover .fmark { scale: 1.05; } .hover .fmark::before { background: var(--td-hover); }
.drag .fmark { scale: 1.08; }
.open .fmark { scale: .94; } .open .fmark::before { background: var(--td-open); }
.near .fmark { scale: .8; }
.away .fmark { transition: scale var(--fly, .38s) cubic-bezier(.5,0,.3,1), opacity calc(var(--fly, .38s) * .4) calc(var(--fly, .38s) * .6); scale: .34; opacity: 0; }
.coming .fmark { transition: scale .42s cubic-bezier(.2,.8,.3,1), opacity .2s; }
.fhide { position: absolute; top: __ST__px; width: 18px; height: 18px; border-radius: 50%; display: grid; place-items: center; color: var(--ink-2);
  background: var(--td-bg); box-shadow: var(--td-edge-sm); opacity: 0; scale: .8; transition: opacity .14s, scale .14s; }
[data-side="left"] .fhide { left: __SL__px; } [data-side="right"] .fhide { left: __SR__px; }
.sign .fhide { opacity: 1; scale: 1; }
.bd { position: absolute; z-index: 1; top: 0; right: -1px; min-width: 13px; height: 13px; padding: 0 3.5px; border-radius: 6.5px;
  background: var(--ink); color: var(--card); font: 600 9px/13px 'Geist', system-ui, sans-serif; letter-spacing: .01em; text-align: center;
  font-variant-numeric: tabular-nums; pointer-events: none; box-sizing: border-box;
  box-shadow: 0 0 0 .5px rgb(0 0 0 / .06), 0 1px 2px rgb(0 0 0 / .22); }
@media (prefers-color-scheme: dark) { .bd { box-shadow: 0 0 0 .5px rgb(0 0 0 / .4), 0 1px 2px rgb(0 0 0 / .4); } }
.bd[hidden] { display: none; }
.pulse .fmark { animation: pulse .5s ease; }
@keyframes pulse { 40% { scale: 1.12; } }
.fhide svg { fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
@media (prefers-reduced-motion: reduce) { *, *::before { transition: none !important; animation: none !important; } }
</style></head><body data-side="right">
<div class="fmark"><img class="lt" alt="" src="__LT__"><img class="dk" alt="" src="__DK__"><span class="bd" hidden></span></div>
<div class="fhide"><svg width="11" height="11" viewBox="0 0 24 24"><path d="M5 3h14"/><path d="m18 13-6-6-6 6"/><path d="M12 7v14"/></svg></div>
<script>
window.orbit = { set(o) { for (const k in o) { if (k === 'side') document.body.dataset.side = o[k];
  else if (k === 'fly') document.body.style.setProperty('--fly', o[k] + 's');
  else if (k === 'count') { const b = document.querySelector('.bd'); b.hidden = !o[k]; b.textContent = o[k] || ''; }
  else if (k === 'pulse') { document.body.classList.remove('pulse'); void document.body.offsetWidth; document.body.classList.add('pulse'); }
  else document.body.classList.toggle(k, !!o[k]); } } };
</script></body></html>"""


def _count_font() -> str:
    """The count's face (Geist 600, the panel's) from the built pages, as the
    mark's page has no server to load it from; none when not built."""
    import base64
    path = os.path.join(static_dir(), "fonts", "geist-600.woff2")
    try:
        with open(path, "rb") as fh:
            data = base64.b64encode(fh.read()).decode()
    except OSError:
        return ""
    return ("@font-face { font-family: 'Geist'; font-weight: 600; "
            f"src: url(data:font/woff2;base64,{data}) format('woff2'); }}")


def mark_page(margin: int = 10) -> str:
    return (MARK_PAGE.replace("__FONT__", _count_font())
            .replace("__M__", str(margin)).replace("__ST__", str(margin - 8))
            .replace("__SL__", str(margin + MARK - 10)).replace("__SR__", str(margin - 8))
            .replace("__LT__", _svg_uri(logo_svg("#1A1A2E")))
            .replace("__DK__", _svg_uri(logo_svg("#E8EAED"))))


# --------------------------------------------------------------------------
# The panel's page
# --------------------------------------------------------------------------


def static_dir() -> str:
    """The built pages the host serves."""
    return paths.static_dir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"))


def page_built() -> bool:
    """The panel's page is in the built pages."""
    return os.path.isfile(os.path.join(static_dir(), LAUNCHER_PAGE.lstrip("/")))


def available() -> bool:
    """This system has the launcher's windows (its shell is not a named
    stub) and the panel's page is built: what the first run asks before it
    starts the launcher rather than the dashboard."""
    from orbital_plugin.core.hostos.base import HostOS
    shell = getattr(type(hostos.current()), "launcher_shell", None)
    if shell is None or shell is HostOS.launcher_shell or (shell.__doc__ or "").startswith("Stub."):
        return False
    return page_built()


def start_detached() -> bool:
    """``orbit launcher`` in a process of its own that outlives this one (a
    launcher already running opens its panel instead). Its error stream is
    appended to ``launcher.log``, so what it writes before its trail starts
    (``trail.py``) is kept, as a detached host's is in ``host.log``."""
    state = paths.state_dir()
    try:
        os.makedirs(state, exist_ok=True)
        log = open(os.path.join(state, "launcher.log"), "ab")
    except OSError:
        log = None
    try:
        hostos.current().popen_new_session(
            launcher_argv(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=log if log is not None else subprocess.DEVNULL, close_fds=True)
        return True
    except OSError:
        return False
    finally:
        if log is not None:
            log.close()


def attention_count(host) -> int:
    """The sessions that are new and want the person: the rows the feed
    marks ``counts`` (``dashboard/feed.py`` ``Feed.counted``: needs you;
    done or stopped on a failure while nobody watched, after Orbit's first
    start here, and not looked at since; running never). Read from the feed, newest first, until a page ends the list or reaches
    sessions older than ``COUNT_DAYS`` (an error is one only within 30 days),
    at most ``COUNT_PAGES`` pages."""
    from datetime import datetime, timedelta
    n, offset = 0, 0
    for _ in range(COUNT_PAGES):
        status, got = host.call("GET", f"/api/plugin/launcher/sessions?limit={COUNT_PAGE}"
                                       f"&offset={offset}", timeout=20)
        if status != 200 or not isinstance(got, dict):
            break
        rows = got.get("sessions") or []
        n += sum(1 for r in rows if r.get("counts") is True)
        offset += len(rows)
        if len(rows) < COUNT_PAGE or offset >= (got.get("total") or 0):
            break
        try:
            now = datetime.fromisoformat(got["now"])
            last = datetime.fromisoformat(rows[-1]["at"])
            if now - last > timedelta(days=COUNT_DAYS):
                break
        except (KeyError, TypeError, ValueError):
            break
    return n


# --------------------------------------------------------------------------
# Start at login
# --------------------------------------------------------------------------


def login_label() -> str:
    return os.environ.get(LOGIN_LABEL_ENV) or LOGIN_LABEL


def login_folder() -> str | None:
    return os.environ.get(LOGIN_FOLDER_ENV) or None


def launcher_argv() -> list[str]:
    # Absolute but not resolved: a virtual environment's python is a link.
    return [os.path.abspath(sys.executable), "-I", "-m", "orbital_plugin.cli", "launcher"]


def _not_own_login() -> bool:
    """A run on another state folder (a test, a scratch run) that has no
    folder and name of its own to register under: its start at login would
    be the person's own LaunchAgent."""
    return bool(os.environ.get(paths.STATE_ENV)) and not (
        login_folder() and os.environ.get(LOGIN_LABEL_ENV))


def set_start_at_login(on: bool) -> None:
    """Turn start at login on or off. Refused (``PermissionError``) on
    another state folder without its own folder and name (``_not_own_login``),
    whoever asks: the first run, the menu's tick, ``host.start_at_login``."""
    if _not_own_login():
        raise PermissionError("start at login is registered only under this run's own "
                              f"{LOGIN_FOLDER_ENV} and {LOGIN_LABEL_ENV}")
    env = {k: os.environ[k] for k in CARRIED_ENV if os.environ.get(k)}
    hostos.current().start_at_login(launcher_argv() if on else None, label=login_label(),
                                    folder=login_folder(), env=env or None)


def starts_at_login() -> bool:
    try:
        return hostos.current().starts_at_login(label=login_label(), folder=login_folder())
    except hostos.NotBuiltForPlatform:
        return False


def _first_run_login(state: str, place: dict) -> None:
    """Start at login is turned on once, on the first run; the person's
    switch decides after that. A run on another state folder (a test, a
    scratch run) turns it on only where it registers under its own name."""
    if place.get("login_set") or _not_own_login():
        return
    try:
        set_start_at_login(True)
    except (hostos.NotBuiltForPlatform, OSError):
        return
    place["login_set"] = True
    try:
        write_place(state, place)
    except OSError:
        logger.warning("start at login was set; launcher.json was not written", exc_info=True)


# --------------------------------------------------------------------------
# The host serves the panel's page (scratch only, until the real panel)
# --------------------------------------------------------------------------


def register_routes(server) -> None:
    from orbital_plugin.server import HTTPError, Response

    @server.route("GET", PAGE_ROUTE)
    def scratch_page(req):
        folder = os.environ.get(PAGE_ENV)
        name = req.params["name"]
        if not folder or "/" in name or "\\" in name or name.startswith("."):
            raise HTTPError(404, "not found")
        target = os.path.join(os.path.realpath(folder), name)
        if not os.path.isfile(target):
            raise HTTPError(404, "not found")
        ctype = "text/html; charset=utf-8" if name.endswith(".html") else "application/octet-stream"
        return Response(200, file=target, content_type=ctype)


# --------------------------------------------------------------------------
# The launcher
# --------------------------------------------------------------------------


class Launcher:
    """What the launcher does; its shell (``core/hostos``) draws it and calls
    the methods below from its main thread for what the person does."""

    def __init__(self, state: str, host, place: dict, *, lang: str = "en"):
        self.state = state
        self.host = host
        self.place = place
        self.lang = lang
        self.words = words(lang)
        self.shell = None
        self.panel_open = False
        self.code_stamp = orbit_host.stamp()
        self.restart = False
        self._children: list = []
        self.panel_h: int | None = None     # the page's last reported height
        self.count = 0
        self._count_kick = threading.Event()
        self._stopping = threading.Event()
        self._placing = False               # an item is being placed for the menu-bar form

    # ---- the shell asks ----------------------------------------------------

    def panel_url(self) -> str:
        """The panel's page on the host: the built page in the system's
        language (and the home folder, which its folder lines are shown
        under), or a scratch run's page."""
        if os.environ.get(PAGE_ENV):
            return self.host.url(PANEL_PAGE)
        from urllib.parse import urlencode
        return self.host.url(LAUNCHER_PAGE + "?" + urlencode({"lang": self.lang,
                                                              "home": paths.home()}))

    def menu_items(self) -> list[tuple]:
        """(key, title, ticked or None), or (key, title, None, [its items])
        for a submenu: the fewest items."""
        w = self.words
        from orbital_plugin.core import listed, settings
        conf = settings.read(self.state)
        # Other agents' sessions in each agent's own list (core/listed.py):
        # one tick for every agent that can have them; off until turned on.
        lists = [(LISTED_KEY, w["listed"], settings.listed_on(data=conf))] \
            if listed.receivers() else []
        return [("dashboard", w["dashboard"], None),
                ("login", w["login"], starts_at_login()),
                *lists,
                *self.terminal_menu(conf),
                ("form", w["toBar"] if self.place["form"] == "float" else w["toDesk"], None),
                ("quit", w["quit"], None)]

    def terminal_menu(self, conf: dict) -> list[tuple]:
        """The one place to overrule where a command line opens
        (core/places.py): Automatic, then each terminal installed here, the
        picked one ticked. None where the system lists no terminals."""
        from orbital_plugin.core import places, settings
        found = places.terminals()
        if not found:
            return []
        picked = settings.terminal(data=conf)
        if picked not in {t["id"] for t in found}:
            picked = None
        items = [(f"{TERMINAL_KEY}:{AUTO}", self.words["auto"], picked is None)]
        items += [(f"{TERMINAL_KEY}:{t['id']}", t["name"], picked == t["id"]) for t in found]
        return [(TERMINAL_KEY, self.words["terminal"], None, items)]

    def started(self) -> None:
        """The shell is up: show the form the person chose. The menu-bar
        form only while its item can be seen: an item macOS cannot show
        (``item_hidden``) leaves the mark on the desktop instead, with the
        reason, and the form saved as ``float``."""
        if self.place["form"] == "menubar":
            self.shell.place_item(self._placed_at_start, reveal=True)
        else:
            self.shell.show_mark(*rest_point(self.place, self.shell.screens()))

    def _placed_at_start(self, visible: bool) -> None:
        if visible:
            return
        self.shell.hide_item()
        self.place["form"] = "float"
        self._remember()
        self.shell.show_mark(*rest_point(self.place, self.shell.screens()))
        self.shell.notice(self.words["noRoom"])

    def _remember(self) -> None:
        """The form and the place saved (``launcher.json``). A folder that
        cannot be written (a full disk) keeps them for this run only: what
        is on screen goes on as if it was saved, and the trail says why."""
        try:
            write_place(self.state, self.place)
        except OSError:
            logger.warning("the mark's place was not saved", exc_info=True)

    # ---- what the person does ----------------------------------------------

    def toggle(self) -> None:
        if self.panel_open:
            self.close_panel()
        else:
            self.open_panel()

    def open_panel(self) -> None:
        screens = self.shell.screens()
        if self.place["form"] == "float":
            mark = self.shell.mark_point()
            rect = place_panel("float", screens, mark=mark, h=self.panel_h)
            origin = (mark[0] + 1, mark[1] + 1, MARK - 2, MARK - 2, (MARK - 2) / 2)
            plate = True
        else:
            item = self.shell.item_rect()
            rect = place_panel("menubar", screens, item=item, h=self.panel_h)
            origin = (*item, 5.0)
            plate = False
        self.panel_open = True
        self.shell.open_panel(rect, origin, plate)
        self.shell.set_panel_room(panel_room(rect, screens))

    def close_panel(self, *, animate: bool = True) -> None:
        if self.panel_open:
            self.panel_open = False
            self.shell.close_panel(animate)
            self._count_kick.set()

    def panel_closed(self) -> None:
        """The shell closed the panel by itself (Esc, a click outside)."""
        self.panel_open = False
        self._count_kick.set()

    def mark_dragging(self) -> None:
        self.close_panel(animate=False)

    def mark_dropped(self, x: float, y: float) -> None:
        screens = self.shell.screens()
        to = drop_point(x, y, screens)
        if to is None:
            self.put_away()
            return
        self.shell.move_mark(*to)
        self.place.update(x=to[0], y=to[1])
        self._remember()

    def panel_dropped(self, x: float, y: float) -> None:
        """The open panel was dragged by its top and let go, the mark's
        top left at (x, y): the mark lands as a dropped mark does (the
        nearer side edge, remembered; on the menu bar it goes in there),
        and the panel is placed beside it again as it opens there
        (``place_panel``: the side away from the nearer edge, inside the
        screen)."""
        screens = self.shell.screens()
        to = drop_point(x, y, screens)
        if to is None:
            self.put_away()
            return
        self.shell.move_mark(*to)
        self.place.update(x=to[0], y=to[1])
        self._remember()
        rect = place_panel("float", screens, mark=to, h=self.panel_h)
        self.shell.place_open_panel(rect, (to[0] + 1, to[1] + 1, MARK - 2, MARK - 2, (MARK - 2) / 2))
        self.shell.set_panel_room(panel_room(rect, screens))

    def put_away(self) -> None:
        """Into the menu bar (dropped on it, its sign, or the menu): the item
        is placed first and looked at (``_placed``); the form is saved only
        once it can be seen."""
        if self._placing or self.place["form"] == "menubar":
            return
        self.close_panel(animate=False)
        self._placing = True
        self.shell.place_item(self._placed)

    def _placed(self, visible: bool) -> None:
        """The item is in the menu bar and can be seen: the form is saved and
        the mark flies into it (the first time ever with a note under it).
        It cannot be seen: the item goes, and the mark goes back to where it
        last rested on the desktop and says why."""
        self._placing = False
        if not visible:
            self.shell.hide_item()
            self.shell.move_mark(*rest_point(self.place, self.shell.screens()))
            self.shell.notice(self.words["noRoom"])
            return
        first = not self.place.get("bar_note")
        self.place["form"] = "menubar"
        self.place["bar_note"] = True
        self._remember()
        self.shell.fly_in(self.words["barNote"] if first else None)

    def bring_back(self) -> None:
        self.close_panel(animate=False)
        self.place["form"] = "float"
        self._remember()
        self.shell.bring_back(*rest_point(self.place, self.shell.screens()))

    def menu(self, key: str) -> None:
        if key == "dashboard":
            self.open_dashboard()
        elif key == "login":
            try:
                set_start_at_login(not starts_at_login())
            except (hostos.NotBuiltForPlatform, OSError):
                pass
        elif key == LISTED_KEY:
            self.set_listed()
        elif key.startswith(TERMINAL_KEY + ":"):
            self.set_terminal(key.split(":", 1)[1])
        elif key == "form":
            self.put_away() if self.place["form"] == "float" else self.bring_back()
        elif key == "quit":
            self.shell.stop()

    def set_listed(self) -> None:
        """Turn other agents' sessions in each agent's own list on or off.
        The host does the work (``core/listed.py``): writing them, or
        removing every copy the person has not continued, in every agent.
        Nothing changes when the host does not answer."""
        from orbital_plugin.core import settings
        try:
            self.host.call("POST", "/api/plugin/listed",
                           {"on": not settings.listed_on(self.state)})
        except OSError:
            pass

    def set_terminal(self, tid: str) -> None:
        """The terminal every command-line start opens in from now on, or
        Automatic (``core/places.py``); read by the host at each start."""
        from orbital_plugin.core import places, settings
        if tid != AUTO and tid not in {t["id"] for t in places.terminals()}:
            return
        try:
            settings.set_terminal(None if tid == AUTO else tid, self.state)
        except OSError:
            pass

    def page_message(self, msg) -> None:
        """What the panel's page asks (``webkit.messageHandlers.orbit``,
        ``web/src/launcher/bridge.ts``): ``ready`` (it takes Esc itself:
        first the picker, the typed words and the filter, then it asks to
        close), ``close`` (``pulse``: something was started; ``front``: the
        application the start opened, brought to the front), ``dashboard``
        (at ``page``, an address of the dashboard), ``size`` (its height; taller than its rows while an agent picker
        that needs the room is open, up to what ``set_panel_room`` told it),
        ``drag`` (a press on its top bar at ``x``, ``y``: the panel and the
        mark follow the pointer, ``panel_dropped``), ``count`` (it marked
        sessions read: the count is read again now, ``watch_count``)."""
        if not isinstance(msg, dict):
            return
        what = msg.get("do")
        if what == "ready":
            self.shell.page_ready(True)
        elif what == "count":
            self._count_kick.set()
        elif what == "dashboard":
            page = msg.get("page")
            self.open_dashboard(page if isinstance(page, str) and page in orbit_host.PAGES else "/")
        elif what == "drag":
            # a press on the panel's top bar, at the pointer's screen point:
            # the mark and the panel follow it (the floating form only; in
            # the menu bar the panel stays under its item)
            try:
                x, y = float(msg.get("x")), float(msg.get("y"))
            except (TypeError, ValueError):
                return
            if self.panel_open and self.place["form"] == "float":
                self.shell.drag_panel(x, y)
        elif what == "close":
            self.close_panel()
            if msg.get("pulse"):
                self.shell.pulse()
            # a start: the application it opened or reused (the host's
            # answer, ``front``) comes to the front; the host cannot take
            # the focus, the launcher has the person's click
            front = msg.get("front")
            if isinstance(front, str) and APP_ID.fullmatch(front):
                self.shell.bring_app_forward(front)
        elif what == "size":
            try:
                h = max(PANEL_H_MIN, min(PANEL_H_MAX, round(float(msg.get("h")))))
            except (TypeError, ValueError):
                return
            if h != self.panel_h:
                self.panel_h = h
                self.shell.resize_panel(h)

    def reopen(self) -> None:
        """Orbit was opened again (a second ``orbit launcher``, Orbit.app)."""
        if not self.panel_open:
            self.open_panel()

    def open_dashboard(self, page: str = "/") -> None:
        """The dashboard window in front, at ``page``: an open one is asked
        to come forward there, else ``orbit view`` starts one and is sent
        there once it waits on the host; the launcher, which the person just
        used, then passes it the focus (macOS lets no background program
        take it)."""
        self.close_panel()
        pid = None
        if orbit_host.held(self.state, "window.lock"):
            try:
                self.host.call("POST", "/api/plugin/window/front", {"page": page})
                _status, facts = self.host.call("GET", "/api/plugin/host")
                pid = ((facts or {}).get("client_pids") or {}).get("window")
            except OSError:
                pid = None
        if pid is None:
            self._children = [p for p in self._children if p.poll() is None]
            with open(os.path.join(self.state, orbit_host.LOG_FILE), "ab") as log:
                proc = hostos.current().popen_new_session(
                    [sys.executable, "-I", "-m", "orbital_plugin.cli", "view"], cwd=self.state,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log,
                    close_fds=True)
            self._children.append(proc)
            pid = proc.pid
            if page != "/":
                threading.Thread(target=self._send_when_open, args=(page, proc.pid),
                                 name="dashboard-page", daemon=True).start()
        self.shell.bring_forward(pid)

    def _send_when_open(self, page: str, pid: int | None = None, timeout: float = 30.0) -> None:
        """A window just started opens on ``/``: once it waits on the host,
        it is sent to ``page``. It is that window (``pid``, the pid its
        wait gives) that must be waiting: a window closed a moment ago can
        still count as waiting until its wait times out on the host, and a
        message sent then is lost with it."""
        until = time.monotonic() + timeout
        while time.monotonic() < until and not self._stopping.is_set():
            try:
                _status, facts = self.host.call("GET", "/api/plugin/host")
                facts = facts or {}
                if (facts.get("clients") or {}).get("window") and (
                        pid is None or (facts.get("client_pids") or {}).get("window") == pid):
                    self.host.call("POST", "/api/plugin/window/front", {"page": page})
                    return
            except OSError:
                pass
            time.sleep(0.2)

    # ---- the count on the mark ----------------------------------------------

    def watch_count(self) -> None:
        """The count on the resting mark and the menu-bar item, read every
        ``COUNT_SECONDS``, when the panel closes (the person may have
        acted) and when the panel marks sessions read, on a thread of its
        own; shown when it changes."""
        while not self._stopping.is_set():
            try:
                n = attention_count(self.host)
            except OSError:
                n = None
            if n is not None and n != self.count:
                self.count = n
                self.shell.on_main(lambda n=n: self.shell.set_count(n))
            self._count_kick.wait(COUNT_SECONDS)
            self._count_kick.clear()

    # ---- the host ----------------------------------------------------------

    def listen(self) -> None:
        """Messages from the host, on a thread of their own. A host that
        vanished is started again once; if that fails the launcher ends. So
        does a host that vanishes again within ``RESTART_QUIET`` of being
        started again (one that cannot stay up is not started forever)."""
        restarted_at = None
        while True:
            try:
                status, msg = self.host.call(
                    "GET", f"/api/plugin/clients/launcher/next?timeout={POLL_SECONDS:.0f}"
                           f"&client={os.getpid()}", timeout=POLL_SECONDS + 15)
            except OSError:
                again = restarted_at is not None and time.monotonic() - restarted_at < RESTART_QUIET
                if again or not self._reconnect():
                    logger.warning("the host vanished%s; the launcher ends",
                                   " again at once" if again else " and did not start again")
                    self.shell.on_main(self.shell.stop)
                    return
                # the host's own trail cannot say it was killed: this is the line
                logger.warning("the host stopped answering; started again (pid %s)", self.host.pid
                               if isinstance(getattr(self.host, "pid", None), int) else "?")
                restarted_at = time.monotonic()
                continue
            restarted_at = None
            if status == 204:
                continue
            if status != 200 or not isinstance(msg, dict):
                time.sleep(1.0)
                continue
            if msg.get("do") == "close":
                if msg.get("restart") and self._reconnect(wait=True):
                    continue
                self.shell.on_main(self.shell.stop)
                return
            if msg.get("do") == "panel":
                self.shell.on_main(self.reopen)

    def _reconnect(self, wait: bool = False) -> bool:
        """The host again (started when none runs). When it runs another
        build than this launcher was started on, the launcher starts again
        on that build (``restart``)."""
        until = time.monotonic() + (orbit_host.START_SECONDS if wait else 0)
        while True:
            try:
                self.host, _ = orbit_host.ensure_running(self.state)
                break
            except (orbit_host.HostDidNotStart, OSError):
                # OSError: no process could be made, or the folder cannot be
                # written; either way no host, as when it does not answer
                if time.monotonic() >= until:
                    logger.warning("the host could not be started again", exc_info=True)
                    return False
                time.sleep(0.2)
        if self.host.facts.get("stamp") != self.code_stamp:
            self.restart = True
            self.shell.on_main(self.shell.stop)
            return True
        self.shell.on_main(lambda: self.shell.load_panel(self.panel_url()))
        return True


def system_lang() -> str:
    try:
        return "zh" if hostos.current().preferred_language().startswith("zh") else "en"
    except (hostos.NotBuiltForPlatform, AttributeError):
        return "en"


def run(out=None) -> int:
    out = out or sys.stdout
    # As the host: no session's marks, whatever started it (core/session_env.py).
    from orbital_plugin.core import session_env
    session_env.scrub()
    if paths.app_overrides_mismatched():
        print(f"Set both {paths.APP_DATA_ENV} and {paths.APP_PID_DIR_ENV}, or neither.",
              file=sys.stderr)
        return 2
    state = paths.state_dir()
    lock = orbit_host.InstanceLock(state, LAUNCHER_LOCK)
    if not lock.acquire():
        # One runs: it opens its panel (Orbit.app opened again, or a second
        # ``orbit launcher``).
        host = orbit_host.running(state)
        if host is not None:
            facts = host.facts.get("client_pids") or {}
            try:
                if facts.get("launcher"):
                    hostos.current().pass_focus_to(int(facts["launcher"]))
            except (hostos.NotBuiltForPlatform, OSError):
                pass
            try:
                host.call("POST", "/api/plugin/launcher/panel")
            except OSError:
                pass
        print("Orbit's launcher is already running.", file=out)
        return 0
    try:
        try:
            host, _ = orbit_host.ensure_running(state)
        except orbit_host.HostDidNotStart as e:
            print(str(e), file=sys.stderr)
            return 1
        place = read_place(state)
        _first_run_login(state, place)
        launcher = Launcher(state, host, place, lang=system_lang())
        shell = hostos.current().launcher_shell(launcher)
        launcher.shell = shell
        system = hostos.current()
        system.hold_stop_signals()
        threading.Thread(target=launcher.listen, name="host-messages", daemon=True).start()
        threading.Thread(target=launcher.watch_count, name="count", daemon=True).start()
        system.watch_stop_signals(lambda: shell.on_main(shell.stop))
        shell.run()
        launcher._stopping.set()
        launcher._count_kick.set()
    finally:
        lock.release()
    if launcher.restart:
        os.execv(sys.executable, launcher_argv())
    return 0


def run_make_app_cli(folder: str, out=None) -> int:
    out = out or sys.stdout
    env = {k: os.environ[k] for k in CARRIED_ENV if os.environ.get(k)}
    try:
        path = hostos.current().make_launcher_app(os.path.abspath(os.path.expanduser(folder)),
                                                  launcher_argv(), env=env or None)
    except hostos.NotBuiltForPlatform as e:
        print(str(e), file=sys.stderr)
        return 1
    print(path, file=out)
    return 0
