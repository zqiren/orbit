# SPDX-License-Identifier: GPL-3.0-or-later
"""Codex and the short session (``core/short_session.py``): a rollout read
as items, the mark of a copy Orbit gave Codex, and the JSON-RPC client of
Codex's own app server: the one a landing runs (``codex_list.py``), and the
shared one a task sent with no window goes to (``Codex.send_unseen``).

**Reading.** The records the app's conversion reads (``session_import``
``_codex_turns``, by its own helpers ``_codex_user_text``,
``_codex_assistant_text`` and ``_cleaned``), in order: the user's and the
agent's messages, and each ``*_call`` item as a stub. Codex 0.157.1's own
tool is a JavaScript wrapper (``exec`` calling ``tools.exec_command`` and
``tools.apply_patch``, docs/evidence/native-session/REPORT.md §A); its
calls are read out of the script. Reasoning and every ``*_output`` item are
never read.

**Landing** is Codex's own import (``codex_list.land``). Nothing is written
into Codex's store: a rollout written there is not listed without a row in
Codex's own database, the format moved during testing, and carried
reasoning made every turn fail (the same report). Until 2026-11-28 a
landing started a thread and sent the whole short session as its opening
message, waiting for a model turn; that turn could fail (a model the
command line could not use) with the thread opened anyway, so it is gone.

**The mark** (``carried``, ``core/carried.py``'s rule). A thread Codex's
own import made (``external-import-turn-*`` turns: Orbit's landed and
listed copies, ``codex_list.py``, and the person's own ``/import`` of
Claude Code chats) is a copy, whatever its originator: Orbit's part ends
with the last of those turns, and its original is Orbit's ``land`` line
(``note_landed``: ``from.session`` -> ``to.session``, kept in Orbit's own
event log because Codex's rollout has no place for it) or Codex's own
record of the file it imported. The import's tool-call blocks read as
stubs; its tool results and closing line are never read.

A thread landed by the old opening-message route is still read as a copy:
Codex writes the app-server client's name as the rollout's ``originator``,
so it says ``orbit`` (``CLIENT_NAME``) in its first record and its first
message of the user's is the short session's lead; Orbit's part ends with
that opening turn (its ``task_complete`` or ``turn_aborted``).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time

# The app server's client name: Codex writes it as the rollout's originator.
# Not the app's "orbital" (the plugin then treats a session as the app's).
CLIENT_NAME = "orbit"
RPC_TIMEOUT_S = 30.0


class AppServerError(Exception):
    """The app server refused or did not answer; its words when it gave
    any."""


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------

_TOOL_CALL_RE = re.compile(r"tools\.(\w+)\(")
# A string property of a JavaScript object literal: ``cmd:"…"`` or ``"cmd":"…"``
# (Codex writes its keys bare: ``tools.exec_command({cmd:"ls",…})``, seen in a
# real 0.157.1 rollout).
_JS_PROP_RE = re.compile(r'"?([A-Za-z_]\w*)"?\s*:\s*"((?:[^"\\]|\\.)*)"')


def _js_calls(script: str) -> list[tuple[str, object]]:
    """``(tool, argument)`` for each ``tools.<name>(…)`` in a code-mode
    script: the argument as JSON where it is JSON, else the string
    properties of its object literal."""
    out = []
    dec = json.JSONDecoder()
    calls = list(_TOOL_CALL_RE.finditer(script or ""))
    for k, m in enumerate(calls):
        end = calls[k + 1].start() if k + 1 < len(calls) else len(script)
        rest = script[m.end():end].lstrip()
        try:
            arg, _end = dec.raw_decode(rest)
        except ValueError:
            arg = {}
            for key, raw in _JS_PROP_RE.findall(rest):
                try:
                    arg.setdefault(key, json.loads(f'"{raw}"'))
                except ValueError:
                    arg.setdefault(key, raw)
        out.append((m.group(1), arg))
    return out


def _patch_files(text: str, folder: str | None) -> list[str]:
    from agent_os.onboarding.sources._common import PATCH_RE

    from orbital_plugin.core import short_session as ss
    files = []
    for _kind, rel in PATCH_RE.findall(text or ""):
        rel = ss.relative(rel.strip(), folder)
        if rel not in files:
            files.append(rel)
    return files


def _call_items(payload: dict, folder: str | None, at: str | None) -> list:
    from orbital_plugin.core import short_session as ss
    ptype = payload.get("type") or ""
    name = payload.get("name") or ptype[:-len("_call")] or "tool"
    blob = payload.get("arguments") if "arguments" in payload else payload.get("input")
    if ptype == "local_shell_call":
        action = payload.get("action") if isinstance(payload.get("action"), dict) else {}
        blob = {"command": action.get("command")}
    elif ptype == "web_search_call":
        action = payload.get("action") if isinstance(payload.get("action"), dict) else {}
        blob = {"query": action.get("query")}
    if name == "exec" and isinstance(blob, str) and "tools." in blob:
        out = []
        for tool, arg in _js_calls(blob):
            if tool == "apply_patch" and isinstance(arg, str):
                out.append(ss.Item(ss.TOOL, name=tool, at=at, writes=True,
                                   target=", ".join(_patch_files(arg, folder))))
            else:
                out.append(ss.Item(ss.TOOL, name=tool, at=at, target=ss.tool_target(arg, folder)))
        return out
    if isinstance(blob, str) and "*** Begin Patch" in blob:
        return [ss.Item(ss.TOOL, name=name, at=at, writes=True,
                        target=", ".join(_patch_files(blob, folder)))]
    return [ss.Item(ss.TOOL, name=name, at=at, target=ss.tool_target(blob, folder))]


# What Codex's import of another agent's chat writes into the agent's words
# (seen in 0.157.1's imported threads, REPORT-2.md Part 1 §2): each tool
# call as a block naming the tool and its target, each tool result as a
# block, and one closing line on the first import.
_IMPORTED_CALL = re.compile(r"\[external_agent_tool_call: ([^\]\n]+)\]\n?(.*?)"
                            r"\n?\[/external_agent_tool_call\]", re.S)
_IMPORTED_RESULT = re.compile(r"\[external_agent_tool_result\].*?\[/external_agent_tool_result\]"
                              r"|\[external_agent_tool_result\].*\Z", re.S)
IMPORTED_CLOSING = "<EXTERNAL SESSION IMPORTED>"
_PATH_KEYS = ("file", "path", "file_path", "notebook_path")


def _imported_items(text: str, folder: str | None, at: str | None) -> list:
    """The agent's words of one message, with the import's tool-call blocks
    as stubs; its tool results and closing line are never read."""
    from orbital_plugin.core import short_session as ss
    if "[external_agent_tool_" not in text and IMPORTED_CLOSING not in text:
        return [ss.Item(ss.AGENT, text=text, at=at)]
    text = _IMPORTED_RESULT.sub("", text.replace(IMPORTED_CLOSING, ""))
    out, pos = [], 0
    for m in _IMPORTED_CALL.finditer(text):
        words = text[pos:m.start()].strip()
        if words:
            out.append(ss.Item(ss.AGENT, text=words, at=at))
        target = ""
        for line in m.group(2).splitlines():
            key, sep, value = line.partition(":")
            if sep and value.strip():
                value = value.strip()
                target = ss.one_line(ss.relative(value, folder) if key.strip() in _PATH_KEYS
                                     else value)
                break
        from orbital_plugin.core.agents.claude_short import WRITE_TOOLS
        name = m.group(1).strip()
        out.append(ss.Item(ss.TOOL, name=name, target=target, at=at, writes=name in WRITE_TOOLS))
        pos = m.end()
    words = text[pos:].strip()
    if words:
        out.append(ss.Item(ss.AGENT, text=words, at=at))
    return out


def session_items(path: str, folder: str | None = None) -> list:
    from agent_os.onboarding.session_import import (
        _cleaned, _codex_assistant_text, _codex_user_text,
    )
    from agent_os.onboarding.sources._common import iter_json_lines

    from orbital_plugin.core import short_session as ss
    out: list = []
    start = None        # a sub-agent rollout's copy of its parent's history ends here
    for rec in iter_json_lines(path):
        kind = rec.get("type")
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        if kind == "session_meta":
            if folder is None and isinstance(payload.get("cwd"), str):
                folder = payload["cwd"]
            s = payload.get("subagent_history_start_ordinal")
            start = s if isinstance(s, int) else start
            continue
        if kind != "response_item":
            continue
        ordinal = rec.get("ordinal")
        if start is not None and isinstance(ordinal, int) and ordinal < start:
            continue
        at = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
        ptype = payload.get("type")
        if ptype == "message":
            role = payload.get("role")
            if role == "user":
                text = _codex_user_text(payload)
                text = _cleaned(text) if text else None
                if text:
                    out.append(ss.Item(ss.USER, text=text, at=at))
            elif role == "assistant":
                text = _codex_assistant_text(payload)
                if text:
                    out.extend(_imported_items(text, folder, at))
        elif isinstance(ptype, str) and ptype.endswith("_call"):
            out.extend(_call_items(payload, folder, at))
        # reasoning, *_call_output, developer messages: never read
    return out


# --------------------------------------------------------------------------
# The mark
# --------------------------------------------------------------------------

LAND_EVENT = "land"
_TURN_ENDS = ("task_complete", "turn_aborted")


# The turns Codex's own import writes (``externalAgentConfig/import``, and
# the screen's ``/import``): ``external-import-turn-1``, ``-2``, …
IMPORT_TURN = "external-import-turn-"


def carried(path: str):
    """The ``core.carried.Mark`` of a copy in Codex, else None: a thread
    Codex's own import made (Orbit's copies written into its list,
    ``codex_list.py``, and the person's own ``/import`` of another agent's
    chats alike: both are copies of a session read elsewhere), or a thread
    landed by the old opening-message route (the module's docstring). Any
    other rollout is decided by its first two records."""
    import itertools

    from agent_os.onboarding.session_import import _codex_user_text
    from agent_os.onboarding.sources._common import iter_json_lines

    from orbital_plugin.core import carried as rule
    rows = iter_json_lines(path)
    meta = next(rows, None)
    payload = meta.get("payload") if isinstance(meta, dict) else None
    if not (isinstance(meta, dict) and meta.get("type") == "session_meta"
            and isinstance(payload, dict)):
        return None
    thread = payload.get("id") if isinstance(payload.get("id"), str) else None
    second = next(rows, None)
    p2 = second.get("payload") if isinstance(second, dict) else None
    if isinstance(p2, dict) and second.get("type") == "event_msg" \
            and p2.get("type") == "task_started" \
            and str(p2.get("turn_id") or "").startswith(IMPORT_TURN):
        return _imported_mark(path, thread, itertools.chain([second], rows))
    if payload.get("originator") != CLIENT_NAME:
        return None
    rows = itertools.chain([second] if second is not None else [], rows)
    opening = edge = None
    for rec in rows:
        kind = rec.get("type")
        p = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        at = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
        said = (kind == "response_item" and p.get("type") == "message"
                and p.get("role") == "user" and _codex_user_text(p))
        if opening is None:
            if said:
                if not rule.is_lead(said):
                    return None
                opening, edge = said, at
            continue
        if said:
            break                           # the person's first message
        if kind == "event_msg" and p.get("type") in _TURN_ENDS:
            edge = at or edge
            break                           # the opening turn ended
        if kind == "response_item":         # the opening turn's own reply
            edge = at or edge
    if opening is None:
        return None
    return rule.Mark(after=edge, source=landed_source(thread), title=rule.lead_title(opening),
                     how="originator")


def _imported_mark(path: str, thread: str | None, rows):
    """A thread Codex's import made: what the import wrote ends with the
    last ``external-import-turn-*`` turn (an import that grew the thread
    adds turns after the first ones); the person's part is after it. The
    original's ref: Orbit's ``land`` line for the thread, else Codex's own
    record of the file it imported (``imported_source``)."""
    from agent_os.onboarding.session_import import _codex_user_text

    from orbital_plugin.core import carried as rule
    opening = edge = None
    inside = False
    for rec in rows:
        kind = rec.get("type")
        p = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        at = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
        if kind == "event_msg" and p.get("type") == "task_started":
            inside = str(p.get("turn_id") or "").startswith(IMPORT_TURN)
        if inside:
            edge = at or edge
            if opening is None and kind == "response_item" and p.get("type") == "message" \
                    and p.get("role") == "user":
                opening = _codex_user_text(p) or None
        if kind == "event_msg" and p.get("type") in _TURN_ENDS:
            inside = False
    source = landed_source(thread) or imported_source(path, thread)
    title = rule.lead_title(opening) if rule.is_lead(opening) else None
    return rule.Mark(after=edge, source=source, title=title, how="import")


def imported_source(rollout: str, thread: str | None) -> str | None:
    """The ref of the session Codex's own import made ``thread`` from, by
    Codex's record of it (``external_agent_session_imports.json`` in the
    store the rollout is in; read only): a Claude Code session file is
    ``claude-code:<its id>``, or that file's own original when it is itself
    a copy of Orbit's. None when not known."""
    from orbital_plugin.core.agents import codex_list
    if not thread:
        return None
    store = rollout
    for _ in range(5):                  # <store>/sessions/YYYY/MM/DD/<file>
        store = os.path.dirname(store)
    for rec in codex_list.import_records(store):
        if rec.get("imported_thread_id") != thread:
            continue
        src = rec["source_path"]
        if f"{os.sep}.claude{os.sep}projects{os.sep}" not in src or not src.endswith(".jsonl"):
            return None
        from orbital_plugin.core import carried as rule
        copy = rule.of("claude-code", src)
        if copy is not None:
            return copy.mark.source
        return "claude-code:" + os.path.basename(src)[:-len(".jsonl")]
    return None


def note_landed(short, thread: str, folder: str, state: str | None = None) -> None:
    """Keep the original's ref of a thread just landed, in Orbit's event
    log. Never fails a landing."""
    from orbital_plugin.core import events
    if not thread or not short.agent or not short.native_id:
        return
    try:
        events.append({"event": LAND_EVENT, "at": events.now().isoformat(), "workspace": folder,
                       "from": {"session": f"{short.agent}:{short.native_id}"},
                       "to": {"session": f"codex:{thread}"}}, state)
    except OSError:
        pass


def landed_source(thread: str | None, state: str | None = None) -> str | None:
    """The ref ``note_landed`` kept for ``thread``, else None."""
    import json

    from orbital_plugin.core import events
    if not thread:
        return None
    want = f"codex:{thread}"
    found = None
    try:
        with open(events.events_path(state), encoding="utf-8") as fh:
            for line in fh:
                if f'"{LAND_EVENT}"' not in line or want not in line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict) or ev.get("event") != LAND_EVENT:
                    continue
                src, dst = ev.get("from"), ev.get("to")
                if isinstance(src, dict) and isinstance(dst, dict) \
                        and dst.get("session") == want and isinstance(src.get("session"), str):
                    found = src["session"]
    except OSError:
        return None
    return found


# --------------------------------------------------------------------------
# The app server
# --------------------------------------------------------------------------



class _Stdio:
    """An app server Orbit runs itself, spoken to over its stdio: one JSON
    message per line."""

    def __init__(self, argv: list[str], cwd: str, env: dict | None):
        self.p = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                  errors="replace", bufsize=1, env=env)
        self.said = ""              # the last line on stderr
        self._err = threading.Thread(target=self._read_err, name="orbit-codex-rpc-err",
                                     daemon=True)
        self._err.start()

    def _read_err(self):
        for line in self.p.stderr:
            if line.strip():
                self.said = line.strip()[:300]

    def messages(self):
        yield from self.p.stdout
        self._err.join(1.0)                 # its last words, before it is called closed

    def write(self, text: str) -> None:
        try:
            self.p.stdin.write(text + "\n")
            self.p.stdin.flush()
        except (OSError, ValueError):
            pass

    def close(self) -> None:
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(5)
        except subprocess.TimeoutExpired:
            self.p.terminate()
            try:
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                self.p.kill()
        except OSError:
            pass


class _Socket:
    """Codex's shared app server (the one the command line and ``codex
    agents`` use), reached through its control socket: WebSocket text frames
    over a Unix socket (``docs/evidence/send-probe/REPORT.md`` §1; raw JSON
    lines get no answer). Orbit only connects and disconnects; the server is
    Codex's own and goes on without it. Raises ``OSError`` when nothing
    listens there."""

    def __init__(self, path: str, timeout: float):
        import base64
        import socket
        self.said = ""
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.s.settimeout(timeout)
            self.s.connect(path)
            key = base64.b64encode(os.urandom(16)).decode()
            self.s.sendall(("GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n"
                            "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
                            "Sec-WebSocket-Version: 13\r\n\r\n" % key).encode())
            buf = b""
            while b"\r\n\r\n" not in buf:
                got = self.s.recv(4096)
                if not got:
                    raise ConnectionError("the Codex server closed the connection")
                buf += got
            head, _, self.rest = buf.partition(b"\r\n\r\n")
            if b" 101 " not in head.split(b"\r\n", 1)[0] + b" ":
                raise ConnectionError("the Codex server refused the connection")
            self.s.settimeout(None)
        except BaseException:
            self.s.close()
            raise
        self.lock = threading.Lock()

    def _take(self, n: int) -> bytes:
        while len(self.rest) < n:
            got = self.s.recv(65536)
            if not got:
                raise EOFError
            self.rest += got
        out, self.rest = self.rest[:n], self.rest[n:]
        return out

    def messages(self):
        import struct
        msg = b""
        try:
            while True:
                b0, b1 = self._take(2)
                op, n = b0 & 0x0F, b1 & 0x7F
                if n == 126:
                    n = struct.unpack(">H", self._take(2))[0]
                elif n == 127:
                    n = struct.unpack(">Q", self._take(8))[0]
                mask = self._take(4) if b1 & 0x80 else None
                data = self._take(n)
                if mask:
                    data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
                if op == 9:                  # ping
                    self._frame(10, data)
                    continue
                if op == 8:                  # close
                    return
                if op not in (0, 1, 2):
                    continue
                msg += data
                if b0 & 0x80:                # the message's last frame
                    yield msg.decode("utf-8", "replace")
                    msg = b""
        except (EOFError, OSError):
            return

    def _frame(self, op: int, data: bytes) -> None:
        import struct
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x80 | op])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        with self.lock:
            self.s.sendall(head + mask + body)

    def write(self, text: str) -> None:
        try:
            self._frame(1, text.encode("utf-8"))
        except OSError:
            pass

    def close(self) -> None:
        import socket
        try:
            self._frame(8, b"")
        except OSError:
            pass
        try:
            self.s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.s.close()


class _Rpc:
    """JSON-RPC with Codex's app server: requests by id, notifications
    collected. Two ways to it, one client:

    * ``_Rpc(argv, cwd, env)``: an app server Orbit runs itself for a
      landing (``codex_list.py``), over its stdio, ended by ``close``. The
      server's own requests are answered with a refusal (an import has no
      approvals to give). A server that ends before answering is reported
      with the last line it wrote to stderr (Codex's own words, such as a
      ``CODEX_HOME`` that does not exist).
    * ``_Rpc.shared(path)``: Codex's own shared server at its control socket
      (a task sent with no window, ``Codex.send_unseen``), which Orbit only
      connects to: ``close`` disconnects and the server goes on. Its
      requests are never answered: an approval it asks belongs to the
      person, who answers it where they open the thread."""

    def __init__(self, argv: list[str] | None = None, cwd: str | None = None,
                 env: dict | None = None, *, _io=None):
        self.io = _io if _io is not None else _Stdio(argv, cwd, env)
        self.answers_requests = _io is None
        self.n = 0
        self.lock = threading.Condition()
        self.answers: dict[int, dict] = {}
        self.notes: list[dict] = []
        self.closed = False
        threading.Thread(target=self._read, name="orbit-codex-rpc", daemon=True).start()

    @classmethod
    def shared(cls, path: str, timeout: float = 5.0) -> "_Rpc":
        """Connected to the shared server's control socket at ``path``.
        Raises ``OSError`` when no server listens there."""
        return cls(_io=_Socket(path, timeout))

    @property
    def said(self) -> str:
        return self.io.said

    @property
    def p(self):
        return getattr(self.io, "p", None)

    def _read(self):
        for line in self.io.messages():
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if "method" in msg and "id" in msg:            # the server asks something
                if self.answers_requests:
                    self._send({"id": msg["id"], "error": {"code": -32601,
                                                          "message": "not available"}})
                continue
            with self.lock:
                if "id" in msg and ("result" in msg or "error" in msg):
                    self.answers[msg["id"]] = msg
                elif "method" in msg:
                    self.notes.append(msg)
                self.lock.notify_all()
        with self.lock:
            self.closed = True
            self.lock.notify_all()

    def _send(self, obj: dict) -> None:
        self.io.write(json.dumps(obj, ensure_ascii=False))

    def call(self, method: str, params: dict, timeout: float = RPC_TIMEOUT_S) -> dict:
        with self.lock:
            self.n += 1
            i = self.n
        self._send({"id": i, "method": method, "params": params})
        end = time.monotonic() + timeout
        with self.lock:
            while i not in self.answers:
                left = end - time.monotonic()
                if left <= 0 or self.closed:
                    if self.closed and self.said:
                        raise AppServerError(f"no answer to {method}: {self.said}")
                    raise AppServerError(f"no answer to {method}")
                self.lock.wait(left)
            msg = self.answers.pop(i)
        if "error" in msg:
            err = msg["error"] if isinstance(msg["error"], dict) else {}
            raise AppServerError(f"{method}: {err.get('message') or msg['error']}")
        return msg.get("result") or {}

    def notify(self, method: str, params: dict | None = None) -> None:
        self._send({"method": method, **({"params": params} if params is not None else {})})

    def wait_note(self, method: str, match, timeout: float) -> dict | None:
        end = time.monotonic() + timeout
        with self.lock:
            while True:
                for k, note in enumerate(self.notes):
                    if note.get("method") == method and match(note.get("params") or {}):
                        return self.notes.pop(k)
                left = end - time.monotonic()
                if left <= 0 or self.closed:
                    return None
                self.lock.wait(min(left, 1.0))

    def close(self) -> None:
        self.io.close()
