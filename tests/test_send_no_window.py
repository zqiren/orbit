# SPDX-License-Identifier: GPL-3.0-or-later
"""A task sent from the launcher makes no window (docs/architecture.md §39).

Three moments, one route (``core/sent.py``) with each agent's own facts:

* **Send**: the launcher's words go to the agent's own background way
  (Claude Code ``claude --bg``; Codex one request to its shared server);
  refused or not there, the terminal behind the person as before. The
  answer says which (``via``).
* **Come back**: the row's state from the agent's own status (Claude Code's
  status file, a background session's too) or, where the waiting is in no
  file (Codex's approvals), the agent's answer at the looks; unread as
  before.
* **Open**: a session the agent's background holds opens on the command
  line attached to it; any other by the ordinary rule.

The agents' answers here are the ones recorded in real runs on 2026-11-30
(``FIXTURE_*``). No agent, terminal or app is started: Claude Code's
``claude --bg`` is a stand-in, Codex's shared server is a small WebSocket
server on a Unix socket in this test."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import tempfile
import threading
from types import SimpleNamespace

import pytest

from orbital_plugin.core import agents, hostos, paths, places, seen, sent
from orbital_plugin.core.agents import claude_code
from test_dash_pages import CC_SID, _write, dash_world  # noqa: F401  (fixtures)
from test_front import codex_path, cx_answer, cx_meta, cx_user
from test_places import app_sessions, placed  # noqa: F401  (fixtures)

URL = "/api/plugin/launcher/new"
CC = agents.get("claude-code")
CX = agents.get("codex")
SENT_TID = "01a22a88-e168-7411-ae33-f1062959002c"     # the thread of the real run
JOB = "c96c3213"

# ``~/.claude/sessions/<pid>.json`` of a background session waiting on a
# permission (the real run's, its folder and ids changed).
FIXTURE_CC_BG_WAITING = {
    "pid": 27823, "sessionId": CC_SID, "cwd": "{ws}", "startedAt": 1796010048815,
    "version": "2.1.332", "kind": "bg", "entrypoint": "cli", "jobId": JOB,
    "status": "waiting", "waitingFor": "permission prompt", "name": "create probe.txt file"}
# ``claude --bg``'s own words, given and refused.
FIXTURE_CC_BG_OUT = ("backgrounded · c96c3213\n  claude agents             list sessions\n"
                     "  claude attach c96c3213    open in this terminal\n")
FIXTURE_CC_UNTRUSTED = ("Workspace not trusted. Run `claude` in {ws} once and accept the "
                        "trust prompt\n")
# Codex's shared server's answers (``thread/read``), as the real run gave them.
FIXTURE_CX_WAITING = {"type": "active", "activeFlags": ["waitingOnApproval"]}
FIXTURE_CX_RUNNING = {"type": "active", "activeFlags": []}
FIXTURE_CX_IDLE = {"type": "idle"}
FIXTURE_CX_UNLOADED = {"type": "notLoaded"}


# --------------------------------------------------------------------------
# A stand-in for Codex's shared server: WebSocket frames over a Unix socket
# --------------------------------------------------------------------------


class SharedServer:
    """Listens at ``path``; answers each request by ``answer(method,
    params)`` (a dict result, or an ``Exception`` for an error); records
    every message it was sent. A request of its own (an approval) can be
    sent to a client with ``ask``."""

    def __init__(self, path: str, answer):
        self.path, self.answer = path, answer
        self.got: list[dict] = []
        self.clients = 0
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.bind(path)
        self.s.listen(8)
        self.ask_first: dict | None = None
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        self.s.close()

    def _serve(self):
        while True:
            try:
                conn, _ = self.s.accept()
            except OSError:
                return
            self.clients += 1
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    @staticmethod
    def _recv(conn, n, buf):
        while len(buf[0]) < n:
            got = conn.recv(65536)
            if not got:
                raise EOFError
            buf[0] += got
        out, buf[0] = buf[0][:n], buf[0][n:]
        return out

    @staticmethod
    def _send(conn, text):
        data = text.encode()
        n = len(data)
        head = bytes([0x81]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n)
                                if n < 65536 else bytes([127]) + struct.pack(">Q", n))
        conn.sendall(head + data)

    def _client(self, conn):
        buf = [b""]
        try:
            while b"\r\n\r\n" not in buf[0]:
                buf[0] += conn.recv(4096)
            head, _, buf[0] = buf[0].partition(b"\r\n\r\n")
            key = [ln.split(b":", 1)[1].strip() for ln in head.split(b"\r\n")
                   if ln.lower().startswith(b"sec-websocket-key")][0]
            acc = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11")
                                   .digest()).decode()
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                          f"Connection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n").encode())
            if self.ask_first:
                self._send(conn, json.dumps(self.ask_first))
            while True:
                b0, b1 = self._recv(conn, 2, buf)
                assert b1 & 0x80, "a client's frames are masked"
                n = b1 & 0x7F
                if n == 126:
                    n = struct.unpack(">H", self._recv(conn, 2, buf))[0]
                elif n == 127:
                    n = struct.unpack(">Q", self._recv(conn, 8, buf))[0]
                mask = self._recv(conn, 4, buf)
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(self._recv(conn, n, buf)))
                if b0 & 0x0F == 8:
                    return
                msg = json.loads(data)
                self.got.append(msg)
                if "id" in msg and "method" in msg:
                    res = self.answer(msg["method"], msg.get("params") or {})
                    out = {"id": msg["id"], "error": {"code": -1, "message": str(res)}} \
                        if isinstance(res, Exception) else {"id": msg["id"], "result": res}
                    self._send(conn, json.dumps(out))
        except (EOFError, OSError):
            return
        finally:
            conn.close()

    def methods(self):
        return [m.get("method") for m in self.got if "method" in m]


@pytest.fixture
def sock(monkeypatch):
    """A short socket path (a Unix socket's path is at most 104 bytes), named
    as Codex's control socket."""
    d = tempfile.mkdtemp(prefix="cx", dir="/tmp")
    path = os.path.join(d, "s.sock")
    monkeypatch.setenv("ORBITAL_CODEX_SOCKET", path)
    yield path
    shutil.rmtree(d, ignore_errors=True)


def _codex(status_by_thread=None, thread=SENT_TID):
    status_by_thread = status_by_thread if status_by_thread is not None else {}

    def answer(method, params):
        if method == "initialize":
            return {"userAgent": "codex/0.172.0", "codexHome": "/x", "platformOs": "macos"}
        if method == "thread/start":
            return {"thread": {"id": thread, "cwd": params.get("cwd"), "source": "vscode"}}
        if method == "turn/start":
            return {"turn": {"id": "01a22a88-e5e8-7092-a5d5-e9bac29921ca", "status": "inProgress"}}
        if method == "thread/read":
            st = status_by_thread.get(params.get("threadId"))
            if st is None:
                return RuntimeError(f"thread not loaded: {params.get('threadId')}")
            return {"thread": {"id": params["threadId"], "status": st}}
        return RuntimeError("unknown method")
    return answer


# --------------------------------------------------------------------------
# The world: the dashboard's, a terminal that records, Claude Code's --bg
# --------------------------------------------------------------------------


@pytest.fixture
def sent_thread(tmp_path):
    """Before the dashboard's world is read: a Codex thread a send made (its
    server writes originator ``orbit``, source ``vscode``: no place of its
    own), finished with a reply."""
    home = str(tmp_path / "home")
    ws = os.path.join(home, "work", "proj")
    _write(codex_path(home, SENT_TID, "2026/11/16"), [
        cx_meta(SENT_TID, ws, "2026-11-16T12:00:00Z", originator="orbit", source="vscode"),
        cx_user("2026-11-16T12:00:00Z", "Create probe.txt containing OK"),
        cx_answer("2026-11-16T12:00:09Z")])


@pytest.fixture
def w(sent_thread, placed, monkeypatch):
    """``placed`` (Claude Code and Codex learned at their desktop apps), the
    terminal recording what it opens, and ``claude --bg`` a stand-in that
    records its call and answers as the real one did."""
    host = hostos.current()
    calls, bg = [], []
    monkeypatch.setattr(host, "open_terminal",
                        lambda f, a, state, **k: calls.append((f, a, k)) or "terminal")
    monkeypatch.setattr(host, "terminal_app_id", lambda t: "com.apple.Terminal")
    placed.calls, placed.bg = calls, bg
    placed.bg_answer = (0, FIXTURE_CC_BG_OUT, "")

    def run(argv, **kw):
        bg.append((argv, kw))
        code, out, err = placed.bg_answer
        return SimpleNamespace(returncode=code, stdout=out, stderr=err.format(ws=kw.get("cwd")))
    monkeypatch.setattr(claude_code, "_run_bg", run)
    return placed


def _send(w, **body):
    return w.c.call("POST", URL, body)[:2]


def _launches():
    return seen.launches(state=paths.state_dir())


def _rows(w, want=(f"claude-code:{CC_SID}", f"codex:{SENT_TID}")):
    """The launcher's rows once the index holds the sessions ``want``."""
    import time
    end = time.monotonic() + 30
    while True:
        status, body = w.c.call("GET", "/api/plugin/launcher/sessions?limit=200")[:2]
        assert status == 200
        rows = {r["ref"]: r for r in body["sessions"]}
        if all(r in rows for r in want) or time.monotonic() > end:
            return rows
        time.sleep(0.05)


# --------------------------------------------------------------------------
# Send: no window is made
# --------------------------------------------------------------------------


def test_a_send_to_claude_code_goes_to_its_background_and_makes_no_window(w):
    status, body = _send(w, agent="claude-code", message="add tests", project=w.pid)
    assert status == 200, body
    assert body["via"] == "background" and body["launched"] and body["place"] == "cli"
    assert "front" not in body and "terminal" not in body and w.calls == []
    ((argv, kw),) = w.bg
    # its own background way, the work kept in the folder, the words after
    # "--", no permission flag
    assert argv == ["/fake/bin/claude", "--bg",
                    "--settings", '{"worktree":{"bgIsolation":"none"}}', "--", "add tests"]
    assert not any(a.startswith("--permission") or a.startswith("--dangerously") for a in argv)
    assert kw["cwd"] == os.path.normpath(w.ws) and "CLAUDECODE" not in kw["env"]
    # its background service names the session (``--session-id`` is not
    # honoured with ``--bg``), so the new session is found as a terminal's is:
    # the first to start in the folder (core/seen.py), and never asked about
    assert body["new_session"] is None and body["sent"] == "add tests"
    (x,) = _launches()
    assert (x["agent"], x["folder"], x["ref"], x.get("unseen")) == (
        "claude-code", os.path.normpath(w.ws), None, True)
    assert seen.unseen_pending(state=paths.state_dir()) == []
    (p,) = places._read_launches(paths.state_dir())
    assert (p["place"], p["ref"], p["picked"]) == ("cli", None, False)


def test_a_folder_claude_code_refuses_in_the_background_gets_the_window_behind(w):
    # a git folder Claude Code was never trusted in: its own words, exit 1
    w.bg_answer = (1, "", FIXTURE_CC_UNTRUSTED)
    status, body = _send(w, agent="claude-code", message="add tests", project=w.pid)
    assert status == 200, body
    assert body["via"] == "terminal" and body["unsent"].startswith("Workspace not trusted.")
    ((folder, argv, opts),) = w.calls
    assert argv == ["/fake/bin/claude", "--", "add tests"] and opts.get("behind") is True
    assert "front" not in body
    (x,) = _launches()
    assert x["ref"] is None and "unseen" not in x            # matched by folder and time, as before


def test_claude_code_that_cannot_be_run_in_the_background_gets_the_window_behind(w, monkeypatch):
    def gone(argv, **kw):
        raise FileNotFoundError(argv[0])
    monkeypatch.setattr(claude_code, "_run_bg", gone)
    status, body = _send(w, agent="claude-code", message="add tests")
    assert status == 200 and body["via"] == "terminal" and len(w.calls) == 1


def test_a_send_to_codex_is_one_request_to_its_shared_server(w, sock):
    server = SharedServer(sock, _codex())
    try:
        status, body = _send(w, agent="codex", message="add tests", project=w.pid)
    finally:
        server.close()
    assert status == 200, body
    assert body["via"] == "background" and body["launched"] and w.calls == []
    assert body["new_session"] == f"codex:{SENT_TID}" and "front" not in body
    assert server.methods() == ["initialize", "initialized", "thread/start", "turn/start"]
    start, turn = server.got[2]["params"], server.got[3]["params"]
    # the folder, nothing else: the person's own approval and sandbox settings decide
    assert start == {"cwd": os.path.normpath(w.ws)}
    assert turn == {"threadId": SENT_TID, "input": [{"type": "text", "text": "add tests"}]}
    assert server.got[0]["params"]["clientInfo"]["name"] == "orbit"
    (x,) = _launches()
    assert (x["ref"], x.get("unseen")) == (f"codex:{SENT_TID}", True)


def test_an_approval_codex_asks_while_orbit_is_connected_is_never_answered(w, sock):
    server = SharedServer(sock, _codex())
    server.ask_first = {"id": 99, "method": "item/commandExecution/requestApproval",
                        "params": {"threadId": SENT_TID}}
    try:
        status, body = _send(w, agent="codex", message="add tests")
    finally:
        server.close()
    assert status == 200 and body["via"] == "background"
    assert not any(m.get("id") == 99 for m in server.got)


def test_with_no_codex_server_the_task_goes_to_the_window_behind(w, sock):
    status, body = _send(w, agent="codex", message="add tests", project=w.pid)
    assert status == 200, body
    assert body["via"] == "terminal" and body["unsent"] == "no Codex server is running"
    ((folder, argv, opts),) = w.calls
    assert argv == ["/fake/bin/codex", "--", "add tests"] and opts.get("behind") is True
    # a socket left behind by a server that is gone: the same
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(sock)
    s.close()
    status, body = _send(w, agent="codex", message="add tests")
    assert status == 200 and body["via"] == "terminal" and len(w.calls) == 2
    assert "did not answer" in body["unsent"]


def test_codex_refusing_the_turn_sends_it_the_other_way(w, sock):
    def answer(method, params):
        if method == "turn/start":
            return RuntimeError("model unavailable")
        return _codex()(method, params)
    server = SharedServer(sock, answer)
    try:
        status, body = _send(w, agent="codex", message="add tests")
    finally:
        server.close()
    assert status == 200 and body["via"] == "terminal" and "model unavailable" in body["unsent"]
    assert len(w.calls) == 1


def test_a_dry_run_says_which_way_and_sends_nothing(w, sock):
    status, body = _send(w, agent="claude-code", message="-v please", dry_run=True)
    assert status == 200 and body["via"] == "background" and body["launched"] is False
    assert body["argv"][:2] == ["/fake/bin/claude", "--bg"] and body["argv"][-2:] == ["--", "-v please"]
    assert w.bg == [] and w.calls == [] and _launches() == []
    # Codex: its server, when it is there; else the terminal's script
    status, body = _send(w, agent="codex", message="add tests", dry_run=True)
    assert status == 200 and body["via"] == "terminal" and "script" in body
    server = SharedServer(sock, _codex())
    try:
        status, body = _send(w, agent="codex", message="add tests", dry_run=True)
    finally:
        server.close()
    assert status == 200 and body["via"] == "background" and body["server"] == sock
    assert server.got == [] and _launches() == []


def test_only_a_send_from_the_launcher_goes_to_the_background(w, sock):
    server = SharedServer(sock, _codex())
    try:
        # nothing typed: the agent opened in front, as before
        status, body = _send(w, agent="claude-code", place="cli")
        assert status == 200 and body["front"] and "via" not in body
        # the dashboard's Start box with words: in front, its window, as before
        status, body = w.c.call("POST", f"/api/plugin/projects/{w.pid}/start",
                                {"agent": "codex", "message": "add tests"})[:2]
        assert status == 200 and body["front"] and "via" not in body
    finally:
        server.close()
    assert w.bg == [] and server.got == [] and len(w.calls) == 2


def test_agents_with_no_windowless_way_keep_the_window_behind(w):
    for slug in ("minimax-code", "pi", "opencode", "kilo-code"):
        assert not agents.get(slug).sends_unseen
    assert CC.sends_unseen and CX.sends_unseen
    status, body = _send(w, agent="pi", message="add tests", dry_run=True)
    assert status == 200 and body["via"] == "terminal" and "unsent" not in body


# --------------------------------------------------------------------------
# Come back: the row's state
# --------------------------------------------------------------------------


def _status_file(w, monkeypatch, rec, alive=True):
    folder = os.path.join(w.home, ".claude", "sessions")
    os.makedirs(folder, exist_ok=True)
    rec = {**rec, "cwd": w.ws}
    with open(os.path.join(folder, f"{rec['pid']}.json"), "w", encoding="utf-8") as fh:
        json.dump(rec, fh)
    monkeypatch.setattr(hostos.current(), "process_alive", lambda pid: alive)


def test_a_claude_code_background_session_reads_as_needs_then_running(w, monkeypatch):
    _status_file(w, monkeypatch, FIXTURE_CC_BG_WAITING)
    assert CC.live_state([(CC_SID, None)], home=w.home) == {CC_SID: "needs"}
    row = _rows(w)[f"claude-code:{CC_SID}"]
    assert row["state"] == "needs" and row["counts"] is True
    _status_file(w, monkeypatch, {**FIXTURE_CC_BG_WAITING, "status": "busy"})
    assert _rows(w)[f"claude-code:{CC_SID}"]["state"] == "running"
    # its process gone: its file says nothing any more
    _status_file(w, monkeypatch, FIXTURE_CC_BG_WAITING, alive=False)
    assert CC.live_state([(CC_SID, None)], home=w.home) == {}
    # Claude Code is never asked: its files say it
    assert CC.sent_state([CC_SID]) is None


def _note_sent(ref, answer=None, at=None):
    st = paths.state_dir()
    seen.note_launch(ref.split(":")[0], "/w", ref, state=st, unseen=True)
    if answer:
        from datetime import datetime
        seen.note_answers({ref: answer}, state=st,
                          now=datetime.fromisoformat(at) if at else None)


def test_codex_is_asked_at_the_looks_and_its_waiting_shows(w, sock):
    ref = f"codex:{SENT_TID}"
    _note_sent(ref)
    _note_sent("claude-code:" + CC_SID)
    server = SharedServer(sock, _codex({SENT_TID: FIXTURE_CX_WAITING}))
    try:
        assert sent.ask(state=paths.state_dir()) == {ref: "needs"}
    finally:
        server.close()
    # one connection, the thread asked by its id; Claude Code asked nothing
    assert server.clients == 1
    assert [m["params"] for m in server.got if m.get("method") == "thread/read"] == [
        {"threadId": SENT_TID}]
    row = _rows(w)[ref]
    assert row["state"] == "needs" and row["counts"] is True


@pytest.mark.parametrize("status,state", [
    (FIXTURE_CX_RUNNING, "running"), (FIXTURE_CX_IDLE, "done"), (FIXTURE_CX_UNLOADED, "done"),
    (None, "done"),                         # "thread not loaded"
])
def test_each_codex_answer(w, sock, status, state):
    server = SharedServer(sock, _codex({SENT_TID: status} if status else {}))
    try:
        assert CX.sent_state([SENT_TID]) == {SENT_TID: state}
    finally:
        server.close()


def test_a_session_known_done_is_not_asked_again(w, sock):
    ref = f"codex:{SENT_TID}"
    _note_sent(ref, "done")
    server = SharedServer(sock, _codex({SENT_TID: FIXTURE_CX_WAITING}))
    try:
        assert sent.ask(state=paths.state_dir()) == {}
    finally:
        server.close()
    assert server.clients == 0
    assert seen.unseen_pending(state=paths.state_dir()) == []


def test_with_no_server_nothing_is_asked_and_nothing_changes(w, sock):
    _note_sent(f"codex:{SENT_TID}", "needs")
    assert sent.ask(state=paths.state_dir()) == {}
    assert seen.answers(state=paths.state_dir())[f"codex:{SENT_TID}"][0] == "needs"


def test_an_answer_holds_until_the_session_file_says_something_newer(w):
    from datetime import datetime, timezone
    ref = f"codex:{SENT_TID}"
    seen._file(state=paths.state_dir(), now=datetime(2026, 11, 1, tzinfo=timezone.utc))  # Orbit's first start
    # asked before the thread's last record (12:00:09): the file is newer
    _note_sent(ref, "needs", at="2026-11-16T12:00:05+00:00")
    row = _rows(w)[ref]
    assert row["state"] != "needs"
    assert row["state"] == "unread"                         # its reply came while nobody watched
    _note_sent(ref, "needs", at="2026-11-16T12:30:00+00:00")
    assert _rows(w)[ref]["state"] == "needs"


def test_the_feed_asks_after_each_look(tmp_path, monkeypatch):
    from orbital_plugin.dashboard import feed
    from orbital_plugin.server import LocalServer
    asked = []
    monkeypatch.setattr(sent, "ask", lambda state=None: asked.append(state))

    class Live:
        fns: list = []

        def after_look(self, fn):
            self.fns.append(fn)
    live = Live()
    static = tmp_path / "static"
    static.mkdir()
    feed.register(LocalServer(str(static)), live)
    assert len(live.fns) == 1 and asked == []
    live.fns[0]()
    assert asked == [paths.state_dir()]


# --------------------------------------------------------------------------
# Open: where the person answers it
# --------------------------------------------------------------------------


def _open_row(w, ref, **extra):
    return w.c.call("POST", f"/api/plugin/projects/{w.pid}/start",
                    {"agent": ref.split(":")[0], "session": ref, **extra})[:2]


def test_a_claude_code_background_session_opens_attached_to_it(w, monkeypatch):
    _status_file(w, monkeypatch, FIXTURE_CC_BG_WAITING)
    status, body = _open_row(w, f"claude-code:{CC_SID}", dry_run=True)
    assert status == 200, body
    assert body["how"] == "own" and body["place"] == "cli"
    assert body["argv"] == ["/fake/bin/claude", "attach", JOB] and "script" in body
    # its process gone: the ordinary resume
    _status_file(w, monkeypatch, FIXTURE_CC_BG_WAITING, alive=False)
    status, body = _open_row(w, f"claude-code:{CC_SID}", dry_run=True)
    assert body["argv"] == ["/fake/bin/claude", "--resume", CC_SID]


def test_a_codex_thread_its_server_holds_opens_on_the_command_line_attached(w, sock):
    ref = f"codex:{SENT_TID}"
    open(sock, "w").close()                                 # the server's socket is there
    _note_sent(ref, "needs", at="2026-11-16T12:30:00+00:00")
    status, body = _open_row(w, ref, dry_run=True)
    assert status == 200, body
    # Codex is learned at its desktop app here; the app runs a server of its
    # own, so a waiting thread opens where its server is
    assert body["place"] == "cli"
    assert body["argv"] == ["/fake/bin/codex", "resume", "--remote", f"unix://{sock}", "--",
                            SENT_TID]
    # known done: the ordinary rule, the person's desktop app
    _note_sent(ref, "done", at="2026-11-16T12:31:00+00:00")
    status, body = _open_row(w, ref, dry_run=True)
    assert status == 200 and body["place"] == "app" and body["link"] == f"codex://threads/{SENT_TID}"
    # a real open of a held thread: the terminal, in front (the person asked to see it)
    _note_sent(ref, "running", at="2026-11-16T12:32:00+00:00")
    status, body = _open_row(w, ref)
    assert status == 200 and body["front"] == "com.apple.Terminal"
    assert w.calls[-1][1][1:4] == ["resume", "--remote", f"unix://{sock}"]


def test_the_person_picking_a_place_still_wins(w, sock):
    ref = f"codex:{SENT_TID}"
    open(sock, "w").close()
    _note_sent(ref, "needs", at="2026-11-16T12:30:00+00:00")
    status, body = _open_row(w, ref, place="app", dry_run=True)
    assert status == 200 and body["place"] == "app"
