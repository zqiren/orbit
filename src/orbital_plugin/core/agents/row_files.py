# SPDX-License-Identifier: GPL-3.0-or-later
"""One small file per session for an agent that keeps all its sessions in
one store (a SQLite database): the scan, search and the dashboard know a
session by a file on disk, stat it, and read it again only when its
``(mtime, size)`` changes (the app's ``HistoryScanner``). A row of a
database has no file, so Orbit gives it one, in its own state folder,
never beside the agent's store:

``<state>/rows/<agent>/<store key>/<row id>.json``, holding
``{"store", "row", "mark"}``: where the store is, which row, and the row's
fingerprint as the reader last saw it (anything that changes when the
session does: its last update time, a message count). ``stub_files``
writes a stub only when its fingerprint changed, so an unchanged session
keeps its stat and is not read again, and removes the stubs of rows that
are gone. ``stub_row`` maps a stub back to its store and row.

The stubs are a rebuildable index: removing the folder loses nothing (the
next listing writes them again). Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re

FOLDER = "rows"
SUFFIX = ".json"
_PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}")


def _state(state: str | None) -> str:
    if state:
        return state
    from orbital_plugin.core import paths
    return paths.state_dir()


def store_key(store_path: str) -> str:
    """A short, stable name for one store, from its real path."""
    real = os.path.realpath(store_path)
    return hashlib.sha1(real.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def folder(agent: str, store_path: str, state: str | None = None) -> str:
    """Where the stubs of ``store_path``'s rows live."""
    return os.path.join(_state(state), FOLDER, agent, store_key(store_path))


def _name(row_id: str) -> str:
    if _PLAIN.fullmatch(row_id) and not row_id.endswith(".tmp"):
        return row_id + SUFFIX
    return hashlib.sha1(row_id.encode("utf-8", "surrogatepass")).hexdigest() + SUFFIX


def _read(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("store"), str) \
            or not isinstance(data.get("row"), str):
        return None
    return data


def _write(path: str, data: dict) -> None:
    try:
        before = os.stat(path)
    except OSError:
        before = None
    tmp = os.path.join(os.path.dirname(path), f".{os.path.basename(path)}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, path)
    if before is not None:
        # A rewrite must read as a change (a clock that did not move, the
        # same length): the scan compares (mtime, size).
        after = os.stat(path)
        if (after.st_mtime_ns, after.st_size) == (before.st_mtime_ns, before.st_size):
            os.utime(path, ns=(after.st_atime_ns, after.st_mtime_ns + 1000))


def stub_files(agent: str, store_path: str, rows, *, state: str | None = None) -> list[str]:
    """The stub of each of ``rows`` (``(row id, fingerprint)``, in the order
    wanted) of the store at ``store_path``: written when missing or when its
    fingerprint changed, left as it is otherwise; the stubs of rows not in
    ``rows`` are removed. A stub that cannot be written is left out (the
    next listing tries again). Never raises."""
    base = folder(agent, store_path, state)
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        return []
    store = os.path.realpath(store_path)
    out: list[str] = []
    keep: set[str] = set()
    for row_id, mark in rows:
        if not isinstance(row_id, str) or not row_id:
            continue
        name = _name(row_id)
        if name in keep:
            continue
        path = os.path.join(base, name)
        mark = "" if mark is None else str(mark)
        old = _read(path)
        if old is None or old.get("mark") != mark or old.get("row") != row_id \
                or old.get("store") != store:
            try:
                _write(path, {"store": store, "row": row_id, "mark": mark})
            except OSError:
                continue
        keep.add(name)
        out.append(path)
    try:
        names = os.listdir(base)
    except OSError:
        names = []
    for name in names:
        if name.endswith(SUFFIX) and not name.startswith(".") and name not in keep:
            try:
                os.remove(os.path.join(base, name))
            except OSError:
                pass
    return out


def existing(agent: str, store_path: str, *, state: str | None = None) -> list[str]:
    """The stubs already there for the store, unchanged: what to list when
    the store cannot be read just now (locked, or mid-write), so its
    sessions do not drop out of the scan for a moment."""
    base = folder(agent, store_path, state)
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    return [os.path.join(base, n) for n in names if n.endswith(SUFFIX) and not n.startswith(".")]


def _stub(path: str) -> dict | None:
    if not isinstance(path, str) or not path.endswith(SUFFIX) \
            or os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(path)))) != FOLDER:
        return None
    return _read(path)


def stub_row(path: str) -> tuple[str, str] | None:
    """``(store path, row id)`` of a stub; None for any other file."""
    data = _stub(path)
    return (data["store"], data["row"]) if data is not None else None


def stub_mark(path: str) -> str | None:
    """The fingerprint a stub holds; None when it is not a stub."""
    data = _stub(path)
    return data.get("mark") if data is not None and isinstance(data.get("mark"), str) else None
