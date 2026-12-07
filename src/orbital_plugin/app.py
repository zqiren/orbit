# SPDX-License-Identifier: GPL-3.0-or-later
"""``orbit view`` and ``orbit setup``: the plugin's pages in one native
window (pywebview, as the Orbital app uses), a client of the host
(``host.py``, the long-lived process that serves the pages and keeps the
history read). The host is started detached when it is not running, and
started again when it runs an older build. Closing the window ends the
window only; the host stays, so the next open does not read again.

One window at a time (``window.lock``): a second launch while one is open
asks the host to bring it to the front, on the asked page. ``--browser``
prints the address of the running host's page, or serves in the
foreground (the host itself, ``host.serve``) when none runs.

Nothing on the hook or scan path imports this module.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.request

from orbital_plugin import host as orbit_host
from orbital_plugin.core import hostos, paths
from orbital_plugin.host import InstanceLock, build_server  # noqa: F401  (tests build servers)

WINDOW_LOCK = "window.lock"
# Written only by a window from before the host (its own server inside):
# while one is open, a launch talks to it as before.
OLD_WINDOW_FILE = "window.json"
# A window being closed by a stopped host lets go of its lock within this.
WINDOW_WAIT_SECONDS = 5.0
# One long poll's wait for a message from the host.
POLL_SECONDS = 300.0
# How long a window being sent to a page waits for its current load to end.
LOAD_WAIT_SECONDS = 20.0
# What the dashboard's page calls on its window (``WindowApi``), the only
# names its bridge answers (``hostos.guard_window_bridge``).
PAGE_CALLS = frozenset({"front"})


def start_page(command: str) -> str:
    """``/setup`` for ``orbital setup``; for ``orbital view``, setup only
    when nothing is set up yet, marked as the first run (``?first=1``: the
    Projects step is passed over when the scan finds nothing to offer)."""
    if command == "setup":
        return "/setup"
    from orbital_plugin.setup import needs_setup
    return "/setup?first=1" if needs_setup() else "/"


# --------------------------------------------------------------------------
# A window from before the host
# --------------------------------------------------------------------------


def _old_window(state: str) -> dict | None:
    """The instance file of an open window that serves its own pages (the
    build before the host), or None."""
    path = os.path.join(state, OLD_WINDOW_FILE)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            info = json.load(fh)
    except (OSError, ValueError):
        info = None
    if not orbit_host.held(state, WINDOW_LOCK):
        try:
            os.remove(path)   # left by a crash
        except OSError:
            pass
        return None
    return info if isinstance(info, dict) and info.get("port") and info.get("token") else None


def _ask_old_window(info: dict, page: str) -> bool:
    port, token = int(info["port"]), str(info["token"])
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/plugin/window/front", method="POST",
        data=json.dumps({"page": page}).encode(),
        headers={"Content-Type": "application/json",
                 "Cookie": f"orbital_plugin_{port}={token}"})
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=3) as resp:
            return resp.status == 200
    except OSError:
        return False


# --------------------------------------------------------------------------
# Run
# --------------------------------------------------------------------------


def run(command: str, *, browser: bool = False, out=None) -> int:
    out = out or sys.stdout
    if paths.app_overrides_mismatched():
        print(f"Set both {paths.APP_DATA_ENV} and {paths.APP_PID_DIR_ENV}, or neither.",
              file=sys.stderr)
        return 2
    state = paths.state_dir()
    page = "/setup" if command == "setup" else "/"
    old = _old_window(state)
    if old is not None:
        if browser:
            print(f"http://127.0.0.1:{old['port']}{page}?token={old['token']}", file=out)
        else:
            _ask_old_window(old, page)
            print("Orbit is already open.", file=out)
        return 0

    if browser:
        running = orbit_host.running(state)
        if running is not None and running.current():
            print(running.url(page), file=out, flush=True)
            return 0
        if running is not None:
            orbit_host.stop(running, state)
        return orbit_host.serve(page=start_page(command), out=out)

    try:
        host, restarted = orbit_host.ensure_running(state)
    except orbit_host.HostDidNotStart as e:
        print(str(e), file=sys.stderr)
        return 1
    lock = InstanceLock(state, WINDOW_LOCK)
    if not lock.acquire(wait=WINDOW_WAIT_SECONDS if restarted else 0.0):
        try:
            host.call("POST", "/api/plugin/window/front", {"page": page})
        except OSError:
            pass
        print("Orbit is already open.", file=out)
        return 0
    try:
        return _serve_in_window(host, start_page(command), state)
    finally:
        lock.release()


def _serve_in_window(host, page: str, state: str) -> int:
    import webview

    # Ctrl-C or a TERM closes the window the way its close button does. The
    # signals are taken by one waiting thread: the main thread runs the
    # window's event loop and would not see them.
    system = hostos.current()
    system.hold_stop_signals()
    # Only the window's own page reaches WindowApi, never a frame in it (an
    # agent's HTML in the file viewer) nor a page at another origin.
    page_at = {"origin": host.origin}
    system.guard_window_bridge(lambda: page_at["origin"], PAGE_CALLS)
    window = webview.create_window("Orbit", host.url(page), width=1200, height=800,
                                   min_size=(430, 560), text_select=True, js_api=WindowApi())
    threading.Thread(target=_listen, args=(host, window, state), kwargs={"page_at": page_at},
                     name="host-messages", daemon=True).start()
    system.watch_stop_signals(window.destroy)
    webview.start(private_mode=False, storage_path=os.path.join(state, "webview"))
    return 0


class WindowApi:
    """What the dashboard's page may ask of its own window (pywebview's
    ``js_api``, ``window.pywebview.api``): ``front(app_id)``, the
    application a start from the page opened or reused (the host's answer,
    ``front``) brought to the front. The host is a background program and
    cannot take the focus; the window has the person's click.

    Nothing else: every public function here is one the page calls
    (``PAGE_CALLS``, the only names the window's bridge answers), and each
    checks its own arguments."""

    def front(self, app_id):
        from orbital_plugin.launcher import APP_ID
        if not isinstance(app_id, str) or not APP_ID.fullmatch(app_id):
            return False
        try:
            hostos.current().bring_app_forward(app_id)
        except hostos.NotBuiltForPlatform:
            return False
        return True


def _listen(host, window, state: str, page_at: dict | None = None) -> None:
    """The window as a client of the host (``host.Clients``, kind
    ``window``): come to the front, or close when the host ends. A host that
    vanished without a word (it crashed) is started again and the window
    reloads on it, each time, as the launcher does (``Launcher.listen``):
    the window stops listening only when a host it just started vanishes
    again within ``launcher.RESTART_QUIET`` (one that cannot stay up is not
    started forever), or when none can be started."""
    from orbital_plugin import launcher
    restarted_at = None
    tokened = False         # the first load, with the token, has ended
    while True:
        try:
            status, msg = host.call(
                "GET", f"/api/plugin/clients/window/next?timeout={POLL_SECONDS:.0f}&client={os.getpid()}",
                timeout=POLL_SECONDS + 15)
        except OSError:
            if restarted_at is not None and time.monotonic() - restarted_at < launcher.RESTART_QUIET:
                return
            try:
                host, _ = orbit_host.ensure_running(state)
            except (orbit_host.HostDidNotStart, OSError):
                return
            restarted_at = time.monotonic()
            if page_at is not None:
                page_at["origin"] = host.origin     # the bridge follows the page
            window.load_url(host.url("/"))
            tokened = False
            continue
        restarted_at = None
        if status == 204:          # the wait ended with nothing
            continue
        if status != 200 or not isinstance(msg, dict):
            time.sleep(1.0)
            continue
        if msg.get("do") == "close":
            window.destroy()
            return
        if msg.get("do") == "front":
            if msg.get("page") in orbit_host.PAGES:
                # A window just opened is still loading its first page, the
                # address with the token that sets its cookie: going
                # elsewhere before that load ends cancels it, and every
                # later load is refused ("this page was not opened by
                # orbit"). pywebview's load_url waits only for the window to
                # be shown, so the first load is waited for here, once (a
                # move within the page, ``/#…``, never says it finished).
                if not tokened:
                    window.events.loaded.wait(LOAD_WAIT_SECONDS)
                    tokened = True
                window.load_url(f"{host.origin}{msg['page']}")
            window.restore()
            window.show()
            hostos.current().bring_to_front()
