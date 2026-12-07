# SPDX-License-Identifier: GPL-3.0-or-later
"""What MiniMax Code's own records and process say, for the plug-in side
(``minimax_code.py``). Standard library only; nothing here ever raises.

* **The agent process.** Hooks and tool servers are started by the
  ``mcode`` process itself, whose process title is ``minimax-code`` (seen in
  the interactive screen, ``mcode exec`` and ``mcode acp``, 0.6.8). A hook
  runs under a shell; the tool server directly.
* **The session a process runs** is in MiniMax's runtime database,
  ``<data>/v2/sqlite/runtime-state.sqlite``: each turn's ingress row names
  the process that claimed it (``input_metadata_json`` →
  ``pluginHookSession.ownership.claimId`` = ``turn-lease:<pid>:…``), and
  the session's row its ``workspaceDir``. This is MiniMax's internal format
  (seen on 0.6.8, in sessions the owner ran from 2026-10-11 to 2026-11-22
  and in new ones): when it is absent or shaped otherwise, the answer is
  the agent process's own working folder (the interactive screen's folder).
  The database is never opened in place: it and its write-ahead log are
  copied to a temporary folder and the copy is read.
* **Turns of the protocol mode** (``mcode acp``, which the Orbital app
  drives) are named by a bare UUID; the interactive screen and ``mcode
  exec`` name theirs ``turn_<time>_<random>`` (seen live).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

PROCESS_TITLE = "minimax-code"
DB = os.path.join("v2", "sqlite", "runtime-state.sqlite")
LEASE = "turn-lease:{pid}:"
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def protocol_turn(turn_id) -> bool:
    """Whether a hook's ``prompt_id`` is a turn of ``mcode acp``."""
    return isinstance(turn_id, str) and _UUID.fullmatch(turn_id) is not None


# --------------------------------------------------------------------------
# The agent process
# --------------------------------------------------------------------------


def _ps(pid: int) -> tuple[int, str] | None:
    try:
        out = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True,
                             text=True, timeout=2).stdout.strip()
        ppid, comm = out.split(None, 1)
        return int(ppid), comm.strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def agent_pid(start: int | None = None, depth: int = 4) -> int | None:
    """The ``minimax-code`` process this process runs under: the parent, or
    an ancestor a few levels up (a hook runs under a shell)."""
    pid = os.getppid() if start is None else start
    for _ in range(depth):
        if pid <= 1:
            return None
        got = _ps(pid)
        if got is None:
            return None
        ppid, comm = got
        if os.path.basename(comm) == PROCESS_TITLE:
            return pid
        pid = ppid
    return None


def process_cwd(pid: int) -> str | None:
    """A process's working folder (Linux ``/proc``, else ``lsof``)."""
    try:
        if os.path.isdir(f"/proc/{pid}"):
            return os.readlink(f"/proc/{pid}/cwd")
        out = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
                             capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        if line.startswith("n") and os.path.isabs(line[1:]):
            return line[1:]
    return None


def process_environment(pid: int) -> dict | None:
    """Another process's environment, as it was started (the same user's
    process): Linux ``/proc/<pid>/environ``, macOS ``KERN_PROCARGS2``."""
    try:
        if os.path.isfile(f"/proc/{pid}/environ"):
            with open(f"/proc/{pid}/environ", "rb") as fh:
                parts = fh.read().split(b"\0")
            return _env_from(parts)
        # Elsewhere (macOS) the kernel's argument area; a system without
        # it fails the call and gets None.
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        mib = (ctypes.c_int * 3)(1, 49, pid)        # CTL_KERN, KERN_PROCARGS2
        size = ctypes.c_size_t(0)
        if libc.sysctl(mib, 3, None, ctypes.byref(size), None, 0) != 0 or not size.value:
            return None
        buf = ctypes.create_string_buffer(size.value)
        if libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0) != 0:
            return None
        # argc, the executable path, then the arguments and the environment,
        # each NUL-terminated. MiniMax writes its process title over its
        # arguments (they read as ``minimax-code`` and blanks), so the
        # environment is every ``NAME=value`` after the path.
        rest = buf.raw[4:size.value]
        exe_end = rest.find(b"\0")
        return _env_from(p for p in rest[exe_end:].split(b"\0") if p)
    except Exception:
        return None


_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _env_from(parts) -> dict:
    out = {}
    for p in parts:
        k, sep, v = p.decode("utf-8", "replace").partition("=")
        if sep and _ENV_NAME.fullmatch(k):
            out.setdefault(k, v)
    return out


def agent_environment() -> dict | None:
    pid = agent_pid()
    return process_environment(pid) if pid else None


# --------------------------------------------------------------------------
# The runtime database, read from a copy
# --------------------------------------------------------------------------


def _read(data_dir: str | None, query):
    """``query(connection)`` on a copy of the database; None when there is
    none or anything fails."""
    if not data_dir:
        return None
    src = os.path.join(data_dir, DB)
    if not os.path.isfile(src):
        return None
    tmp = tempfile.mkdtemp(prefix="orbit-mm-")
    try:
        import sqlite3
        dst = os.path.join(tmp, "db")
        shutil.copyfile(src, dst)
        if os.path.isfile(src + "-wal"):
            shutil.copyfile(src + "-wal", dst + "-wal")
        con = sqlite3.connect(dst, timeout=0.5)
        try:
            return query(con)
        finally:
            con.close()
    except Exception:
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _claimed(con, pid: int):
    """``(session_id, status)`` of the turns process ``pid`` claimed, newest first."""
    rows = con.execute(
        "SELECT session_id, status, input_metadata_json FROM local_runtime_turn_ingress "
        "WHERE input_metadata_json LIKE ? ORDER BY accepted_at_ms DESC LIMIT 50",
        (f"%{LEASE.format(pid=pid)}%",)).fetchall()
    out = []
    for sid, status, meta in rows:
        try:
            claim = json.loads(meta)["pluginHookSession"]["ownership"]["claimId"]
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(claim, str) and claim.startswith(LEASE.format(pid=pid)):
            out.append((sid, status))
    return out


def _session_of(con, pid: int):
    """``(session id, workspace)`` of the turn ``pid`` runs now, else of the
    last one it ran."""
    claimed = _claimed(con, pid)
    if not claimed:
        return None
    sid = next((s for s, st in claimed if st == "accepted"), claimed[0][0])
    row = con.execute("SELECT record_json FROM local_runtime_sessions WHERE session_id = ?",
                      (sid,)).fetchone()
    ws = None
    if row:
        try:
            ws = json.loads(row[0]).get("workspaceDir")
        except (ValueError, AttributeError):
            ws = None
    return sid, ws if isinstance(ws, str) and os.path.isabs(ws) else None


def _lookup(data_dir: str | None):
    """``(pid, (session id, workspace) or None)`` for the agent process this
    tool server runs under. Never waits: MiniMax lists the tools once, at
    once (``mcode exec`` records its turn ~0.2 s after it starts the server,
    and a tool list that comes later is left out of the run; seen live)."""
    pid = agent_pid()
    if pid is None:
        return None, None
    return pid, _read(data_dir, lambda con: _session_of(con, pid))


def session_folder(data_dir: str | None) -> str | None:
    """The folder of the session the agent process runs (its turn record),
    else the agent process's own working folder; None when neither is known."""
    try:
        pid, got = _lookup(data_dir)
        if pid is None:
            return None
        if got and got[1]:
            return got[1]
        return process_cwd(pid)
    except Exception:
        return None


def session_id(data_dir: str | None) -> str | None:
    try:
        pid = agent_pid()
        got = _read(data_dir, lambda con: _session_of(con, pid)) if pid else None
        return got[0] if got else None
    except Exception:
        return None


def disabled_roots(data_dir: str | None) -> set[str] | None:
    """The plugin folders MiniMax records as switched off
    (``local_runtime_plugin_local_disabled``). Empty when it has no database
    yet; None when it cannot be read."""
    if not data_dir or not os.path.isfile(os.path.join(data_dir, DB)):
        return set()
    rows = _read(data_dir, lambda con: con.execute(
        "SELECT canonical_root FROM local_runtime_plugin_local_disabled").fetchall())
    if rows is None:
        return None
    return {os.path.realpath(r[0]) for r in rows if isinstance(r[0], str)}


# --------------------------------------------------------------------------
# ``python -m orbital_plugin.core.agents.minimax_runtime copy SRC DEST``:
# the install's copy step (``MiniMaxCode.install_commands``)
# --------------------------------------------------------------------------


def copy_package(source: str, dest: str) -> int:
    """Replace ``dest`` with a copy of ``source`` (written beside it, then
    moved in)."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    # Written outside the plugins folder MiniMax watches, then moved in.
    tmp = os.path.join(os.path.dirname(os.path.dirname(dest)), f".orbit-install-{os.getpid()}")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(source, tmp)
    old = None
    if os.path.lexists(dest):
        old = tmp + ".old"
        os.replace(dest, old)
    os.replace(tmp, dest)
    if old:
        shutil.rmtree(old, ignore_errors=True)
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "copy":
        sys.exit(copy_package(sys.argv[2], sys.argv[3]))
    sys.exit(2)
