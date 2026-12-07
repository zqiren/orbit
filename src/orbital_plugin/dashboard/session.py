# SPDX-License-Identifier: GPL-3.0-or-later
"""The session page's data: one session's conversation, as the app's
``convert_transcript`` reads it (through the agent's adapter,
``conversation(path)``), read only: nothing is copied into a project
(the app's ``materialize_session`` is never called).

The app's rows are shaped for a page and nothing else: a user row is a
user message; a reply row (``_meta.event == "sub_agent_terminal"``) is an
agent message whose text is ``_meta.reply``, the whole reply the app keeps,
split into the words and the tool-count note the app appends as its last
paragraph (``(tools: Edit ×3, Bash ×1)``); ``text + "\\n\\n" + tools`` (or
either alone) is the app's reply exactly. The header row says whether the
app's caps cut older messages (``MAX_TURNS`` 400 turns, ``MAX_REPLY_BYTES``
2 MB of reply text, counted newest first); that is ``truncated``.

A long session is paged newest first: a page is at most ``limit`` messages
and about ``PAGE_BYTES`` of text (always at least one message), ending just
before ``before``; ``start`` is where the page begins, so the next request
for earlier messages passes ``before=start``. A converted session is kept in
memory per file (path, size, modification time) for the next pages.
"""

from __future__ import annotations

import os
import re
import threading
from collections import OrderedDict

from orbital_plugin.core import agents, artifacts as artifact_rule, handover, memory
from orbital_plugin.dashboard import project as project_page
from orbital_plugin.dashboard.front import _sid
from orbital_plugin.server import HTTPError

DEFAULT_LIMIT = 40
MAX_LIMIT = 200
PAGE_BYTES = 256 * 1024
CACHED = 4

_TOOLS_RE = re.compile(r"(?:^|\n\n)(\(tools: [^\n]*\))$")


def split_reply(reply: str) -> tuple[str, str | None]:
    """``(words, tool-count note or None)`` of the app's reply text."""
    m = _TOOLS_RE.search(reply)
    if not m:
        return reply, None
    return reply[:m.start()], m.group(1)


def shape(conv) -> dict:
    """The app's rows as page messages."""
    messages = []
    header = None
    for row in conv.rows:
        meta = row.get("_meta") if isinstance(row.get("_meta"), dict) else {}
        if row.get("role") == "user":
            messages.append({"role": "user", "text": row.get("content") or "",
                             "tools": None, "at": row.get("timestamp")})
        elif meta.get("event") == "sub_agent_terminal":
            text, tools = split_reply(meta.get("reply") or "")
            messages.append({"role": "agent", "text": text, "tools": tools,
                             "at": row.get("timestamp")})
        elif meta.get("event") == "imported_transcript":
            header = row.get("content")
    for i, m in enumerate(messages):
        m["index"] = i
    return {"messages": messages, "truncated": bool(conv.truncated), "header": header,
            "last_activity": conv.last_activity}


class Conversations:
    """The last few converted sessions, by file identity."""

    def __init__(self, size: int = CACHED):
        self.size = size
        self._lock = threading.Lock()
        self._items: OrderedDict[tuple, dict] = OrderedDict()

    def get(self, s) -> dict | None:
        adapter = agents.get(s.agent)
        if adapter is None or not adapter.converts:
            return None
        try:
            st = os.stat(s.path)
        except OSError:
            raise HTTPError(404, "the session's file is gone")
        key = (s.path, st.st_size, st.st_mtime_ns)
        with self._lock:
            hit = self._items.get(key)
            if hit is not None:
                self._items.move_to_end(key)
                return hit
        conv = adapter.conversation(s.path, native_id=s.native_id,
                                    rollout_path=s.resume_path or None)
        shaped = shape(conv) if conv is not None else None
        with self._lock:
            self._items[key] = shaped
            while len(self._items) > self.size:
                self._items.popitem(last=False)
        return shaped


def _int_arg(value, default: int | None, *, lo: int, hi: int | None = None) -> int | None:
    if value is None or value == "":
        return default
    try:
        n = int(value)
    except ValueError:
        raise HTTPError(422, "not a number")
    if n < lo or (hi is not None and n > hi):
        raise HTTPError(422, "out of range")
    return n


def page_of(messages: list[dict], before: int | None, limit: int) -> tuple[int, list[dict]]:
    end = len(messages) if before is None else min(before, len(messages))
    out: list[dict] = []
    used = 0
    i = end
    while i > 0 and len(out) < limit:
        m = messages[i - 1]
        size = len(m["text"].encode("utf-8")) + len((m["tools"] or "").encode("utf-8"))
        if out and used + size > PAGE_BYTES:
            break
        out.append(m)
        used += size
        i -= 1
    out.reverse()
    return i, out


def page(dash, conversations: Conversations, project_id: str, ref: str, *,
         before=None, limit=None) -> dict:
    from orbital_plugin.core import events
    project = dash.project(project_id)
    workspace = os.path.normpath(project["workspace"])
    if not dash.ready():
        return {"status": "scanning"}
    members = dash.members(workspace)
    s = next((m for m in members if _sid(m) == ref), None)
    if s is None:
        raise HTTPError(404, "no such session in this project")
    before = _int_arg(before, None, lo=0)
    limit = _int_arg(limit, DEFAULT_LIMIT, lo=1, hi=MAX_LIMIT)
    data = project_page.build(members, workspace=workspace, env=dash.env(),
                              tokens=dash.tokens(), now=events.now(), made=dash.made())
    session = next(x for x in data["sessions"] if x["id"] == ref)
    arts = [{"path": a["path"], "rel": a["rel"], "name": a["name"], "exists": a["exists"],
             **{k: r[k] for r in a["lineage"] if r["session"] == ref for k in ("edits", "created")}}
            for a in data["artifacts"] if any(r["session"] == ref for r in a["lineage"])]
    arts.sort(key=lambda a: (-a["edits"], a["path"]))
    # The session's other files (code, images, data, the agents' instruction
    # files): not artifacts (core/artifacts.py), still listed after them.
    named = {a["path"] for a in arts}
    orbital_dir = os.path.join(workspace, "orbital") + os.sep
    touched = []
    for p in artifact_rule.written(s, dash.env()):
        if p in named or p.startswith(orbital_dir):
            continue
        made = int(s.creates.get(p, 0))
        touched.append({"path": p, "rel": project_page._rel(p, workspace), "name": os.path.basename(p),
                        "exists": os.path.isfile(p), "edits": max(1, made + int(s.edits.get(p, 0))),
                        "created": made > 0})
    touched.sort(key=lambda a: (-a["edits"], a["path"]))
    conv = conversations.get(s)
    if conv is None:
        conversation = None
    else:
        start, msgs = page_of(conv["messages"], before, limit)
        conversation = {"total": len(conv["messages"]), "truncated": conv["truncated"],
                        "header": conv["header"], "start": start, "earlier": start > 0,
                        "messages": msgs}
    shown = dash.shown()
    return {
        "status": "ready",
        "project": {"id": project.get("project_id"), "name": project.get("name"),
                    "workspace": workspace},
        "session": session,
        "conversation": conversation,
        "artifacts": arts,
        "touched": touched,
        "memory": memory.find_entries(workspace, ref),
        # The agents "Continue in" opens it in with one click, nothing typed
        # (core/handover.py ``offered``: its own agent's reopen, or a landing).
        "continue_in": handover.offered(s, dash.hidden()),
    }
