# SPDX-License-Identifier: GPL-3.0-or-later
"""What every page below the front page shares: the setup's projects (by
id, through ``choose_route().projects()``), the agents shown, and the live
history the window already holds.

No page here starts a scan or a refresh: they read the analysis and the
tokens as the front page last left them (``LiveHistory`` refreshes when the
front page is loaded). Until the first scan is done the history parts of a
page answer ``"status": "scanning"``.
"""

from __future__ import annotations

import os
import threading
import time

from agent_os.onboarding.import_scanner import path_key

from orbital_plugin.core import agents, paths
from orbital_plugin.server import HTTPError
from orbital_plugin.setup.store import StoreError, choose_route

# How long the setup's project list and hidden agents are reused (the file
# viewer asks many times a second while a folder opens).
REGISTRY_SECONDS = 5.0


class Dashboard:
    def __init__(self, live, *, state: str | None = None):
        self.live = live
        self.state = state or paths.state_dir()
        self._lock = threading.Lock()
        self._registry: tuple[float, list[dict], set[str]] | None = None

    # -- the setup ---------------------------------------------------------

    def _setup(self) -> tuple[list[dict], set[str]]:
        with self._lock:
            cached = self._registry
            if cached and time.monotonic() - cached[0] < REGISTRY_SECONDS:
                return cached[1], cached[2]
        try:
            route = choose_route()
            projects = route.projects()
            try:
                hidden = set(route.hidden_agents())
            except StoreError:
                hidden = set()
        except StoreError as e:
            raise HTTPError(503, str(e))
        with self._lock:
            self._registry = (time.monotonic(), projects, hidden)
        return projects, hidden

    def forget_setup(self) -> None:
        with self._lock:
            self._registry = None

    def projects(self) -> list[dict]:
        """The setup's projects the dashboard shows (not the scratch one)."""
        return [p for p in self._setup()[0] if not p.get("is_scratch")]

    def project(self, project_id: str) -> dict:
        """One project by its id; 404 ``Project not found`` (the app's words)
        when the setup has none, or only the scratch one, by that id."""
        for p in self.projects():
            if p.get("project_id") == project_id and p.get("workspace"):
                return p
        raise HTTPError(404, "Project not found")

    def hidden(self) -> set[str]:
        return self._setup()[1]

    def shown(self) -> list[str]:
        """The agents shown: the ones Orbit reads that are on this machine
        (as setup finds them), not hidden in setup."""
        hidden = self.hidden()
        return self.live.present([a for a in agents.readable_slugs() if a not in hidden])

    # -- the live history ----------------------------------------------------

    def ready(self) -> bool:
        self.live.start()
        return self.live.ready() and self.live.tokens() is not None

    def members(self, workspace: str) -> list:
        """The sessions the dashboard's analysis places in this project, of
        the agents shown; [] until the first scan is done."""
        analysis = self.live.dashboard_analysis(self.hidden())
        if analysis is None:
            return []
        want = path_key(workspace)
        shown = set(self.shown())
        for root, fp in analysis.projects.items():
            if path_key(root) == want:
                return [s for s in fp.sessions if s.agent in shown]
        return []

    def tokens(self) -> dict:
        return self.live.tokens() or {}

    def env(self):
        return self.live.scanner.env()

    def made(self) -> dict:
        """The files each session's commands made, as the search index found
        them (``search.made``)."""
        from orbital_plugin.core import search
        return search.made(self.state)


def workspace_of(project: dict) -> str:
    return os.path.normpath(project["workspace"])
