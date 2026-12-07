# SPDX-License-Identifier: GPL-3.0-or-later
"""The history as the host sees it (``host.py``, the long-lived process the
dashboard window is a client of): the app's background ``HistoryScanner``
over the readers of the agents Orbit reads (``core/agents`` ``readable``, the
same as the scan's), kept fresh by ``freshen`` (a page load, and the host
between loads); and the tokens each session recorded (``tokens.TokenIndex``),
read in a thread of their own beside it.

The first read of a host (``start``) hands the files the caches do not
hold to a few reading processes (``core/firstread.py``); the scanner and
the token reader take their results instead of reading the files again, and
end exactly as they would alone. What is known while it runs
(``partial``) is what the front page draws in the meantime.

The setup pages and the projects page share one instance. Agents the user
hid in setup are left out of what both show (``analysis(hidden=...)``).

Two analyses of the same sessions:

* ``analysis()`` is the app's, unchanged: the setup list, the import and
  ``folder_members`` use it, so they offer what the app's own Projects step
  offers.
* ``dashboard_analysis()`` is the dashboard's. Its job is to show context
  from every agent, including the conversations a person had through the
  Orbital app, so a session is not dropped for being started by Orbital.
  The app's ``analyze`` is handed copies of the sessions with that one flag
  (``orbital_started``) cleared; ``is_noise`` is the only code that reads
  it, so everything else in the app's noise rule still applies as lifted
  (automation-only runs, temp folders, no user turn, one-word probes).
"""

from __future__ import annotations

import dataclasses
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from agent_os.onboarding.history import (HistoryScanner, analyze, git_main_root, is_noise,
                                          session_from_dict, session_to_dict)
from agent_os.onboarding.import_scanner import path_key

from orbital_plugin.core import firstread, paths
from orbital_plugin.core.scan import SOURCES
from orbital_plugin.core.tokens import CHECKPOINT_SECONDS, TokenIndex

logger = logging.getLogger(__name__)


GIT_WORKERS = 8

# Looking again soon (``LiveHistory.look_soon``): after a start or a send,
# a few seconds later (the agent writes its session file only once it has
# started) and again a little later; when the launcher's panel opens, now.
LOOKS_AFTER_LAUNCH = (3.0, 12.0)
LOOK_MERGE_SECONDS = 1.0
LOOKS_MAX = 4


class _Checkpoint:
    """Keeps a long first read when the window closes before it ends. The
    app's scanner writes its cache only once its whole pass is done, and the
    window's process ends with the window (its read threads with it), so a
    window closed during a first read of a long history used to leave
    nothing and the next one started from zero. Here each file the scanner
    parses also goes into the scanner's cache as the entry the scanner itself
    would store, and every ``CHECKPOINT_SECONDS`` that cache is written. The
    pass's own end still writes the exact cache, so a completed read is
    unchanged. The file is stat'ed before it is read, so an entry never
    claims content newer than it has: a file that changes meanwhile is
    parsed again next time."""

    def __init__(self, scanner: HistoryScanner | None = None):
        self.scanner = scanner
        self._saved_at = time.monotonic()
        self._lock = threading.Lock()

    def add(self, path: str, stat, agent: str, parsed) -> None:
        self.put(path, {"mtime_ns": stat.st_mtime_ns, "size": stat.st_size, "agent": agent,
                        "session": session_to_dict(parsed) if parsed else None})

    def put(self, path: str, entry: dict) -> None:
        """The entry the scanner would store for ``path``, into its cache;
        the cache written when the last write is ``CHECKPOINT_SECONDS`` old.
        Called by the scanner's own pass and by a first read's results
        (``core/firstread.py``) as they come, in any order."""
        scanner = self.scanner
        if scanner is None:
            return
        try:
            with self._lock:
                scanner._cache[path] = entry
                if time.monotonic() - self._saved_at >= CHECKPOINT_SECONDS:
                    scanner._save_cache()
                    self._saved_at = time.monotonic()
        except Exception:       # a checkpoint is a bonus: the read goes on without it
            logger.debug("history checkpoint skipped", exc_info=True)


class _CheckpointedSource:
    """One of the app's readers, as the window's scanner reads it: the same
    reader, with each parsed file handed to the checkpoint."""

    def __init__(self, source, checkpoint: _Checkpoint, live=None):
        self._source = source
        self._checkpoint = checkpoint
        self._live = live

    def __getattr__(self, name):
        return getattr(self._source, name)

    def read(self, path: str):
        try:
            st = os.stat(path)
        except OSError:
            st = None
        first = self._live._first if self._live is not None else None
        if first is not None:
            # A first read has this file: its result, not a second read.
            d = first.history_result(path, st)
            if d is not firstread.MISSING:
                return session_from_dict(d) if d else None
        parsed = self._source.read(path)
        if st is not None:
            self._checkpoint.add(path, st, getattr(self._source, "agent", "?"), parsed)
        return parsed


def counted_on_dashboard(sessions) -> list:
    """The sessions as the dashboard's analysis reads them: an Orbital-started
    one is a copy with the flag cleared (shallow; ``analyze`` only reads)."""
    return [dataclasses.replace(s, orbital_started=False) if s.orbital_started else s
            for s in sessions]


def partial_analysis(sessions, env):
    """The dashboard's analysis of the sessions read so far, keeping only what
    no session still to come can change. A session is placed in a project by
    its own folder (the analysis' first pass: its git root, else its
    folder), which no other session changes; the second pass attaches a
    session to a project by the files it touched, which can change as more
    sessions are read (a deeper project becoming one, the shares moving), so
    those sessions are held back until the read is complete. So a project's
    sessions here only ever grow, and are a part of the final ones."""
    from agent_os.onboarding.history import _folder_of
    seen: dict[str, bool] = {}

    def isdir(path: str) -> bool:      # asked many times per folder in one analysis
        got = seen.get(path)
        if got is None:
            got = seen[path] = os.path.isdir(path)
        return got

    analysis = analyze(counted_on_dashboard(sessions), env, isdir=isdir)
    for root, project in analysis.projects.items():
        project.sessions = [s for s in project.sessions if _folder_of(s, env, isdir) == root]
    return analysis


def warm_git_roots(sessions, env) -> None:
    """Fill the app's per-folder ``git_main_root`` cache for the folders
    ``analyze`` will ask about, a few at a time. ``analyze`` asks one folder
    after another, one ``git`` process each; the Orbital-started sessions
    bring many folders the setup's analysis never asked about (about 120 on
    one real machine, 1.9 s in a row). Same function, same cache, so the
    analysis is unchanged."""
    cwds = {os.path.normpath(s.cwd) for s in sessions if s.cwd and not is_noise(s, env)}
    cwds = [c for c in cwds if os.path.isdir(c)]
    if not cwds:
        return
    with ThreadPoolExecutor(max_workers=GIT_WORKERS, thread_name_prefix="git-root") as pool:
        roots = {r for r in pool.map(git_main_root, cwds) if r}
        list(pool.map(git_main_root, sorted(roots)))


class LiveHistory:
    def __init__(self, *, state: str | None = None, home: str | None = None):
        self.home = home or paths.home()
        checkpoint = _Checkpoint()
        self._first: firstread.FirstRead | None = None
        self._started = False
        from orbital_plugin.core.scan import prepare_cache
        prepare_cache(state)
        self.scanner = HistoryScanner(state or paths.state_dir(), home=self.home,
                                      sources=[_CheckpointedSource(s, checkpoint, self)
                                               for s in SOURCES],
                                      on_ready=self._scanned)
        checkpoint.scanner = self.scanner
        self.checkpoint = checkpoint
        self._lock = threading.Lock()
        self._filtered: tuple | None = None   # (base analysis id, hidden, analysis)
        self._dashboard: tuple | None = None  # (base analysis id, hidden, analysis)
        self.token_index = TokenIndex(state or paths.state_dir(), self.home)
        self._tokens: dict | None = None
        self._tokens_thread: threading.Thread | None = None
        self._tokens_ready = threading.Event()
        self._tokens_read_at = 0.0
        self._present: dict[str, bool] = {}   # slug -> on this machine (once per window)
        self._freshen_lock = threading.Lock()
        self._after_refresh: list = []
        self._after_look: list = []
        self._looks: list[float] = []            # monotonic times a look is due
        self._looks_cv = threading.Condition()
        self._looker: threading.Thread | None = None
        self.last_look: dict | None = None

    def start(self) -> None:
        """Start the first read, once: the history scan and the token read,
        with the files the caches do not hold read in processes of their own
        (``core/firstread.py``), unless that is switched off."""
        with self._lock:
            if self._started:
                return
            self._started = True
            first = firstread.FirstRead(self) if firstread.enabled() else None
            self._first = first
            self._tokens_thread = threading.Thread(target=self._read_tokens, args=(first,),
                                                   name="tokens", daemon=True)
            self._tokens_thread.start()
        if first is not None:
            first.begin()           # starts the scanner once its files are planned
        else:
            self.scanner.start()

    def _scanned(self, _scanner) -> None:
        """The scanner's first pass is done. Results a first read put in its
        cache may have left the pass nothing of its own to write: the cache
        is written once more, exactly as the pass left it."""
        first = self._first
        if first is not None and first.workers:
            try:
                with self.checkpoint._lock:
                    self.scanner._save_cache()
            except Exception:
                logger.debug("history cache not written", exc_info=True)
        if first is not None:
            first.release()

    def partial(self):
        """What the first read knows so far (``FirstRead.snapshot``), or None
        when no first read runs."""
        first = self._first
        if first is None or first.failed or not first.started.is_set():
            return None
        return first.snapshot()

    def _read_tokens(self, first=None) -> None:
        try:
            if first is not None:
                first.done.wait()
            if first is not None and not first.failed and first.token_plan is not None:
                result = self.token_index.finish(first.token_plan)
            else:
                result = self.token_index.collect()
        except Exception:
            logger.exception("token read failed")
            result = {}
        with self._lock:
            self._tokens = result
            self._tokens_read_at = time.monotonic()
        self._tokens_ready.set()

    def tokens(self) -> dict | None:
        """Session file -> tokens (None for a session that recorded none);
        None until the first read is done."""
        with self._lock:
            return self._tokens if self._tokens_ready.is_set() else None

    def wait_tokens(self, timeout: float) -> bool:
        self.start()
        return self._tokens_ready.wait(timeout)

    def refresh_tokens(self, max_age: float = 0.0) -> None:
        """Re-read the files that changed, once the first read is done and
        the last one is older than ``max_age`` seconds. Blocking."""
        with self._lock:
            if not self._tokens_ready.is_set() or time.monotonic() - self._tokens_read_at < max_age:
                return
        self._read_tokens()

    def freshen(self, max_age: float) -> bool:
        """Re-read the history and the tokens (only what changed) once the
        first read is done and the last read is older than ``max_age``
        seconds; then call what asked to follow a refresh (``after_refresh``:
        the search index). Blocking, one at a time; True when it ran. A page
        load asks with 20 s, the host between loads with 300 s (``host.py``)."""
        with self._freshen_lock:
            with self._lock:
                if (not self._tokens_ready.is_set() or not self.scanner.is_ready()
                        or time.monotonic() - self._tokens_read_at < max_age):
                    return False
            self.refresh()
            self._read_tokens()
        for fn in list(self._after_refresh):
            try:
                fn()
            except Exception:
                logger.exception("after refresh")
        return True

    def after_refresh(self, fn) -> None:
        """Call ``fn()`` after every ``freshen`` that ran."""
        self._after_refresh.append(fn)

    # -- looking again soon (a send, the launcher's panel opening) -----------

    def after_look(self, fn) -> None:
        """Call ``fn()`` after every look of ``look_soon`` that ran (the
        search index, at once: the launcher's lists are read from it)."""
        self._after_look.append(fn)

    def look_soon(self, delays) -> None:
        """Look at the history again ``delays`` seconds from now (each one a
        look), in the background: never waits, never more than one look at
        a time, looks due within ``LOOK_MERGE_SECONDS`` of one another are
        one, at most ``LOOKS_MAX`` wait. One thread, started here and gone
        once nothing waits: no timer runs while nothing is asked. A look is
        ``look``."""
        now = time.monotonic()
        with self._looks_cv:
            for d in delays:
                due = now + max(0.0, float(d))
                if any(abs(due - t) < LOOK_MERGE_SECONDS for t in self._looks):
                    continue
                if len(self._looks) >= LOOKS_MAX:
                    break
                self._looks.append(due)
            self._looks.sort()
            if self._looker is None or not self._looker.is_alive():
                self._looker = threading.Thread(target=self._look_loop, name="look-soon",
                                                daemon=True)
                self._looker.start()
            self._looks_cv.notify()

    def _look_loop(self) -> None:
        while True:
            with self._looks_cv:
                while self._looks and self._looks[0] > time.monotonic():
                    self._looks_cv.wait(self._looks[0] - time.monotonic())
                if not self._looks:
                    self._looker = None
                    return
                now = time.monotonic()
                self._looks = [t for t in self._looks if t > now + LOOK_MERGE_SECONDS]
            try:
                self.look()
            except Exception:
                logger.exception("look failed")

    def look(self) -> bool:
        """Re-read what changed in the history now (the scanner's
        incremental pass; not the tokens), then call what follows a look
        (``after_look``). Blocking; one at a time with ``freshen``; False
        before the first read is done."""
        with self._freshen_lock:
            if not self.scanner.is_ready():
                return False
            started = time.monotonic()
            self.refresh()
            self.last_look = {"seconds": round(time.monotonic() - started, 3)}
        for fn in list(self._after_look):
            try:
                fn()
            except Exception:
                logger.exception("after look")
        return True

    def status(self) -> dict:
        self.start()
        return self.scanner.status()

    def refresh(self) -> None:
        """Re-read what changed since the last pass (a no-op until the first
        scan is done)."""
        self.scanner.refresh()

    def ready(self) -> bool:
        return self.scanner.is_ready()

    def present(self, slugs) -> list[str]:
        """Of ``slugs``, in order, the agents on this machine as setup finds
        them (``AgentAdapter.installed``: a store with sessions, or the
        command found), looked up once per window; an agent with a session in
        the history already read needs no look."""
        from orbital_plugin.core import agents
        have = {s.agent for s in self.scanner.sessions()}
        out = []
        for slug in slugs:
            with self._lock:
                known = slug in have or self._present.get(slug)
            if known is None:
                a = agents.get(slug)
                known = a is not None and a.installed(self.home)
                with self._lock:
                    self._present[slug] = known
            if known:
                out.append(slug)
        return out

    def forget_present(self) -> None:
        """The next ``present`` looks again at the agents it looked up (one
        installed or removed since: the launcher's panel opening, its fresh
        read of the agents)."""
        with self._lock:
            self._present.clear()

    def wait(self, timeout: float) -> bool:
        self.start()
        first, until = self._first, time.monotonic() + timeout
        if first is not None and not first.started.wait(timeout):
            return False
        return self.scanner.wait(max(0.0, until - time.monotonic()))

    def analysis(self, hidden=()):
        """The app's analysis of every session except the hidden agents'; None
        until the first scan is done."""
        base = self.scanner.analysis()
        hidden = tuple(sorted(set(hidden)))
        if base is None or not hidden:
            return base
        with self._lock:
            if self._filtered and self._filtered[0] == id(base) and self._filtered[1] == hidden:
                return self._filtered[2]
        sessions = [s for s in self.scanner.sessions() if s.agent not in hidden]
        result = analyze(sessions, self.scanner.env())
        with self._lock:
            self._filtered = (id(base), hidden, result)
        return result

    def dashboard_analysis(self, hidden=()):
        """The app's analysis as the dashboard counts: the hidden agents'
        sessions left out, Orbital-started sessions kept (module docstring).
        None until the first scan is done; recomputed after a refresh."""
        base = self.scanner.analysis()
        if base is None:
            return None
        hidden = tuple(sorted(set(hidden)))
        with self._lock:
            if self._dashboard and self._dashboard[0] == id(base) and self._dashboard[1] == hidden:
                return self._dashboard[2]
        sessions = counted_on_dashboard(
            [s for s in self.scanner.sessions() if s.agent not in hidden])
        env = self.scanner.env()
        warm_git_roots(sessions, env)
        result = analyze(sessions, env)
        with self._lock:
            self._dashboard = (id(base), hidden, result)
        return result

    def notes(self) -> list:
        return self.scanner.notes()


def folder_members(analysis, folder: str) -> list[dict]:
    """Sessions placed in ``folder`` that its own folder match would miss
    (worktrees, sessions attached by the files they touched), stored with
    the project so the app's session list includes them. The app's
    ``_folder_members`` (agent_os/api/routes/onboarding.py), which lives in a
    route module the plugin does not lift."""
    if analysis is None:
        return []
    want = path_key(folder)
    for root, project in analysis.projects.items():
        if path_key(root) == want:
            return [{"agent": s.agent, "native_id": s.native_id} for s in project.sessions
                    if not s.cwd or path_key(s.cwd) != want]
    return []
