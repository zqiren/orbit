# SPDX-License-Identifier: GPL-3.0-or-later
"""Kimi Code's sessions, read from its own files (``kimi_code.py`` is the
adapter).

The app's reader (``sources/kimi_code.py``) reads the format Kimi Code 2.1
wrote: the agent's replies and tool calls were ``context.append_message``
records with ``role: assistant``. Kimi Code 2.7 writes them as
``context.append_loop_event`` records instead, which that reader skips, so
every session read there had no replies, no files and "no reply" at every
turn (docs/evidence/agents-cli-live/REPORT.md). This reader reads both.

**Where things are** (``~/.kimi-code``, or ``$KIMI_CODE_HOME``; the layout,
``state.json`` and the listing rule are the app reader's, used as they are):

* ``sessions/wd_<folder>_<hash>/session_<uuid>/state.json``: the id, the
  folder (``cwd``), ``createdAt``, the title, ``archived``, and
  ``custom.child_session_kind`` for a sub-session (not listed);
* ``agents/main/wire.jsonl``: the main agent's event log, one record per
  line, each with ``time`` (epoch ms). The conversation is:

  - ``context.append_message``, ``message.role: user``: a message. The
    person's when ``origin.kind`` is ``user`` (or absent), or a slash
    command they typed (``skill_activation`` / ``plugin_command`` with
    ``trigger: user-slash``); every other origin is Kimi's own (injection,
    retry, compaction summary, cron, hook result, …). Text parts marked
    ``meta.source: "user prompt submit hook"`` are a prompt hook's output
    put in front of the person's words: left out.
  - ``context.append_loop_event`` (2.7): ``event.type`` ``step.begin``
    (``uuid``, ``turnId``, ``step``), ``content.part`` (``part.type`` text
    or think), ``tool.call`` (``name``, ``args``), ``tool.result``,
    ``step.end`` (``finishReason``). A step that ended in ``error`` and is
    retried at the same index is dropped, as Kimi's own screen drops it.
  - ``context.append_message``, ``role: assistant`` (2.1): the reply, with
    ``toolCalls`` (``function.name`` / ``arguments``).
  - ``turn.ended``: ``reason`` completed, cancelled, failed or blocked,
    with ``error.message``: how the turn ended.
  - ``context.undo`` (``count``): the last ``count`` messages of the person
    are taken back, with what followed them.

  Everything else (``llm.request``, ``usage``, ``token_counting``, …) is
  bookkeeping and not read.
* ``agents/<id>/wire.jsonl``: a sub-agent's own log; the files it created
  and edited are the session's.

**What the files do not hold:** a time per reply other than the record's;
a token figure the plugin reads (no figure, never zero).
"""

from __future__ import annotations

import os

from agent_os.onboarding.sources import kimi_code as _app
from agent_os.onboarding.sources._native import error_stop, iso_ms, json_lines, text_parts

from orbital_plugin.core.agents import own_reader as own
from orbital_plugin.core.agents.own_reader import END, SAY, TOOL, USER, Step

HOOK_PART_SOURCE = "user prompt submit hook"
_PERSON = (None, "user")
_SLASH = ("skill_activation", "plugin_command")


def _person(origin) -> bool:
    origin = origin if isinstance(origin, dict) else {}
    kind = origin.get("kind")
    return kind in _PERSON or (kind in _SLASH and origin.get("trigger") == "user-slash")


def _user_text(content) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n\n".join(
        p["text"] for p in content
        if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)
        and not (isinstance(p.get("meta"), dict) and p["meta"].get("source") == HOOK_PART_SOURCE))


def _turn_end(rec: dict, at: str | None):
    reason = rec.get("reason")
    if reason == "completed":
        return None
    if reason == "cancelled":
        return own.interrupted()
    err = rec.get("error")
    text = err.get("message") if isinstance(err, dict) else err if isinstance(err, str) else None
    return error_stop(text or reason, at)


def steps_of(path: str) -> list[Step]:
    """One ``wire.jsonl`` as steps, in order."""
    out: list[Step] = []
    open_steps: dict[str, list[Step]] = {}   # step uuid -> its steps so far
    keys: dict[str, tuple] = {}              # step uuid -> (turnId, step)
    failed: tuple | None = None              # (key, steps) of a step that ended in error

    def settle(retry_of: tuple | None = None) -> None:
        nonlocal failed
        if failed is not None and failed[0] != retry_of:
            out.extend(failed[1])
        failed = None

    for rec in json_lines(path):
        rtype = rec.get("type")
        at = iso_ms(rec.get("time"))
        if rtype == "context.append_loop_event":
            ev = rec.get("event") if isinstance(rec.get("event"), dict) else {}
            etype = ev.get("type")
            if etype == "step.begin":
                key = (ev.get("turnId"), ev.get("step"))
                settle(retry_of=key)
                uid = str(ev.get("uuid"))
                open_steps[uid], keys[uid] = [], key
            elif etype in ("content.part", "tool.call"):
                bucket = open_steps.get(str(ev.get("stepUuid")))
                if bucket is None:
                    settle()
                    bucket = out
                if etype == "content.part":
                    part = ev.get("part") if isinstance(ev.get("part"), dict) else {}
                    if part.get("type") == "text" and isinstance(part.get("text"), str):
                        bucket.append(Step(SAY, text=part["text"], at=at))
                else:
                    bucket.append(own.tool(ev.get("name"), ev.get("args"), at))
            elif etype == "step.end":
                uid = str(ev.get("uuid"))
                done = open_steps.pop(uid, [])
                key = keys.pop(uid, None)
                settle()
                if ev.get("finishReason") == "error":
                    failed = (key, done)
                else:
                    out.extend(done)
            continue
        if rtype not in ("context.append_message", "turn.ended", "context.undo"):
            continue
        msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
        if rtype == "context.append_message" and not (
                msg.get("role") == "assistant"
                or (msg.get("role") == "user" and _person(msg.get("origin")))):
            continue    # tool results, system messages, Kimi's own user messages
        settle()
        for bucket in open_steps.values():   # a step cut off by a message: what it had
            out.extend(bucket)
        open_steps.clear()
        keys.clear()
        if rtype == "turn.ended":
            out.append(Step(END, stop=_turn_end(rec, at), at=at))
        elif rtype == "context.undo":
            _undo(out, rec.get("count"))
        elif msg.get("role") == "user":
            out.append(Step(USER, text=_user_text(msg.get("content")), at=at))
        else:                                   # the 2.1 format's reply
            text = text_parts(msg.get("content"))
            if text:
                out.append(Step(SAY, text=text, at=at))
            for call in msg.get("toolCalls") if isinstance(msg.get("toolCalls"), list) else []:
                if isinstance(call, dict):
                    fn = call.get("function") if isinstance(call.get("function"), dict) else call
                    out.append(own.tool(fn.get("name"), fn.get("arguments"), at))
    settle()
    for bucket in open_steps.values():
        out.extend(bucket)
    return out


def _undo(out: list[Step], count) -> None:
    """Take back the last ``count`` messages of the person and everything
    after them (Kimi's ``context.undo``)."""
    if not isinstance(count, int) or count <= 0:
        return
    taken = 0
    while out and taken < count:
        if out.pop().kind == USER:
            taken += 1


class KimiCodeReader:
    """The app's ``HistorySource`` shape: ``session_files``, ``read``, and
    ``transcript`` for the app's conversion."""

    agent = "kimi-code"

    # The store's layout and listing rule: the app's reader's, unchanged.
    def root(self, home: str) -> str:
        return _app.SOURCE.root(home)

    def session_dirs(self, home: str) -> list[str]:
        return _app.SOURCE.session_dirs(home)

    def session_files(self, home: str) -> list[str]:
        return _app.SOURCE.session_files(home)

    session_dir_of = staticmethod(_app.KimiCodeSource.session_dir_of)
    state = staticmethod(_app.KimiCodeSource.state)
    is_listed = staticmethod(_app.KimiCodeSource.is_listed)

    def steps(self, path: str) -> list[Step]:
        return steps_of(path)

    def subagent_files(self, path: str) -> list[str]:
        """The sub-agents' logs beside the main one (``agents/<id>/wire.jsonl``)."""
        agents_dir = os.path.dirname(os.path.dirname(path))
        try:
            names = sorted(os.listdir(agents_dir))
        except OSError:
            return []
        return [p for p in (os.path.join(agents_dir, n, "wire.jsonl") for n in names
                            if n != os.path.basename(os.path.dirname(path)))
                if os.path.isfile(p)]

    def folder(self, path: str) -> str | None:
        cwd = self.state(self.session_dir_of(path)).get("cwd")
        return cwd if isinstance(cwd, str) and cwd else None

    def transcript(self, path: str):
        sdir = self.session_dir_of(path)
        st = self.state(sdir)
        if not self.is_listed(st):
            return None
        try:
            steps = steps_of(path)
        except OSError:
            return None
        native_id = st.get("id") if isinstance(st.get("id"), str) else os.path.basename(sdir)
        title = st.get("title") if isinstance(st.get("title"), str) else None
        cwd = st.get("cwd") if isinstance(st.get("cwd"), str) else None
        t = own.transcript(self.agent, native_id, path, steps, cwd=cwd, title=title,
                           started_at=iso_ms(st.get("createdAt")))
        for sub in self.subagent_files(path):
            try:
                own.add_files(t, steps_of(sub))
            except OSError:
                continue
        return t

    def read(self, path: str):
        try:
            return own.history(self.transcript(path))
        except Exception:  # never raises (the app's contract): a bad file is skipped
            return None

    def write_times(self, path: str) -> list[tuple[str, str]]:
        cwd = self.folder(path)
        out = own.write_times(steps_of(path), cwd)
        for sub in self.subagent_files(path):
            out += own.write_times(steps_of(sub), cwd)
        return out

    def folder_sessions(self, workspace: str, home: str) -> list:
        """The folder's sessions, by the app's own Kimi Code listing (which
        reads each through this reader once it is registered)."""
        from agent_os.onboarding import session_import as si
        return si._list_kimi(workspace, home)


SOURCE = KimiCodeReader()
own.register(SOURCE, "Kimi Code")
