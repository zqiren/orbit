# SPDX-License-Identifier: GPL-3.0-or-later
"""Sessions an agent started, not a person, so the lists and the search
put the person's own conversations first.

What the records say, checked on a real machine (2026-11-23):

* **Headless runs.** An agent that records how a session was started says
  so in the session's own file (each adapter's ``headless_run``: Claude
  Code's ``claude -p``, Codex's ``codex exec``): a one-shot run with nobody
  at the keyboard. Who started it is not recorded, so it ranks after the
  person's sessions.
* **The Orbital app's dispatches.** The Orbital app drives every agent
  through its SDK, so a chat the person had with an agent there and a task
  the app's manager handed an agent look the same in the agent's own
  records. The app's session file says which is which
  (``<project>/orbital/sessions/<app session>.jsonl``): ``sub_agent_thread``
  rows name each agent session the app session used (``handle`` and
  ``thread.session_id``), ``session_start`` names the agent the chat is
  pinned to (``pinned_target``) and each of the person's messages names
  the agent it went to (``target``; the app's own rows are
  ``source: daemon``). An agent session whose agent the person never
  addressed in that app session was started by an agent: by the person's
  own session there when there is one (its parent), else by the app's
  manager (no parent the dashboard knows).
* **Sub-agents a session started inside itself** (Claude Code's) are not
  sessions of their own here: their files are the session's
  (``core/agents/claude_subagents.py``).

``started_by(sessions, workspace)`` answers ``{(agent, native id): parent
ref or None}`` for the sessions an agent started; a session not in it is
the person's. ``order`` puts a list in that order: the person's sessions
newest first, each followed by the ones it started (folded under it), then
the rest, newest first. Both read only; the files read are cached by size
and modification time, and an app session file that grew is read from
where the last read stopped.
"""

from __future__ import annotations

import json
import os
import threading

_lock = threading.Lock()
_heads: dict[str, tuple] = {}       # session file -> (mtime_ns, size, headless)
_apps: dict[str, dict] = {}         # app session file -> parse state


# --------------------------------------------------------------------------
# Headless runs: the session's own file
# --------------------------------------------------------------------------


def headless(agent: str, path: str) -> bool:
    """Whether the session's own file says it was a headless run (the
    agent's adapter reads it: ``headless_run``)."""
    from orbital_plugin.core import agents
    adapter = agents.get(agent)
    if adapter is None or not path:
        return False
    try:
        st = os.stat(path)
    except OSError:
        return False
    key = (st.st_mtime_ns, st.st_size)
    with _lock:
        got = _heads.get(path)
    if got and got[:2] == key:
        return got[2]
    try:
        value = bool(adapter.headless_run(path))
    except Exception:
        value = False
    with _lock:
        _heads[path] = (*key, value)
    return value


# --------------------------------------------------------------------------
# The Orbital app's dispatches: the app's session files
# --------------------------------------------------------------------------


def _new_state() -> dict:
    return {"offset": 0, "size": 0, "mtime": 0, "ino": None, "pinned": None,
            "person": set(), "threads": []}   # threads: [(handle, native id, first seen)]


def _take(state: dict, line: bytes) -> None:
    if b'"session_start"' not in line and b'"sub_agent_thread"' not in line \
            and not line.startswith(b'{"role": "user"'):
        return
    try:
        rec = json.loads(line)
    except ValueError:
        return
    if not isinstance(rec, dict):
        return
    event = rec.get("event")
    if event == "session_start" and rec.get("role") == "meta":
        if state["pinned"] is None and isinstance(rec.get("pinned_target"), str):
            state["pinned"] = rec["pinned_target"]
    elif event == "sub_agent_thread":
        thread = rec.get("thread") if isinstance(rec.get("thread"), dict) else {}
        sid, handle = thread.get("session_id"), rec.get("handle")
        if isinstance(sid, str) and sid and isinstance(handle, str):
            if not any(t[1] == sid for t in state["threads"]):
                state["threads"].append((handle, sid, rec.get("timestamp") or ""))
    elif rec.get("role") == "user" and rec.get("source") != "daemon":
        if isinstance(rec.get("target"), str) and rec["target"]:
            state["person"].add(rec["target"])


def _read_app_file(path: str) -> dict | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    with _lock:
        state = _apps.get(path)
    if state is not None and (state["mtime"], state["size"]) == (st.st_mtime_ns, st.st_size):
        return state
    if state is None or state["ino"] != st.st_ino or st.st_size < state["offset"]:
        state = _new_state()
    try:
        with open(path, "rb") as fh:
            fh.seek(state["offset"])
            data = fh.read()
    except OSError:
        return None
    end = data.rfind(b"\n") + 1      # a line still being written waits for the next read
    for line in data[:end].split(b"\n"):
        if line:
            _take(state, line)
    state.update(offset=state["offset"] + end, size=st.st_size, mtime=st.st_mtime_ns,
                 ino=st.st_ino)
    with _lock:
        _apps[path] = state
    return state


def app_dispatched(workspace: str) -> dict[tuple[str, str], str | None]:
    """``{(agent, native id): parent native id or None}`` for the agent
    sessions the Orbital app ran in this project for an agent the person
    did not address."""
    folder = os.path.join(workspace, "orbital", "sessions")
    try:
        files = [e.path for e in os.scandir(folder)
                 if e.name.endswith(".jsonl") and e.is_file()]
    except OSError:
        return {}
    person: set[tuple[str, str]] = set()
    dispatched: dict[tuple[str, str], str | None] = {}
    for path in files:
        state = _read_app_file(path)
        if not state or not state["threads"]:
            continue
        mine = set(state["person"])
        if state["pinned"]:
            mine.add(state["pinned"])
        own = [t for t in state["threads"] if t[0] in mine]
        for handle, sid, first in state["threads"]:
            if handle in mine:
                person.add((handle, sid))
                continue
            # the person's latest session there that began before it
            earlier = [t for t in own if t[2] <= first]
            parent = max(earlier, key=lambda t: t[2]) if earlier else None
            dispatched[(handle, sid)] = parent[1] if parent else None
    # a session the person addressed in any app session is the person's
    return {k: v for k, v in dispatched.items() if k not in person}


# --------------------------------------------------------------------------
# Together
# --------------------------------------------------------------------------


def started_by(sessions, workspace: str | None) -> dict[tuple[str, str], str | None]:
    """``{(agent, native id): parent ref or None}`` for those of ``sessions``
    (the reader's sessions of one project) an agent started."""
    out: dict[tuple[str, str], str | None] = {}
    app = app_dispatched(workspace) if workspace else {}
    present = {s.native_id: s for s in sessions}
    for s in sessions:
        key = (s.agent, s.native_id)
        if key in app:
            parent = present.get(app[key]) if app[key] else None
            out[key] = f"{parent.agent}:{parent.native_id}" if parent is not None else None
        elif headless(s.agent, s.path):
            out[key] = None
    return out


def order(rows: list[dict], *, ref="id", at="at") -> list[dict]:
    """The person's rows newest first, each followed by the rows it started
    (``parent``, newest first; marked ``sub``), then the other rows an agent
    started (``by_agent``), newest first. Rows carry ``by_agent`` and
    ``parent``; ``sub`` is set here."""
    def newest(xs):
        return sorted(xs, key=lambda r: r.get(at) or "", reverse=True)
    mine = [r for r in rows if not r.get("by_agent")]
    refs = {r[ref] for r in mine}
    children: dict[str, list] = {}
    rest = []
    for r in rows:
        if not r.get("by_agent"):
            continue
        if r.get("parent") in refs:
            children.setdefault(r["parent"], []).append(r)
        else:
            rest.append(r)
    out = []
    for r in newest(mine):
        r["sub"] = False
        out.append(r)
        for c in newest(children.get(r[ref], [])):
            c["sub"] = True
            out.append(c)
    for r in newest(rest):
        r["sub"] = False
        out.append(r)
    return out
