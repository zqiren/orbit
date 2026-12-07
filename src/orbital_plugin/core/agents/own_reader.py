# SPDX-License-Identifier: GPL-3.0-or-later
"""The part the plugin's own session readers share (Kimi Code, Cursor,
Antigravity): the agents the app has no reader for, or whose reader no
longer matches the agent's files.

Each reader turns one session's files into ``Step``s, in order: the
person's words, the agent's words, each tool call, and how a turn ended
where the files say. Everything the rest of the plugin reads is made from
those steps, by the app's own shapes and rules:

* ``transcript``: the app's ``NativeTranscript`` (``sources/_native.py``),
  so ``to_history`` gives the scan's ``HistorySession`` (folder, title,
  times, the user's words cleaned by the app's rule, the stop cause, the
  files created and edited) exactly as for pi, Kimi Code and MiniMax Code;
* ``register``: the reader is put in the app's conversion table
  (``session_import._HISTORY_SOURCES``) at import, so the app's own
  ``convert_transcript`` makes the session page's and the recap's rows and
  the app's own listing (``_history_native``) reads the folder's sessions.
  Nothing in ``vendor/`` is changed; the table is the app's way in;
* ``items``: the short session's ``Item``s; ``write_times``: each write
  with its time, for search; ``actions_after_last_words``: what the last
  round did after its last words, for the recap.

A format that does not hold something gives None for it (no time, no
folder, no title), never a made-up value.

Imported only by the readers, which load only when something reads a
session (never on a hook's path).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass

from agent_os.onboarding.history_types import CAUSE_INTERRUPTED, StopInfo
from agent_os.onboarding.sources import _native
from agent_os.onboarding.sources._native import NativeTranscript, to_history

USER, SAY, TOOL, END = "user", "say", "tool", "end"
EDIT, CREATE, READ = "edit", "create", "read"

# Where a tool call names the file it works on, in the order looked at
# (the app's keys, then Antigravity's capitalised ones).
PATH_KEYS = ("path", "file_path", "filePath", "filename", "TargetFile", "AbsolutePath", "Path")


@dataclass(frozen=True)
class Step:
    """One thing in a session, in order. ``USER``: the person's words as
    stored (not yet cleaned); ``SAY``: the agent's words; ``TOOL``: one tool
    call (``name``, ``args``; ``kind`` EDIT, CREATE or READ when it touches
    the file it names, None otherwise); ``END``: the turn ended, with
    ``stop`` None for a real answer, else why it did not."""
    kind: str
    text: str = ""
    name: str = ""
    args: object = None
    tool_kind: str | None = None
    at: str | None = None
    stop: StopInfo | None = None


def tool_kind(name: str | None) -> str | None:
    """What a tool does to the file it names, by the app's tool-name rule
    (``sources/_native.py``): EDIT, CREATE, READ or None."""
    low = (name or "").lower()
    if low in _native._EDIT_TOOLS:
        return EDIT
    if low in _native._CREATE_TOOLS:
        return CREATE
    if low in _native._READ_TOOLS:
        return READ
    return None


def tool(name: str, args, at: str | None, kind: str | None = None) -> Step:
    """A ``TOOL`` step; ``kind`` defaults to the app's rule for the name."""
    return Step(TOOL, name=name or "tool", args=args, at=at,
                tool_kind=kind if kind is not None else tool_kind(name))


def interrupted() -> StopInfo:
    return StopInfo(CAUSE_INTERRUPTED)


def args_dict(args) -> dict:
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except (ValueError, TypeError):
            return {}
    return args if isinstance(args, dict) else {}


# --------------------------------------------------------------------------
# Steps -> the app's shapes
# --------------------------------------------------------------------------


def _record_tool(t: NativeTranscript, step: Step) -> None:
    t.open_turn().add_tool(step.name, step.at)
    args = args_dict(step.args)
    if step.name.lower() in _native._SKILL_TOOLS:
        skill = args.get("skill") or args.get("name")
        if isinstance(skill, str) and skill.strip():
            t._skill(skill.strip())
    raw = next((args[k] for k in PATH_KEYS if isinstance(args.get(k), str) and args[k].strip()),
               None)
    path = t._abs(raw) if raw else None
    if path is None:
        return
    bag = {EDIT: t.edits, CREATE: t.creates, READ: t.reads}.get(step.tool_kind)
    if bag is not None:
        bag[path] = bag.get(path, 0) + 1
    m = _native._SKILL_PATH_RE.search(path)
    if m:
        t._skill(m.group(1))


def transcript(agent: str, native_id: str, path: str, steps, *, cwd: str | None = None,
               title: str | None = None, started_at: str | None = None,
               resume_path: str | None = None) -> NativeTranscript:
    """The app's ``NativeTranscript`` of one session from its steps."""
    t = NativeTranscript(agent=agent, native_id=native_id, path=path, cwd=cwd,
                         title=(title or "").strip() or None, started_at=started_at,
                         resume_path=resume_path)
    for step in steps:
        if step.kind == USER:
            t.new_turn(step.text, step.at)
        elif step.kind == SAY:
            t.open_turn().add_text(step.text, step.at)
        elif step.kind == TOOL:
            _record_tool(t, step)
        elif step.kind == END and t.turns:
            t.turns[-1].stop = step.stop
    return t


def add_files(t: NativeTranscript, steps) -> None:
    """Add the files ``steps`` (another transcript of the same session: a
    sub-agent's) created and edited to ``t``; nothing else of it."""
    other = NativeTranscript(agent=t.agent, native_id=t.native_id, path=t.path, cwd=t.cwd)
    for step in steps:
        if step.kind == TOOL and step.tool_kind in (EDIT, CREATE):
            _record_tool(other, step)
    for bag, add in ((t.edits, other.edits), (t.creates, other.creates)):
        for p, n in add.items():
            bag[p] = bag.get(p, 0) + n


def history(t: NativeTranscript | None):
    """The scan's ``HistorySession`` (None: nobody said anything)."""
    return to_history(t) if t is not None else None


def items(steps, folder: str | None) -> list:
    """The short session's items (``core/short_session.py``): the user's
    words cleaned by the app's rule (Orbital's own injected turns drop out),
    the agent's words, each tool call as a stub. Thinking and tool output are
    never in the steps."""
    from agent_os.onboarding.session_import import _cleaned

    from orbital_plugin.core import short_session as ss
    out: list = []
    for step in steps:
        if step.kind == USER:
            text = _cleaned(step.text) if step.text else None
            if text:
                out.append(ss.Item(ss.USER, text=text, at=step.at))
        elif step.kind == SAY and step.text.strip():
            out.append(ss.Item(ss.AGENT, text=step.text, at=step.at))
        elif step.kind == TOOL:
            out.append(ss.Item(ss.TOOL, name=step.name, at=step.at,
                               target=ss.tool_target(_target_args(step.args), folder),
                               writes=step.tool_kind in (EDIT, CREATE)))
    return out


def _target_args(args) -> dict:
    """The tool's arguments with its file under the key the short session
    looks for first (Antigravity names it ``TargetFile``)."""
    d = args_dict(args)
    raw = next((d[k] for k in PATH_KEYS if isinstance(d.get(k), str) and d[k].strip()), None)
    return {**d, "path": raw} if raw and "path" not in d else d


def write_times(steps, cwd: str | None) -> list[tuple[str, str]]:
    """``[(file, when)]``: each create or edit with its step's time, by the
    rule ``transcript`` counts them. A step with no time gives none."""
    out: list[tuple[str, str]] = []
    for step in steps:
        if step.kind != TOOL or step.tool_kind not in (EDIT, CREATE) or not step.at:
            continue
        t = NativeTranscript(agent="", native_id="", path="", cwd=cwd)
        _record_tool(t, step)
        out += [(p, step.at) for p in (*t.creates, *t.edits)]
    return out


def actions_after_last_words(steps) -> list[dict]:
    """The last round's tool calls after its last words, oldest first, as
    ``{"name", "arguments"}`` rows. ``[]``: it ended on its words."""
    out: list[dict] = []
    for step in reversed(list(steps)):
        if step.kind in (USER, SAY):
            break
        if step.kind == TOOL:
            out.append({"name": step.name, "arguments": step.args})
    out.reverse()
    return out


# --------------------------------------------------------------------------
# The app's conversion and listing
# --------------------------------------------------------------------------


def register(source, name: str) -> None:
    """Have the app's ``session_import`` read ``source.agent`` with
    ``source`` (its ``read`` and ``transcript``): ``convert_transcript``,
    ``_history_native`` and the header's agent name."""
    from agent_os.onboarding import session_import as si
    si._HISTORY_SOURCES[source.agent] = source
    si.AGENT_DISPLAY_NAMES[source.agent] = name


def listed(agent: str, files_and_folders, workspace: str) -> list:
    """The app's listing entries (``NativeSession``) of the sessions whose
    recorded folder is ``workspace``: ``files_and_folders`` gives each
    session file with its folder as cheaply known (None: not known, read
    in full), and each match is read by the app's memoized
    ``_history_native``."""
    from agent_os.onboarding import session_import as si
    from agent_os.onboarding.import_scanner import path_key
    want = path_key(workspace)
    out = []
    for path, folder in files_and_folders:
        if folder is not None and path_key(folder) != want:
            continue
        native = si._history_native(agent, path, want)
        if native is not None:
            out.append(native)
    return out


# --------------------------------------------------------------------------
# Reading an agent's SQLite file without touching it
# --------------------------------------------------------------------------


@contextlib.contextmanager
def sqlite_copy(path: str):
    """A connection to a copy of the SQLite file ``path`` (with its ``-wal``,
    so what is only in the log is read too), made in a temporary folder that
    is removed afterwards. Opening an agent's own file can write beside it
    (the shared-memory index, a checkpoint); a copy never does. The
    ``-shm`` is not copied: it is rebuilt from the copied log, so a copy
    taken while the agent writes is never read through a stale index.
    Raises ``OSError`` or ``sqlite3.Error``."""
    folder = tempfile.mkdtemp(prefix="orbit-read-")
    try:
        copy = os.path.join(folder, "store.db")
        shutil.copyfile(path, copy)
        if os.path.isfile(path + "-wal"):
            shutil.copyfile(path + "-wal", copy + "-wal")
        con = sqlite3.connect(copy, timeout=1.0)
        try:
            yield con
        finally:
            con.close()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def stat_key(path: str) -> tuple | None:
    """``(mtime_ns, size)`` of a SQLite file and its ``-wal``, or None."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    try:
        wal = os.stat(path + "-wal")
        return (st.st_mtime_ns, st.st_size, wal.st_mtime_ns, wal.st_size)
    except OSError:
        return (st.st_mtime_ns, st.st_size, 0, 0)


_TAG_CACHE: dict[str, re.Pattern] = {}


def inside(text: str, tag: str) -> str | None:
    """The text inside ``<tag>…</tag>`` (the first), stripped; None when the
    tag is not there."""
    pat = _TAG_CACHE.get(tag)
    if pat is None:
        pat = _TAG_CACHE[tag] = re.compile(rf"<{tag}>\s*(.*?)\s*</{tag}>", re.S)
    m = pat.search(text or "")
    return m.group(1) if m else None
