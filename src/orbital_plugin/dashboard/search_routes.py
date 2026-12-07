# SPDX-License-Identifier: GPL-3.0-or-later
"""``GET /api/plugin/search?q=…&project=<project id>&agents=a,b[&limit=n]``:
the dashboard's search (``core/search.py``), in the shape ``search.search``
returns, with the project ids the front page uses.

The open window keeps the index fresh: once its history scan is done, and
again when a search comes in and the last refresh is older than
``REFRESH_SECONDS``, a background thread refreshes the index from the
dashboard's own analysis (``LiveHistory.dashboard_analysis``). A search
never waits for it; ``complete`` in the answer says whether the index has
every session yet.

Like every route, it is behind the server's Host, token and cookie checks
(``server/http.py``).
"""

from __future__ import annotations

import logging
import threading
import time

from orbital_plugin.core import paths, search
from orbital_plugin.core.live import LiveHistory
from orbital_plugin.server import HTTPError, LocalServer

logger = logging.getLogger(__name__)

REFRESH_SECONDS = 60.0
# How long the first refresh waits for the window's history scan.
SCAN_WAIT_SECONDS = 600.0


class Indexer:
    """Refreshes the index in one background thread at a time."""

    def __init__(self, live: LiveHistory, *, state: str | None = None):
        self.live = live
        self.state = state
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._done_at = 0.0
        self._again = False
        self.last: dict | None = None

    def kick(self, *, force: bool = False) -> bool:
        """Start a refresh unless one runs or the last is recent. True when
        one was started. ``force`` (a look after a send: what it read must
        reach the index): even when the last is recent, and when one runs,
        one more right after it (at most one waits)."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                if force:
                    self._again = True
                return False
            if not force and self._done_at and time.monotonic() - self._done_at < REFRESH_SECONDS:
                return False
            self._thread = threading.Thread(target=self._run, name="search-index", daemon=True)
            self._thread.start()
            return True

    def wait(self, timeout: float) -> bool:
        t = self._thread
        if t is not None:
            t.join(timeout)
        return t is None or not t.is_alive()

    def _run(self) -> None:
        try:
            self.live.start()
            if not self.live.wait(SCAN_WAIT_SECONDS):
                return
            from orbital_plugin.setup.store import StoreError, choose_route
            try:
                route = choose_route()
                registry = route.projects()
                hidden = set(route.hidden_agents())
            except StoreError:
                return
            analysis = self.live.dashboard_analysis(hidden)
            # every session read, so those in no project are indexed too
            # (the launcher); core/search.py ``_setup`` passes the same
            sessions = search.placed(analysis, self.live.scanner.env(), registry, hidden,
                                     sessions=self.live.scanner.sessions())
            self.last = search.refresh(sessions=sessions, projects=search.projects_of(registry),
                                       state=self.state)
        except Exception:
            logger.exception("search index refresh failed")
        finally:
            with self._lock:
                self._done_at = time.monotonic()
                again, self._again = self._again, False
                if again:
                    self._thread = threading.Thread(target=self._run, name="search-index",
                                                    daemon=True)
                    self._thread.start()


def _agents_arg(value: str | None) -> list[str]:
    return [a.strip() for a in (value or "").split(",") if a.strip()]


def register(server: LocalServer, live: LiveHistory) -> Indexer:
    state = paths.state_dir()
    indexer = Indexer(live, state=state)

    @server.route("GET", "/api/plugin/search")
    def search_data(req):
        q = (req.arg("q") or "").strip()
        try:
            limit = int(req.arg("limit") or 20)
        except ValueError:
            raise HTTPError(400, "limit is not a number")
        workspace = None
        project = req.arg("project")
        if project:
            workspace = search.project_workspace(project, state=state)
            if workspace is None:
                raise HTTPError(404, "no such project")
        indexer.kick()
        return search.search(q, workspace=workspace, agents=_agents_arg(req.arg("agents")),
                             limit=limit, state=state)

    indexer.kick(force=True)
    return indexer
