# SPDX-License-Identifier: GPL-3.0-or-later
"""What an artifact is: a file a session (or its sub-agents) made or edited
for a person to read. One rule, used by every surface that lists or counts
artifacts (the front page, the project's Artifacts, the session page's
count, the search index, the launcher's Artifacts); the Files tab and the
viewer show any file.

* **Markdown, HTML and documents** (``.md``, ``.markdown``, ``.html``,
  ``.htm``; ``DOCUMENTS``: PDF, slides, sheets, word-processor files): what
  an agent makes for people. Code, images, data (``.csv`` too: it is the
  data, not the thing made from it) and logs are the work itself or its
  by-products.
* **Never the agents' own notes**: the project's memory layer (anything
  under an ``orbital/`` folder: PROJECT_STATE, DECISIONS, LESSONS, INDEX,
  ASKS, the archives, instructions, a sub-agent's MEMORY), the instruction
  files written for agents (``AGENTS.md``, ``SKILL.md`` and each agent's own:
  its adapter's ``instruction_file``) and anything under an agent's own
  folder (``.agents/`` and each adapter's ``own_folders``).

**Which session made it.** Two ways, the second in addition to the first:

1. The agent's own write tools (``written``: the readers' ``edits`` and
   ``creates``; Claude Code's Write and Edit, Codex's ``apply_patch``).
2. A command the agent ran (``made_by_commands``): a PDF, a deck or a sheet
   is never written by a write tool, always by a script or a command. A
   session made such a file when the session names it and the file was
   written while the session ran: the file's birth or modified time on disk
   is inside the session's start and end (``SLACK_BEFORE`` before,
   ``SLACK_AFTER`` after). "Names it": the file's name appears anywhere in
   the session's own files (``AgentAdapter.transcript_chunks``), bounded so
   ``BP.pdf`` is not found inside ``Orbital-BP.pdf``. Markdown and HTML a
   command wrote (a heredoc, a build script) by the same rule, but named by
   their folder and name (``deck/index.html``, or the whole path), never by
   the name alone (``PAGES_BY_COMMAND`` turns this part off). An agent
   whose files cannot be read that way has only the first way. Worked out once when
   the search index reads the session (``core/search.py``), never on a
   page load; every page reads the index's answer (``search.made``).

Only files on disk now, in the session's project folder or the folder it
ran in (``folders``), never a container folder (home, Desktop, Documents),
a temporary or an agent's private one; links are not followed; the walk
leaves out ``SKIP_FOLDERS``, folders starting with ``.``, virtual
environments, the agents' own folders, a top-level ``uploads/`` (the
Orbital app puts the person's own uploads there), the files of a
vendored folder (``COPIED_FOLDERS``: someone else's), another repository
inside the folder (a clone: its own sessions find its files), a folder
that stages a home of its own (a test's fixtures, a demo's rig:
``_stages_a_home``), and stops after ``WALK_MAX`` files per folder (the
Files tab's limits, ``dashboard/files.py``). A page a command wrote that
is an app's page or a copy of an older one (``_not_a_page_made``: a build's
output, a fixture copied in) never counts.

A session's other files stay reachable from its session page
(``dashboard/session.py``: ``touched``).
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass

PAGES = (".md", ".markdown", ".html", ".htm")
# PDF, slides, sheets, word-processor files. Not .csv (data).
DOCUMENTS = (".pdf", ".pptx", ".ppt", ".key", ".xlsx", ".xls", ".numbers",
             ".docx", ".doc", ".pages")
EXTENSIONS = PAGES + DOCUMENTS
# What a row says it is (``dashboard/feed.py``, the web's marks).
KINDS = {".md": "markdown", ".markdown": "markdown", ".html": "html", ".htm": "html",
         ".pdf": "pdf", ".pptx": "slides", ".ppt": "slides", ".key": "slides",
         ".xlsx": "sheet", ".xls": "sheet", ".numbers": "sheet",
         ".docx": "document", ".doc": "document", ".pages": "document"}
# Beside each agent's own instruction file and folders (core/agents): the
# shared ones.
SHARED_FILES = frozenset({"agents.md", "skill.md"})
SHARED_FOLDERS = frozenset({"orbital", ".agents"})
_rule: tuple[frozenset, frozenset] | None = None

# Markdown and HTML a command wrote (a heredoc, a build script) count too,
# found by their folder and name (``_needle``). False: only documents are
# looked for; the rest of the rule is the same.
PAGES_BY_COMMAND = True

# "Written while the session ran": a script may start writing just before
# the record that ran it, and finish after the session's last record.
SLACK_BEFORE = 5.0
SLACK_AFTER = 60.0
# The walk (dashboard/files.py: _RESOLVE_SKIP_DIRS, MAX_RESOLVE_SCAN).
SKIP_FOLDERS = frozenset({"node_modules", "__pycache__", "venv", "dist", "build"})
# Someone else's files copied in: never an artifact, only what a copy of
# one is told by (``_not_a_page_made``).
COPIED_FOLDERS = frozenset({"vendor"})
SKIP_TOP = frozenset({"uploads"})
WALK_MAX = 50_000
# The session's files are read in pieces of this size.
CHUNK = 1 << 22


def _agents_rule() -> tuple[frozenset, frozenset]:
    global _rule
    if _rule is None:
        from orbital_plugin.core import agents
        files = set(SHARED_FILES) | {a.instruction_file.lower() for a in agents.ALL
                                     if a.instruction_file}
        folders = set(SHARED_FOLDERS) | {f for a in agents.ALL for f in a.own_folders}
        _rule = (frozenset(files), frozenset(folders))
    return _rule


def is_artifact(path: str) -> bool:
    """Whether a file a session wrote counts as an artifact."""
    if not isinstance(path, str) or not path:
        return False
    files, folders = _agents_rule()
    name = os.path.basename(path).lower()
    if not name.endswith(EXTENSIONS) or name in files:
        return False
    parts = os.path.normpath(path).replace("\\", "/").split("/")[:-1]
    return not any(p in folders for p in parts)


def kind(path: str) -> str:
    """``markdown``, ``html``, ``pdf``, ``slides``, ``sheet`` or
    ``document``, by the file's extension (``markdown`` for anything else)."""
    return KINDS.get(os.path.splitext(path)[1].lower(), "markdown")


def written(s, env) -> list[str]:
    """Every file the session created or edited (the app's ``_written``:
    temporary and private paths left out)."""
    from agent_os.onboarding.history import _written
    return _written(s, env)


def of_session(s, env, made=None) -> list[str]:
    """The session's artifacts: those its write tools wrote, then those its
    commands made (``made``: the index's answer for this session,
    ``search.made``), each once."""
    out = [p for p in written(s, env) if is_artifact(p)]
    if made:
        have = set(out)
        out += [p for p in made if p not in have]
    return out


# --------------------------------------------------------------------------
# Made by a command the session ran
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Made:
    """A file a session's command made: ``at`` its time inside the session
    (the modified time when that is inside, else the birth time),
    ``created`` when it was born inside."""
    path: str
    at: float
    created: bool


def folders(workspace: str | None, cwd: str | None, env) -> tuple[str, ...]:
    """Where a session's commands are looked for: its project folder and the
    folder it ran in, each once (one inside the other: the outer), never a
    container, temporary or private folder."""
    out: list[str] = []
    for f in (workspace, cwd):
        if not f or not os.path.isabs(f):
            continue
        f = os.path.normpath(f)
        if env is not None and (env.is_container(f) or env.is_temp(f) or env.is_private(f)):
            continue
        out.append(f)
    keep = []
    for f in out:
        if f in keep or any(f.startswith(k.rstrip(os.sep) + os.sep) for k in out if k != f):
            continue
        keep.append(f)
    return tuple(keep)


class Disk:
    """The files of the kinds an artifact can be under each folder, each
    folder walked once per ``Disk`` (one index refresh): ``[(path, born,
    modified)]``, ``born`` None where the system keeps no birth time; and,
    asked only for a page, the paths git ignores there."""

    def __init__(self):
        self._walked: dict[str, tuple[list, list]] = {}
        self._by_name: dict[str, dict[str, list[tuple[str, float | None, float]]]] = {}

    def _both(self, root: str) -> tuple[list, list]:
        if root not in self._walked:
            self._walked[root] = _walk(root)
        return self._walked[root]

    def files(self, root: str) -> list[tuple[str, float | None, float]]:
        return self._both(root)[0]

    def same_name(self, root: str, name: str) -> list[tuple[str, float | None, float]]:
        """The files under ``root`` called ``name``, vendored ones too."""
        if root not in self._by_name:
            got: dict[str, list[tuple[str, float | None, float]]] = {}
            files, copies = self._both(root)
            for f in files + copies:
                got.setdefault(os.path.basename(f[0]), []).append(f)
            self._by_name[root] = got
        return self._by_name[root].get(name, [])


# What a page's scripts say about where it runs (dashboard/html.py shows the
# note for such a page): a module the browser cannot run from a file, or a
# script at a server's root (a built app's /assets/…).
_SCRIPT = re.compile(r"<script\b([^>]*)>", re.I)
_SRC = re.compile(r"""\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", re.I)
_DEV = (".ts", ".tsx", ".jsx", ".vue", ".svelte")


def page_needs(html: str) -> dict | None:
    """Whether the page's script cannot run from its file: ``{"kind":
    "dev-server" | "server", "script"}`` for the first such script, else
    None."""
    server = None
    for m in _SCRIPT.finditer(html):
        s = _SRC.search(m.group(1))
        if not s:
            continue
        src = next(g for g in s.groups() if g is not None).strip()
        bare = src.split("?", 1)[0].split("#", 1)[0].lower()
        if bare.endswith(_DEV) or bare.startswith("/@") or "/@vite/" in bare:
            return {"kind": "dev-server", "script": src}
        if server is None and bare.startswith("/") and not bare.startswith("//"):
            server = {"kind": "server", "script": src}
    return server


def _read(path: str, cap: int = 1 << 20) -> bytes | None:
    try:
        with open(path, "rb") as fh:
            return fh.read(cap)
    except OSError:
        return None


def _not_a_page_made(m: "Made", roots, disk: "Disk") -> bool:
    """A Markdown or HTML file a command wrote that was not made for a
    person to read: an app's page (its scripts run only on a server: an
    entry page, a build's ``index.html``), or a copy of an older file of
    the same name in the same folders (a build copying ``public/``, a
    fixture copied in)."""
    data = _read(m.path)
    if data is None:
        return True
    if m.path.lower().endswith((".html", ".htm")) \
            and page_needs(data.decode("utf-8", "replace")) is not None:
        return True
    try:
        st = os.stat(m.path)
    except OSError:
        return True
    mine = getattr(st, "st_birthtime", st.st_mtime)
    for r in roots:
        for other, o_born, o_mod in disk.same_name(r, os.path.basename(m.path)):
            if other == m.path or (o_born or o_mod) >= mine:
                continue
            try:
                if os.path.getsize(other) == st.st_size and _read(other) == data:
                    return True
            except OSError:
                continue
    return False


_stores: tuple[str, ...] | None = None


def _stages_a_home(entries) -> bool:
    """Whether one of these folders is a home of its own (an agent keeps its
    sessions there: ``AgentAdapter.session_store``): the folder holding it is
    a machine staged for a run, a test's fixtures or a demo's rig."""
    global _stores
    if _stores is None:
        from orbital_plugin.core import agents
        _stores = tuple(sorted({a.session_store for a in agents.ALL if a.session_store}))
    for e in entries:
        try:
            if e.name.startswith(".") or not e.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        if any(os.path.isdir(os.path.join(e.path, s)) for s in _stores):
            return True
    return False


def _walk(root: str) -> tuple[list, list]:
    """``(files, copies)`` under ``root`` (``Disk``), ``copies`` those under
    ``COPIED_FOLDERS``."""
    _files, own = _agents_rule()
    out: list[tuple[str, float | None, float]] = []
    copies: list[tuple[str, float | None, float]] = []
    seen = 0
    stack = [(root, False)]
    while stack:
        folder, copied = stack.pop()
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except OSError:
            continue
        if folder != root and any(e.name in ("pyvenv.cfg", ".git") for e in entries):
            continue                    # a virtual environment, another repository
        if folder != root and _stages_a_home(entries):
            continue
        dirs = []
        for e in entries:
            name = e.name
            try:
                if e.is_symlink():
                    continue
                if e.is_dir(follow_symlinks=False):
                    if name.startswith(".") or name in SKIP_FOLDERS or name in own \
                            or (folder == root and name in SKIP_TOP):
                        continue
                    dirs.append((e.path, copied or name in COPIED_FOLDERS))
                    continue
            except OSError:
                continue
            seen += 1
            if seen > WALK_MAX:
                return out, copies
            if not name.lower().endswith(EXTENSIONS) or not is_artifact(e.path):
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            (copies if copied else out).append(
                (e.path, getattr(st, "st_birthtime", None), st.st_mtime))
        stack.extend(sorted(dirs, reverse=True))
    return out, copies


def _forms(needle: str) -> list[bytes]:
    """The ways a name can be written in a session's files: as is (both
    Unicode forms), JSON-escaped (``\\u…``, a quote), a space escaped for
    the shell."""
    out: list[bytes] = []
    for n in {needle, unicodedata.normalize("NFC", needle), unicodedata.normalize("NFD", needle)}:
        for f in (n, json.dumps(n)[1:-1], json.dumps(n, ensure_ascii=False)[1:-1]):
            for g in (f, f.replace(" ", "\\\\ ") if " " in f else f):
                b = g.encode("utf-8")
                if b not in out:
                    out.append(b)
    return out


_NAME_BYTES = frozenset(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.")
_ALNUM = frozenset(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


def _bounded(buf: bytes, i: int, j: int, wide: bool) -> bool:
    """Whether ``buf[i:j]`` is a whole name: nothing of a longer name right
    before it (a JSON escape such as ``\\n`` is not) or right after it. A
    name starting with a non-Latin character (``wide``) must not follow one."""
    if i > 0:
        c = buf[i - 1]
        if c in _NAME_BYTES and not (i >= 2 and buf[i - 2] == 0x5C and c in b"ntr"):
            return False
        if wide and c >= 0x80:
            return False
    if j < len(buf):
        c = buf[j]
        if c in _ALNUM or c in b"_-":
            return False
        if c == 0x2E and j + 1 < len(buf) and buf[j + 1] in _ALNUM:
            return False
    return True


def _found_in(buf: bytes, form: bytes, *, first: bool, last: bool) -> bool:
    wide = form[0] >= 0x80
    i = buf.find(form)
    while i >= 0:
        j = i + len(form)
        # judged only with its context in this piece; the overlap carries it on
        if (first or i >= 2) and (last or j + 2 <= len(buf)) and _bounded(buf, i, j, wide):
            return True
        i = buf.find(form, i + 1)
    return False


def named(needles: dict[str, list[bytes]], chunks) -> set[str]:
    """The keys of ``needles`` (each with its forms) one of whose forms is
    in the text ``chunks`` gives (an iterable of bytes), as a whole name."""
    left = {k: v for k, v in needles.items() if v}
    if not left:
        return set()
    keep = max(len(f) for v in left.values() for f in v) + 8
    found: set[str] = set()
    tail = b""
    first = True
    it = iter(chunks)
    nxt = next(it, None)
    while nxt is not None and left:
        cur, nxt = nxt, next(it, None)
        buf = tail + cur
        for k in list(left):
            if any(_found_in(buf, f, first=first, last=nxt is None) for f in left[k]):
                found.add(k)
                del left[k]
        tail = buf[-keep:]
        first = False
    return found


def made_by_commands(*, roots, start: float | None, end: float | None, written,
                     chunks, disk: Disk) -> list[Made]:
    """The files a session's commands made (module docstring): under
    ``roots`` (``folders``), written between ``start`` and ``end`` (epoch
    seconds), not in ``written`` (its write tools' files: each file once),
    named in what ``chunks()`` gives (the session's files as bytes; None:
    this agent cannot say, and nothing is found)."""
    if not roots or not start or not end:
        return []
    lo, hi = start - SLACK_BEFORE, end + SLACK_AFTER
    written = set(written or ())
    cands: dict[str, Made] = {}
    for root in roots:
        for path, born, modified in disk.files(root):
            if path in written or path in cands or not path.lower().endswith(_kinds()):
                continue
            born_in = born is not None and lo <= born <= hi
            mod_in = lo <= modified <= hi
            if born_in or mod_in:
                cands[path] = Made(path, modified if mod_in else born, born_in)
    if not cands:
        return []
    got = chunks()
    if got is None:
        return []
    hits = named({p: _forms(_needle(p, roots, disk)) for p in cands}, got)
    return sorted((cands[p] for p in hits if p.lower().endswith(DOCUMENTS)
                   or not _not_a_page_made(cands[p], roots, disk)), key=lambda m: m.path)


def _kinds() -> tuple[str, ...]:
    return EXTENSIONS if PAGES_BY_COMMAND else DOCUMENTS


def _needle(path: str, roots, disk: Disk) -> str:
    """What the session must name: a document's name; a page's folder and
    name (``deck/index.html``: ``index.html`` or ``README.md`` alone names a
    file in every other folder too), with as many folders before them as
    it takes to name no other file of the same name there (three copies of
    ``site/index.html``: ``rig/site/index.html``), up to the whole path."""
    if path.lower().endswith(DOCUMENTS):
        return os.path.basename(path)
    parts = path.split(os.sep)
    others = [o[0].split(os.sep) for r in roots for o in disk.same_name(r, parts[-1])
              if o[0] != path]
    for k in range(2, len(parts)):
        tail = parts[-k:]
        if not any(o[-k:] == tail for o in others):
            return "/".join(tail)
    return path
