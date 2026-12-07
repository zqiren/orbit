# SPDX-License-Identifier: GPL-3.0-or-later
"""The setup's endpoints on the plugin's server.

The app's own Projects step (``ImportProjectsStep`` and its hook, copied
unedited into ``vendor/web``) calls the app's onboarding, platform,
telemetry and language routes, so the plugin answers those paths with the
same shapes as ``agent_os/api/routes/onboarding.py`` and ``platform.py``.
Telemetry and the language report are accepted and dropped: the plugin
sends no telemetry and writes no app setting for them.

The plugin's own steps use ``/api/plugin/setup…``.

The Projects list is the app's (``scan_importable_projects`` while the
history scan runs, then ``candidates_from_analysis``) with one difference:
it offers only folders agents have worked in. The app also lists Obsidian
vaults and the git repos its walk of the disk finds; the plugin has nothing
to show for a folder with no sessions, so it leaves both out and does not
run the walk. Add a folder brings in any other folder.
"""

from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from agent_os.onboarding import scan_importable_projects
from agent_os.onboarding.import_scanner import SOURCE_OBSIDIAN, candidates_from_analysis

from orbital_plugin.core.live import LiveHistory, folder_members
from orbital_plugin.server import HTTPError, LocalServer
from orbital_plugin.setup import agents, platform, write_marker
from orbital_plugin.setup.store import StoreError, choose_route

logger = logging.getLogger(__name__)

# How long an import waits for the history scan before it imports without
# the folders' extra sessions (the app's _IMPORT_SCAN_WAIT_SECONDS).
IMPORT_SCAN_WAIT_SECONDS = 30.0


def _route():
    return choose_route()


def _store_error(e: StoreError) -> HTTPError:
    return HTTPError(503, str(e))


def _hidden(route) -> list[str]:
    try:
        return route.hidden_agents()
    except StoreError:
        return []


# The quick list's git lookups, at a time (it asks them one after another).
QUICK_GIT_THREADS = 8


class _QuickList:
    """The app's quick folder list, shown while the history scan runs, one
    at a time. Its first run asks one ``git`` process per folder, one after
    another (several seconds), and the setup page polls every 1.5 s, so
    polls used to start the same lookups again beside the ones still
    running, all competing with the first read. Here a poll waits for the
    run in progress, and the folders' git roots are looked up a few at a
    time into the same cache first. The list itself is the app's,
    unchanged. Asking an adapter for its setup folders also puts its
    remembering probe in place (``remember_quick_probe`` in the adapters
    that have one): the head start and the list read each session file
    once, and a later poll opens only the files that changed since."""

    def __init__(self):
        self._lock = threading.Lock()

    def get(self, home: str, existing: list[str]) -> list:
        with self._lock:
            _warm(home)
            return [c for c in scan_importable_projects(home=home, existing_workspaces=existing)
                    if c.source != SOURCE_OBSIDIAN]


def _warm(home: str) -> None:
    from agent_os.onboarding.history import git_main_root

    from orbital_plugin.core import agents as agent_registry
    try:
        raw = [f for a in agent_registry.readable() for f in a.setup_folders(home)]
        folders = sorted({os.path.normpath(f) for f in raw if f and os.path.isdir(f)})
    except Exception:       # a head start only: the list asks them itself
        logger.debug("quick list: no head start", exc_info=True)
        return
    with ThreadPoolExecutor(max_workers=QUICK_GIT_THREADS, thread_name_prefix="quick-git") as pool:
        list(pool.map(git_main_root, folders))


def candidates(live: LiveHistory, route, quick: "_QuickList | None" = None) -> tuple[bool, list]:
    """``(ready, rows)``: the Projects step's rows, as the page lists them.
    Once the history scan is done, the app's ``candidates_from_analysis``
    (only folders with conversations); while it runs, the quicker list."""
    try:
        existing = [p.get("workspace") for p in route.projects() if p.get("workspace")]
    except StoreError as e:
        raise _store_error(e)
    hidden = set(_hidden(route))
    ready = live.ready()
    analysis = live.analysis(hidden) if ready else None
    if analysis is not None:
        # No vaults and no repos: only folders with conversations.
        notes = [n for n in live.notes() if n.agent not in hidden]
        return True, candidates_from_analysis(analysis, existing_workspaces=existing, notes=notes)
    try:
        return False, (quick or _QuickList()).get(live.home, existing)
    except Exception:
        logger.exception("importable-projects scan failed")
        return False, []


def ticked_by_default(rows: list) -> list[str]:
    """The folders the page ticks before the user touches anything: the
    app's ``isFolderChecked`` with no tick changes (not already imported,
    and not a minor folder)."""
    return [c.path for c in rows if not c.already_imported and not c.minor]


def import_folders(live: LiveHistory, route, folders: list) -> dict:
    """The import the page's Import button makes (``POST
    /api/v2/onboarding/import``), for any caller: through the running app
    when it answers, else into the files, with each folder's extra sessions
    once the history scan is done (waiting up to
    ``IMPORT_SCAN_WAIT_SECONDS``). ``{"created": [...], "skipped": [...]}``."""
    try:
        if route.kind == "file":
            if folders:
                live.wait(IMPORT_SCAN_WAIT_SECONDS)
            analysis = live.analysis(_hidden(route))
            return route.import_folders(
                folders, members_for=lambda f: folder_members(analysis, f))
        return route.import_folders(folders) if folders else {"created": [], "skipped": []}
    except StoreError as e:
        raise _store_error(e)


def finish(route) -> None:
    """The page's last step: the app's key step marked skipped, and the
    plugin's setup marker written."""
    try:
        route.mark_wizard_done()
    except StoreError as e:
        raise _store_error(e)
    write_marker(route.kind)


def register(server: LocalServer, live: LiveHistory) -> None:
    quick = _QuickList()

    # -- the app's onboarding routes -------------------------------------

    @server.route("GET", "/api/v2/onboarding/history")
    def history(_req):
        return live.status()

    @server.route("GET", "/api/v2/onboarding/importable-projects")
    def importable(_req):
        live.start()
        # A folder worked in since the window opened reaches the list on the
        # next open, as in the app (incremental; a no-op while scanning).
        live.refresh()
        ready, rows = candidates(live, _route(), quick)
        # Groups carry ids only the app's own scan can resolve at import, so
        # this version offers none.
        return {"status": "ready" if ready else "scanning",
                "candidates": [c.to_dict() for c in rows],
                "groups": []}

    @server.route("POST", "/api/v2/onboarding/import")
    def do_import(req):
        body = req.json()
        folders = body.get("folders") or []
        groups = body.get("groups") or []
        if not isinstance(folders, list) or not isinstance(groups, list):
            raise HTTPError(422, "folders and groups must be lists")
        result = import_folders(live, _route(), folders)
        for g in groups:
            g = g if isinstance(g, dict) else {}
            result["skipped"].append({"path": g.get("workspace") or g.get("id"),
                                      "reason": "invalid"})
        return result

    # -- the app's platform routes (FolderBrowserPanel) ------------------

    @server.route("GET", "/api/v2/platform/browse")
    def browse(req):
        return platform.browse(req.arg("path"))

    @server.route("GET", "/api/v2/platform/folders")
    def folders(_req):
        return platform.folders()

    @server.route("POST", "/api/v2/platform/mkdir")
    def mkdir(req):
        body = req.json()
        parent, name = body.get("parent"), body.get("name")
        if not isinstance(parent, str) or not isinstance(name, str):
            raise HTTPError(422, "parent and name are required")
        return platform.mkdir(parent, name)

    # -- accepted and dropped --------------------------------------------

    @server.route("POST", "/api/v2/telemetry/event")
    def telemetry(_req):
        return 204, None

    @server.route("PUT", "/api/v2/settings/ui-language")
    def ui_language(req):
        body = req.json()
        langs = body.get("ui_languages")
        return {"ui_language": body.get("ui_language") if isinstance(body.get("ui_language"), str)
                else None,
                "ui_languages": [x for x in langs if isinstance(x, str)][:8]
                if isinstance(langs, list) else []}

    # -- the plugin's own steps ------------------------------------------

    @server.route("GET", "/api/plugin/setup")
    def setup_state(_req):
        live.start()
        route = _route()
        try:
            hidden = route.hidden_agents()
        except StoreError as e:
            raise _store_error(e)
        return {"agents": agents.detect(live.home), "hidden": hidden, "route": route.kind}

    @server.route("POST", "/api/plugin/setup/agents")
    def save_agents(req):
        body = req.json()
        unticked = body.get("unticked") or []
        if not isinstance(unticked, list):
            raise HTTPError(422, "unticked must be a list")
        shown = [a["slug"] for a in agents.detect(live.home) if a["installed"]]
        route = _route()
        try:
            hidden = agents.merged_hidden(route.hidden_agents(), shown,
                                          [s for s in unticked if isinstance(s, str)])
            route.set_hidden_agents(hidden)
        except StoreError as e:
            raise _store_error(e)
        return {"hidden": hidden}

    @server.route("POST", "/api/plugin/setup/finish")
    def finish_route(_req):
        finish(_route())
        return {"ok": True}
