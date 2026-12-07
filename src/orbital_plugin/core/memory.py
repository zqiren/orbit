# SPDX-License-Identifier: GPL-3.0-or-later
"""A project's memory files and the user's preferences, read and written the
way the Orbital app reads and writes them.

**Reading.** A memory file is a list of entries from the app's own parser
(``state_blocks.parse``, the unit ``memory_entries`` counts, stamps, archives
and injects): the bullet line, its indented detail, the ``## `` section it
sits in, and the fields of its hidden ``<!--mem …-->`` line. Besides the
app's own fields (``id``, ``created``, ``touched``, ``tag``) the line may
carry three of the plugin's: ``by`` (the agent slug that added the entry),
``session`` (``<agent slug>:<native id>`` of the session it came from) and
``edited`` (the date the user last edited it by hand, written here). Sizes
are the app's estimate, characters ÷ 4, against its ``FILE_BUDGETS``; what a
new session loads is the app's ``inject_view`` of each file at its hard
budget, plus the goals file in full.

**Writing** one entry (add, edit, remove) or the goals file. The app has no
such function, so this is built on its parser and its write chokepoint:

* The new file text goes through the app's ``process_on_write`` (format
  header, normalisation, ids and dates, the id-conservation guard,
  ``supersedes:``), run on a copy of the project's ``orbital/`` files in a
  temporary folder, so nothing in the project changes until the result is
  known. Whatever the app's path changed there (the file, its archive,
  ``ASKS.md``) is the write. The result must be a fixed point of that same
  path (running it again changes nothing), or the write is refused: the
  app reads the result as its own.
* Ids and the hidden line are the app's; the plugin only adds ``edited`` (an
  add or an edit) and, where the app's rule drops them, re-attaches ``by``
  and ``session`` with the app's own renderer. The app drops them when a
  PROJECT_STATE line is reworded (a reworded state line is a new line, new
  id, today's dates: ``flag_chokepoint.reconcile_flags``), and when a new
  entry's comment has no id yet (``stamp``).
* A removed DECISIONS or LESSONS entry is archived, as the app requires
  (``conserve_ids`` puts back any id that left the live file without
  reaching its archive): appended verbatim to ``*_ARCHIVE.md`` under
  ``## [archived <date>]`` with the app's ``append_archive_section``, the
  heading the app's memory editor uses for a plain archive
  (``memory_editor.py`` line 440). A removed PROJECT_STATE entry is dropped,
  as any writer that saw the file may drop a state line (PROJECT_STATE's
  contract is overwrite; ``conserve_ids`` with the ids the writer saw).
* Before anything is replaced, every file of the write is re-read and
  compared with what was read at the start; any difference (an agent wrote
  in between) refuses the write with a conflict and changes nothing. Files
  are replaced atomically (temp file in the same folder, ``os.replace``),
  archive first, the live file last.
* Every write first keeps the previous bytes of every file it changes, and
  the new ones, under ``<plugin state>/backups/``; ``undo(write_id)`` puts
  the previous bytes back, and refuses when any of those files changed
  since.

The user's preferences (the app's ``user_memory.md``) are saved whole, like
the app's Settings, under the lock the app's ``remember_about_user`` tool
takes, with the same backup, conflict and undo rules.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import textwrap
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from agent_os.agent import memory_entries as me
from agent_os.agent import state_blocks, user_flags
from agent_os.utils.text_io import _universal_newlines, decode_lenient

from orbital_plugin.core import hidden_lines, paths

# The four files a project page shows, in its order: key -> path in the
# project. ``goals`` is no entry file of the app's (no ids, no header).
GOALS = "goals"
FILES: dict[str, str] = {
    GOALS: "orbital/instructions/project_goals.md",
    "state": "orbital/" + me.MEMORY_FILENAME["state"],
    "decisions": "orbital/" + me.MEMORY_FILENAME["decisions"],
    "lessons": "orbital/" + me.MEMORY_FILENAME["lessons"],
}
ENTRY_FILES = ("state", "decisions", "lessons")
# The plugin's fields in the hidden line.
MARKS = ("by", "session", "edited")
ASKS_FILE = "ASKS.md"
# The plain-archive heading of the app's memory editor (memory_editor.py:440).
ARCHIVE_HEADING = "## [archived {today}]"

# The app's caps on the user file (agent/tools/remember_user.py).
from agent_os.agent.tools.remember_user import MAX_CHARS as USER_MAX_CHARS  # noqa: E402
from agent_os.agent.tools.remember_user import MAX_LINES as USER_MAX_LINES  # noqa: E402

# The goals file is one paragraph; a save is capped like a viewer preview.
GOALS_MAX_BYTES = 512_000

BACKUPS = "backups"
_WRITE_ID_RE = re.compile(r"^\d{8}T\d{12}Z-[0-9a-f]{8}$")
_FROM_RE = re.compile(r"\s*<!--from:(?P<from>.*?)-->\s*$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LOCK_ATTEMPTS = 3          # remember_user's retry
_LOCK_RETRY_S = 0.1

# One write at a time in this process (one window per machine).
_write_lock = threading.Lock()


class MemoryError(Exception):
    """A write that was refused. ``status`` is the HTTP status the dashboard
    answers with; ``detail`` its body."""
    status = 400

    def __init__(self, detail, status: int | None = None):
        super().__init__(detail if isinstance(detail, str) else json.dumps(detail))
        self.detail = detail
        if status is not None:
            self.status = status


class Invalid(MemoryError):
    status = 400


class NotFound(MemoryError):
    status = 404


class Conflict(MemoryError):
    status = 409


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def tokens(text: str | None) -> int:
    """The app's estimate (characters ÷ 4, ``memory_entries.est_tokens``),
    rounded up to a whole token."""
    return math.ceil(me.est_tokens(text)) if text else 0


def revision(data: bytes | None) -> str | None:
    """A file's revision: the first 16 hex digits of its SHA-256; None when
    the file does not exist."""
    return None if data is None else hashlib.sha256(data).hexdigest()[:16]


def _read_bytes(path: str) -> bytes | None:
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None
    except IsADirectoryError:
        raise Invalid(f"{os.path.basename(path)} is a folder")


def _text(data: bytes | None) -> str | None:
    # The app's lenient read (text_io.read_text_lenient): BOM, UTF-8, then
    # the platform's fallback, line by line; newlines folded to "\n".
    return None if data is None else _universal_newlines(decode_lenient(data)[0])


def _today() -> str:
    from orbital_plugin.core import events
    return events.local_date(events.now())


def _section_of(lines: list[str], start: int) -> str | None:
    for i in range(start - 1, -1, -1):
        if state_blocks.heading_level(lines[i]) == 2:
            return user_flags._clean_heading(state_blocks.heading_text(lines[i]))
    return None


def _bullet_text(block: state_blocks.Block) -> str:
    first = block.content_lines[0] if block.content_lines else ""
    return first[len(block.prefix):].strip()


def _detail(block: state_blocks.Block) -> str:
    return textwrap.dedent("\n".join(block.content_lines[1:])).strip("\n")


def entry_of(lines: list[str], block: state_blocks.Block, index: int) -> dict:
    f = block.fields
    return {
        "id": block.id,
        # What a write names the entry by: its id, or its place for an entry
        # the app has not stamped yet (such a write needs the file revision).
        "ref": block.id or f"@{index}",
        "text": _bullet_text(block),
        "detail": _detail(block),
        "section": _section_of(lines, block.start),
        "created": f.get("created"),
        "touched": f.get("touched"),
        "by": f.get("by"),
        "session": f.get("session"),
        "edited": f.get("edited"),
        "pinned": f.get("tag") == "pinned",
        "tokens": tokens("\n".join(block.content_lines)),
    }


def entries(text: str | None) -> list[dict]:
    """Every entry of a memory file, in file order."""
    if not text:
        return []
    lines, blocks = state_blocks.parse(text)
    return [entry_of(lines, b, i) for i, b in enumerate(blocks)]


# --------------------------------------------------------------------------
# Reading a project's memory
# --------------------------------------------------------------------------


def read_file(workspace: str, key: str) -> dict:
    """One file of the project page's Memory tab."""
    if key not in FILES:
        raise NotFound(f"no memory file {key!r}")
    rel = FILES[key]
    data = _read_bytes(os.path.join(workspace, rel))
    text = _text(data)
    out = {"key": key, "path": rel, "exists": data is not None, "revision": revision(data),
           "size": len(data) if data is not None else 0}
    if key == GOALS:
        body = (text or "").strip()
        out.update({"text": text or "", "tokens": tokens(body), "loads": tokens(body),
                    "budget": None, "budget_tokens": None, "over_soft": False, "over_hard": False,
                    "entries": entries(text)})
        return out
    budget = me.FILE_BUDGETS[key]
    view = me.inject_view(text, key, budget["hard"]) if text else None
    out.update({
        # The whole file without its format header and hidden lines, which
        # is what the app measures against the hard budget.
        "tokens": tokens(user_flags.strip_mem_comments(me.strip_format_header(text))) if text else 0,
        # What a new session loads of it (the app's injected view).
        "loads": tokens(view),
        "budget": dict(budget),
        # The soft budget's measure: bullet lines and headings only.
        "budget_tokens": tokens(me._budget_text(text, key)) if text else 0,
        "over_soft": me.over_soft_budget(text, key),
        "over_hard": me.over_hard_budget(text, key),
        "entries": entries(text),
    })
    return out


def read_memory(workspace: str) -> dict:
    """The Memory tab: the four files and what a new session loads in total.
    A project without ``orbital/`` reads as four empty files."""
    files = [read_file(workspace, k) for k in FILES]
    return {"exists": os.path.isdir(os.path.join(workspace, "orbital")),
            "loads": sum(f["loads"] for f in files), "files": files}


def find_entries(workspace: str, session_ref: str) -> list[dict]:
    """The entries whose ``session`` mark names ``session_ref``, with their
    file key."""
    out = []
    for key in ENTRY_FILES:
        text = _text(_read_bytes(os.path.join(workspace, FILES[key])))
        for e in entries(text):
            if e["session"] == session_ref:
                out.append({"file": key, **e})
    return out


# --------------------------------------------------------------------------
# The app's write path, run on a copy
# --------------------------------------------------------------------------


def _archive_rel(key: str) -> str:
    return "orbital/" + me.ARCHIVE_FILENAME[me.ARCHIVE_OF[key]]


def _companions(key: str) -> list[str]:
    """The project files the app's write path for ``key`` may change besides
    the file itself."""
    out = [_archive_rel(key)]
    if key == "state":
        out.append("orbital/" + ASKS_FILE)
    return out


def _app_write(workspace: str, key: str, new_text: str, *, today: str,
               originals: dict[str, bytes | None], seen: set[str] | None = None,
               pre: dict[str, bytes | None] | None = None) -> tuple[str, dict[str, bytes | None], list[str]]:
    """``process_on_write`` on a copy of the files in ``originals`` (project
    relative path -> bytes). ``pre`` replaces some of them before the run
    (an archive written first). Returns ``(the live text the app would write,
    {path: bytes} of every other file the run changed, warnings)``.

    In DECISIONS and LESSONS, a hidden line left below a detail line is put
    back under its bullet first (``hidden_lines.reattach_hidden_lines``), in
    the new text and in the copy the app's rules read as the previous text,
    so a write on such a file carries the repair instead of being refused."""
    rel = FILES[key]
    with tempfile.TemporaryDirectory(prefix="orbital-plugin-mem-") as tmp:
        start = dict(originals)
        start.update(pre or {})
        if key in hidden_lines.KEYS:
            new_text = hidden_lines.reattach_hidden_lines(new_text)
            on_disk = _text(start.get(rel))
            fixed = hidden_lines.reattach_hidden_lines(on_disk)
            if fixed != on_disk:
                start[rel] = fixed.encode("utf-8")
        for r, data in start.items():
            if data is None:
                continue
            p = os.path.join(tmp, r)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as fh:
                fh.write(data)
        os.makedirs(os.path.join(tmp, "orbital"), exist_ok=True)
        token = me.bind_seen_state_ids(seen) if seen is not None else None
        try:
            merged, warnings = me.process_on_write(tmp, os.path.join(tmp, rel), new_text, today=today)
        finally:
            if token is not None:
                me.unbind_seen_state_ids(token)
        changed = {}
        for r in _companions(key):
            after = _read_bytes(os.path.join(tmp, r))
            if after != originals.get(r):
                changed[r] = after
    return merged, changed, warnings


def _is_fixed_point(workspace: str, key: str, text: str, files: dict[str, bytes | None],
                    *, today: str) -> bool:
    """Whether the app's write path, run over ``text`` with ``text`` and
    ``files`` (the other files as they will be) already on disk, changes
    nothing: the app reads the result as its own."""
    files = {**files, FILES[key]: text.encode("utf-8")}
    merged, changed, _w = _app_write(workspace, key, text, today=today, originals=files)
    return merged == text and not changed


def _render_block(prefix: str, text: str, fields: dict[str, str] | None,
                  detail_lines: list[str]) -> list[str]:
    out = [prefix + text]
    if fields:
        out.append(state_blocks.COMMENT_INDENT + user_flags.render_comment(fields))
    return out + detail_lines


def _with_marks(text: str, find, marks: dict[str, str]) -> str:
    """``text`` with ``marks`` merged into the hidden line of the block
    ``find(lines, blocks)`` returns, rendered by the app's own renderer."""
    lines, blocks = state_blocks.parse(text)
    block = find(lines, blocks)
    if block is None:
        return text
    fields = dict(block.fields)
    want = {k: v for k, v in marks.items() if v and fields.get(k) != v}
    if not want:
        return text
    fields.update(want)
    out = lines[:block.start] + state_blocks.render(block, fields) + lines[block.end + 1:]
    return "\n".join(out)


def _check_text(text) -> str:
    if not isinstance(text, str):
        raise Invalid("text must be a string")
    text = " ".join(text.split())
    if not text:
        raise Invalid("text is empty")
    if "<!--" in text:
        raise Invalid("text cannot hold an HTML comment: the hidden line is the app's")
    return text


def _check_detail(detail) -> list[str]:
    if detail is None:
        return []
    if not isinstance(detail, str):
        raise Invalid("detail must be a string")
    out = []
    for ln in detail.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        ln = ln.rstrip()
        if not ln.strip():
            continue        # a blank line would end the entry
        if "<!--" in ln:
            raise Invalid("detail cannot hold an HTML comment: the hidden line is the app's")
        out.append(ln if ln[:1] in (" ", "\t") else "  " + ln)
    return out


def _find(blocks: list[state_blocks.Block], ref) -> state_blocks.Block:
    if not isinstance(ref, str) or not ref:
        raise Invalid("no entry named")
    if ref.startswith("@"):
        try:
            i = int(ref[1:])
        except ValueError:
            raise NotFound(f"no entry {ref}")
        if 0 <= i < len(blocks):
            return blocks[i]
        raise NotFound(f"no entry {ref}")
    for b in blocks:
        if b.id == ref:
            return b
    raise NotFound(f"no entry {ref}")


# --------------------------------------------------------------------------
# Backups, conflicts, undo
# --------------------------------------------------------------------------


def _area(workspace: str | None) -> str:
    if workspace is None:
        return "user"
    from agent_os.onboarding.import_scanner import path_key
    return "projects/" + hashlib.sha1(path_key(workspace).encode("utf-8")).hexdigest()[:16]


def _new_write_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8]


def _atomic_replace(path: str, data: bytes) -> None:
    """Temp file in the same folder, fsync, ``os.replace``; the file keeps its
    permission bits."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    try:
        mode = os.stat(path).st_mode & 0o7777
    except OSError:
        mode = None
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", suffix=".orbital-plugin.tmp",
                               dir=folder)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def _store(state: str, area: str, write_id: str, *, kind: str, root: str | None,
           files: list[tuple[str, bytes | None, bytes | None]], made_dirs: list[str],
           extra: dict) -> None:
    folder = os.path.join(state, BACKUPS, area, write_id)
    os.makedirs(os.path.join(folder, "before"))
    os.makedirs(os.path.join(folder, "after"))
    rows = []
    for n, (path, before, after) in enumerate(files):
        row = {"path": path, "before": None, "after": None,
               "before_rev": revision(before), "after_rev": revision(after)}
        for side, data in (("before", before), ("after", after)):
            if data is not None:
                with open(os.path.join(folder, side, str(n)), "wb") as fh:
                    fh.write(data)
                row[side] = f"{side}/{n}"
        rows.append(row)
    manifest = {"id": write_id, "at": datetime.now(timezone.utc).isoformat(), "kind": kind,
                "area": area, "root": root, "files": rows, "made_dirs": made_dirs,
                "undone_at": None, **extra}
    with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=1)


def _commit(*, root: str | None, files: list[tuple[str, bytes | None, bytes | None]],
            kind: str, state: str | None, extra: dict | None = None,
            absent_is_empty: bool = False) -> str:
    """Write ``files`` (absolute path, bytes read at the start, new bytes;
    new None removes), in order, after keeping both versions. Refuses with
    ``Conflict`` when any file no longer holds what was read at the start;
    nothing is written then. Returns the write id. ``absent_is_empty``: a
    file that was absent may now be empty (the app's lock creates it)."""
    state = state or paths.state_dir()

    def same(path: str, before: bytes | None) -> bool:
        now = _read_bytes(path)
        return now == before or (absent_is_empty and before is None and now == b"")

    for path, before, _after in files:
        if not same(path, before):
            raise Conflict({"conflict": True, "path": _shown(path, root),
                            "message": "the file changed since it was read; nothing was written",
                            "revision": revision(_read_bytes(path))})
    made_dirs = []
    for path, _b, after in files:
        d = os.path.dirname(path)
        stack = []
        while after is not None and d and not os.path.isdir(d):
            stack.append(d)
            d = os.path.dirname(d)
        made_dirs += [x for x in reversed(stack) if x not in made_dirs]
    write_id = _new_write_id()
    _store(state, _area(root), write_id, kind=kind, root=root,
           files=files, made_dirs=made_dirs, extra=extra or {})
    done: list[tuple[str, bytes | None]] = []
    try:
        for path, before, after in files:
            # Once more, just before this file is replaced.
            if not same(path, before):
                raise Conflict({"conflict": True, "path": _shown(path, root),
                                "message": "the file changed while it was being written; "
                                           "nothing was written", "revision": revision(_read_bytes(path))})
            if after is None:
                _remove(path)
            else:
                _atomic_replace(path, after)
            done.append((path, before))
    except BaseException:
        for path, before in reversed(done):
            if before is None:
                _remove(path)
            else:
                _atomic_replace(path, before)
        shutil.rmtree(os.path.join(state, BACKUPS, _area(root), write_id), ignore_errors=True)
        raise
    return write_id


def _shown(path: str, root: str | None) -> str:
    if root and (path == root or path.startswith(root.rstrip(os.sep) + os.sep)):
        return os.path.relpath(path, root)
    return os.path.basename(path)


def _manifest_dir(write_id: str, state: str | None) -> str:
    if not isinstance(write_id, str) or not _WRITE_ID_RE.match(write_id):
        raise NotFound("no such change")
    base = os.path.join(state or paths.state_dir(), BACKUPS)
    candidates = [os.path.join(base, "user", write_id)]
    try:
        candidates += [os.path.join(base, "projects", n, write_id)
                       for n in os.listdir(os.path.join(base, "projects"))]
    except OSError:
        pass
    for d in candidates:
        if os.path.isfile(os.path.join(d, "manifest.json")):
            return d
    raise NotFound("no such change")


def undo(write_id: str, *, state: str | None = None) -> dict:
    """Put back the bytes every file held before write ``write_id``.
    Refuses (``Conflict``) when any of them changed since that write, or when
    it was undone already. Returns ``{"undone", "kind", "root", "files"}``."""
    folder = _manifest_dir(write_id, state)
    with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as fh:
        man = json.load(fh)
    with _write_lock, _user_lock_if(man):
        if man.get("undone_at"):
            raise Conflict({"conflict": True, "message": "this change was undone already"})
        for row in man["files"]:
            now = _read_bytes(row["path"])
            if revision(now) != row["after_rev"]:
                raise Conflict({"conflict": True, "path": _shown(row["path"], man.get("root")),
                                "message": "the file changed after this change; undo would "
                                           "overwrite it, so nothing was undone",
                                "revision": revision(now)})
        done = []
        try:
            for row in reversed(man["files"]):
                before = None
                if row["before"]:
                    with open(os.path.join(folder, row["before"]), "rb") as fh:
                        before = fh.read()
                after = None
                if row["after"]:
                    with open(os.path.join(folder, row["after"]), "rb") as fh:
                        after = fh.read()
                if before is None:
                    _remove(row["path"])
                else:
                    _atomic_replace(row["path"], before)
                done.append((row["path"], after))
        except BaseException:
            for path, after in reversed(done):
                if after is None:
                    _remove(path)
                else:
                    _atomic_replace(path, after)
            raise
        for d in reversed(man.get("made_dirs") or []):
            try:
                os.rmdir(d)
            except OSError:
                pass
        man["undone_at"] = datetime.now(timezone.utc).isoformat()
        tmp = os.path.join(folder, "manifest.json.tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(man, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(folder, "manifest.json"))
    return {"undone": write_id, "kind": man.get("kind"), "root": man.get("root"),
            "files": [_shown(r["path"], man.get("root")) for r in man["files"]],
            **{k: man[k] for k in ("file", "user_memory") if k in man}}


@contextmanager
def _user_lock_if(man: dict):
    if man.get("kind") == "preferences" and man.get("files"):
        with _user_lock(man["files"][0]["path"]):
            yield
    else:
        yield


# --------------------------------------------------------------------------
# One entry: add, edit, remove; the goals file
# --------------------------------------------------------------------------


def _snapshot(workspace: str, key: str) -> dict[str, bytes | None]:
    rels = [FILES[key]] + (_companions(key) if key in ENTRY_FILES else [])
    return {r: _read_bytes(os.path.join(workspace, r)) for r in rels}


# "No revision given" for the whole-file saves, where None is a revision
# (the file did not exist).
UNSET = object()


def _check_revision(given, data: bytes | None, *, required: bool = False) -> None:
    if given is UNSET:
        return
    if given is None:
        if required:
            raise Invalid("this entry has no id yet: name the file's revision")
        return
    if given != revision(data):
        raise Conflict({"conflict": True, "message": "the file changed since the page read it",
                        "revision": revision(data)})


def _check_whole(given, data: bytes | None) -> None:
    """A whole-file save names the revision it read; None: the file did not
    exist."""
    if given is not UNSET and given != revision(data):
        raise Conflict({"conflict": True, "message": "the file changed since the page read it",
                        "revision": revision(data)})


def _entry_file(key: str) -> None:
    if key not in ENTRY_FILES:
        raise NotFound(f"{key!r} has no entries to change")


def _finish(workspace: str, key: str, snap: dict[str, bytes | None], live: str,
            others: dict[str, bytes | None], *, today: str, kind: str, state: str | None,
            warnings: list[str], entry_find=None) -> dict:
    """Check the result is the app's own, write it, answer."""
    if not _is_fixed_point(workspace, key, live, {**snap, **others}, today=today):
        raise MemoryError("the app's own write rules would change this result again; "
                          "nothing was written", status=500)
    rel = FILES[key]
    files = [(os.path.join(workspace, r), snap.get(r), data) for r, data in others.items()]
    files.append((os.path.join(workspace, rel), snap.get(rel), live.encode("utf-8")))
    write_id = _commit(root=workspace, files=files, kind=kind, state=state, extra={"file": key})
    out = {"ok": True, "undo": write_id, "file": read_file(workspace, key),
           "archived": [r for r in others if r.endswith("_ARCHIVE.md")],
           "warnings": warnings}
    if entry_find is not None:
        lines, blocks = state_blocks.parse(live)
        b = entry_find(lines, blocks)
        if b is not None:
            out["entry"] = entry_of(lines, b, blocks.index(b))
    return out


def add_entry(workspace: str, key: str, text, *, detail=None, section=None, revision_=None,
              today: str | None = None, state: str | None = None) -> dict:
    """Add one entry to a memory file, at the end of ``section`` (a ``## ``
    heading, made at the end of the file when missing) or of the file. The
    first add makes ``orbital/`` and the file, as the app's write path
    would: its format header, then ``# <NAME>``."""
    _entry_file(key)
    text = _check_text(text)
    detail_lines = _check_detail(detail)
    if section is not None:
        if not isinstance(section, str) or not " ".join(section.split()):
            raise Invalid("section must be a heading's text")
        section = " ".join(section.split())
        if "<!--" in section:
            raise Invalid("section cannot hold an HTML comment")
    today = today or _today()
    with _write_lock:
        snap = _snapshot(workspace, key)
        data = snap[FILES[key]]
        _check_revision(revision_, data)
        old = _text(data)
        if old is None or not old.strip():
            old = f"# {me.DISPLAY_NAME[key]}\n"
        new_block = _render_block("- ", text, None, detail_lines)
        new = _insert(old, new_block, section)
        old_ids = {b.id for b in state_blocks.parse(_text(data) or "")[1] if b.id}
        seen = old_ids if key == "state" else None
        merged, others, warnings = _app_write(workspace, key, new, today=today, originals=snap,
                                              seen=seen)

        want = state_blocks.match_key(" ".join([text, *[d.strip() for d in detail_lines]]))

        def find(lines, blocks):
            fresh = [b for b in blocks if b.id not in old_ids]
            for b in reversed(fresh):
                if b.match_key == want:
                    return b
            # The app's normalisation reshaped the words: the one new entry.
            return fresh[0] if len(fresh) == 1 else None

        merged = _with_marks(merged, find, {"edited": today})
        return _finish(workspace, key, snap, merged, others, today=today, kind="add",
                       state=state, warnings=warnings, entry_find=find)


def _insert(text: str, block_lines: list[str], section: str | None) -> str:
    lines = text.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    if section is not None:
        at = None
        for i, ln in enumerate(lines):
            if state_blocks.heading_level(ln) == 2 and \
                    user_flags._clean_heading(state_blocks.heading_text(ln)) == section:
                at = i
                break
        if at is not None:
            end = len(lines)
            for j in range(at + 1, len(lines)):
                if state_blocks.heading_level(lines[j]) and state_blocks.heading_level(lines[j]) <= 2:
                    end = j
                    break
            k = end
            while k > at + 1 and not lines[k - 1].strip():
                k -= 1
            gap = [] if _joins(lines[k - 1]) else [""]
            tail = lines[k:]
            if tail and tail[0].strip():
                tail = [""] + tail
            return "\n".join(lines[:k] + gap + block_lines + tail) + "\n"
        lines += ["", f"## {section}"]
    gap = [] if lines and _joins(lines[-1]) else ([""] if lines else [])
    return "\n".join(lines + gap + block_lines) + "\n"


def _joins(prev: str) -> bool:
    """A new bullet may follow ``prev`` directly: a heading or a line of
    another entry."""
    return bool(state_blocks.heading_level(prev) >= 2 or state_blocks.is_bullet_line(prev)
                or (prev[:1] in (" ", "\t") and prev.strip()))


def edit_entry(workspace: str, key: str, ref, text, *, detail=None, revision_=None,
               today: str | None = None, state: str | None = None) -> dict:
    """Reword one entry (and its detail, when ``detail`` is given; None keeps
    it). It keeps its ``by`` and ``session`` marks and gets ``edited``."""
    _entry_file(key)
    text = _check_text(text)
    today = today or _today()
    with _write_lock:
        snap = _snapshot(workspace, key)
        data = snap[FILES[key]]
        old = _text(data)
        if old is None:
            raise NotFound(f"{FILES[key]} does not exist")
        lines, blocks = state_blocks.parse(old)
        block = _find(blocks, ref)
        _check_revision(revision_, data, required=block.id is None)
        if detail is None or detail.strip("\n") == _detail(block):
            detail_lines = list(block.content_lines[1:])
        else:
            detail_lines = _check_detail(detail)
        keep = {k: block.fields[k] for k in ("by", "session") if block.fields.get(k)}
        fields = {**block.fields, "edited": today} if block.id else None
        new_lines = _render_block(block.prefix, text, fields, detail_lines)
        new = "\n".join(lines[:block.start] + new_lines + lines[block.end + 1:])
        old_ids = {b.id for b in blocks if b.id}
        seen = old_ids if key == "state" else None
        merged, others, warnings = _app_write(workspace, key, new, today=today, originals=snap,
                                              seen=seen)
        want = state_blocks.match_key(" ".join([text, *[d.strip() for d in detail_lines]]))

        def find(m_lines, m_blocks):
            if block.id:
                for b in m_blocks:
                    if b.id == block.id:
                        return b
            # A reworded state line (or an entry the app had not stamped) has
            # a new id: the block with this text that the old file lacked.
            fresh = [b for b in m_blocks if b.id not in old_ids]
            for b in fresh:
                if b.match_key == want:
                    return b
            for b in m_blocks:
                if b.match_key == want:
                    return b
            return fresh[0] if len(fresh) == 1 else None

        merged = _with_marks(merged, find, {**keep, "edited": today})
        return _finish(workspace, key, snap, merged, others, today=today, kind="edit",
                       state=state, warnings=warnings, entry_find=find)


def remove_entry(workspace: str, key: str, ref, *, revision_=None, today: str | None = None,
                 state: str | None = None) -> dict:
    """Take one entry out of a memory file: archived for DECISIONS and
    LESSONS, dropped for PROJECT_STATE (module docstring)."""
    _entry_file(key)
    today = today or _today()
    with _write_lock:
        snap = _snapshot(workspace, key)
        data = snap[FILES[key]]
        old = _text(data)
        if old is None:
            raise NotFound(f"{FILES[key]} does not exist")
        lines, blocks = state_blocks.parse(old)
        block = _find(blocks, ref)
        _check_revision(revision_, data, required=block.id is None)
        rest = lines[:block.start] + lines[block.end + 1:]
        new = "\n".join(rest)
        pre = None
        if key in me.DURABLE_KEYS:
            arch_rel = _archive_rel(key)
            archive = me.append_archive_section(
                _text(snap.get(arch_rel)), me.ARCHIVE_FILENAME[me.ARCHIVE_OF[key]],
                ARCHIVE_HEADING.format(today=today), block.raw)
            pre = {arch_rel: archive.encode("utf-8")}
        seen = {b.id for b in blocks if b.id} if key == "state" else None
        merged, others, warnings = _app_write(workspace, key, new, today=today, originals=snap,
                                              seen=seen, pre=pre)
        others = {**(pre or {}), **others}
        others = {r: d for r, d in others.items() if d != snap.get(r)}
        if block.id and block.id in {b.id for b in state_blocks.parse(merged)[1]}:
            raise MemoryError("the app's write rules put the entry back; nothing was written",
                              status=500)
        out = _finish(workspace, key, snap, merged, others, today=today, kind="remove",
                      state=state, warnings=warnings)
        out["removed"] = entry_of(lines, block, blocks.index(block))
        return out


def save_goals(workspace: str, text, *, revision_=UNSET, state: str | None = None) -> dict:
    """Replace the goals file (``orbital/instructions/project_goals.md``),
    which the app writes whole and never stamps."""
    if not isinstance(text, str):
        raise Invalid("text must be a string")
    data_new = text.encode("utf-8")
    if len(data_new) > GOALS_MAX_BYTES:
        raise MemoryError("Content too large", status=413)
    with _write_lock:
        path = os.path.join(workspace, FILES[GOALS])
        data = _read_bytes(path)
        _check_whole(revision_, data)
        if data == data_new:
            return {"ok": True, "undo": None, "file": read_file(workspace, GOALS),
                    "archived": [], "warnings": []}
        write_id = _commit(root=workspace, files=[(path, data, data_new)], kind="goals",
                           state=state, extra={"file": GOALS})
        return {"ok": True, "undo": write_id, "file": read_file(workspace, GOALS),
                "archived": [], "warnings": []}


def save_file(workspace: str, target: str, data: bytes, *, state: str | None = None) -> str | None:
    """The file viewer's save of an existing file (the app's ``PUT
    files/content``: last write wins, no memory rules), with the previous
    version kept for undo. Returns the write id; None when nothing changed."""
    with _write_lock:
        before = _read_bytes(target)
        if before is None:
            raise NotFound("File not found")
        if before == data:
            return None
        return _commit(root=workspace, files=[(target, before, data)], kind="file", state=state,
                       extra={"file": _shown(target, workspace)})


# --------------------------------------------------------------------------
# The user's preferences (the app's user_memory.md)
# --------------------------------------------------------------------------


@contextmanager
def _user_lock(path: str):
    """The lock the app's ``remember_about_user`` holds while it appends
    (``session_lock`` on the file, three tries 0.1 s apart)."""
    from agent_os.utils.file_lock import FileLockError, session_lock
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    lock = session_lock(path)
    for attempt in range(_LOCK_ATTEMPTS):
        try:
            lock.acquire()
            break
        except FileLockError:
            if attempt == _LOCK_ATTEMPTS - 1:
                raise Conflict({"conflict": True, "message": "the preferences file is busy "
                                "(an agent is writing it); try again in a moment"})
            time.sleep(_LOCK_RETRY_S)
    try:
        yield
    finally:
        lock.release()


def _measure(text: str) -> tuple[int, int]:
    """(non-empty lines, characters), as ``remember_user`` counts them."""
    return sum(1 for ln in text.splitlines() if ln.strip()), len(text)


def preference_lines(text: str | None) -> list[dict]:
    """Each non-empty line of the user file: the fact, and the origin the
    app's tool writes after it (``<!--from:<project> <date>-->``)."""
    out = []
    for n, raw in enumerate((text or "").splitlines()):
        if not raw.strip():
            continue
        m = _FROM_RE.search(raw)
        origin = m.group("from").strip() if m else None
        body = raw[:m.start()] if m else raw
        body = body.strip()
        bullet = body.startswith("- ")
        fact = " ".join((body[2:] if bullet else body).split())
        project = date = None
        if origin:
            head, _, last = origin.rpartition(" ")
            if _DATE_RE.match(last):
                project, date = (head.strip() or None), last
            else:
                project = origin
        out.append({"line": n, "text": fact, "bullet": bullet, "project": project, "date": date})
    return out


def read_preferences(path: str, *, enabled: bool = True) -> dict:
    data = _read_bytes(path)
    text = _text(data) or ""
    lines, chars = _measure(text)
    from types import SimpleNamespace

    from agent_os.agent.prompt_builder import PromptBuilder
    block = PromptBuilder()._user_memory(SimpleNamespace(user_memory_path=path)) if enabled else None
    return {"path": path, "exists": data is not None, "enabled": enabled, "content": text,
            "revision": revision(data), "entries": preference_lines(text),
            "lines": lines, "chars": chars, "max_lines": USER_MAX_LINES, "max_chars": USER_MAX_CHARS,
            # The "About the User" block the app puts into every session.
            "tokens": tokens(block)}


def save_preferences(path: str, content, *, revision_=UNSET, enabled: bool = True,
                     state: str | None = None) -> dict:
    """Replace the whole user file, as the app's Settings save does. Refused
    while the app's ``user_memory_enabled`` is off, and when the new text is
    over a cap of ``remember_user`` that the old one was within (a file
    already over a cap can still be shortened)."""
    if not enabled:
        raise Conflict({"conflict": False, "message": "preferences are turned off in Orbital's "
                        "settings (user_memory_enabled)"})
    if not isinstance(content, str):
        raise Invalid("content must be a string")
    new = content.encode("utf-8")
    existed = os.path.exists(path)
    with _write_lock, _user_lock(path):
        data = _read_bytes(path)
        if not existed and data == b"":
            data = None         # made empty by the lock just now
        _check_whole(revision_, data)
        old_lines, old_chars = _measure(_text(data) or "")
        lines, chars = _measure(content)
        if (lines > USER_MAX_LINES and lines > old_lines) or (chars > USER_MAX_CHARS and chars > old_chars):
            raise MemoryError({"message": "over the preferences caps", "lines": lines, "chars": chars,
                               "max_lines": USER_MAX_LINES, "max_chars": USER_MAX_CHARS}, status=413)
        if data == new:
            return {"ok": True, "undo": None, "preferences": read_preferences(path)}
        write_id = _commit(root=None, files=[(path, data, new)], kind="preferences", state=state,
                           extra={"user_memory": True}, absent_is_empty=data is None)
    return {"ok": True, "undo": write_id, "preferences": read_preferences(path)}
