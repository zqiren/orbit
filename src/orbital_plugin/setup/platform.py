# SPDX-License-Identifier: GPL-3.0-or-later
"""The three folder routes the app's ``FolderBrowserPanel`` calls, with the
answers of the app's ``agent_os/api/routes/platform.py``: browse a folder,
the shortcut folders, make a new folder. That module needs the app's web
framework and platform providers, so the plugin answers the same contract
here instead of lifting it.
"""

from __future__ import annotations

import os
from pathlib import Path

from orbital_plugin.core import hostos, paths
from orbital_plugin.server import HTTPError

# platform.py _validate_folder_name and its limits.
_INVALID_NAME_CHARS = '<>:"/\\|?*'
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_MAX_FOLDER_PATH_LENGTH = 240

# The shortcuts the panel has an icon for (FolderBrowserPanel SHORTCUT_ICONS).
_SHORTCUTS = (("", "Home"), ("Desktop", "Desktop"), ("Documents", "Documents"),
              ("Downloads", "Downloads"))


def _validate_folder_name(name: str) -> str | None:
    if not name or not name.strip():
        return "Folder name cannot be empty"
    if name != name.strip():
        return "Folder name cannot start or end with a space"
    if name.startswith(".") or name.endswith("."):
        return "Folder name cannot start or end with a dot"
    for ch in name:
        if ch in _INVALID_NAME_CHARS or ord(ch) < 0x20:
            return f"Folder name cannot contain any of: {_INVALID_NAME_CHARS}"
    if name.split(".", 1)[0].upper() in _RESERVED_NAMES:
        return f'"{name}" is a reserved name on Windows'
    return None


def browse(path: str | None) -> dict:
    """The subfolders of ``path`` (default: home), dot folders left out."""
    home = Path(paths.home())
    roots = hostos.current().drive_roots() if path == "/" else None
    if roots is not None:       # Windows' drive letters (core/hostos)
        drives = [{"name": r.rstrip("\\"), "path": r, "has_children": True} for r in roots]
        return {"path": "/", "parent": None, "display_name": "This PC", "entries": drives}
    target = Path(path) if path else home
    if not target.exists():
        raise HTTPError(404, "Path not found")
    if not target.is_dir():
        raise HTTPError(400, "Path is not a directory")
    entries = []
    try:
        for item in sorted(target.iterdir()):
            try:
                if not item.is_dir() or item.name.startswith("."):
                    continue
            except OSError:
                continue
            try:
                has_children = any(c.is_dir() for c in item.iterdir() if not c.name.startswith("."))
            except OSError:
                has_children = False
            entries.append({"name": item.name, "path": str(item), "has_children": has_children})
    except OSError:
        pass
    resolved = target.resolve()
    parent = str(resolved.parent) if resolved.parent != resolved else None
    return {"path": str(target), "parent": parent,
            "display_name": target.name or str(target), "entries": entries}


def folders() -> dict:
    home = paths.home()
    out = []
    for rel, display in _SHORTCUTS:
        folder = os.path.join(home, rel) if rel else home
        if os.path.isdir(folder):
            out.append({"path": folder, "display_name": display, "accessible": True,
                        "access_note": None})
    return {"status": "ok", "folders": out}


def mkdir(parent: str, name: str) -> dict:
    """One new leaf folder inside an existing absolute parent."""
    reason = _validate_folder_name(name)
    if reason:
        raise HTTPError(400, reason)
    base = Path(parent)
    if not base.is_absolute():
        raise HTTPError(400, "Parent path must be absolute")
    if not base.is_dir():
        raise HTTPError(400, "Parent directory does not exist")
    new_path = base / name
    if len(str(new_path)) > _MAX_FOLDER_PATH_LENGTH:
        raise HTTPError(400, "Resulting path is too long")
    if new_path.exists():
        raise HTTPError(409, "A folder with that name already exists")
    try:
        new_path.mkdir()
    except FileExistsError:
        raise HTTPError(409, "A folder with that name already exists")
    except PermissionError:
        raise HTTPError(403, "Permission denied creating this folder")
    except OSError as e:
        raise HTTPError(400, str(e))
    return {"status": "ok", "path": str(new_path)}
