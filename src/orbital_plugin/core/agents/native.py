# SPDX-License-Identifier: GPL-3.0-or-later
"""One project folder's sessions, metadata only: the app's
``session_import`` listing, per agent, with the agent's own stores.

What "continue" picks from (``core/recap.py``). It must be affordable in a
hook, so it never scans the machine: each agent's listing reads only that
folder's part of the store (Claude Code: the folder's project directory,
bounded head and tail reads; Codex: the threads index), exactly as the app's
``list_native_sessions`` does. Only the agents asked for are listed (the
recap asks for the agents Orbit reads: pi's and MiniMax Code's listings,
which read more, run too). Kimi Code, Cursor, Antigravity and DeepSeek
Harness are listed by the plugin's own readers (``folder_sessions``), each session read once and
memoized by the app's ``_history_native``.

**Sessions Orbital itself started.** The app's listing leaves out every
session the Orbital app drove (its import offers native sessions to bring
into Orbital, and those are Orbital's already). For "continue" they count: a
person who worked through the app continues that work in an agent. They are
found by the app's own flags (``_CLAUDE_SKIP_ENTRYPOINTS``,
``_CODEX_SKIP_ORIGINATORS``), read by the app's own metadata readers, and
marked ``orbital_started``. Codex's sub-agent and reviewer threads stay out
(``_CODEX_SKIP_THREAD_SOURCES``): they are children of a session the person
had, not a session of their own.

Private helpers of the vendored module are used as they are; nothing in
``vendor/`` is changed.
"""

from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Listed:
    """One session of the folder: the app's ``NativeSession`` and whether
    Orbital itself started it."""
    native: object              # agent_os.onboarding.session_import.NativeSession
    orbital_started: bool = False


def _stores(home: str | None) -> dict:
    """The stores each listing reads: the app's defaults for ``home=None``
    (``~``, ``CLAUDE_CONFIG_DIR``, ``CODEX_HOME``), else under ``home``."""
    from agent_os.onboarding import history_paths
    from agent_os.onboarding import session_import as si
    return {
        "claude-code": si.claude_home(history_paths.claude_dir(home) if home else None),
        "codex": si.codex_home(history_paths.codex_dir(home) if home else None),
        "history": si.history_home(home),
    }


# ---- the user's own sessions: the app's per-agent listings ---------------


def _own_claude(workspace: str, stores: dict) -> list:
    from agent_os.onboarding import session_import as si
    return si._list_claude(workspace, stores["claude-code"])


def _own_codex(workspace: str, stores: dict) -> list:
    from agent_os.onboarding import session_import as si
    return si._list_codex(workspace, stores["codex"])


def _own_history(lister_name: str):
    def own(workspace: str, stores: dict) -> list:
        from agent_os.onboarding import session_import as si
        out = getattr(si, lister_name)(workspace, stores["history"])
        if out:
            # The app's rule for the ACP agents: drop the runs Orbital's own
            # sessions hold as worker threads.
            mine = si.orbital_thread_ids(workspace)
            out = [s for s in out if s.native_id not in mine]
        return out
    return own


def _own_reader(slug: str):
    """The listing of an agent read by the plugin's own reader
    (``own_reader.py``): its ``folder_sessions``, with the app's rule for the
    ACP agents applied."""
    def own(workspace: str, stores: dict) -> list:
        from agent_os.onboarding import session_import as si

        from orbital_plugin.core import agents
        out = agents.get(slug).reader().folder_sessions(workspace, stores["history"])
        if out:
            mine = si.orbital_thread_ids(workspace)
            out = [s for s in out if s.native_id not in mine]
        return out
    return own


def _own_minimax(workspace: str, stores: dict) -> list:
    """The app's ``_list_minimax`` (its rows of the runtime database, the
    ones it lists), read in the data folder MiniMax Code uses (the adapter's
    reader, ``minimax_code.data_dir``: ``MINIMAX_DATA_DIR`` for the person's
    own home); the app's builds ``<home>/.minimax`` itself. With the app's
    rule for the ACP agents."""
    from agent_os.onboarding import session_import as si
    from agent_os.onboarding.import_scanner import path_key

    from orbital_plugin.core import agents
    src = agents.get("minimax-code").reader()
    want = path_key(workspace)
    v2 = src.root(stores["history"])
    out = []
    for row in src.runtime_rows(v2).values():
        cwd = row.get("workspace_dir")
        if not isinstance(cwd, str) or not cwd or path_key(cwd) != want or not src.is_listed(row):
            continue
        native = si._history_native(src.agent, si._minimax_messages_path(v2, row), want)
        if native is not None:
            out.append(native)
    if out:
        mine = si.orbital_thread_ids(workspace)
        out = [s for s in out if s.native_id not in mine]
    return out


_OWN = {
    "claude-code": _own_claude,
    "codex": _own_codex,
    "pi": _own_history("_list_pi"),
    "kimi-code": _own_reader("kimi-code"),
    "minimax-code": _own_minimax,
    "cursor": _own_reader("cursor"),
    "antigravity": _own_reader("antigravity"),
    "dsh": _own_reader("dsh"),
}


def _own_listing(slug: str):
    """The listing of ``slug``'s own sessions: the table's, else its reader's
    own ``folder_sessions`` (a reader of the plugin's own that lists the
    folder itself, named only in its agent's module); None: none."""
    fn = _OWN.get(slug)
    if fn is not None:
        return fn
    from orbital_plugin.core import agents
    a = agents.get(slug)
    reader = a.reader() if a is not None and a.reads else None
    return _own_reader(slug) if hasattr(reader, "folder_sessions") else None


# ---- sessions Orbital started: the app's flags and metadata readers ------


def _orbital_claude(workspace: str, stores: dict) -> list:
    from agent_os.onboarding import session_import as si
    from agent_os.onboarding.import_scanner import path_key
    projects_dir = os.path.join(stores["claude-code"], "projects")
    want = path_key(workspace)
    out = []
    for d in si._claude_dirs(workspace, projects_dir):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for name in names:
            if not name.endswith(".jsonl"):
                continue
            fpath = os.path.join(d, name)
            try:
                st = os.stat(fpath)
            except OSError:
                continue
            # The app's own memo key, so a file the app's listing just read
            # is not read twice.
            key = ("claude-meta", fpath, st.st_mtime_ns, st.st_size)
            meta = si._cache_get(key)
            if meta is None:
                meta = si._claude_metadata(fpath, st)
                si._cache_put(key, meta)
            if not meta or not meta.get("has_user"):
                continue
            if meta.get("entrypoint") not in si._CLAUDE_SKIP_ENTRYPOINTS:
                continue        # the user's own: already in the app's listing
            cwd = meta.get("cwd")
            if cwd and path_key(cwd) != want:
                continue
            out.append(si.NativeSession(
                agent="claude-code", native_id=meta.get("session_id") or name[:-len(".jsonl")],
                path=fpath, title=meta.get("title"), last_activity=meta.get("last_activity"),
                size_bytes=st.st_size))
    return out


def _orbital_codex(workspace: str, stores: dict) -> list:
    from agent_os.agent.session import _derive_name
    from agent_os.onboarding import session_import as si
    from agent_os.onboarding.import_scanner import path_key
    from agent_os.onboarding.text_clean import clean_user_text
    index = os.path.join(stores["codex"], "state_5.sqlite")
    rows = si._codex_threads(index) if os.path.isfile(index) else None
    if not rows:
        return []       # no index: the app's own fallback lists the user's only
    want = path_key(workspace)
    out = []
    for row in rows:
        cwd = row.get("cwd")
        if not isinstance(cwd, str) or not cwd or path_key(cwd) != want:
            continue
        if (row.get("originator") or "") not in si._CODEX_SKIP_ORIGINATORS:
            continue        # the user's own: already in the app's listing
        if (row.get("thread_source") or "") in si._CODEX_SKIP_THREAD_SOURCES:
            continue
        source = row.get("source") or ""
        if isinstance(source, str) and source.startswith("{") and "subagent" in source:
            continue
        first = (row.get("first_user_message") or "").strip()
        rollout = row.get("rollout_path")
        if not first or not isinstance(rollout, str) or not rollout:
            continue
        if not os.path.exists(rollout) and os.path.exists(rollout + ".zst"):
            rollout += ".zst"
        try:
            size = os.path.getsize(rollout)
        except OSError:
            continue
        ms = row.get("updated_at_ms")
        last = (si._iso_epoch(ms / 1000.0) if isinstance(ms, (int, float)) and ms
                else si._iso_epoch(row.get("updated_at")))
        # Orbital's dispatch carries its own recap ahead of the task: the
        # title is the task (the app's cleaning), not the recap's header.
        title = (row.get("title") or "").strip()
        if not title or title == first:
            title = clean_user_text(first).text or first
        out.append(si.NativeSession(
            agent="codex", native_id=str(row["id"]), path=rollout, title=_derive_name(title),
            last_activity=last, size_bytes=size, rollout_path=rollout))
    return out


_ORBITAL = {
    "claude-code": _orbital_claude,
    "codex": _orbital_codex,
    # pi, Kimi Code, MiniMax Code: Orbital drives them over ACP and their
    # runs are recognised only by the project's own chat logs, which the
    # app's listing already applies; none is listed here.
}


def list_sessions(workspace: str, agents_on, *, home: str | None = None,
                  orbital_started: bool = True) -> list[Listed]:
    """The sessions of ``workspace`` from the agents in ``agents_on`` (slugs),
    newest first, each once. ``home`` is the home whose stores are read
    (None: the app's defaults). Never raises: an agent whose listing fails
    contributes nothing."""
    import logging

    from orbital_plugin.core import carried
    if not workspace or not os.path.isdir(workspace):
        return []
    stores = _stores(home)
    out: list[Listed] = []
    seen: set[tuple[str, str]] = set()
    for slug in agents_on:
        for table, flag in ((_OWN, False), (_ORBITAL if orbital_started else {}, True)):
            fn = _own_listing(slug) if table is _OWN else table.get(slug)
            if fn is None:
                continue
            try:
                found = fn(workspace, stores)
            except Exception:
                logging.getLogger(__name__).warning("listing %s failed for a folder", slug,
                                                    exc_info=True)
                continue
            for s in found:
                if (s.agent, s.native_id) in seen or carried.skipped(s.agent, s.path):
                    continue        # a copy Orbit landed that nobody continued is no session
                seen.add((s.agent, s.native_id))
                title = carried.listed_title(s.agent, s.path, s.title)
                if title != s.title:    # a continued copy: the title the scan gives it
                    s = dataclasses.replace(s, title=title)     # the app's memo keeps its own
                out.append(Listed(s, flag))
    out.sort(key=lambda x: x.native.last_activity or "", reverse=True)
    return out
