# SPDX-License-Identifier: GPL-3.0-or-later
"""The window's first read, made short and shown while it runs.

When the window opens, every session file the caches do not hold is read
twice: once by the app's history scanner (what each session is, where it was
worked) and once by the token reader (what it cost). On one real machine
that was about 20 seconds in one Python process, which uses one core.

Here the files to read are handed to a few processes of their own
(``core/readworker.py``, at most ``MAX_WORKERS``, fewer than the cores), each
running the same readers on its share, and each result comes back to the
window's process as it is read:

* the history scanner still runs its own pass, unchanged. A file it reaches
  is either already in its cache (the result came back first and was put
  there, as the checkpoint does) or it waits for that file's result instead
  of reading it a second time; a file changed meanwhile, or one this read
  does not know, it reads itself. So what it ends with is what it would
  have read alone;
* the token reader takes each file's figures as they come (``TokenIndex.put``)
  and ends exactly as its own pass does (``TokenIndex.finish``);
* what is known so far (``snapshot``) is what the front page draws while
  the read runs: the sessions read (and the ones the caches held), and the
  tokens as far as they are certain, so no figure shown is later lowered.

The order the files are read in is the picture's: the history first, oldest
session first, so projects appear in the order they began; then the tokens,
each folder of sessions read at the same pace as the others (a share of its
bytes at a time), so every project's figure grows toward its own at once
rather than one after another.

Nothing keeps running after the window closes: a reading process ends when
its input closes, and the window's process ending closes it. The caches are
written as before, every ``CHECKPOINT_SECONDS`` while reading and exactly
once a pass ends, so a window closed mid-read leaves what was read.
"""

from __future__ import annotations

import collections
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import zlib

from agent_os.onboarding.history import git_main_root, is_noise, session_from_dict

logger = logging.getLogger(__name__)

# At most this many reading processes, and never more than the cores less two
# (the window and the agents working on this machine keep theirs).
MAX_WORKERS = 8
# One process per this many bytes to read, so a launch with caches that has
# a few changed files does not start eight processes for them.
BYTES_PER_WORKER = 48 * 1024 * 1024
# Folders whose git root is looked up while sessions come in, at a time (the
# app's analysis asks them one after another).
GIT_THREADS = 8
# A launch with nothing to read waits at most this long for them.
GIT_WAIT_SECONDS = 5.0
# Files handed to a reading process before its first answer is taken.
AHEAD = 3
DISABLE_ENV = "ORBITAL_PLUGIN_FIRST_READ_INLINE"

MISSING = object()


def enabled() -> bool:
    return not os.environ.get(DISABLE_ENV)


# A reading process: ``readworker``'s loop under ``worker_trail``.
WORKER_CODE = "from orbital_plugin.core.firstread import worker; worker()"


def worker_trail() -> None:
    """In a reading process, whose error stream is the host's (its trail,
    ``host.log``): its log records and its own end written as the host's
    trail writes them (``trail.py``: warnings from Orbit's code, only errors
    from the app's readers, whose warnings can quote a session's line;
    words cut short; an error with its traceback), never as Python's bare
    last-resort lines."""
    from orbital_plugin import trail
    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(logging.WARNING)
    handler.addFilter(trail._Quiet())
    handler.setFormatter(trail._Formatter(trail.FORMAT))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    log = logging.getLogger("orbital_plugin.readworker")

    def uncaught(t, value, tb):
        if issubclass(t, KeyboardInterrupt):
            return
        log.critical("a reading process ended on an error", exc_info=(t, value, tb))

    sys.excepthook = uncaught


def worker() -> None:
    """``WORKER_CODE``: ``readworker.main`` with ``worker_trail``."""
    worker_trail()
    from orbital_plugin.core.readworker import main
    sys.exit(main())


def workers_for(n_files: int, n_bytes: int) -> int:
    if n_files <= 0:
        return 0
    cores = os.cpu_count() or 2
    return max(1, min(MAX_WORKERS, cores - 2, n_files, 1 + n_bytes // BYTES_PER_WORKER))


def _born(st) -> float:
    """When a session file began: when it was made, or when it was last
    written if that is earlier (a copied file keeps its times)."""
    made = getattr(st, "st_birthtime", None)
    return min(made, st.st_mtime) if made else st.st_mtime


def _spread(path: str) -> int:
    return zlib.crc32(path.encode("utf-8", "surrogateescape"))


def token_order(stale: list[tuple], keys: dict[str, str | None]) -> list[tuple]:
    """The token files in the order that grows every folder at the same pace:
    each folder's files (the reader's ``group``; one group per agent without
    it) in their reader's order (``order_key``, oldest first; else spread),
    the folders interleaved by the share of their bytes read."""
    groups: dict[tuple, list[tuple]] = collections.defaultdict(list)
    for item in stale:
        agent, reader, path, parent, _st = item
        group = getattr(reader, "group", None)
        groups[(agent, group(path, parent) if group else "")].append(item)
    placed = []
    for g, items in groups.items():
        if any(getattr(it[1], "order_key", None) for it in items[:1]):
            items.sort(key=lambda it: (keys.get(it[2]) or "~", it[2]))
        else:
            items.sort(key=lambda it: (_spread(it[2]), it[2]))
        total = sum(max(1, it[4].st_size) for it in items) or 1
        done = 0
        for it in items:
            size = max(1, it[4].st_size)
            placed.append(((done + size / 2) / total, _spread(g[1] + g[0]), it))
            done += size
    placed.sort(key=lambda x: (x[0], x[1]))
    return [it for _f, _s, it in placed]


# --------------------------------------------------------------------------
# The reading processes
# --------------------------------------------------------------------------


class Pool:
    """``n`` reading processes fed from one queue; ``on_result(task, ok,
    result)`` is called from the pool's threads as results come back. A
    process that cannot start or dies hands its task, and the ones after it,
    to ``local`` (read in this process)."""

    def __init__(self, n: int, on_result, local):
        self._on_result = on_result
        self._local = local
        self._q: collections.deque = collections.deque()
        self._cv = threading.Condition()
        self._closed = False
        self._threads = []
        self.procs: list[subprocess.Popen] = []
        for i in range(n):
            t = threading.Thread(target=self._serve, name=f"first-read-{i}", daemon=True)
            self._threads.append(t)
            t.start()

    def submit(self, tasks) -> None:
        with self._cv:
            self._q.extend(tasks)
            self._cv.notify_all()

    def close(self) -> None:
        """No more tasks: each process ends once the queue is empty."""
        with self._cv:
            self._closed = True
            self._cv.notify_all()

    def _take(self, wait: bool = True):
        with self._cv:
            while wait and not self._q and not self._closed:
                self._cv.wait()
            return self._q.popleft() if self._q else None

    def _spawn(self):
        """A reading process (``worker``) on this process's error stream: in
        the host, its trail (``host.log``), so one that crashes leaves its
        traceback there."""
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        p = subprocess.Popen([sys.executable, "-c", WORKER_CODE],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=None, env=env, close_fds=True,
                             encoding="utf-8", errors="strict")
        with self._cv:
            self.procs.append(p)
        return p

    def _serve(self) -> None:
        """One process: ``AHEAD`` tasks sent before the first answer is read,
        so it never waits for this process between files."""
        try:
            proc = self._spawn()
        except (OSError, ValueError):
            logger.warning("first read: a reading process did not start", exc_info=True)
            proc = None
        sent: collections.deque = collections.deque()
        try:
            while True:
                while proc is not None and len(sent) < AHEAD:
                    task = self._take(wait=not sent)
                    if task is None:
                        break
                    sent.append(task)
                    try:
                        proc.stdin.write(json.dumps([task.id, task.kind, task.agent, task.path],
                                                    ensure_ascii=False) + "\n")
                        proc.stdin.flush()
                    except (OSError, ValueError):
                        proc = self._lost(proc)
                if proc is None:
                    # no process: what was sent, then the rest, read here
                    while sent:
                        self._give(sent.popleft(), None, None)
                    task = self._take()
                    if task is None:
                        return
                    self._give(task, None, None)
                    continue
                if not sent:
                    return
                task = sent[0]
                try:
                    tid, ok, result = json.loads(proc.stdout.readline())
                    if tid != task.id:
                        raise ValueError("out of step")
                except (OSError, ValueError, TypeError):
                    proc = self._lost(proc)
                    continue
                sent.popleft()
                self._give(task, ok, result)
        finally:
            if proc is not None:
                self._end(proc)

    def _lost(self, proc):
        logger.warning("first read: a reading process stopped", exc_info=True)
        self._end(proc)
        return None

    def _give(self, task, ok, result) -> None:
        if ok is None:
            ok, result = self._local(task)
        try:
            self._on_result(task, ok, result)
        except Exception:
            logger.exception("first read: a result was not taken")

    @staticmethod
    def _end(proc) -> None:
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


class Task:
    __slots__ = ("id", "kind", "agent", "path", "st", "extra")

    def __init__(self, tid, kind, agent, path, st, extra=None):
        self.id, self.kind, self.agent, self.path, self.st, self.extra = \
            tid, kind, agent, path, st, extra


# --------------------------------------------------------------------------
# The read
# --------------------------------------------------------------------------


class FirstRead:
    """One window's first read (``LiveHistory.start``). ``started`` is set
    once the plan is made and the history scanner runs; ``done`` once every
    file is read (or the read gave up, ``failed``)."""

    def __init__(self, live):
        self.live = live
        self.started = threading.Event()
        self.done = threading.Event()
        self.failed = False
        self.seconds: float | None = None
        self.workers = 0
        self._lock = threading.Lock()
        self._waits: dict[str, threading.Event] = {}
        self._results: dict[str, tuple] = {}         # history path -> (stat, session dict)
        self.sessions: dict[str, object] = {}        # path -> HistorySession, known so far
        self.version = 0
        self.token_plan = None
        self._keys: dict[str, str | None] = {}
        self._keys_wanted = 0
        self._token_tasks: list[tuple] = []
        self._tokens_sent = False
        self._tid = 0
        self._all_done = threading.Event()
        self._left = 0
        self._bytes = {"h": [0, 0], "t": [0, 0]}     # read, to read
        self._git_q: queue.Queue = queue.Queue()
        self._git_seen: set[str] = set()
        self._git_threads: list[threading.Thread] = []
        self._memo: tuple | None = None
        self.pool: Pool | None = None

    def begin(self) -> None:
        threading.Thread(target=self._run, name="first-read", daemon=True).start()

    # -- what the window's own readers ask ----------------------------------

    def history_result(self, path: str, st) -> object:
        """The session dict read for ``path`` (waiting for it), or MISSING
        when this read does not have it for the file as it is now."""
        with self._lock:
            ev = self._waits.get(path)
        if ev is None:
            return MISSING
        ev.wait()
        with self._lock:
            got = self._results.get(path)
        if got is None or st is None:
            return MISSING
        st0, d = got
        if (st0.st_mtime_ns, st0.st_size) != (st.st_mtime_ns, st.st_size):
            return MISSING
        return d

    def release(self) -> None:
        """The scanner's pass is over: the sessions it took are its own now.
        A later pass reads changed files itself (``history_result`` then has
        nothing for them)."""
        with self._lock:
            self._results.clear()

    def snapshot(self):
        """``(version, sessions, tokens, progress)``: what is known so far.
        Tokens are as far as they are certain (``TokenIndex.partial``)."""
        with self._lock:
            version = self.version
            if self._memo and self._memo[0] == version:
                return self._memo
            sessions = list(self.sessions.values())
            keys = dict(self._keys)
            prog = {k: (round(r / t, 4) if t else 1.0) for k, (r, t) in self._bytes.items()}
        plan = self.token_plan
        tokens = self.live.token_index.partial(plan, keys) if plan is not None else {}
        memo = (version, sessions, tokens, prog)
        with self._lock:
            self._memo = memo
        return memo

    # -- the pass -----------------------------------------------------------

    def _run(self) -> None:
        started = time.monotonic()
        try:
            self._plan_and_read()
        except Exception:
            logger.exception("first read failed; the readers read on their own")
            self.failed = True
        finally:
            if not self.started.is_set():
                self.started.set()
                self.live.scanner.start()
            with self._lock:
                for ev in self._waits.values():
                    ev.set()
            self.seconds = time.monotonic() - started
            self.done.set()
            for _ in self._git_threads:
                self._git_q.put(None)
            if self.pool is not None:
                self.pool.close()
            logger.info("first read: %s files in %.2fs on %d processes",
                        self._bytes, self.seconds or 0, self.workers)

    def _plan_and_read(self) -> None:
        live = self.live
        scanner = live.scanner
        home = scanner.home()
        # The scanner's cache, loaded before its pass starts (its own load is
        # skipped once loaded), so a result can be put into it as it comes.
        scanner._cache = scanner._load_cache()
        scanner._cache_loaded = True
        cache = scanner._cache
        tasks: list[Task] = []
        tid = 0
        for wrapper in scanner.sources():
            src = getattr(wrapper, "_source", wrapper)
            agent = getattr(src, "agent", "?")
            try:
                files = src.session_files(home)
            except Exception:
                continue        # the scanner logs it on its own pass
            for path in files:
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                e = cache.get(path)
                if (e is not None and e.get("mtime_ns") == st.st_mtime_ns
                        and e.get("size") == st.st_size and e.get("agent") == agent):
                    if e.get("session"):
                        s = session_from_dict(e["session"])
                        if s is not None:
                            self.sessions[path] = s
                    continue
                tid += 1
                tasks.append(Task(tid, "h", agent, path, st, wrapper))
        tasks.sort(key=lambda t: (_born(t.st), t.path))
        for t in tasks:
            self._waits[t.path] = threading.Event()
        self._bytes["h"][1] = sum(t.st.st_size for t in tasks)

        plan = live.token_index.plan()
        self.token_plan = plan
        keyed = []
        for agent, reader, path, parent, st in plan.stale:
            if getattr(reader, "order_key", None):
                tid += 1
                keyed.append(Task(tid, "k", agent, path, st, reader))
        self._keys_wanted = len(keyed)
        self._token_tasks = list(plan.stale)
        self._bytes["t"][1] = sum(st.st_size for *_x, st in plan.stale)
        self._tid = tid
        self._left = len(tasks) + len(plan.stale) + len(keyed)

        for s in list(self.sessions.values()):
            self._warm_git(s)
        if not tasks:
            # no session to read (a launch with caches): the folders' git roots first, a few
            # at a time, so the scanner's analysis that follows finds them all answered
            until = time.monotonic() + GIT_WAIT_SECONDS
            while self._git_q.unfinished_tasks and time.monotonic() < until:
                time.sleep(0.01)
        self.started.set()
        scanner.start()
        if not self._left:
            return
        self.workers = workers_for(len(tasks) + len(plan.stale),
                                   self._bytes["h"][1] + self._bytes["t"][1])
        self.pool = Pool(self.workers, self._on_result, self._local)
        self.pool.submit(keyed + tasks)
        if not keyed:
            self._tokens_sent = True
            self._submit_tokens()
        self._all_done.wait()

    def _submit_tokens(self) -> None:
        tasks = []
        for agent, reader, path, parent, st in token_order(self._token_tasks, self._keys):
            self._tid += 1
            tasks.append(Task(self._tid, "t", agent, path, st, (reader, parent)))
        self.pool.submit(tasks)

    def _local(self, task: Task):
        """A file read in this process (its reading process is gone)."""
        try:
            if task.kind == "h":
                from agent_os.onboarding.history import session_to_dict
                parsed = task.extra._source.read(task.path) if hasattr(task.extra, "_source") \
                    else task.extra.read(task.path)
                return True, session_to_dict(parsed) if parsed else None
            if task.kind == "t":
                return True, task.extra[0].read(task.path)
            return True, task.extra.order_key(task.path)
        except Exception:
            return False, None

    def _on_result(self, task: Task, ok, result) -> None:
        if task.kind == "k":
            with self._lock:
                self._keys[task.path] = result if ok else None
                send = len(self._keys) >= self._keys_wanted and not self._tokens_sent
                if send:
                    self._tokens_sent = True
            if send:
                self._submit_tokens()
        elif task.kind == "h":
            d = result if ok else None      # a reader that raised: no session, as the scanner
            entry = {"mtime_ns": task.st.st_mtime_ns, "size": task.st.st_size,
                     "agent": task.agent, "session": d}
            self.live.checkpoint.put(task.path, entry)
            s = session_from_dict(d) if d else None
            with self._lock:
                self._results[task.path] = (task.st, d)
                if s is not None:
                    self.sessions[task.path] = s
                self._bytes["h"][0] += task.st.st_size
                self.version += 1
                ev = self._waits.get(task.path)
            if ev is not None:
                ev.set()
            if s is not None:
                self._warm_git(s)
        else:
            reader, parent = task.extra
            data = result if ok and isinstance(result, dict) else {}
            ti = self.live.token_index
            ti.put(self.token_plan, task.path, ti.entry(task.agent, reader, task.path, parent,
                                                       task.st, data))
            with self._lock:
                self._bytes["t"][0] += task.st.st_size
                self.version += 1
        with self._lock:
            self._left -= 1
            last = self._left <= 0
        if last:
            self._all_done.set()

    # -- git roots, while sessions come in ------------------------------------

    def _warm_git(self, s) -> None:
        """The app's analysis asks each session folder's git root, one
        ``git`` process after another; asked here as sessions come in, a few
        at a time, into the same cache, its answers are ready when it runs."""
        if not s.cwd:
            return
        cwd = os.path.normpath(s.cwd)
        with self._lock:
            if cwd in self._git_seen:
                return
            self._git_seen.add(cwd)
            if len(self._git_threads) < GIT_THREADS:
                t = threading.Thread(target=self._git_loop, name="first-read-git", daemon=True)
                self._git_threads.append(t)
                t.start()
        self._git_q.put(s)

    def _git_loop(self) -> None:
        env = self.live.scanner.env()
        while True:
            s = self._git_q.get()
            if s is None:
                self._git_q.task_done()
                return
            try:
                if s.orbital_started:
                    import dataclasses
                    s = dataclasses.replace(s, orbital_started=False)
                if is_noise(s, env):
                    continue
                cwd = os.path.normpath(s.cwd)
                if os.path.isdir(cwd):
                    root = git_main_root(cwd)
                    if root:
                        git_main_root(root)
            except Exception:
                logger.debug("first read: git root skipped", exc_info=True)
            finally:
                self._git_q.task_done()
