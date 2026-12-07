# SPDX-License-Identifier: GPL-3.0-or-later
"""Tokens per session, as the agents themselves recorded them.

The app's readers do not read token usage, so this is the plugin's own
reader, beside the lifted code. It counts what each agent wrote down for
every model reply it received, re-reads of cached context included, and the
replies its sub-agents received on the session's behalf. How one agent's
files are found, read and rolled up into sessions is that agent's adapter's
(``core/agents/<agent>.py``, ``tokens``); this module caches the per-file
figures and adds them up, for every agent Orbit reads that has a token
reader.

Nothing is estimated: a session whose files record no usage has no token
figure (``None``), not zero; an agent with no token reader has none at all.

Reads the agents' stores; writes only its cache under the plugin's state
folder (``tokens/tokens-cache.json``), one entry per file keyed by path,
modification time and size. The cache can be deleted at any time. A first
read of a long history takes several seconds and the window may close
before it ends, so what was read so far is written every
``CHECKPOINT_SECONDS`` while files are being parsed; the next read starts
from there.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time

from orbital_plugin.core import agents

logger = logging.getLogger(__name__)

CACHE_VERSION = 1
CACHE_DIRNAME = "tokens"
CACHE_FILENAME = "tokens-cache.json"
# While a read parses files, what it has so far is written this often (the
# history scan's checkpoint, ``core/live.py``, uses the same).
CHECKPOINT_SECONDS = 3.0


def _readers() -> list:
    """``(slug, token reader)`` of the agents read that have one."""
    return [(a.slug, a.tokens) for a in agents.readable() if a.tokens is not None]


# --------------------------------------------------------------------------
# All sessions, cached
# --------------------------------------------------------------------------


class TokenIndex:
    """Tokens per session file (the path the app's reader gives a
    ``HistorySession``), for every session on this machine of the agents
    read. ``collect()`` stats every file and re-reads only the ones whose
    modification time or size changed since the cache was written."""

    def __init__(self, state: str | None, home: str):
        self.home = home
        self._state = state
        self._lock = threading.Lock()
        self._cache: dict[str, dict] = {}
        self._loaded = False
        self.seconds: float | None = None
        self.parsed = 0

    # -- cache ------------------------------------------------------------

    def _cache_path(self) -> str | None:
        return os.path.join(self._state, CACHE_DIRNAME, CACHE_FILENAME) if self._state else None

    def _load(self) -> dict:
        path = self._cache_path()
        if not path:
            return {}
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return {}
        if (not isinstance(data, dict) or data.get("version") != CACHE_VERSION
                or data.get("home") != self.home or not isinstance(data.get("files"), dict)):
            return {}
        return data["files"]

    def _save(self, files: dict | None = None) -> None:
        path = self._cache_path()
        if not path:
            return
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = f"{path}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"version": CACHE_VERSION, "home": self.home,
                           "files": self._cache if files is None else files}, fh,
                          separators=(",", ":"))
            os.replace(tmp, path)
        except OSError:
            logger.warning("tokens: could not write the cache", exc_info=True)

    # -- the read pass ----------------------------------------------------
    #
    # ``collect()`` is ``plan()``, then each file to read read here and
    # handed to ``put()``, then ``finish()``. A first read hands the files to
    # read to processes of their own instead (core/firstread.py) and calls
    # ``put()`` as each comes back, in any order; ``partial()`` is what is
    # certain so far.

    def plan(self) -> "Plan":
        """Every file of the agents read, stat'ed: the ones whose cache
        entry still holds (``fresh``) and the ones to read (``stale``:
        ``(agent, reader, path, parent, stat)``)."""
        with self._lock:
            if not self._loaded:
                self._cache = self._load()
                self._loaded = True
            plan = Plan()
            for agent, reader in _readers():
                plan.readers[agent] = reader
                for path, parent in reader.files(self.home):
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    old = self._cache.get(path)
                    if (old is not None and old.get("mtime_ns") == st.st_mtime_ns
                            and old.get("size") == st.st_size and old.get("agent") == agent):
                        plan.fresh[path] = old
                    else:
                        plan.stale.append((agent, reader, path, parent, st))
                        plan.pending[path] = parent
                        plan.agent_of[path] = agent
            return plan

    def entry(self, agent: str, reader, path: str, parent: str | None, st, data: dict) -> dict:
        """The cache entry of a file read into ``data``."""
        return {"mtime_ns": st.st_mtime_ns, "size": st.st_size, "agent": agent, **data,
                **reader.file_fields(parent)}

    def put(self, plan: "Plan", path: str, entry: dict) -> None:
        """One file read; every ``CHECKPOINT_SECONDS`` what was read so far is
        written over the old entries (each is checked by time and size when
        used)."""
        with plan.lock:
            plan.fresh[path] = entry
            plan.pending.pop(path, None)
            plan.parsed += 1
            due = time.monotonic() - plan.saved_at >= CHECKPOINT_SECONDS
            if due:
                files = {**self._cache, **plan.fresh}
                plan.saved_at = time.monotonic()
        if due:
            self._save(files)

    def finish(self, plan: "Plan") -> dict[str, int | None]:
        """The read is over: the cache becomes exactly the files listed, and
        is written when anything changed."""
        with self._lock, plan.lock:
            fresh = plan.fresh
            self.parsed = plan.parsed
            changed = plan.parsed > 0 or set(fresh) != set(self._cache)
            self._cache = fresh
            if changed:
                self._save()
            return totals(fresh)

    def partial(self, plan: "Plan", keys: dict[str, str | None] | None = None) -> dict[str, int | None]:
        """Session path -> tokens as far as they are certain while files are
        still being read: each agent's ``partial`` rule if it has one (a
        figure that only grows toward the final one), else its rollup of the
        files read so far. ``keys``: the files still to read, by the order
        key their reader gave them."""
        with plan.lock:
            files = dict(plan.fresh)
            pending = dict(plan.pending)
        out: dict[str, int | None] = {}
        for agent, reader in plan.readers.items():
            mine = {p: e for p, e in files.items() if e.get("agent") == agent}
            rule = getattr(reader, "partial", None)
            if rule is None:
                out.update(reader.rollup(mine))
                continue
            waiting = {p: {"key": (keys or {}).get(p), "parent": parent}
                       for p, parent in pending.items()
                       if plan.agent_of.get(p) == agent}
            out.update(rule(mine, waiting))
        return out

    def collect(self) -> dict[str, int | None]:
        """``{session path: tokens or None}`` for every session file."""
        started = time.monotonic()
        plan = self.plan()
        plan.saved_at = time.monotonic()
        for agent, reader, path, parent, st in plan.stale:
            try:
                data = reader.read(path)
            except Exception:
                logger.warning("tokens: could not read %s", path, exc_info=True)
                data = {}
            self.put(plan, path, self.entry(agent, reader, path, parent, st, data))
        out = self.finish(plan)
        self.seconds = time.monotonic() - started
        return out


class Plan:
    """One read pass: the files whose entries hold, the files still to read."""

    def __init__(self):
        self.lock = threading.Lock()
        self.readers: dict[str, object] = {}
        self.fresh: dict[str, dict] = {}
        self.stale: list[tuple] = []
        self.pending: dict[str, str | None] = {}    # still to read: path -> parent
        self.agent_of: dict[str, str] = {}         # each file to read: its agent
        self.parsed = 0
        self.saved_at = time.monotonic()


def totals(files: dict[str, dict]) -> dict[str, int | None]:
    """Session path -> tokens, from the per-file entries: each agent's files
    rolled up by its own rule (``TokenReader.rollup``)."""
    out: dict[str, int | None] = {}
    for agent, reader in _readers():
        out.update(reader.rollup({p: e for p, e in files.items() if e.get("agent") == agent}))
    return out
