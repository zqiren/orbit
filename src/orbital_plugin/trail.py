# SPDX-License-Identifier: GPL-3.0-or-later
"""The trail: what went wrong in Orbit's long-lived processes, in a file.

The host (``orbit serve``) writes ``host.log`` and the launcher (``orbit
launcher``) ``launcher.log``, in the state folder. Each line has the time,
the process and its thread; an error has its traceback. Everything those
processes would write to their error stream lands there too (a request
handler's traceback, a thread that died, an exception PyObjC turned into an
Objective-C one, a crash's own report), so nothing that goes wrong vanishes
into ``/dev/null`` (a LaunchAgent's, a detached start's).

* **Bounded**: ``MAX_BYTES`` per file and one older file (``host.log.1``),
  so at most 2 MiB per process; the older file is replaced, never kept.
* **No session text**: it holds where things went wrong (files, lines,
  routes without their query), never what was read: each line is cut to
  ``LINE_CHARS`` and an exception's own words to ``WORDS_CHARS``.
* **Warnings and errors only**, and from the lifted app's readers (``agent_os``,
  which warn once per unreadable file) errors only.
* **Never in the way**: a trail that cannot be written (a read-only folder,
  a full disk) is skipped; nothing here raises into the process it serves.

Only ``cli.py``'s ``serve`` and ``launcher`` start it; tests and the agent
side never do.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import threading
import traceback

MAX_BYTES = 1 << 20
BACKUPS = 1
LINE_CHARS = 600
WORDS_CHARS = 240
FORMAT = "%(asctime)s %(levelname)s [%(process)d %(threadName)s] %(name)s: %(message)s"

_local = threading.local()


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + "…"


class _Formatter(logging.Formatter):
    """The record's time and place; an exception as its traceback (code and
    lines only) and its type with its words cut short."""

    def format(self, record: logging.LogRecord) -> str:
        record.message = _cut(record.getMessage(), LINE_CHARS)
        record.asctime = self.formatTime(record)
        out = self.formatMessage(record)
        if record.exc_info and record.exc_info[1] is not None:
            out += "\n" + self.formatException(record.exc_info)
        return out

    def formatException(self, ei) -> str:
        _t, value, _tb = ei
        lines, seen = [], set()
        while value is not None and id(value) not in seen:
            seen.add(id(value))
            part = "".join(traceback.format_tb(value.__traceback__)).rstrip("\n").splitlines()
            part.append(f"{type(value).__module__}.{type(value).__qualname__}: "
                        f"{_cut(str(value), WORDS_CHARS)}")
            lines[:0] = [_cut(x, LINE_CHARS) for x in part]
            cause = value.__cause__ or (None if value.__suppress_context__ else value.__context__)
            if cause is not None:
                lines[:0] = ["(caused by)" if value.__cause__ else "(while handling)"]
            value = cause
        return "\n".join(lines)


class _Quiet(logging.Filter):
    """Warnings from Orbit's own code; from anything else (the lifted app's
    readers), errors only."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.ERROR or record.name.startswith(("orbital_plugin", "stderr"))


class _File(logging.handlers.RotatingFileHandler):
    """The trail's file; with ``own_stderr`` the process's error stream (fd
    2) is pointed at it again after each roll, so what the C side writes
    (a crash's report, the system's logging) follows."""

    def __init__(self, path: str, own_stderr: bool):
        super().__init__(path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
        self.own_stderr = own_stderr

    def doRollover(self) -> None:
        super().doRollover()
        self._take_stderr()

    def _take_stderr(self) -> None:
        if self.own_stderr and self.stream is not None:
            try:
                self.stream.flush()
                os.dup2(self.stream.fileno(), 2)
            except OSError:
                pass

    def handleError(self, record) -> None:
        pass                 # a full disk or a removed folder: the trail is skipped


class _Stamped:
    """The process's ``sys.stderr``: each line written becomes a record of
    the trail (logger ``stderr``), so a traceback printed by the server or
    by PyObjC has the time and the thread like the rest."""

    def __init__(self, raw):
        self._raw = raw
        self._log = logging.getLogger("stderr")
        self.encoding = getattr(raw, "encoding", "utf-8")

    def write(self, s) -> int:
        if not isinstance(s, str):
            s = str(s)
        if getattr(_local, "busy", False):
            try:
                self._raw.write(s)     # written while a record was being written
            except Exception:
                pass
            return len(s)
        _local.busy = True
        try:
            # each thread's own unfinished line, so two threads' lines never mix
            buf = getattr(_local, "buf", "") + s
            while "\n" in buf:
                line, buf = buf.split("\n", 1)
                if line.strip():
                    self._log.error("%s", line)
            _local.buf = buf[-LINE_CHARS * 4:]
        except Exception:
            pass
        finally:
            _local.busy = False
        return len(s)

    def flush(self) -> None:
        if getattr(_local, "buf", "").strip():
            self.write("\n")

    @property
    def buffer(self):
        return self._raw.buffer          # bytes go to the file as they are

    def isatty(self) -> bool:
        return False

    def fileno(self) -> int:
        return 2

    def writable(self) -> bool:
        return True


def _hooks() -> None:
    log = logging.getLogger("orbital_plugin.trail")

    def uncaught(t, value, tb):
        if issubclass(t, KeyboardInterrupt):
            return sys.__excepthook__(t, value, tb)
        # the process's own end, or PyObjC reporting one AppKit drops
        log.critical("an error nobody caught", exc_info=(t, value, tb))

    def thread_died(args):
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread is not None else "?"
        log.error("thread %s ended on an error", name,
                  exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = uncaught
    threading.excepthook = thread_died


def start(name: str, state: str | None = None, *, own_stderr: bool | None = None) -> str | None:
    """Start the trail of the process ``name`` (``host``, ``launcher``) in
    ``<state>/<name>.log``: the root logger's only handler, the uncaught
    exceptions of the process and its threads, and (``own_stderr``, default:
    when the error stream is not a terminal) the error stream itself. The
    file's path, or None when it cannot be written (nothing changes then)."""
    from orbital_plugin.core import paths
    state = state or paths.state_dir()
    path = os.path.join(state, f"{name}.log")
    if own_stderr is None:
        try:
            own_stderr = not os.isatty(2)
        except OSError:
            own_stderr = False
    try:
        os.makedirs(state, exist_ok=True)
        handler = _File(path, own_stderr)
    except OSError:
        return None
    handler.setFormatter(_Formatter(FORMAT))
    handler.addFilter(_Quiet())
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    logging.raiseExceptions = False
    _hooks()
    if own_stderr:
        handler._take_stderr()
        sys.stderr = _Stamped(sys.__stderr__)
    return path
