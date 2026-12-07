# SPDX-License-Identifier: GPL-3.0-or-later
"""The plugin's own settings: ``<state>/settings.json`` (architecture §2,
"the parts that are not rebuildable").

Four things live here, the first two keyed by folder:

* **Folder routes**: a folder the user sent to a project by hand. The value
  is that project's folder, or None for "this folder is in no project" (the
  plugin then stays silent there even if a project encloses it). A route
  covers the folder and everything below it; the nearest one wins.
* **The record switch**, per project: on unless switched off.
* **Other agents' sessions in each agent's own list** (``core/listed.py``):
  one switch for every agent, off unless the person turned it on.
* **The terminal** a command-line start opens in, when the person picked
  one in the launcher's menu (``core/places.py``); absent: automatic.

``{"version": 1, "routes": {<folder>: <project folder> | null},
   "record": {<project folder>: false}, "listed": true, "terminal": "<id>"}``
(the first build stored ``"listed": {<agent slug>: true}``, read as on).

Folders are stored as given (absolute) and compared by the app's identity
of a folder (realpath, then normcase). Writes take a lock on a file beside
the settings and replace the file atomically, so the dashboard and a hook
writing at the same moment never lose each other's change. Standard library
only: a hook reads this.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager

from orbital_plugin.core import hostos, paths

SETTINGS_FILE = "settings.json"
VERSION = 1


def folder_key(path: str) -> str:
    """The app's identity of a folder (``import_scanner._path_key``):
    realpath, then normcase."""
    return os.path.normcase(os.path.realpath(path))


def settings_path(state: str | None = None) -> str:
    return os.path.join(state or paths.state_dir(), SETTINGS_FILE)


def read(state: str | None = None) -> dict:
    """The settings, with both maps present. A missing or damaged file reads
    as the defaults (nothing routed, every switch on)."""
    try:
        with open(settings_path(state), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    routes = data.get("routes") if isinstance(data.get("routes"), dict) else {}
    record = data.get("record") if isinstance(data.get("record"), dict) else {}
    out = {"version": VERSION,
           "routes": {k: v for k, v in routes.items()
                      if isinstance(k, str) and (v is None or isinstance(v, str))},
           "record": {k: v for k, v in record.items()
                      if isinstance(k, str) and isinstance(v, bool)}}
    raw = data.get("listed")
    # One switch for every agent. The first build had one per agent
    # (``{"claude-code": true}``): any of those on reads as on.
    if raw is True or (isinstance(raw, dict) and any(v is True for v in raw.values())):
        out["listed"] = True        # absent while off (the default)
    if isinstance(data.get("terminal"), str) and data["terminal"]:
        out["terminal"] = data["terminal"]     # absent: automatic (core/places.py)
    return out


@contextmanager
def _locked(state: str | None):
    path = settings_path(state)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        hostos.current().lock_exclusive(fd)   # none on Windows; the write is still atomic
        yield
    finally:
        os.close(fd)


def _write(data: dict, state: str | None) -> None:
    path = settings_path(state)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def _change(change, state: str | None) -> None:
    with _locked(state):
        data = read(state)
        change(data)
        _write(data, state)


# --------------------------------------------------------------------------
# Folder routes
# --------------------------------------------------------------------------


def routes(state: str | None = None) -> dict[str, str | None]:
    """Every folder route: folder -> project folder (None: no project)."""
    return dict(read(state)["routes"])


def route_for(folder: str, state: str | None = None,
              data: dict | None = None) -> tuple[bool, str | None]:
    """``(found, project folder or None)`` for the nearest route at or above
    ``folder``. ``found`` False: no route covers it."""
    table = (data or read(state))["routes"]
    if not table:
        return False, None
    by_key = {folder_key(k): v for k, v in table.items()}
    cur = folder_key(folder)
    while True:
        if cur in by_key:
            return True, by_key[cur]
        parent = os.path.dirname(cur)
        if parent == cur:
            return False, None
        cur = parent


def set_route(folder: str, project_folder: str | None, state: str | None = None) -> None:
    """Send ``folder`` (and what is below it) to the project at
    ``project_folder``; None keeps the plugin silent there."""
    if not os.path.isabs(folder):
        raise ValueError("a route's folder must be absolute")
    if project_folder is not None and not os.path.isabs(project_folder):
        raise ValueError("a route's project folder must be absolute")

    def change(data: dict) -> None:
        key = folder_key(folder)
        for k in [k for k in data["routes"] if folder_key(k) == key]:
            del data["routes"][k]
        data["routes"][os.path.normpath(folder)] = (
            os.path.normpath(project_folder) if project_folder else None)

    _change(change, state)


def remove_route(folder: str, state: str | None = None) -> None:
    def change(data: dict) -> None:
        key = folder_key(folder)
        for k in [k for k in data["routes"] if folder_key(k) == key]:
            del data["routes"][k]

    _change(change, state)


# --------------------------------------------------------------------------
# The record switch
# --------------------------------------------------------------------------


def record_on(project_folder: str, state: str | None = None, data: dict | None = None) -> bool:
    """Whether the record step runs in this project (on by default)."""
    key = folder_key(project_folder)
    for k, v in (data or read(state))["record"].items():
        if folder_key(k) == key:
            return v
    return True


def set_record(project_folder: str, on: bool, state: str | None = None) -> None:
    def change(data: dict) -> None:
        key = folder_key(project_folder)
        for k in [k for k in data["record"] if folder_key(k) == key]:
            del data["record"][k]
        if not on:      # on is the default: only "off" is stored
            data["record"][os.path.normpath(project_folder)] = False

    _change(change, state)


# --------------------------------------------------------------------------
# Other agents' sessions in an agent's own list
# --------------------------------------------------------------------------


def listed_on(state: str | None = None, data: dict | None = None) -> bool:
    """Whether other agents' recent sessions are written into each agent's
    own session list (``core/listed.py``), one switch for every agent that
    can have them. Off by default."""
    return (data or read(state)).get("listed") is True


def set_listed(on: bool, state: str | None = None) -> None:
    def change(data: dict) -> None:
        data.pop("listed", None)
        if on:          # off is the default: only "on" is stored
            data["listed"] = True

    _change(change, state)


def terminal(state: str | None = None, data: dict | None = None) -> str | None:
    """The terminal the person picked in the launcher's menu (an id of
    ``HostOS.terminals``), or None: automatic (``core/places.py``)."""
    return (data or read(state)).get("terminal")


def set_terminal(tid: str | None, state: str | None = None) -> None:
    def change(data: dict) -> None:
        data.pop("terminal", None)
        if tid:         # automatic is the default: only a pick is stored
            data["terminal"] = tid

    _change(change, state)
