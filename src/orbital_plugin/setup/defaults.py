# SPDX-License-Identifier: GPL-3.0-or-later
"""Setup without the window, through the window's own code path
(``setup/routes.py``: ``candidates``, ``ticked_by_default``,
``import_folders``, ``finish``).

* ``orbit setup --defaults``: what the setup page does when the user
  presses Import without touching a tick. Every folder the page ticks by
  default is imported; the agents are left as they are; the app's key step
  is marked skipped and the plugin's setup marker is written, as the page's
  last step does. The user unticks later on the dashboard.
* ``orbit init``: the session's folder made a project, by the same
  import. The folder is the one "continue" reads there
  (``route.folder_only``: its git main root, else the folder itself).

What an import writes is the window's: entries added to the app's
``projects.json`` (through the running app when it answers, else into the
file after a timestamped backup), ``setup_api_key_skipped`` in the app's
``settings.json`` and ``~/.orbital-plugin/setup.json`` (``--defaults``
only), and the history scan's cache in the plugin's state folder. Nothing
inside a user's folder: an entry carries ``deferred_seed: true``, so
``<folder>/orbital/`` appears at the first record step.
"""

from __future__ import annotations

import os

from orbital_plugin.core.live import LiveHistory
from orbital_plugin.setup.routes import (IMPORT_SCAN_WAIT_SECONDS, candidates, finish,
                                         import_folders, ticked_by_default)
from orbital_plugin.setup.store import choose_route


def _live() -> LiveHistory:
    live = LiveHistory()
    live.start()
    live.wait(IMPORT_SCAN_WAIT_SECONDS)
    return live


def import_defaults(live: LiveHistory | None = None) -> dict:
    """Import what the page ticks by default, then finish as the page does.
    ``{"route", "ready", "offered", "folders", "created", "skipped"}``."""
    live = live or _live()
    route = choose_route()
    ready, rows = candidates(live, route)
    folders = ticked_by_default(rows) if ready else []
    result = import_folders(live, route, folders)
    finish(route)
    return {"route": route.kind, "ready": ready, "offered": len(rows), "folders": folders,
            "created": result.get("created") or [], "skipped": result.get("skipped") or []}


def make_project(folder: str, live: LiveHistory | None = None) -> dict:
    """The folder a session runs in, made a project (``orbit init``).
    ``{"folder", "project": name or None, "created": bool, "reason"}``; the
    reason, when nothing was created: ``already`` (it, or a folder above
    it, is a project), ``not_here`` (a home, Desktop, Documents, Downloads
    or temporary folder), or the import's own skip reason."""
    from orbital_plugin.core import route as router
    folder = os.path.abspath(folder)
    existing = router.route(folder)
    if existing is not None:
        return {"folder": existing.workspace, "project": existing.name, "created": False,
                "reason": "already"}
    stand_in = router.folder_only(folder)
    if stand_in is None:
        return {"folder": folder, "project": None, "created": False, "reason": "not_here"}
    live = live or _live()
    result = import_folders(live, choose_route(), [stand_in.workspace])
    created = result.get("created") or []
    if created:
        return {"folder": stand_in.workspace, "project": created[0].get("name"),
                "created": True, "reason": None}
    skipped = result.get("skipped") or [{}]
    return {"folder": stand_in.workspace, "project": None, "created": False,
            "reason": skipped[0].get("reason") or "skipped"}
