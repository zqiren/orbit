# SPDX-License-Identifier: GPL-3.0-or-later
"""The host: Orbit's one long-lived process, with no window of its own.

It owns the local server (``server/``: every request still needs the
Host header and this run's token), the live history (``core/live.py``: the
scan, the first read, the tokens) and keeping the search index fresh. The
dashboard window is a client of it (``app.py``): closing the window ends the
window only; ending the host closes its windows.

* **One per user and state folder.** ``host.lock`` in the state folder is
  held while the host runs (the OS lets go of it however the process ends);
  ``host.json`` (mode 0600) says where it listens: pid, port, token, and the
  stamp of the program it runs. A crash leaves ``host.json`` behind; it is
  trusted only when the host it names answers (``running``).
* **Started on demand.** ``orbit view`` and ``orbit setup`` start it detached
  when it is not running (``ensure_running``, through ``core/hostos``
  ``popen_new_session``: ``orbit serve`` in a session of its own, its errors
  in ``host.log``). ``orbit serve`` is the host in the foreground; ``orbit
  quit`` stops it; ``orbit status`` says whether it runs.
* **Upgrades.** A host whose stamp (the version, the newest modified time
  of the package's and the vendored app's Python files, and the overrides
  that say where the data lives) differs from the program asking is stopped
  and started again by the next ``orbit view``, so a build that changed
  Python needs no manual restart.
* **Fresh while no window is open.** A page load re-reads what changed when
  the last read is older than 20 s (``dashboard/routes.py``); between loads
  the host re-reads every ``IDLE_REFRESH_SECONDS`` and then the search
  index catches up (``LiveHistory.after_refresh``), and so do other agents'
  sessions in an agent's own list when the person turned that on
  (``core/listed.py``).
* **Caught up after a send.** A start or a send from a page or the
  launcher, and the launcher's panel opening, ask for a look soon
  (``LiveHistory.look_soon``: a few seconds after a launch and again a
  little later, now for the panel), in one background thread that exists
  only while a look waits; each look re-reads what changed and refreshes
  the search index at once, so the new session's row is in the launcher's
  list within seconds. No list request waits on it.

Nothing an agent runs talks to the host: hooks and the tool server read
files and exit, and never import this module (``tests/test_host.py``).

The launcher (``launcher.py``) is a second client, kind ``launcher`` of
``Clients``: it reads messages from ``GET /api/plugin/clients/launcher/next``
(``panel``: open the panel; ``close``: the host is ending, ``restart`` when
another build replaces it). Starting at login is ``start_at_login``,
registered through ``core/hostos``.
"""

from __future__ import annotations

import collections
import http.client
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

from orbital_plugin.core import hostos, paths

HOST_FILE = "host.json"
HOST_LOCK = "host.lock"
LOG_FILE = "host.log"
LOG_MAX_BYTES = 1 << 20
# A host starting retries its lock this long (a client may hold it for an
# instant to see whether a host runs).
LOCK_WAIT_SECONDS = 1.0
# How long a client waits for a host it started to answer, and for one it
# stopped to let go of its lock.
START_SECONDS = 20.0
STOP_SECONDS = 5.0
PING_SECONDS = 3.0
# Between page loads the history and tokens are re-read when the last read
# is older than this (checked every ``TICK_SECONDS``). One pass over the
# owner's 1,190 sessions costs 0.2 to 0.9 s of CPU while agents are writing
# (docs/architecture.md §18), so this is 0.1 to 0.3 % of one core.
IDLE_REFRESH_SECONDS = 300.0
TICK_SECONDS = 60.0
# The overrides that say which data a host serves: a host started with
# other values serves other data, so it counts as another program.
STAMP_ENV = (paths.SCAN_HOME_ENV, paths.APP_DATA_ENV, paths.APP_PID_DIR_ENV,
             paths.USER_MEMORY_ENV, paths.STATIC_ENV, "ORBITAL_PLUGIN_NOW",
             "ORBITAL_PLUGIN_LAUNCHER_PAGE")

_children: list = []     # hosts this process started, reaped when they end


class HostDidNotStart(Exception):
    pass


# --------------------------------------------------------------------------
# Locks and the instance file
# --------------------------------------------------------------------------


class InstanceLock:
    """An exclusive OS lock on a file in the state folder (``host.lock``,
    ``window.lock``). The OS releases it when the process ends, however it
    ends, so a crash never blocks the next start."""

    def __init__(self, state: str, name: str = HOST_LOCK):
        self.path = os.path.join(state, name)
        self._fh = None
        self._own = False

    def acquire(self, wait: float = 0.0, *, own: bool = False) -> bool:
        """``own``: the holder writes its pid in the file (the host), so a
        client that finds the lock held and nothing answering knows whom to
        stop (``holder``); a client that only looks never writes it."""
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        until = time.monotonic() + wait
        while True:
            fh = open(self.path, "a+")
            try:
                hostos.current().try_lock_exclusive(fh)
            except OSError:
                fh.close()
                if time.monotonic() >= until:
                    return False
                time.sleep(0.05)
                continue
            self._fh = fh
            self._own = own
            if own:
                try:
                    fh.truncate(0)
                    fh.write(str(os.getpid()))
                    fh.flush()
                except OSError:
                    pass
            return True

    def release(self) -> None:
        if self._fh is not None:
            if self._own:
                try:
                    self._fh.truncate(0)
                except OSError:
                    pass
            self._fh.close()
            self._fh = None


def holder(state: str, name: str = HOST_LOCK) -> int | None:
    """The pid the lock's holder wrote in it (``acquire(own=True)``), or None."""
    try:
        with open(os.path.join(state, name), encoding="utf-8") as fh:
            text = fh.read(32).strip()
    except OSError:
        return None
    return int(text) if text.isdigit() and int(text) > 0 else None


def held(state: str, name: str = HOST_LOCK) -> bool:
    """Whether a process holds the lock (taken and let go at once)."""
    lock = InstanceLock(state, name)
    if lock.acquire():
        lock.release()
        return False
    return True


def instance_path(state: str) -> str:
    return os.path.join(state, HOST_FILE)


def write_instance(state: str, facts: dict) -> None:
    path = instance_path(state)
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(facts, fh)
    os.replace(path + ".tmp", path)


def read_instance(state: str) -> dict | None:
    try:
        with open(instance_path(state), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("port") and data.get("token") else None


def remove_instance(state: str, pid: int | None = None) -> None:
    """Remove ``host.json`` (only when it is ``pid``'s, if given)."""
    if pid is not None and (read_instance(state) or {}).get("pid") != pid:
        return
    try:
        os.remove(instance_path(state))
    except OSError:
        pass


# --------------------------------------------------------------------------
# The program's stamp
# --------------------------------------------------------------------------


def _code_roots() -> list[str]:
    import importlib.util
    roots = [os.path.dirname(os.path.abspath(__file__))]
    spec = importlib.util.find_spec("agent_os")
    if spec and spec.submodule_search_locations:
        roots.extend(spec.submodule_search_locations)
    return roots


def code_mtime(roots: list[str] | None = None) -> int:
    """The newest modified time (ns) of the Python files under ``roots``
    (default: this package and the vendored app's ``agent_os``); the built
    pages are read per request and need no restart."""
    newest = 0
    for root in roots if roots is not None else _code_roots():
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in ("static", "__pycache__")]
            for name in files:
                if name.endswith(".py"):
                    try:
                        newest = max(newest, os.stat(os.path.join(dirpath, name)).st_mtime_ns)
                    except OSError:
                        pass
    return newest


def stamp() -> dict:
    """What a running host must match to be this program's."""
    from orbital_plugin import __version__
    return {"version": __version__, "code": code_mtime(),
            "env": {k: os.environ.get(k) or None for k in STAMP_ENV}}


# --------------------------------------------------------------------------
# Talking to a host
# --------------------------------------------------------------------------


class Host:
    """A running host, as a client sees it."""

    def __init__(self, port: int, token: str, facts: dict):
        self.port = int(port)
        self.token = str(token)
        self.facts = facts
        self.pid = facts.get("pid")

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def url(self, page: str = "/") -> str:
        """The address a window or browser opens: carries the token once."""
        from urllib.parse import urlencode
        # before the address's fragment (``/#project=…``), never inside it
        page, hash_, fragment = page.partition("#")
        sep = "&" if "?" in page else "?"
        return f"{self.origin}{page}{sep}{urlencode({'token': self.token})}{hash_}{fragment}"

    def current(self) -> bool:
        return self.facts.get("stamp") == stamp()

    def call(self, method: str, path: str, body: dict | None = None,
             timeout: float = PING_SECONDS) -> tuple[int, dict | None]:
        return call(self.port, self.token, method, path, body, timeout)


def call(port: int, token: str, method: str, path: str, body: dict | None = None,
         timeout: float = PING_SECONDS) -> tuple[int, dict | None]:
    """One request with the token's cookie; no proxy (``http.client``).
    Raises ``OSError`` when nothing answers."""
    conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Host": f"127.0.0.1:{port}", "Cookie": f"orbital_plugin_{port}={token}"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    try:
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
    except (http.client.HTTPException, ValueError) as e:
        raise OSError(str(e)) from e
    finally:
        conn.close()
    try:
        return resp.status, json.loads(raw) if raw else None
    except ValueError:
        return resp.status, None


def running(state: str | None = None) -> Host | None:
    """The host the instance file names, when it answers with its token."""
    state = state or paths.state_dir()
    info = read_instance(state)
    if info is None:
        return None
    try:
        status, facts = call(info["port"], info["token"], "GET", "/api/plugin/host")
    except OSError:
        return None
    if status != 200 or not isinstance(facts, dict):
        return None
    return Host(info["port"], info["token"], facts)


def _reap() -> None:
    _children[:] = [p for p in _children if p.poll() is None]


def start_detached(state: str | None = None):
    """``orbit serve`` in a session of its own (``core/hostos``), its errors
    appended to ``host.log``; returns at once."""
    state = state or paths.state_dir()
    os.makedirs(state, exist_ok=True)
    log_path = os.path.join(state, LOG_FILE)
    try:
        if os.path.getsize(log_path) > LOG_MAX_BYTES:
            os.remove(log_path)
    except OSError:
        pass
    _reap()
    with open(log_path, "ab") as log:
        proc = hostos.current().popen_new_session(
            [sys.executable, "-I", "-m", "orbital_plugin.cli", "serve"], cwd=state,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log, close_fds=True)
    _children.append(proc)
    return proc


def stop(host: Host | None = None, state: str | None = None, *, restart: bool = False) -> bool:
    """Ask the host to end (it closes its windows first) and wait for its
    lock to be let go; a host that does not end in ``STOP_SECONDS`` is
    terminated. True when no host holds the lock afterwards. ``restart``:
    another build takes its place (the launcher then starts again rather
    than quitting)."""
    state = state or paths.state_dir()
    host = host or running(state)
    pid = host.pid if host is not None else None
    if host is not None:
        try:
            host.call("POST", "/api/plugin/host/quit", {"restart": True} if restart else None)
        except OSError:
            pass
    elif held(state):
        # Holds the lock and does not answer: the pid it wrote in the lock.
        # Not host.json's: a host that hangs before writing it leaves the
        # one a crashed host wrote, whose pid may now be anyone's. Only a
        # host of the build before the pid was in the lock goes by host.json.
        pid = holder(state)
        if pid is None:
            pid = (read_instance(state) or {}).get("pid")
    if _wait_free(state, STOP_SECONDS):
        return True
    if isinstance(pid, int) and pid > 0 and pid != os.getpid():
        import signal
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    return _wait_free(state, STOP_SECONDS)


def _wait_free(state: str, seconds: float) -> bool:
    until = time.monotonic() + seconds
    while held(state):
        _reap()
        if time.monotonic() >= until:
            return False
        time.sleep(0.05)
    return True


def ensure_running(state: str | None = None) -> tuple[Host, bool]:
    """The running host of this state folder, started when there is none and
    started again when it runs another build (``stamp``). ``(host, whether
    a host was stopped for it)``. Raises ``HostDidNotStart``."""
    state = state or paths.state_dir()
    host = running(state)
    if host is not None and host.current():
        return host, False
    restarted = False
    if host is not None:
        stop(host, state, restart=True)
        restarted = True
    old = host.pid if host is not None else None
    start_detached(state)
    until = time.monotonic() + START_SECONDS
    while time.monotonic() < until:
        # The first host that answers, whichever process started it: a
        # second client may have started one at the same moment.
        got = running(state)
        if got is not None and got.pid != old:
            return got, restarted
        time.sleep(0.05)
    raise HostDidNotStart(f"Orbit's background process did not answer; its errors are in "
                          f"{os.path.join(state, LOG_FILE)}. `orbit quit` stops one that hangs.")


def describe(state: str | None = None) -> dict:
    """For ``orbit status``: whether the host runs, and on this build."""
    host = running(state)
    if host is None:
        return {"running": False}
    return {"running": True, "pid": host.pid, "port": host.port,
            "version": host.facts.get("stamp", {}).get("version"),
            "current": host.current(), "started_at": host.facts.get("started_at"),
            "clients": host.facts.get("clients")}


def describe_text(d: dict) -> str:
    if not d.get("running"):
        return "Host: not running"
    if d.get("current"):
        return f"Host: running (pid {d['pid']})"
    return f"Host: running an older build (pid {d['pid']}); the next orbit view restarts it"


# --------------------------------------------------------------------------
# Clients: where a window (and later the launcher) attaches
# --------------------------------------------------------------------------


class Clients:
    """Messages from the host to the clients attached to it, one queue per
    kind of client. A client waits on ``GET /api/plugin/clients/<kind>/next``
    (a long poll: no CPU while it waits) and gets one message, or nothing
    when the wait ends. ``window`` is the dashboard window (``front``: come
    to the front on a page; ``close``: the host is ending). ``launcher`` is
    the seam for the floating launcher, which attaches the same way (not
    built). When the host ends, every waiting client gets ``close``.

    There is one client of each kind at a time (``window.lock``), so a wait
    from another client of the same kind (``client``: its pid) ends the
    older waits with nothing: a window that closed while it waited would
    otherwise keep waiting here, and could take the next window's message."""

    KINDS = ("window", "launcher")
    # A message no client took in this long is dropped (its window died).
    KEEP_SECONDS = 10.0

    def __init__(self):
        self._cv = threading.Condition()
        self._queues = {k: collections.deque() for k in self.KINDS}
        self._waiting = collections.Counter()
        self._newest: dict[str, str | None] = {}
        self._closing = False
        self._restart = False

    def send(self, kind: str, message: dict) -> None:
        with self._cv:
            self._queues[kind].append((time.monotonic(), message))
            self._cv.notify_all()

    def next(self, kind: str, timeout: float, client: str | None = None) -> dict | None:
        until = time.monotonic() + timeout
        with self._cv:
            self._waiting[kind] += 1
            if self._newest.get(kind) != client:
                self._newest[kind] = client
                self._cv.notify_all()
            try:
                while True:
                    if self._closing:
                        return {"do": "close", "restart": True} if self._restart else {"do": "close"}
                    if self._newest.get(kind) != client:
                        return None          # another client of this kind waits now
                    q = self._queues[kind]
                    while q and time.monotonic() - q[0][0] > self.KEEP_SECONDS:
                        q.popleft()
                    if q:
                        return q.popleft()[1]
                    left = until - time.monotonic()
                    if left <= 0:
                        return None
                    self._cv.wait(left)
            finally:
                self._waiting[kind] -= 1
                self._cv.notify_all()

    def waiting(self) -> dict[str, int]:
        with self._cv:
            return {k: self._waiting[k] for k in self.KINDS}

    def pids(self) -> dict[str, int | None]:
        """The pid each kind's newest client gave (``client``), or None."""
        with self._cv:
            return {k: int(v) if str(v or "").isdigit() else None
                    for k, v in ((k, self._newest.get(k)) for k in self.KINDS)}

    def close_all(self, wait: float = 1.0, *, restart: bool = False) -> None:
        """Tell every waiting client the host is ending (``restart``: another
        build takes its place); wait (a little) for them to have been
        answered."""
        until = time.monotonic() + wait
        with self._cv:
            self._closing = True
            self._restart = restart
            self._cv.notify_all()
            while sum(self._waiting.values()) and time.monotonic() < until:
                self._cv.wait(max(0.0, until - time.monotonic()))
        time.sleep(0.1)   # the answers' bytes leave their threads


def start_at_login(on: bool) -> None:
    """Start the launcher (``orbit launcher``, which starts the host) each
    time the user logs in, or stop doing so: the launcher's switch, through
    ``core/hostos``. The overrides this process runs with go with it."""
    from orbital_plugin import launcher
    launcher.set_start_at_login(on)


# --------------------------------------------------------------------------
# The host itself
# --------------------------------------------------------------------------

class _Pages(tuple):
    """The pages a window may be sent to: ``/``, ``/setup``, and the
    dashboard at an address (``/#project=…&file=…``, what the launcher opens
    an artifact at): ``in`` is the check the host and the window make."""

    def __contains__(self, page) -> bool:
        if tuple.__contains__(self, page):
            return True
        return (isinstance(page, str) and page.startswith("/#") and len(page) <= 4096
                and page.isprintable() and not any(c.isspace() for c in page))


PAGES = _Pages(("/", "/setup"))


def build_server(*, static_dir: str | None = None):
    """The server with the setup and dashboard routes on it, sharing one
    live history; its first read starts at once. The pages are served from
    ``static_dir``, else ``$ORBITAL_PLUGIN_STATIC``, else the package's
    ``static/``."""
    from orbital_plugin.core.live import LiveHistory
    from orbital_plugin.dashboard import routes as dashboard_routes
    from orbital_plugin.dashboard import search_routes  # the search box (core/search.py)
    from orbital_plugin.server import LocalServer
    from orbital_plugin.setup import routes as setup_routes

    static = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
    server = LocalServer(static_dir or paths.static_dir(static))
    live = LiveHistory()
    setup_routes.register(server, live)
    dashboard_routes.register(server, live)
    indexer = search_routes.register(server, live)
    from orbital_plugin.dashboard import feed  # the launcher's lists (dashboard/feed.py)
    feed.register(server, live)
    live.after_refresh(indexer.kick)
    # A look soon after a start or a send, and when the launcher's panel
    # opens (``LiveHistory.look_soon``): its sessions reach the index, which
    # the launcher's lists are read from, at once.
    live.after_look(lambda: indexer.kick(force=True))
    _listed(server, live)
    live.start()
    return server, live


def _listed(server, live) -> None:
    """Other agents' sessions in an agent's own list (``core/listed.py``):
    a pass once the first read is done, after each re-read of the history,
    and when the person turns the switch (``POST /api/plugin/listed``
    ``{on}``, the launcher's menu: one switch for every agent). Only here:
    never in a hook or the tool server."""
    from orbital_plugin.core import listed, settings
    from orbital_plugin.server import HTTPError
    lister = listed.Lister(live)
    live.after_refresh(lister.kick)
    lister.kick()

    @server.route("POST", "/api/plugin/listed")
    def set_listed(req):
        body = req.json()
        if not listed.receivers() or not isinstance(body.get("on"), bool):
            raise HTTPError(400, "no such switch")
        settings.set_listed(body["on"])
        lister.kick()
        return {"ok": True, "on": body["on"]}


def _register(server, clients: Clients, facts: dict, stop_host) -> None:
    from orbital_plugin.server import HTTPError

    @server.route("GET", "/api/plugin/host")
    def host_facts(_req):
        return {**facts, "clients": clients.waiting(), "client_pids": clients.pids()}

    @server.route("POST", "/api/plugin/host/quit")
    def host_quit(req):
        restart = bool(req.json().get("restart"))
        threading.Thread(target=stop_host, args=(restart,), name="host-quit", daemon=True).start()
        return {"ok": True}

    @server.route("POST", "/api/plugin/launcher/panel")
    def launcher_panel(_req):
        clients.send("launcher", {"do": "panel"})
        return {"ok": True}

    from orbital_plugin import launcher
    launcher.register_routes(server)

    @server.route("POST", "/api/plugin/window/front")
    def window_front(req):
        page = req.json().get("page")
        clients.send("window", {"do": "front", "page": page if page in PAGES else None})
        return {"ok": True}

    @server.route("GET", "/api/plugin/clients/{kind}/next")
    def client_next(req):
        kind = req.params["kind"]
        if kind not in Clients.KINDS:
            raise HTTPError(404, "no such client")
        try:
            timeout = min(600.0, max(0.0, float(req.arg("timeout") or 60)))
        except ValueError:
            raise HTTPError(400, "timeout is not a number")
        message = clients.next(kind, timeout, req.arg("client"))
        return message if message is not None else (204, None)


def _keep_fresh(live, stopping: threading.Event) -> None:
    while not stopping.wait(TICK_SECONDS):
        try:
            live.freshen(IDLE_REFRESH_SECONDS)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("refresh failed")


def serve(*, page: str | None = None, out=None, signals: bool = True) -> int:
    """The host in the foreground until it is stopped (``orbit quit``, a
    TERM, Ctrl-C). With ``page``, prints the address of that page (``orbit
    view --browser``)."""
    out = out or sys.stdout
    # Whatever started it (another agent's session, the Orbital app), the
    # host and what it starts carry no session's marks (core/session_env.py).
    from orbital_plugin.core import session_env
    session_env.scrub()
    state = paths.state_dir()
    lock = InstanceLock(state, HOST_LOCK)
    if not lock.acquire(wait=LOCK_WAIT_SECONDS, own=True):
        other = running(state)
        if page and other is not None:
            print(other.url(page), file=out, flush=True)
        else:
            print("Orbit is already running.", file=out, flush=True)
        return 0
    pid = os.getpid()
    clients = Clients()
    stopping = threading.Event()
    try:
        server, live = build_server()
        facts = {"pid": pid, "port": server.port, "stamp": stamp(),
                 "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}

        def stop_host(restart: bool = False):
            # The windows are told while the server still answers, so none
            # finds it gone and starts another host.
            if not stopping.is_set():
                stopping.set()
                clients.close_all(restart=restart)
                server.httpd.shutdown()

        _register(server, clients, facts, stop_host)
        write_instance(state, {"pid": pid, "port": server.port, "token": server.token,
                               "stamp": facts["stamp"], "started_at": facts["started_at"]})
        threading.Thread(target=_keep_fresh, args=(live, stopping), name="keep-fresh",
                         daemon=True).start()
        if signals:
            hostos.current().on_terminate(
                lambda: threading.Thread(target=stop_host, daemon=True).start())
        if page:
            print(server.url(page), file=out, flush=True)
        else:
            print(f"Orbit is running (pid {pid}). `orbit view` opens it; `orbit quit` stops it.",
                  file=out, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        stopping.set()
        clients.close_all(wait=0.5)    # Ctrl-C: the server has stopped answering
        server.httpd.server_close()
        return 0
    finally:
        remove_instance(state, pid)
        lock.release()


def run_quit_cli(out=None) -> int:
    out = out or sys.stdout
    state = paths.state_dir()
    host = running(state)
    if host is None and not held(state):
        print("Orbit is not running.", file=out)
        return 0
    if stop(host, state):
        print("Orbit stopped.", file=out)
        return 0
    print("Orbit did not stop.", file=sys.stderr)
    return 1
