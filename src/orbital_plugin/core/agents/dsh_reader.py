# SPDX-License-Identifier: GPL-3.0-or-later
"""DeepSeek Harness (dsh): its sessions, read from its own files (``dsh.py``
is the adapter). The app has no reader for it.

**Where things are** (``$DSH_HOME``, default ``~/.dsh``; seen with the
command line and the desktop app 0.2.2-rc.5, and in the app's own
``session-persistence-jsonl`` source, ``format.ts``):

* ``sessions/--<folder>--/<session id>/session.v<N>.jsonl.zstd``: one log
  per session, the command line's (``dsh headless``) and the desktop app's
  alike (both boot a profile over the same base, whose session root is
  ``$DSH_HOME/sessions``). ``<folder>`` is the session's folder with every
  separator as ``-`` (lossy, so the folder is read from the log's header,
  never from the name); ``<N>`` is the format generation (4 today; an older
  generation can stay beside a migrated one: the highest is read). The log
  is concatenated, checksummed Zstandard frames, one per write batch, or
  plain lines when the store is configured so (``.jsonl``). A
  ``session.lock`` sits beside it.
* The Orbital app drives dsh with a session root inside the project
  (``orbital/sub_agents/<handle>/dsh-sessions/``): those are the app's own
  workers, not read here.

**The log** is one JSON record per line. The first is the header
``{"type": "session", "id", "createdAt" (epoch ms), "cwd", "origin"?,
"parentSession"?, "delegationDepth"?}``; every other record is
``{"type", "seq", "time" (epoch ms), "data"}``. The conversation is:

* ``user/message``: ``data.source.kind`` ``user`` is the person's words;
  every other kind is the harness's own or a plugin's context
  (``runtime-context``, ``skill-catalog``, ``agent-instructions``, Orbit's
  own ``orbit``) and is left out. ``data.content`` is a list of blocks
  (``text``; ``image`` and ``file`` references).
* ``assistant/message``: ``data.message.content`` blocks ``text``,
  ``reasoning`` (never read) and ``tool-call`` (``id``, ``name``,
  ``arguments``: the model's JSON text). ``data.stream`` (the timed raw
  stream) is never kept.
* ``tool/result``: ``data.message.toolCallId``, ``isError``, and ``meta``
  where the tool attaches one (``write`` and ``edit``: ``operation``
  ``create`` / ``update`` and the absolute ``path``).
* ``turn/end``: ``data.reason.kind`` ``completed``, ``aborted``, ``error``
  (``error.message``), ``max-tokens``, ``blocked``, ``interrupted`` (a
  crashed turn closed afterwards), ``forked``.
* ``session/title``: ``data.title``, the latest wins (first the person's
  first words, then a model's title).

Everything else (``request/header``, ``system/message``, inbox splices,
permission and sandbox records, ``session-log-deepseek/*``) is bookkeeping.

**Files**: ``write`` (create, or edit when its result says ``update``),
``edit``, ``str_replace_editor`` (``create`` / ``str_replace`` /
``insert``), and ``apply_patch`` (its ``*** Add File`` / ``*** Update
File`` / ``*** Move to`` lines). A call whose result is an error wrote
nothing. A sub-agent's session (``origin: subagent``) is not listed; the
files it created and edited are its parent's.

**What the files do not hold:** a token figure the plugin reads (no figure,
never zero).
"""

from __future__ import annotations

import os

from agent_os.onboarding.sources._native import error_stop, is_default_home, iso_ms

from orbital_plugin.core.agents import dsh_log as log
from orbital_plugin.core.agents import own_reader as own
from orbital_plugin.core.agents.dsh_log import header, log_in, records
from orbital_plugin.core.agents.own_reader import END, SAY, TOOL, USER, Step

PERSON = log.PERSON


def _stop(reason) -> object:
    kind = reason.get("kind") if isinstance(reason, dict) else None
    if kind in (None, "completed", "max-tokens", "forked"):
        return None
    if kind == "error":
        err = reason.get("error")
        text = err.get("message") if isinstance(err, dict) else err if isinstance(err, str) else None
        return error_stop(text or kind, None)
    return own.interrupted()        # aborted, blocked, interrupted


def tool_steps(name: str, raw_args, at: str | None, result: dict | None) -> list[Step]:
    """One tool call as steps (``dsh_log.file_ops``): one per file it
    names, with what it did to it; a tool that names no file is one step by
    the app's tool-name rule."""
    ops = log.file_ops(name, raw_args, result)
    if ops is None:
        args = log.parse_args(raw_args)
        return [own.tool(name, {k: v for k, v in args.items() if k not in log.BULKY}, at)]
    return [Step(TOOL, name=name or "tool", args=small, at=at, tool_kind=kind)
            for kind, _path, small in ops]


def read_log(path: str) -> tuple[dict, list[Step], str | None]:
    """``(header, steps, title)`` of one session log."""
    head: dict = {}
    events: list[dict] = []
    results: dict[str, dict] = {}
    title = None
    for rec in records(path):
        rtype = rec.get("type")
        if rtype == "session" and not head:
            head = rec
            continue
        data = rec.get("data") if isinstance(rec.get("data"), dict) else {}
        if rtype == "tool/result":
            msg = data.get("message") if isinstance(data.get("message"), dict) else {}
            cid = msg.get("toolCallId")
            if isinstance(cid, str):
                results[cid] = {"error": msg.get("isError") is True, "meta": data.get("meta")}
        elif rtype == "session/title":
            if isinstance(data.get("title"), str) and data["title"].strip():
                title = data["title"].strip()
        elif rtype in ("user/message", "assistant/message", "turn/end"):
            if rtype == "assistant/message":
                data = {k: v for k, v in data.items() if k != "stream"}
            events.append({"type": rtype, "at": iso_ms(rec.get("time")), "data": data})
    steps: list[Step] = []
    for ev in events:
        data, at = ev["data"], ev["at"]
        if ev["type"] == "user/message":
            src = data.get("source") if isinstance(data.get("source"), dict) else {}
            if src.get("kind") == PERSON:
                steps.append(Step(USER, text=log.text_of(data.get("content")), at=at))
        elif ev["type"] == "assistant/message":
            msg = data.get("message") if isinstance(data.get("message"), dict) else {}
            for block in msg.get("content") if isinstance(msg.get("content"), list) else ():
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and isinstance(block.get("text"), str) \
                        and block["text"].strip():
                    steps.append(Step(SAY, text=block["text"], at=at))
                elif block.get("type") == "tool-call":
                    steps += tool_steps(block.get("name") or "tool", block.get("arguments"), at,
                                        results.get(block.get("id")))
                # reasoning: never read
        elif ev["type"] == "turn/end":
            steps.append(Step(END, stop=_stop(data.get("reason")), at=at))
    return head, steps, title


# --------------------------------------------------------------------------
# The reader
# --------------------------------------------------------------------------


class DshReader:
    """The app's ``HistorySource`` shape for DeepSeek Harness."""

    agent = "dsh"

    def root(self, home: str) -> str:
        env = os.environ.get(log.HOME_ENV) if is_default_home(home) else None
        return os.path.expanduser(env) if env else os.path.join(home, ".dsh")

    def sessions_root(self, home: str) -> str:
        return os.path.join(self.root(home), log.SESSIONS)

    def session_files(self, home: str) -> list[str]:
        base = self.sessions_root(home)
        out: list[str] = []
        try:
            projects = sorted(n for n in os.listdir(base) if not n.startswith("."))
        except OSError:
            return out
        for p in projects:
            pdir = os.path.join(base, p)
            try:
                sids = sorted(os.listdir(pdir))
            except OSError:
                continue
            for sid in sids:
                found = log_in(os.path.join(pdir, sid))
                if found:
                    out.append(found)
        return out

    def find(self, native_id: str, home: str | None = None) -> str | None:
        """The log of the session ``native_id``, under any folder."""
        base = self.sessions_root(home or os.path.expanduser("~"))
        if not native_id or "/" in native_id:
            return None
        try:
            projects = os.listdir(base)
        except OSError:
            return None
        for p in projects:
            found = log_in(os.path.join(base, p, native_id))
            if found:
                return found
        return None

    def folder(self, path: str) -> str | None:
        cwd = header(path).get("cwd")
        return cwd if isinstance(cwd, str) and cwd else None

    def steps(self, path: str) -> list[Step]:
        return read_log(path)[1]

    def children(self, path: str, native_id: str) -> list[str]:
        """The logs of this session's sub-agents (``parentSession``), in the
        same folder group."""
        pdir = os.path.dirname(os.path.dirname(path))
        out = []
        try:
            sids = sorted(os.listdir(pdir))
        except OSError:
            return out
        for sid in sids:
            if sid == native_id:
                continue
            found = log_in(os.path.join(pdir, sid))
            if found and header(found).get("parentSession") == native_id:
                out.append(found)
        return out

    def transcript(self, path: str):
        try:
            head, steps, title = read_log(path)
        except OSError:
            return None
        if head.get("type") != "session" or head.get("origin") == "subagent":
            return None
        native_id = head.get("id") if isinstance(head.get("id"), str) else \
            os.path.basename(os.path.dirname(path))
        cwd = head.get("cwd") if isinstance(head.get("cwd"), str) and head["cwd"] else None
        t = own.transcript(self.agent, native_id, path, steps, cwd=cwd, title=title,
                           started_at=iso_ms(head.get("createdAt")))
        for child in self.children(path, native_id):
            try:
                own.add_files(t, read_log(child)[1])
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
        out = own.write_times(self.steps(path), cwd)
        head = header(path)
        for child in self.children(path, head.get("id") or ""):
            out += own.write_times(self.steps(child), cwd)
        return out

    def folder_sessions(self, workspace: str, home: str) -> list:
        return own.listed(self.agent, ((p, self.folder(p) or "") for p in self.session_files(home)),
                          workspace)


SOURCE = DshReader()
own.register(SOURCE, "DeepSeek Harness")
