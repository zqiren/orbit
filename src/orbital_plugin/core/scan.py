# SPDX-License-Identifier: GPL-3.0-or-later
"""The scan: every session on this machine of the agents Orbit reads
(``core/agents`` ``readable``), grouped into projects by folder, and what was left
unfinished.

All the rules are the app's (``vendor/agent_os``): the readers and their stop
causes, what is noise, what makes a folder a project, how projects rank, and
which stops count as "Didn't finish". This module only feeds one into the
next and shapes the result.

Reads the agents' stores; writes only the scan cache under the plugin's
state folder.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from agent_os.onboarding.history import (
    HistoryScanner, LeftOffEntry, analyze, is_noise, resets_at_if_future, select_left_off,
)
from agent_os.onboarding.import_scanner import candidates_from_analysis

from orbital_plugin.core import agents, carried, noise, paths  # noqa: F401  (noise: the plugin's probe rule)

SCHEMA = 1

# The app's readers of the agents Orbit reads, in the registry's order (an
# adapter can switch its reader off: core/agents ``read_off``); a copy Orbit
# landed in an agent is read by the plugin's rule (core/carried.py).
SOURCES = tuple(carried.reader(a) for a in agents.readable())
AGENTS = tuple(src.agent for src in SOURCES)


# What the plugin's readers add to the app's (``core/agents``: a reader's
# ``cache_stale``), as a number: the scanner's cache entries read before it
# are dropped once. 3: the copies Orbit landed (core/carried.py). 4: copies
# Codex's own import made, and Pi's (core/listed.py).
READERS = 4
READERS_FILE = "plugin-readers"


def prepare_cache(state: str | None = None) -> None:
    """Drop the scanner's cached sessions that the plugin's reader of their
    agent reads differently from the app's (its ``cache_stale``: a Claude
    Code session with sub-agents), once, behind a marker beside the cache.
    Never raises: the cache is a cache."""
    import json
    import os

    from agent_os.onboarding.history import CACHE_DIRNAME, CACHE_FILENAME

    stale_of = {src.agent: src.cache_stale for src in SOURCES if hasattr(src, "cache_stale")}
    folder = os.path.join(state or paths.state_dir(), CACHE_DIRNAME)
    marker = os.path.join(folder, READERS_FILE)
    try:
        with open(marker, encoding="utf-8") as fh:
            if fh.read().strip() == str(READERS):
                return
    except OSError:
        pass
    path = os.path.join(folder, CACHE_FILENAME)
    try:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except FileNotFoundError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("entries"), dict):
            entries = data["entries"]
            stale = [p for p, e in entries.items()
                     if isinstance(e, dict) and e.get("agent") in stale_of
                     and stale_of[e["agent"]](p)]
            if stale:
                for p in stale:
                    del entries[p]
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, ensure_ascii=False)
                os.replace(tmp, path)
        os.makedirs(folder, exist_ok=True)
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write(str(READERS))
    except (OSError, ValueError):
        pass


class _Counted:
    """One of the app's readers, counting the files it actually parses (the
    rest come from the scan cache)."""

    def __init__(self, source):
        self._source = source
        self.agent = source.agent
        self.listed = 0
        self.parsed = 0

    def session_files(self, home: str) -> list[str]:
        files = self._source.session_files(home)
        self.listed += len(files)
        return files

    def read(self, path: str):
        self.parsed += 1
        return self._source.read(path)


def kept_by_agent(sessions, env) -> dict[str, int]:
    """Sessions per read agent once the app's noise rule has dropped its
    own (``is_noise``): the count the scan, ``orbit status`` and the agents
    list (``core/agent_list.py``) give. Every read agent has a count, zero
    included."""
    kept = {agent: 0 for agent in AGENTS}
    for s in sessions:
        if not is_noise(s, env):
            kept[s.agent] = kept.get(s.agent, 0) + 1
    return kept


def kept_counts(*, home: str | None = None, state: str | None = None) -> dict[str, int]:
    """``kept_by_agent`` of every session on this machine, through the scan
    cache, without the rest of the scan (no projects, nothing unfinished)."""
    prepare_cache(state)
    scanner = HistoryScanner(state or paths.state_dir(), home=home or paths.scan_home(),
                             sources=list(SOURCES))
    sessions = scanner.collect()
    return kept_by_agent(sessions, scanner.env())


def _entry(s) -> LeftOffEntry:
    # The app's left-off entry of a native session (left_off._native_entry),
    # keyed by agent and native id.
    return LeftOffEntry(session_id=f"{s.agent}:{s.native_id}", agent=s.agent,
                        user_text=s.last_user_text, at=s.ended_at or s.last_user_at,
                        stop=s.stop, branch=s.branch)


def scan(*, home: str | None = None, state: str | None = None,
         now: datetime | None = None) -> dict:
    """Run the scan and return the result as one JSON-ready object.

    ``home`` is the home whose agent stores are read (default: the plugin's
    override, else ``~``); ``state`` the plugin's state folder; ``now`` the
    clock "Didn't finish" is measured against."""
    started = time.monotonic()
    home = home or paths.scan_home()
    state = state or paths.state_dir()
    now = now or datetime.now(timezone.utc)

    sources = [_Counted(src) for src in SOURCES]
    prepare_cache(state)
    scanner = HistoryScanner(state, home=home, sources=sources)
    sessions = scanner.collect()
    env = scanner.env()
    analysis = analyze(sessions, env)
    rows = candidates_from_analysis(analysis)

    by_session = {}
    found = {agent: 0 for agent in AGENTS}
    for s in sessions:
        found[s.agent] = found.get(s.agent, 0) + 1
        if not is_noise(s, env):
            by_session[(s.agent, s.native_id)] = s
    kept = kept_by_agent(sessions, env)

    projects = []
    unfinished = []
    for row in rows:
        folder = analysis.projects[row.path]
        projects.append({
            "name": row.name,
            "folder": row.path,
            "sessions": {agent: row.by_agent.get(agent, 0) for agent in AGENTS},
            "last_activity": row.last_activity,
            "is_git": row.is_git,
            "has_instructions": row.has_agent_md,
            "minor": row.minor,
        })
        picked = select_left_off([_entry(s) for s in folder.sessions], now=now)
        for e in picked["unfinished"]:
            agent, _, native_id = e.session_id.partition(":")
            s = by_session.get((agent, native_id))
            unfinished.append({
                "agent": agent,
                "session_id": native_id,
                "session_file": s.path if s else None,
                "user_text": e.user_text,
                "at": e.at,
                "cause": e.stop.cause,
                "detail": e.stop.detail,
                "resets_at": resets_at_if_future(e.stop, now),
                "project": row.path,
                "project_name": row.name,
            })
    unfinished.sort(key=lambda u: u["at"] or "", reverse=True)

    # Each agent's newest kept session, wherever it ran (``orbital
    # first-run`` offers to continue the other agent's).
    latest: dict[str, dict] = {}
    for (agent, native_id), s in by_session.items():
        at = s.ended_at or s.last_user_at
        if not at or (agent in latest and latest[agent]["at"] >= at):
            continue
        latest[agent] = {"session_id": native_id, "folder": s.cwd, "at": at,
                         "user_text": s.first_user_text, "session_file": s.path}

    placed = set(analysis.placed)
    parsed = sum(src.parsed for src in sources)
    return {
        "schema": SCHEMA,
        "scanned_at": now.isoformat(),
        "home": env.home,
        "seconds": round(time.monotonic() - started, 3),
        "files": {"listed": sum(src.listed for src in sources), "parsed": parsed},
        "sessions": {agent: {"found": found.get(agent, 0), "kept": kept.get(agent, 0)}
                     for agent in AGENTS},
        "unplaced_sessions": sum(1 for key in by_session if key not in placed),
        "unfinished": unfinished,
        "projects": projects,
        "latest": latest,
    }
