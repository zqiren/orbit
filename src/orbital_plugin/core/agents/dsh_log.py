# SPDX-License-Identifier: GPL-3.0-or-later
"""DeepSeek Harness's session log, with the standard library only: what the
hook needs (the record step's gate, whether the person spoke before) and
what the reader (``dsh_reader.py``) builds on. The format is described
there.

``zstandard`` (already a dependency, for Codex's compressed sessions) is
imported only when a compressed log is opened.
"""

from __future__ import annotations

import io
import json
import os
import re

HOME_ENV = "DSH_HOME"
SESSIONS = "sessions"
LOG_RE = re.compile(r"session(?:\.v(\d+))?\.jsonl(\.zstd)?")
PERSON = "user"
# What a tool call does to the file it names (own_reader's words).
CREATE, EDIT, READ = "create", "edit", "read"
# The tool calls' keys that hold a file's text or a patch: never kept.
BULKY = ("content", "old_string", "new_string", "old_str", "new_str", "file_text", "input")
_PATCH_FILE_RE = re.compile(r"^\*\*\* (Add|Update|Delete) File:\s*(.+?)\s*$")
_PATCH_MOVE_RE = re.compile(r"^\*\*\* Move to:\s*(.+?)\s*$")


def home(env=None) -> str:
    """``$DSH_HOME``, else ``~/.dsh``."""
    env = os.environ if env is None else env
    return os.path.expanduser(env.get(HOME_ENV) or "~/.dsh")


def generation(name: str) -> tuple[int, int] | None:
    """``(format generation, 1 when compressed)`` of a log's file name; None
    for any other file (``session.lock``)."""
    m = LOG_RE.fullmatch(name)
    if not m:
        return None
    return (int(m.group(1) or 0), 1 if m.group(2) else 0)


def log_in(session_dir: str) -> str | None:
    """The log of one session folder: the highest generation."""
    try:
        names = os.listdir(session_dir)
    except OSError:
        return None
    best = max(((g, n) for n in names if (g := generation(n)) is not None), default=None)
    return os.path.join(session_dir, best[1]) if best else None


def find_log(session_id: str, env=None) -> str | None:
    """The log of session ``session_id`` under ``$DSH_HOME/sessions``, in
    whichever folder group it is."""
    if not session_id or "/" in session_id or os.sep in session_id or session_id.startswith("."):
        return None
    base = os.path.join(home(env), SESSIONS)
    try:
        groups = os.listdir(base)
    except OSError:
        return None
    for g in groups:
        log = log_in(os.path.join(base, g, session_id))
        if log:
            return log
    return None


def lines(path: str):
    """The log's lines: across every Zstandard frame of a ``.zstd`` file (a
    torn last frame ends the read; what came before stays), or the plain
    lines."""
    if not path.endswith(".zstd"):
        with open(path, encoding="utf-8", errors="replace") as fh:
            yield from fh
        return
    import zstandard
    with open(path, "rb") as raw:
        reader = zstandard.ZstdDecompressor().stream_reader(raw, read_across_frames=True)
        text = io.TextIOWrapper(reader, encoding="utf-8", errors="replace")
        try:
            yield from text
        except zstandard.ZstdError:
            return


def records(path: str, *, head_only: bool = False):
    """The log's JSON objects in order (a damaged line skipped);
    ``head_only``: the first alone."""
    for line in lines(path):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            yield rec
            if head_only:
                return


def header(path: str) -> dict:
    """The log's header record (``type: session``), or ``{}``."""
    try:
        for rec in records(path, head_only=True):
            return rec if rec.get("type") == "session" else {}
    except OSError:
        return {}
    return {}


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n\n".join(b["text"] for b in content
                       if isinstance(b, dict) and b.get("type") == "text"
                       and isinstance(b.get("text"), str))


def person_words(rec: dict) -> str | None:
    """The person's words of a ``user/message`` record (``source.kind``
    ``user``), else None: the harness's and plugins' own context is not."""
    if rec.get("type") != "user/message":
        return None
    data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
    src = data.get("source") if isinstance(data.get("source"), dict) else {}
    return text_of(data.get("content")) if src.get("kind") == PERSON else None


def parse_args(raw) -> dict:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def patch_files(patch: str) -> list[tuple[str, str]]:
    """``[(kind, path)]`` an ``apply_patch`` text names: CREATE for an added
    file, EDIT for an updated one and for where a file moved to; a deleted
    file is neither."""
    out: list[tuple[str, str]] = []
    for line in (patch or "").splitlines():
        m = _PATCH_FILE_RE.match(line)
        if m:
            if m.group(1) != "Delete":
                out.append((CREATE if m.group(1) == "Add" else EDIT, m.group(2)))
            continue
        m = _PATCH_MOVE_RE.match(line)
        if m:
            out.append((EDIT, m.group(1)))
    return out


def file_ops(name: str, raw_args, result: dict | None) -> list[tuple[str | None, str | None, dict]] | None:
    """What one tool call did to files: ``[(kind, path, small args)]`` (kind
    CREATE, EDIT, READ, or None when the call failed and wrote nothing;
    path absolute where the result says so); None for a tool that names no
    file the reader knows (``bash`` and the rest). ``result``: ``{"error",
    "meta"}`` of its ``tool/result``, None when none was recorded."""
    args = parse_args(raw_args)
    low = (name or "").lower()
    failed = bool(result and result.get("error"))
    meta = result.get("meta") if isinstance(result, dict) and isinstance(result.get("meta"), dict) else {}
    small = {k: v for k, v in args.items() if k not in BULKY}
    if low == "apply_patch":
        files = patch_files(args.get("input") if isinstance(args.get("input"), str) else "")
        return [(None if failed else kind, p, {"path": p}) for kind, p in files] or None
    path = meta.get("path") if isinstance(meta.get("path"), str) and meta["path"] else None
    path = path or next((args[k] for k in ("file_path", "path") if isinstance(args.get(k), str)
                         and args[k].strip()), None)
    if low == "write":
        kind = EDIT if meta.get("operation") == "update" else CREATE
    elif low == "edit":
        kind = EDIT
    elif low == "str_replace_editor":
        kind = {"create": CREATE, "str_replace": EDIT, "insert": EDIT,
                "view": READ}.get(args.get("command"))
    elif low == "read":
        kind = READ
    else:
        return None
    if failed and kind in (CREATE, EDIT):
        kind = None
    if path:
        small = {**{k: v for k, v in small.items() if k not in ("file_path", "path")}, "path": path}
    return [(kind, path, small)]


def last_round(path: str) -> tuple[str | None, list, dict]:
    """``(the session's folder, the tool calls since the person's last
    message as (name, arguments text, call id), results by call id)``."""
    cwd = None
    calls: list = []
    results: dict = {}
    for rec in records(path):
        rtype = rec.get("type")
        if rtype == "session":
            cwd = rec.get("cwd") if isinstance(rec.get("cwd"), str) else None
            continue
        if person_words(rec) is not None:
            calls, results = [], {}
            continue
        data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
        if rtype == "assistant/message":
            msg = data.get("message") if isinstance(data.get("message"), dict) else {}
            for b in msg.get("content") if isinstance(msg.get("content"), list) else ():
                if isinstance(b, dict) and b.get("type") == "tool-call":
                    calls.append((b.get("name") or "", b.get("arguments"), b.get("id")))
        elif rtype == "tool/result":
            msg = data.get("message") if isinstance(data.get("message"), dict) else {}
            if isinstance(msg.get("toolCallId"), str):
                results[msg["toolCallId"]] = {"error": msg.get("isError") is True,
                                              "meta": data.get("meta")}
    return cwd, calls, results


def round_tool_rows(path: str) -> list[dict]:
    """The file-writing tool calls of the last round as the app's rows
    (``{"name", "arguments"}``, what ``worker_turn_changed_files`` reads),
    paths made absolute against the session's folder; a call that failed
    wrote nothing and is left out."""
    cwd, calls, results = last_round(path)
    rows: list[dict] = []
    for name, args, cid in calls:
        ops = file_ops(name, args, results.get(cid)) or []
        paths = [p if os.path.isabs(p) or not cwd else os.path.join(cwd, p)
                 for kind, p, _small in ops if kind in (CREATE, EDIT) and p and p.strip()]
        if not paths:
            continue
        if name.lower() == "apply_patch":
            rows.append({"name": "apply_patch",
                         "arguments": {"changes": [{"path": p} for p in paths]}})
        else:
            rows.append({"name": name, "arguments": {"file_path": paths[0]}})
    return rows


def earlier_person_message(path: str | None, prompt: str) -> bool | None:
    """Whether the log holds a message from the person other than
    ``prompt`` (which may be written already). No log yet: none."""
    if not path:
        return None
    if not os.path.exists(path):
        return False
    want = " ".join((prompt or "").split())
    skipped = False
    try:
        for rec in records(path):
            text = person_words(rec)
            if text is None:
                continue
            if not skipped and " ".join(text.split()) == want:
                skipped = True
                continue
            return True
    except OSError:
        return None
    return False
