# SPDX-License-Identifier: GPL-3.0-or-later
"""Claude Code and the short session (``core/short_session.py``): a session
file read as items, and a short session written as a session of Claude
Code's own.

**Reading.** The rows the app's conversion reads (``session_import``
``_claude_turns``, by its own helpers: the user's words by
``_claude_user_text`` and ``_cleaned``, so Orbital's own injected turns and
command plumbing drop out the same way), in order: the user's words, the
agent's text blocks, and each ``tool_use`` as a stub. Thinking, tool
results, sidechain rows (older in-file sub-agents) and synthetic rows are
never read.

**Writing.** One new file ``<claude home>/projects/<folder slug>/<new
id>.jsonl``, in the shape Claude Code 2.1.330 writes and that was listed,
opened and continued (docs/evidence/native-session/REPORT.md §A):

* each message a ``user`` or ``assistant`` row chained by ``parentUuid``,
  with ``sessionId``, ``cwd``, ``version``, ``userType: external``;
* ``entrypoint: "cli"``: a session marked ``sdk-cli`` (``claude -p``) is
  left out of Claude Code's picker (seen there, and its docs say so);
* the agent's words as one text block per turn, tool calls inside it as
  stub lines (no ``tool_use`` blocks: those would need results, ids and
  Claude Code's own tool names);
* no ``model`` on the replies: another vendor's model name made Claude
  Code say "Session model … could not be restored" (harmless; leaving it
  out avoids the line);
* after the messages, one ``orbit-carried`` row (``MARK_TYPE``): the
  original's ref and when it was landed. Claude Code keeps a session with
  a row of a record type it does not know in its list and previews it
  (docs/evidence/native-list/REPORT.md, question 3); the entry points that
  would also mark it (``sdk-*``) hide it there, so they are not used;
* the original's title as a ``custom-title`` row, which the picker shows;
* written ahead of time into the list (``core/listed.py``), also a ``tag``
  row naming the source agent, the file's modified time set to the
  original's last activity, and a fixed id per original and folder
  (``listed_id``); rewritten only while its ``fingerprint`` is what Orbit
  wrote.

The file is created new (never over another), written whole to a
temporary name and moved into place.

**Reading the mark back** (``carried``, ``core/carried.py``'s rule): the
file opens with the short session's lead; the ``orbit-carried`` row says
where Orbit's part ends. A file landed before the row existed is
recognised by what the old writer always wrote: the lead as the first row,
every row in exactly ``_ROW_KEYS`` with ``version`` ``FORMAT_VERSION`` and
``entrypoint`` ``cli``, replies with no ``model``, the rows a millisecond
apart (``how = "shape"``).
"""

from __future__ import annotations

import errno
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

# The Claude Code version whose format this writes (the native-session test).
FORMAT_VERSION = "2.1.330"
# Tools that change the file they name (the stand-in lists those files).
WRITE_TOOLS = frozenset({"Edit", "MultiEdit", "Write", "NotebookEdit"})
# Orbit's own record type: the copy's source and landing time.
MARK_TYPE = "orbit-carried"
# Every message row this writer writes has exactly these keys.
_ROW_KEYS = frozenset({"parentUuid", "isSidechain", "userType", "cwd", "sessionId", "version",
                       "entrypoint", "type", "message", "uuid", "timestamp"})


def session_items(path: str, folder: str | None = None) -> list:
    from agent_os.onboarding.session_import import _claude_user_text, _cleaned
    from agent_os.onboarding.sources._common import iter_json_lines

    from orbital_plugin.core import short_session as ss
    out: list = []
    for rec in iter_json_lines(path):
        if not isinstance(rec, dict) or rec.get("isSidechain") is True:
            continue
        if folder is None and isinstance(rec.get("cwd"), str):
            folder = rec["cwd"]
        kind = rec.get("type")
        at = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
        if kind == "user":
            text = _claude_user_text(rec)
            if text is None:
                continue
            text = _cleaned(text)
            if text:
                out.append(ss.Item(ss.USER, text=text, at=at))
        elif kind == "assistant":
            msg = rec.get("message")
            if not isinstance(msg, dict) or msg.get("model") == "<synthetic>" \
                    or rec.get("isApiErrorMessage"):
                continue
            content = msg.get("content")
            blocks = ([{"type": "text", "text": content}] if isinstance(content, str)
                      else content if isinstance(content, list) else [])
            for b in blocks:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and (b.get("text") or "").strip():
                    out.append(ss.Item(ss.AGENT, text=b["text"], at=at))
                elif b.get("type") == "tool_use":
                    name = b.get("name") or "tool"
                    out.append(ss.Item(ss.TOOL, name=name, at=at,
                                       target=ss.tool_target(b.get("input"), folder),
                                       writes=name in WRITE_TOOLS))
                # thinking, redacted_thinking, anything else: never read
    return out


def _shaped(rec) -> bool:
    """A message row as this writer writes it (and as the writer before the
    mark wrote it)."""
    if not isinstance(rec, dict) or set(rec) != _ROW_KEYS or rec.get("type") not in (
            "user", "assistant"):
        return False
    msg = rec.get("message")
    return (rec.get("version") == FORMAT_VERSION and rec.get("entrypoint") == "cli"
            and rec.get("userType") == "external" and rec.get("isSidechain") is False
            and isinstance(msg, dict) and "model" not in msg)


def _at(rec) -> datetime | None:
    try:
        return datetime.fromisoformat(rec["timestamp"].replace("Z", "+00:00"))
    except (KeyError, TypeError, AttributeError, ValueError):
        return None


def carried(path: str):
    """The ``core.carried.Mark`` of a session file this module wrote, else
    None. Any other file is decided by its first row."""
    from agent_os.onboarding.sources._common import iter_json_lines

    from orbital_plugin.core import carried as rule
    rows = iter_json_lines(path)
    first = next(rows, None)
    msg = first.get("message") if isinstance(first, dict) else None
    if not (isinstance(first, dict) and first.get("type") == "user" and isinstance(msg, dict)
            and rule.is_lead(msg.get("content"))):
        return None
    shaped = _shaped(first) and first.get("parentUuid") is None
    prev, open_run = first, shaped
    for rec in rows:
        if rec.get("type") == MARK_TYPE:
            landed = rec.get("landedAt") if isinstance(rec.get("landedAt"), str) else None
            source = rec.get("source") if isinstance(rec.get("source"), str) else None
            return rule.Mark(after=landed or prev.get("timestamp"), source=source,
                             landed_at=landed, how="mark")
        if not open_run or rec.get("type") not in ("user", "assistant"):
            continue
        a, b = _at(prev), _at(rec)
        if _shaped(rec) and rec.get("parentUuid") == prev.get("uuid") and a and b \
                and b - a == timedelta(milliseconds=1):
            prev = rec
        else:
            open_run = False        # the person's own part began
    if not shaped:
        return None
    return rule.Mark(after=prev.get("timestamp"), how="shape")


def _stamp(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def listed_id(source: str, folder: str) -> str:
    """The session id of the copy of ``source`` (``<agent>:<native id>``)
    written ahead of time into ``folder``'s list (``core/listed.py``): the
    same every time, so a lost state file never makes a second copy."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"orbit-listed:{source}@{folder}"))


def fingerprint(path: str) -> tuple[int, str | None] | None:
    """``(size, uuid of the last row that has one)`` of a session file: what
    changes when Claude Code adds anything to it (opening it adds rows,
    docs/evidence/native-list/REPORT.md Q2). None when it is gone."""
    from orbital_plugin.core.agents.base import json_lines_newest_first
    try:
        size = os.path.getsize(path)
        last = next((r["uuid"] for r in json_lines_newest_first(path, lambda ln: b'"uuid"' in ln)
                     if isinstance(r.get("uuid"), str)), None)
    except OSError:
        return None
    return size, last


def _message_rows(messages, base: dict, parent: str | None, t: datetime) -> list[dict]:
    """The message rows of ``messages`` (``(role, text)``), chained from
    ``parent``, stamped from ``t`` on a millisecond apart."""
    rows = []
    for role, text in messages:
        u = str(uuid.uuid4())
        if role == "user":
            message = {"role": "user", "content": text}
            kind = "user"
        else:
            message = {"id": "msg_" + uuid.uuid4().hex, "type": "message", "role": "assistant",
                       "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                       "stop_sequence": None,
                       "usage": {"input_tokens": 0, "cache_creation_input_tokens": 0,
                                 "cache_read_input_tokens": 0, "output_tokens": 0}}
            kind = "assistant"
        rows.append({"parentUuid": parent, **base, "type": kind, "message": message, "uuid": u,
                     "timestamp": _stamp(t)})
        parent = u
        t += timedelta(milliseconds=1)
    return rows


def written_messages(path: str) -> list[tuple[str, str]]:
    """``(role, text)`` of the message rows this writer wrote in ``path``, in
    order (what ``short.messages()`` gave it)."""
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            msg = rec.get("message") if isinstance(rec, dict) else None
            if not isinstance(msg, dict) or rec.get("type") not in ("user", "assistant"):
                continue
            content = msg.get("content")
            if isinstance(content, list):
                content = "".join(b.get("text") or "" for b in content if isinstance(b, dict))
            out.append(("user" if rec["type"] == "user" else "agent", content or ""))
    return out


def append_messages(path: str, messages, now: datetime) -> None:
    """Add ``messages`` (``(role, text)``) at the end of a session file this
    writer wrote, chained from its last message row, stamped from ``now``:
    the file only grows (``codex_list.py``: Codex's import takes an update
    only when the file grew by appending)."""
    last = None
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("type") in ("user", "assistant"):
                last = rec
    if last is None:
        raise ValueError("no message row to follow")
    base = {k: last[k] for k in ("isSidechain", "userType", "cwd", "sessionId", "version",
                                 "entrypoint")}
    rows = _message_rows(messages, base, last.get("uuid"), now.astimezone(timezone.utc))
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


# Claude Code cuts a project folder's name to this many UTF-16 units.
NAME_UNITS = 200


def project_dir_name(folder: str) -> str:
    """The name Claude Code gives the project folder of ``folder`` (its real
    path), by its own rule (2.1.332, ``eU`` in its binary, run beside this on
    a table of invented paths): every UTF-16 unit that is not
    ``[A-Za-z0-9]`` becomes ``-`` (an emoji is two units, two dashes); a
    name over ``NAME_UNITS`` keeps its first 200 and gets ``-`` and the
    path's 32-bit string hash (``(h << 5) - h + unit``, as JavaScript's
    ``|0``) in base 36. The app's ``claude_project_slug`` (``vendor/``)
    counts code points and never cuts: the same for every folder with
    neither a character outside the Basic Multilingual Plane nor a name
    over 200."""
    real = os.path.realpath(folder)
    data = real.encode("utf-16-le")
    units = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
    name = "".join(chr(u) if 48 <= u <= 57 or 65 <= u <= 90 or 97 <= u <= 122 else "-"
                   for u in units)
    if len(name) <= NAME_UNITS:
        return name
    h = 0
    for u in units:
        h = ((h << 5) - h + u) & 0xFFFFFFFF
    h = abs(h - (1 << 32) if h >= 1 << 31 else h)
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    code = ""
    while True:
        h, r = divmod(h, 36)
        code = digits[r] + code
        if not h:
            break
    return f"{name[:NAME_UNITS]}-{code}"


def write_session(short, folder: str, projects_dir: str, *, now: datetime | None = None,
                  session_id: str | None = None, tag: str | None = None,
                  mtime: float | None = None, replace: tuple | None = None,
                  title: str | None = None) -> tuple[str, str]:
    """Write ``short`` as a new Claude Code session of ``folder`` under
    ``projects_dir`` (``<claude home>/projects``): ``(session id, path)``.
    The rows are stamped from ``now`` on, a millisecond apart, so the
    session is the folder's newest.

    Written ahead of time (``core/listed.py``): ``tag`` adds a ``tag`` row
    after the title (the list shows it as "· #<tag>" on the row's second
    line, REPORT.md Q1); ``mtime`` is the file's modified time, which the
    list sorts and dates by; ``replace`` is the fingerprint the file at the
    path must still have to be rewritten whole (else ``FileExistsError``,
    checked again just before the move); ``title`` replaces the original's
    as the ``custom-title``."""
    sid =session_id or str(uuid.uuid4())
    t = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    base = {"isSidechain": False, "userType": "external", "cwd": folder, "sessionId": sid,
            "version": FORMAT_VERSION, "entrypoint": "cli"}
    messages = short.messages()
    rows = _message_rows(messages, base, None, t)
    t += timedelta(milliseconds=len(messages))
    source = f"{short.agent}:{short.native_id}" if short.agent and short.native_id else None
    rows.append({"type": MARK_TYPE, "source": source, "landedAt": _stamp(t), "sessionId": sid})
    title = short.title if title is None else title
    if title:
        rows.append({"type": "custom-title", "customTitle": title, "sessionId": sid})
    if tag:
        rows.append({"type": "tag", "tag": tag, "sessionId": sid})
    d = os.path.join(projects_dir, project_dir_name(folder))
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, sid + ".jsonl")
    tmp = path + ".orbit-tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        if mtime is not None:
            os.utime(tmp, (mtime, mtime))
        if (fingerprint(path) != tuple(replace)) if replace is not None \
                else os.path.exists(path):
            raise FileExistsError(errno.EEXIST, "a session file is there", path)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return sid, path
