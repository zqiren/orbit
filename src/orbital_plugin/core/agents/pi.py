# SPDX-License-Identifier: GPL-3.0-or-later
"""Pi: read and started, not plugged into.

Sessions: ``~/.pi/agent/sessions/--<cwd>--/<ts>_<id>.jsonl``,
read by the app's ``sources/pi.py``; one session converts to the app's rows.
Read (``reads``): its sessions are in the scan, search, the dashboard and
the recap. No token reader (no figure, never zero) and no plug-in side:
Orbit is not installed inside it.

**Started** (``starts``): the launcher opens ``pi`` in the folder, its own
interactive screen (``pi --help`` 1.5.0: ``pi [options] [--] [@files...]
[messages...]``), bare with nothing typed or with a typed task as its first
message (``takes_message``). No session of another agent continued in it
(no landing, no hooks: ``receives`` is off).

**Its own sessions reopen** (``resume``): ``pi --session <file>``, nothing
typed (its ``docs/cli.md``: "Opens a session by file path or full/partial
ID, and resumes it in its working directory"). Given the session file the
reader read, not its id: an id that only matches sessions stored for
another folder makes Pi offer to fork it instead, and a custom
``sessionDir`` is found the same way.

**Other agents' sessions in its own list** (``core/listed.py``), by writing
a session file in Pi's documented format (its ``docs/session-format.md``,
version 3) into its sessions folder for that working folder
(docs/evidence/native-list/REPORT-2.md, Part 2):

* the header (``cwd`` the folder), then each message of the short session
  as a ``message`` entry chained by ``parentId``: the person's as ``user``,
  the agent's as ``assistant`` text (no tool calls: those would need
  results; the stubs are lines of text);
* Orbit's mark, a documented ``custom`` entry (``customType``
  ``orbit-carried``: the original's ref and when Orbit's part ends), which
  Pi keeps out of the model's context;
* a ``session_info`` entry naming the session after the original and its
  agent (Pi's selector shows the name instead of the first message);
* every time at the original's last activity, a millisecond apart: Pi's
  list sorts by the newest message time inside the file.

A fixed id per original and folder (``claude_short.listed_id``); the file
is written whole to a temporary name and moved into place, and rewritten
only while its fingerprint (size, last entry's id) is what Orbit wrote.
Pi's own docs say a session is removed by deleting its file.
"""

from __future__ import annotations

import errno
import glob
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

from orbital_plugin.core.agents.base import AgentAdapter, StartShape

# The ``custom`` entry's ``customType``: Orbit's mark.
MARK_TYPE = "orbit-carried"
# What an assistant entry written by Orbit says produced it: no model did.
_WRITER = {"api": "orbit", "provider": "orbit", "model": "orbit-carried"}
_NO_USAGE = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "totalTokens": 0,
             "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0}}


def _iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def _ms(t: datetime) -> int:
    return int(round(t.timestamp() * 1000))


def sessions_dir(home: str | None, folder: str) -> str:
    """Where Pi lists ``folder``'s sessions: ``--<folder>--`` under its
    sessions folder (the leading separator dropped, ``/ \\ :`` as ``-``), or
    a custom ``sessionDir``, which Pi keeps flat."""
    from agent_os.onboarding.sources.pi import SOURCE
    dirs = SOURCE.session_dirs(home or os.path.expanduser("~"))
    if len(dirs) > 1:
        return dirs[-1]
    safe = folder.lstrip("/\\")
    for ch in "/\\:":
        safe = safe.replace(ch, "-")
    return os.path.join(dirs[0], f"--{safe}--")


def _entries(short, folder: str, sid: str, at: datetime) -> list[dict]:
    t = at.astimezone(timezone.utc)
    out: list[dict] = [{"type": "session", "version": 3, "id": sid, "timestamp": _iso(t),
                        "cwd": folder}]
    parent = None
    for role, text in short.messages():
        eid = uuid.uuid4().hex[:8]
        if role == "user":
            msg = {"role": "user", "content": text, "timestamp": _ms(t)}
        else:
            msg = {"role": "assistant", "content": [{"type": "text", "text": text}], **_WRITER,
                   "usage": _NO_USAGE, "stopReason": "stop", "timestamp": _ms(t)}
        out.append({"type": "message", "id": eid, "parentId": parent, "timestamp": _iso(t),
                    "message": msg})
        parent = eid
        t += timedelta(milliseconds=1)
    source = f"{short.agent}:{short.native_id}" if short.agent and short.native_id else None
    mark = uuid.uuid4().hex[:8]
    out.append({"type": "custom", "id": mark, "parentId": parent, "timestamp": _iso(t),
                "customType": MARK_TYPE, "data": {"source": source, "landedAt": _iso(t)}})
    out.append({"type": "session_info", "id": uuid.uuid4().hex[:8], "parentId": mark,
                "timestamp": _iso(t), "name": short.listed_title()})
    return out


def fingerprint(path: str) -> list | None:
    """``[size, id of the last entry]``: what changes when Pi adds anything."""
    from orbital_plugin.core.agents.base import json_lines_newest_first
    try:
        size = os.path.getsize(path)
        last = next((r["id"] for r in json_lines_newest_first(path, lambda ln: b'"id"' in ln)
                     if isinstance(r.get("id"), str)), None)
    except OSError:
        return None
    return [size, last]


def write_session(short, folder: str, directory: str, *, session_id: str, at: float,
                  replace: list | None = None) -> tuple[str, str]:
    """Write ``short`` as a Pi session of ``folder`` in ``directory``:
    ``(session id, path)``. A file of this id already there is rewritten only
    while its fingerprint is ``replace`` (else ``FileExistsError``, checked
    again just before the move)."""
    t = datetime.fromtimestamp(at, timezone.utc)
    os.makedirs(directory, exist_ok=True)
    there = sorted(glob.glob(os.path.join(glob.escape(directory), f"*_{session_id}.jsonl")))
    path = there[0] if there else os.path.join(
        directory, f"{_iso(t).replace(':', '-').replace('.', '-')}_{session_id}.jsonl")
    tmp = path + ".orbit-tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for e in _entries(short, folder, session_id, t):
                fh.write(json.dumps(e, ensure_ascii=False) + "\n")
        if (fingerprint(path) != list(replace)) if replace is not None \
                else os.path.exists(path):
            raise FileExistsError(errno.EEXIST, "a session file is there", path)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return session_id, path


def carried(path: str):
    """The ``core.carried.Mark`` of a session file ``write_session`` wrote:
    its first message is the short session's lead and Orbit's ``custom``
    entry says where Orbit's part ends. None for any other file."""
    from orbital_plugin.core import carried as rule
    first = True
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                if rec.get("type") == "message" and first:
                    first = False
                    msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
                    content = msg.get("content")
                    if isinstance(content, list):
                        content = " ".join(b.get("text") or "" for b in content
                                           if isinstance(b, dict) and b.get("type") == "text")
                    if msg.get("role") != "user" or not rule.is_lead(content):
                        return None
                elif rec.get("type") == "custom" and rec.get("customType") == MARK_TYPE:
                    if first:
                        return None
                    data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
                    landed = data.get("landedAt") if isinstance(data.get("landedAt"), str) \
                        else rec.get("timestamp")
                    source = data.get("source") if isinstance(data.get("source"), str) else None
                    return rule.Mark(after=landed, source=source, landed_at=landed, how="mark")
    except OSError:
        return None
    return None


class Pi(AgentAdapter):
    slug = "pi"
    name = "Pi"
    manifest_file = "pi.yaml"
    reader_module = "agent_os.onboarding.sources.pi"
    converts = True
    # ``pi "<task>"``: the interactive screen with the task sent as its first
    # message; bare with nothing typed. Proven with a stand-in model
    # (docs/evidence/send-probe/REPORT.md §1, §3: no credentials here for a
    # real one).
    start = StartShape(interactive=("{prompt}",))
    # ``pi --session <session file>``: one of its own sessions reopened.
    resume = ("--session", "{session}")

    def interactive_command(self, prompt: str | None = None):
        """``pi <task>``, as proven; a task that starts with ``-`` goes after
        ``--`` (its ``--help``: ``pi [options] [--] [@files...]
        [messages...]``), never read as an option."""
        if prompt and prompt.startswith("-"):
            from orbital_plugin.core.agents.base import Launch
            return Launch((self.command, "--", prompt))
        return super().interactive_command(prompt)

    def reopen_id(self, native_id, path):
        """The session's own file (``.jsonl``), when it is still there."""
        if super().reopen_id(native_id, path) is None or not isinstance(path, str):
            return None
        if not (os.path.isabs(path) and path.endswith(".jsonl") and os.path.isfile(path)):
            return None
        return path if super().reopen_id(path, path) else None

    def carried(self, path: str):
        return carried(path)

    # Its list (``pi --resume``) is the folder's session files, newest
    # message first, named by ``session_info`` (REPORT-2.md Part 2).
    lists_others = True

    def list_short_session(self, short, folder: str, *, home: str | None, at: float,
                           replace: tuple | None = None) -> tuple[str, str] | None:
        from orbital_plugin.core.agents import claude_short
        sid = claude_short.listed_id(f"{short.agent}:{short.native_id}", folder)
        return write_session(short, folder, sessions_dir(home, folder), session_id=sid, at=at,
                             replace=list(replace) if replace is not None else None)

    def listed_fingerprint(self, path: str) -> list | None:
        return fingerprint(path)

    def unlist(self, path: str) -> None:
        os.remove(path)


ADAPTER = Pi()
