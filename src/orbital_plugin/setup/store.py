# SPDX-License-Identifier: GPL-3.0-or-later
"""The setup the plugin shares with the Orbital app: which folders are
projects and which agents are hidden. It lives where the app keeps it, in
the app's data folder (``projects.json`` and ``settings.json``); the plugin
keeps no second list.

The app's daemon loads ``projects.json`` once and rewrites the whole file
from memory (``agent_os/daemon_v2/project_store.py``), so a file written
from outside while it runs is lost at its next save. :func:`choose_route`
therefore picks one of two routes for every read and write:

* :class:`AppRoute` while the app answers on the port its daemon recorded
  (the app's own check, ``agent_os/desktop/main.py`` ``_daemon_answers``):
  the app's own endpoints do the work.
* :class:`FileRoute` otherwise: the files are read and written directly, in
  the app's format, never changing or removing an existing entry.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone

from orbital_plugin.core import paths

PROJECTS_FILE = "projects.json"
SETTINGS_FILE = "settings.json"

# The app's default daemon port when its PID sidecar names none
# (``agent_os/desktop/main.py`` ``_daemon_answers``).
APP_DEFAULT_PORT = 8000
_PROBE_TIMEOUT_S = 2.0
# The app's import waits up to 30 s for its own history scan, then creates
# every project; leave it room.
_IMPORT_TIMEOUT_S = 120.0

# The scratch project the app creates at its first start
# (``agent_os/api/app.py`` ``_ensure_scratch_project``). Its agent_name is
# fixed and validated as unique, so on a registry that has no scratch
# project yet the name must stay free or the app's first start fails.
SCRATCH_AGENT_NAME = "Assistant"


class StoreError(RuntimeError):
    """The shared setup cannot be read or written safely (an unreadable file,
    an app that refused). Nothing was changed."""


# --------------------------------------------------------------------------
# Is the app running?
# --------------------------------------------------------------------------


def _opener():
    # Loopback only, bypassing any proxy (the app's ``_local_opener``).
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def recorded_app_port() -> int | None:
    """The port the app's daemon recorded, or None when no daemon PID file
    exists. A PID file without a sidecar port means the app's default."""
    pid_dir = paths.app_pid_dir()
    if not os.path.isfile(os.path.join(pid_dir, "daemon.pid")):
        return None
    try:
        with open(os.path.join(pid_dir, "daemon.pid.meta"), encoding="utf-8") as fh:
            meta = json.load(fh)
        port = int(meta.get("port") or APP_DEFAULT_PORT) if isinstance(meta, dict) else APP_DEFAULT_PORT
    except (OSError, ValueError, TypeError):
        port = APP_DEFAULT_PORT
    return port if 0 < port < 65536 else None


def app_answers(port: int, timeout: float = _PROBE_TIMEOUT_S) -> bool:
    """Whether the Orbital app serves ``GET /api/v2/settings`` on ``port``."""
    try:
        with _opener().open(f"http://127.0.0.1:{port}/api/v2/settings", timeout=timeout) as resp:
            if resp.status != 200:
                return False
            body = json.loads(resp.read() or b"null")
    except (OSError, ValueError, urllib.error.URLError):
        return False
    return isinstance(body, dict) and ("setup" in body or "credential_cards" in body)


def choose_route() -> "AppRoute | FileRoute":
    """The one place the route is picked: the running app, else the files."""
    port = recorded_app_port()
    if port is not None and app_answers(port):
        return AppRoute(port)
    return FileRoute(paths.app_data_dir())


# --------------------------------------------------------------------------
# The app's API
# --------------------------------------------------------------------------


class AppRoute:
    kind = "app"

    def __init__(self, port: int):
        self.port = port

    def _call(self, method: str, path: str, body=None, timeout: float = 10.0):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                     method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with _opener().open(req, timeout=timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise StoreError(f"the Orbital app answered {e.code} to {method} {path}") from e
        except (OSError, urllib.error.URLError) as e:
            raise StoreError(f"the Orbital app did not answer {method} {path}") from e
        try:
            return json.loads(raw) if raw else None
        except ValueError as e:
            raise StoreError(f"the Orbital app sent an unreadable answer to {path}") from e

    def projects(self) -> list[dict]:
        out = self._call("GET", "/api/v2/projects")
        return [p for p in out if isinstance(p, dict)] if isinstance(out, list) else []

    def _settings(self) -> dict:
        out = self._call("GET", "/api/v2/settings")
        return out if isinstance(out, dict) else {}

    def hidden_agents(self) -> list[str]:
        hidden = self._settings().get("sub_agents_hidden")
        return [h for h in hidden if isinstance(h, str)] if isinstance(hidden, list) else []

    def set_hidden_agents(self, hidden: list[str]) -> None:
        self._call("PUT", "/api/v2/settings", {"sub_agents_hidden": hidden})

    def wizard_done(self) -> bool:
        # The app's own gate (web/src/utils/firstRun.ts needsSetupWizard).
        s = self._settings()
        llm = s.get("llm") if isinstance(s.get("llm"), dict) else {}
        setup = s.get("setup") if isinstance(s.get("setup"), dict) else {}
        return bool(llm.get("api_key_set")) or setup.get("api_key_skipped") is True

    def mark_wizard_done(self) -> bool:
        """Skip the app's key step when the user has no card, as the plugin
        has no model to give it a key for. True when it changed anything."""
        s = self._settings()
        setup = s.get("setup") if isinstance(s.get("setup"), dict) else {}
        if setup.get("api_key_skipped") is True or s.get("credential_cards"):
            return False
        self._call("PUT", "/api/v2/settings", {"setup_api_key_skipped": True})
        return True

    def import_folders(self, folders: list[str], members_for=None) -> dict:
        """The app's own import (``POST /api/v2/onboarding/import``); the app
        works out each folder's sessions from its own history scan."""
        out = self._call("POST", "/api/v2/onboarding/import",
                         {"folders": list(folders), "groups": []}, timeout=_IMPORT_TIMEOUT_S)
        if not isinstance(out, dict):
            raise StoreError("the Orbital app sent no import result")
        return {"created": out.get("created") or [], "skipped": out.get("skipped") or []}


# --------------------------------------------------------------------------
# The files
# --------------------------------------------------------------------------

# One lock for every file write in this process; one plugin window runs at a
# time (``orbital_plugin.app``).
_write_lock = threading.Lock()
# Files this process has already copied aside before its first change.
_backed_up: set[str] = set()


def _reset_backups() -> None:
    """Forget which files were backed up (tests)."""
    _backed_up.clear()


def _read_json_object(path: str) -> dict | None:
    """The file's JSON object; None when the file does not exist.
    StoreError when it exists but is not a JSON object."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise StoreError(f"{path} is unreadable; nothing was changed") from e
    if not isinstance(data, dict):
        raise StoreError(f"{path} is not a JSON object; nothing was changed")
    return data


def _backup_once(path: str) -> None:
    """Copy an existing file beside itself before this process first changes
    it: ``<name>.orbital-plugin-<UTC time>.bak``. A file this process
    creates has nothing to keep."""
    if path in _backed_up:
        return
    if not os.path.exists(path):
        _backed_up.add(path)
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    shutil.copy2(path, f"{path}.orbital-plugin-{stamp}.bak")
    _backed_up.add(path)


def _atomic_write_json(path: str, data, *, ensure_ascii: bool) -> None:
    """Temp file, fsync, ``os.replace``: a reader sees the old file or the
    new one (the app's ``_atomic_write_json``)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=ensure_ascii)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _path_key(path: str) -> str:
    # The app's identity of a folder (realpath + normcase).
    from agent_os.onboarding.import_scanner import path_key
    return path_key(path)


def _agent_name_taken(projects: dict, agent_name: str) -> bool:
    # project_store._agent_name_taken
    return any(p.get("agent_name", p.get("name", "")) == agent_name
               for p in projects.values() if isinstance(p, dict))


def unique_agent_name(projects: dict, base: str) -> tuple[str, str]:
    """``(name, agent_name)`` for a folder called ``base``, suffixed -2, -3, …
    while the agent_name is taken (``ProjectStore.create_project`` with
    ``auto_unique_name``; the display name moves with it, as there). With no
    scratch project in the registry yet, the scratch project's fixed agent
    name counts as taken: the app creates it at its first start and refuses
    to start if the name is already used."""
    reserved = set()
    if not any(isinstance(p, dict) and p.get("is_scratch") for p in projects.values()):
        reserved.add(SCRATCH_AGENT_NAME)

    def taken(name: str) -> bool:
        return name in reserved or _agent_name_taken(projects, name)

    if not taken(base):
        return base, base
    n = 2
    while taken(f"{base}-{n}"):
        n += 1
    return f"{base}-{n}", f"{base}-{n}"


def new_project_entry(project_id: str, *, name: str, agent_name: str, workspace: str,
                      hidden: list[str], members: list[dict]) -> dict:
    """One imported project as the app's import writes it
    (``create_project_from_request`` with ``deferred_seed=True`` and the
    import's extra fields, then ``ProjectStore.create_project``), in the
    same key order."""
    entry = {
        "project_id": project_id,
        "name": name,
        "workspace": workspace,
        "card_id": None,
        "migration_note": None,
        "autonomy": "hands_off",
        "instructions": "",
        "is_scratch": False,
        # Written explicitly: a record without the key reads as safe mode on
        # (project_store DEFAULT_PROJECT_FIELDS), which sandboxes the project.
        "safe_mode": False,
        "unsandboxed_executables": [],
        "pending_unsandboxed_runs": [],
    }
    if hidden:
        entry["disabled_sub_agents"] = list(hidden)
    entry["imported"] = True
    if members:
        entry["imported_sessions"] = members
    entry["deferred_seed"] = True
    entry["agent_name"] = agent_name
    return entry


class FileRoute:
    kind = "file"

    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self.projects_path = os.path.join(data_dir, PROJECTS_FILE)
        self.settings_path = os.path.join(data_dir, SETTINGS_FILE)

    # -- the registry ----------------------------------------------------

    def _registry(self) -> dict:
        return _read_json_object(self.projects_path) or {}

    def projects(self) -> list[dict]:
        return [p for p in self._registry().values() if isinstance(p, dict)]

    def import_folders(self, folders: list[str], members_for=None) -> dict:
        """Add one project per folder; existing entries are never changed or
        removed. Same answer shape and skip reasons as the app's import."""
        created: list[dict] = []
        skipped: list[dict] = []
        with _write_lock:
            registry = self._registry()
            hidden = self._hidden_from(self._settings_raw())
            taken = {_path_key(p["workspace"]) for p in registry.values()
                     if isinstance(p, dict) and p.get("workspace")}
            for folder in folders:
                if not isinstance(folder, str) or not folder or not os.path.isabs(folder):
                    skipped.append({"path": folder, "reason": "invalid"})
                    continue
                if not os.path.isdir(folder):
                    skipped.append({"path": folder, "reason": "missing"})
                    continue
                key = _path_key(folder)
                if key in taken:
                    skipped.append({"path": folder, "reason": "already_imported"})
                    continue
                base = (os.path.basename(os.path.normpath(folder)) or folder).strip()
                name, agent_name = unique_agent_name(registry, base)
                pid = "proj_" + uuid.uuid4().hex[:12]
                while pid in registry:
                    pid = "proj_" + uuid.uuid4().hex[:12]
                members = members_for(folder) if members_for else []
                registry[pid] = new_project_entry(pid, name=name, agent_name=agent_name,
                                                  workspace=folder, hidden=hidden,
                                                  members=members)
                taken.add(key)
                created.append({"project_id": pid, "name": name, "workspace": folder,
                                "from": "folder"})
            if created:
                _backup_once(self.projects_path)
                _atomic_write_json(self.projects_path, registry, ensure_ascii=False)
        return {"created": created, "skipped": skipped}

    # -- settings --------------------------------------------------------

    def _settings_raw(self) -> dict:
        return _read_json_object(self.settings_path) or {}

    @staticmethod
    def _hidden_from(raw: dict) -> list[str]:
        hidden = raw.get("sub_agents_hidden")
        return [h for h in hidden if isinstance(h, str) and h] if isinstance(hidden, list) else []

    def _change_settings(self, change) -> bool:
        """Read settings.json, let ``change`` edit the dict in place (True
        when it changed something), write it back. Every key it does not
        touch is kept as it was."""
        with _write_lock:
            raw = self._settings_raw()
            if not change(raw):
                return False
            _backup_once(self.settings_path)
            # The app writes this file with json.dump(indent=2).
            _atomic_write_json(self.settings_path, raw, ensure_ascii=True)
            return True

    def hidden_agents(self) -> list[str]:
        return self._hidden_from(self._settings_raw())

    def set_hidden_agents(self, hidden: list[str]) -> None:
        # The app's PUT /settings stores the list sorted and de-duplicated.
        want = sorted({h.strip() for h in hidden if isinstance(h, str) and h.strip()})

        def change(raw: dict) -> bool:
            if raw.get("sub_agents_hidden", []) == want:
                return False
            raw["sub_agents_hidden"] = want
            return True

        self._change_settings(change)

    def wizard_done(self) -> bool:
        raw = self._settings_raw()
        return raw.get("setup_api_key_skipped") is True or bool(raw.get("credential_cards"))

    def mark_wizard_done(self) -> bool:
        """``setup_api_key_skipped: true`` when it is not already true and the
        file has no credential cards: that key alone is what makes the app
        skip its first-run wizard (web/src/utils/firstRun.ts)."""
        def change(raw: dict) -> bool:
            if raw.get("setup_api_key_skipped") is True or raw.get("credential_cards"):
                return False
            raw["setup_api_key_skipped"] = True
            return True

        return self._change_settings(change)
