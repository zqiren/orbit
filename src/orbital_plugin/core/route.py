# SPDX-License-Identifier: GPL-3.0-or-later
"""Route: which project a session belongs to, by its folder, never by guess
(architecture §4 "Route", §13).

The project list is the setup the plugin shares with the Orbital app: the
app's registry ``projects.json`` in its data folder. A hook cannot afford
``setup.store.choose_route()`` (an HTTP probe of the app, up to 2 s when the
app hangs), so this module reads the same file directly: one small JSON
read, no network, no lock. The app keeps the file current itself (it
rewrites the whole file on every change), so the file is what the app
holds; a project added in the app in the last moment before a session
starts may be missed by that one session.

First match wins:

1. a folder route the user set (``core/settings.py``), nearest first;
2. the session's folder, or its nearest parent, that is a project's folder;
3. the git main root, if that is a project's folder (a worktree belongs to
   its repository). Git runs only when 1 and 2 found nothing and the folder
   sits in a worktree or submodule (its nearest ``.git`` is a file); a
   folder in a plain checkout is its own main root, which step 2 already
   tried, so it costs no process. A project found this way carries the
   root of the asking folder's own worktree (``Project.checkout``), and
   "continue" offers that worktree's sessions with the project's, as it
   does a subfolder's (``recap.own_folders``). Git's answer is kept for the
   rest of the process, so asking again runs no second ``git``.

A folder in no project gives None. Projects the app's rules never treat as
projects are left out: the app's scratch project (Quick Tasks) and any whose
folder is a temporary or container folder (home, Desktop, Documents,
Downloads; the app's ``HistoryEnv``).

Reading needs no project (``folder_only``): in a folder in no project, the
"continue" shortcut, ``/continue``'s list and the tool server's ``search``
and ``continue`` work on that folder's own sessions, with no load, no record
step and nothing written to the registry or into the folder. Container and
temporary folders, the plugin's own state folder and a folder the user
silenced with a route get nothing, as before.

Standard library and ``agent_os.onboarding.history_paths`` only.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass

from orbital_plugin.core import paths, settings

PROJECTS_FILE = "projects.json"
APP_SETTINGS_FILE = "settings.json"
_GIT_TIMEOUT_S = 2.0
# ``Project.via`` of a folder that is in no project (``folder_only``).
NOT_A_PROJECT = "none"


@dataclass(frozen=True)
class Project:
    workspace: str          # the folder, as the registry has it
    name: str
    project_id: str
    via: str = "folder"     # how it was found: route | folder | git | none (folder_only)
    # ``via == "git"`` only: the root of the asking folder's own worktree,
    # outside ``workspace`` (``git worktree add ../somewhere``).
    checkout: str | None = None

    @property
    def is_project(self) -> bool:
        """False for ``folder_only``'s stand-in: a folder in no project."""
        return self.via != NOT_A_PROJECT


def _read_json(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def projects(data_dir: str | None = None) -> list[Project]:
    """The shared setup's projects, scratch and container folders left out.
    An unreadable registry reads as no projects."""
    raw = _read_json(os.path.join(data_dir or paths.app_data_dir(), PROJECTS_FILE))
    if not isinstance(raw, dict):
        return []
    env = None
    out: list[Project] = []
    for pid, p in raw.items():
        if not isinstance(p, dict) or p.get("is_scratch"):
            continue
        ws = p.get("workspace")
        if not isinstance(ws, str) or not os.path.isabs(ws):
            continue
        if env is None:
            from agent_os.onboarding.history_paths import HistoryEnv
            env = HistoryEnv.for_home(paths.home())
        if env.is_container(ws) or env.is_temp(ws):
            continue
        name = p.get("name") if isinstance(p.get("name"), str) and p.get("name") else os.path.basename(ws)
        out.append(Project(workspace=ws, name=name,
                           project_id=p.get("project_id") if isinstance(p.get("project_id"), str) else pid))
    return out


def hidden_agents(data_dir: str | None = None) -> list[str]:
    """The agents turned off in the shared setup (the app's
    ``sub_agents_hidden``)."""
    raw = _read_json(os.path.join(data_dir or paths.app_data_dir(), APP_SETTINGS_FILE))
    hidden = raw.get("sub_agents_hidden") if isinstance(raw, dict) else None
    return [h for h in hidden if isinstance(h, str)] if isinstance(hidden, list) else []


def _nearest_git(folder: str) -> str | None:
    """The nearest ``.git`` at or above ``folder``, or None."""
    cur = folder
    while True:
        cand = os.path.join(cur, ".git")
        if os.path.lexists(cand):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


# Git's answer per folder, for the rest of the process (a hook is one
# process; the tool server asks for its one folder).
_REV_PARSED: dict[str, tuple[str, str] | None] = {}
_REV_PARSED_MAX = 64


def _rev_parse(folder: str) -> tuple[str, str] | None:
    """``(worktree root, main root)`` of the repository holding ``folder``:
    ``rev-parse --show-toplevel --git-common-dir``, the app's
    ``history.git_main_root``. One ``git`` process per folder per process;
    None when git fails."""
    if folder in _REV_PARSED:
        return _REV_PARSED[folder]
    found = None
    try:
        out = subprocess.run(
            ["git", "-C", folder, "rev-parse", "--path-format=absolute",
             "--show-toplevel", "--git-common-dir"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=_GIT_TIMEOUT_S, stdin=subprocess.DEVNULL,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, subprocess.SubprocessError):
        out = None
    lines = out.stdout.strip().splitlines() if out is not None and out.returncode == 0 else []
    if len(lines) >= 2:
        top, common = lines[0], lines[1]
        root = os.path.dirname(common) if os.path.basename(common) == ".git" else top
        found = (os.path.normpath(top), os.path.normpath(root))
    if len(_REV_PARSED) >= _REV_PARSED_MAX:
        _REV_PARSED.clear()
    _REV_PARSED[folder] = found
    return found


def _git_roots(folder: str) -> tuple[str, str] | None:
    """``(worktree root, main root)`` of the repository holding ``folder``,
    or None outside one. A plain checkout (its nearest ``.git`` is a
    folder) is both, with no process."""
    dot_git = _nearest_git(folder)
    if dot_git is None:
        return None
    if os.path.isdir(dot_git):
        return os.path.dirname(dot_git), os.path.dirname(dot_git)
    return _rev_parse(folder)


def git_main_root(folder: str) -> str | None:
    """The main checkout root of the repository holding ``folder``, the way
    the app finds it (``history.git_main_root``: ``rev-parse --show-toplevel
    --git-common-dir``). One ``git`` process, and only for a worktree or a
    submodule; None outside a repository or when git fails."""
    roots = _git_roots(folder)
    return roots[1] if roots else None


def route(folder: str | None, *, data_dir: str | None = None,
          state: str | None = None) -> Project | None:
    """The project ``folder`` belongs to, or None (the plugin stays silent)."""
    if not folder or not os.path.isabs(folder):
        return None
    listed = projects(data_dir)
    if not listed:
        return None
    by_key = {settings.folder_key(p.workspace): p for p in listed}

    found, target = settings.route_for(folder, state)
    if found:
        if target is None:
            return None
        p = by_key.get(settings.folder_key(target))
        return Project(p.workspace, p.name, p.project_id, "route") if p else None

    cur = settings.folder_key(folder)
    while True:
        p = by_key.get(cur)
        if p is not None:
            return p
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent

    roots = _git_roots(folder)
    if roots:
        p = by_key.get(settings.folder_key(roots[1]))
        if p is not None:
            return Project(p.workspace, p.name, p.project_id, "git", checkout=roots[0])
    return None


def _inside(path: str, root: str) -> bool:
    path, root = settings.folder_key(path), settings.folder_key(root).rstrip(os.sep)
    return path == root or path.startswith(root + os.sep)


def folder_only(folder: str | None, *, state: str | None = None) -> Project | None:
    """The stand-in for a session's folder that is in no project, for
    reading only (continue, the list, search): its git main root when that
    is a usable folder, else the folder itself, named after its last part.
    None for a container or temporary folder, a folder inside the plugin's
    state folder (``orbital doctor`` runs there), and a folder the user sent
    nowhere with a route. Nothing is written anywhere."""
    if not folder or not os.path.isabs(folder):
        return None
    folder = os.path.normpath(folder)
    found, target = settings.route_for(folder, state)
    if found and target is None:
        return None
    if _inside(folder, state or paths.state_dir()):
        return None
    from agent_os.onboarding.history_paths import HistoryEnv
    env = HistoryEnv.for_home(paths.home())
    if env.is_container(folder) or env.is_temp(folder):
        return None
    root = git_main_root(folder)
    ws = root if root and not env.is_container(root) and not env.is_temp(root) else folder
    return Project(workspace=ws, name=os.path.basename(ws.rstrip(os.sep)) or ws, project_id="",
                   via=NOT_A_PROJECT)


# --------------------------------------------------------------------------
# Which session started last here (for a tool server the agent does not tell
# its session: it asks for the latest start of its agent in its project)
# --------------------------------------------------------------------------

STARTS_DIR = "starts"


def _start_path(agent: str, workspace: str, state: str | None = None) -> str:
    import hashlib
    key = hashlib.sha1(settings.folder_key(workspace).encode("utf-8")).hexdigest()[:16]
    return os.path.join(state or paths.state_dir(), STARTS_DIR, f"{agent}-{key}.json")


def note_session_start(agent: str, workspace: str, session_id: str | None,
                       state: str | None = None) -> None:
    if not session_id:
        return
    path = _start_path(agent, workspace, state)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"session": session_id}, fh)
    os.replace(tmp, path)


def last_session_start(agent: str, workspace: str, state: str | None = None) -> str | None:
    data = _read_json(_start_path(agent, workspace, state))
    sid = data.get("session") if isinstance(data, dict) else None
    return sid if isinstance(sid, str) and sid else None
