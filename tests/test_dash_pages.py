# SPDX-License-Identifier: GPL-3.0-or-later
"""The pages below the front page, through the HTTP API, on an invented
home: the project page (memory, artifacts with lineage, sessions), the
session page (paging, the app's caps), the artifact page, starting an agent
(the command and its script, hostile input), and the centre page
(preferences, skills, connectors without secrets, instruction files).

``dash_world`` is shared with the other ``test_dash_*`` files."""

from __future__ import annotations

import json
import os
import shlex
import time

import pytest

from orbital_plugin import app as plugin_app
from orbital_plugin.core import agents as agents_mod
from orbital_plugin.core import events, hostos, paths, session_env
from orbital_plugin.dashboard import start as start_mod
from orbital_plugin.setup.store import FileRoute
from test_front import _write, codex_path, cx_answer, cx_meta, cx_user
from test_server import Client

# The macOS terminal and its script, on any machine (core/hostos).
MACOS = hostos.for_platform("darwin")

NOW = "2026-11-17T14:00:00+08:00"
CC_SID = "33333333-0000-4000-8000-000000000001"
CC_LONG = "33333333-0000-4000-8000-000000000002"
CX_TID = "019a0000-0000-7000-8000-0000000000f1"


def cc(sid, cwd, at, kind, **kw):
    base = {"sessionId": sid, "cwd": cwd, "timestamp": at, "entrypoint": "cli"}
    if kind == "user":
        return {**base, "type": "user", "message": {"role": "user", "content": kw["text"]}}
    content = []
    if kw.get("text"):
        content.append({"type": "text", "text": kw["text"]})
    for name, inp in kw.get("tools", []):
        content.append({"type": "tool_use", "id": f"t{len(content)}", "name": name, "input": inp})
    return {**base, "type": "assistant",
            "message": {"id": kw.get("mid", f"m-{at}"), "role": "assistant", "model": "claude-test",
                        "content": content,
                        "usage": {"input_tokens": 10, "cache_creation_input_tokens": 0,
                                  "cache_read_input_tokens": 0, "output_tokens": 5}}}


def cc_path(home, folder, sid):
    return os.path.join(home, ".claude", "projects", "-" + folder.strip("/").replace("/", "-"),
                        sid + ".jsonl")


# A tiny valid PNG (1x1) and a minimal PDF header: invented bytes.
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6300010000050001"
                    "0d0a2db40000000049454e44ae426082")
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest.fixture
def dash_world(tmp_path, monkeypatch):
    """``(server, client, home, project id, workspace)``: one project with
    files, two sessions writing them (one per agent), a long session,
    memory with marks; the server running on it."""
    home = str(tmp_path / "home")
    ws = os.path.join(home, "work", "proj")
    for d in ("src", "docs", "img", "orbital"):
        os.makedirs(os.path.join(ws, d))
    files = {
        "README.md": "# Proj\n\nInvented.\n",
        "src/app.py": "print('hi')\n",
        "page.html": "<p>hi</p>\n",
        "data.csv": "a,b\n1,2\n",
        "notes.txt": "plain\n",
    }
    for rel, text in files.items():
        with open(os.path.join(ws, rel), "w", encoding="utf-8") as fh:
            fh.write(text)
    with open(os.path.join(ws, "img", "logo.png"), "wb") as fh:
        fh.write(PNG)
    with open(os.path.join(ws, "docs", "spec.pdf"), "wb") as fh:
        fh.write(PDF)
    with open(os.path.join(ws, "blob.bin"), "wb") as fh:
        fh.write(bytes(range(256)) * 4)
    with open(os.path.join(ws, "orbital", "DECISIONS.md"), "w", encoding="utf-8") as fh:
        fh.write("# DECISIONS\n\n## Build\n- Use plain files.\n"
                 f"  <!--mem id:use-plain-files created:2026-11-15 touched:2026-11-15 by:claude-code "
                 f"session:claude-code:{CC_SID}-->\n  Because they are simple.\n")
    app_py = os.path.join(ws, "src", "app.py")
    readme = os.path.join(ws, "README.md")
    _write(cc_path(home, ws, CC_SID), [
        cc(CC_SID, ws, "2026-11-15T09:00:00Z", "user", text="Build the app"),
        cc(CC_SID, ws, "2026-11-15T09:00:05Z", "assistant",
           tools=[("Write", {"file_path": app_py, "content": "x"}),
                  ("Edit", {"file_path": readme, "old_string": "a", "new_string": "b"}),
                  ("Edit", {"file_path": readme, "old_string": "b", "new_string": "c"}),
                  ("Write", {"file_path": os.path.join(ws, "orbital", "LESSONS.md"), "content": "x"})]),
        cc(CC_SID, ws, "2026-11-15T09:00:09Z", "assistant", text="Done: wrote the app."),
    ])
    long = [cc(CC_LONG, ws, "2026-11-14T08:00:00Z", "user", text="Long one, turn 0")]
    for i in range(1, 120):
        long.append(cc(CC_LONG, ws, f"2026-11-14T08:{i // 60:02d}:{i % 60:02d}Z", "assistant",
                       text=f"Reply {i}", mid=f"long-{i}"))
        long.append(cc(CC_LONG, ws, f"2026-11-14T08:{i // 60:02d}:{i % 60:02d}.5Z", "user",
                       text=f"Long one, turn {i}"))
    long.append(cc(CC_LONG, ws, "2026-11-14T09:00:00Z", "assistant", text="Last reply",
                   tools=[("Bash", {"command": "ls"}), ("Bash", {"command": "pwd"})], mid="long-end"))
    _write(cc_path(home, ws, CC_LONG), long)
    _write(codex_path(home, CX_TID, "2026/11/16"), [
        cx_meta(CX_TID, ws, "2026-11-16T09:00:00Z"),
        cx_user("2026-11-16T09:00:00Z", "Tidy the app"),
        {"timestamp": "2026-11-16T09:00:05Z", "type": "response_item",
         "payload": {"type": "custom_tool_call", "name": "apply_patch",
                     "input": f"*** Begin Patch\n*** Update File: {app_py}\n@@\n-x\n+y\n"
                              f"*** Update File: {readme}\n@@\n-c\n+d\n*** End Patch"}},
        cx_answer("2026-11-16T09:00:11Z"),
    ])
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    monkeypatch.setenv(events.NOW_ENV, NOW)
    route = FileRoute(paths.app_data_dir())
    created = route.import_folders([ws])["created"]
    pid = created[0]["project_id"]
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    assert live.wait(30) and live.wait_tokens(30)
    try:
        yield srv, Client(srv), home, pid, ws
    finally:
        srv.shutdown()


def _ready(c, path, timeout=30):
    end = time.monotonic() + timeout
    while True:
        body = c.get(path)
        if body.get("status") == "ready" or time.monotonic() > end:
            return body
        time.sleep(0.1)


# --------------------------------------------------------------------------
# The project page
# --------------------------------------------------------------------------


def test_project_page_memory_sessions_and_artifacts(dash_world):
    _srv, c, _home, pid, ws = dash_world
    body = _ready(c, f"/api/plugin/projects/{pid}")
    assert set(body) == {"status", "project", "memory", "now", "sessions", "artifacts", "by_agent"}
    assert body["project"]["id"] == pid and body["project"]["workspace"] == ws
    assert body["project"]["agents"] == ["claude-code", "codex"]

    mem = body["memory"]
    assert [f["key"] for f in mem["files"]] == ["goals", "state", "decisions", "lessons"]
    dec = mem["files"][2]
    assert dec["exists"] and dec["budget"] == {"soft": 7000, "hard": 9000}
    (e,) = dec["entries"]
    assert e["id"] == "use-plain-files" and e["text"] == "Use plain files."
    assert e["detail"] == "Because they are simple." and e["section"] == "Build"
    assert e["by"] == "claude-code" and e["session"] == f"claude-code:{CC_SID}"
    assert e["edited"] is None and e["created"] == "2026-11-15"
    assert mem["loads"] == sum(f["loads"] for f in mem["files"]) > 0
    assert not mem["files"][0]["exists"] and mem["files"][0]["entries"] == []

    by_id = {s["id"]: s for s in body["sessions"]}
    assert set(by_id) == {f"claude-code:{CC_SID}", f"claude-code:{CC_LONG}", f"codex:{CX_TID}"}
    s = by_id[f"claude-code:{CC_SID}"]
    assert s["agent"] == "claude-code" and s["title"] and s["turns"] == 1
    # an artifact is Markdown or HTML (core/artifacts.py): README.md, not src/app.py
    assert s["artifacts"] == 1 and s["tokens"] == 30 and s["stop"] is None
    assert by_id[f"codex:{CX_TID}"]["tokens"] is None    # recorded none

    arts = {a["rel"]: a for a in body["artifacts"]}
    assert set(arts) == {"README.md"}       # orbital/ is memory; src/app.py is code
    rd = arts["README.md"]
    assert rd["agents"] == {"claude-code": 2, "codex": 1} and rd["sessions"] == 2
    assert rd["created_by"] is None and rd["exists"]
    assert [r["session"] for r in rd["lineage"]] == [f"codex:{CX_TID}", f"claude-code:{CC_SID}"]
    assert rd["lineage"][1]["edits"] == 2 and not rd["lineage"][1]["created"]
    assert body["by_agent"]["claude-code"]["entries"] == 1
    assert body["by_agent"]["codex"]["artifacts"] == 1


def test_unknown_project_and_a_project_with_no_memory(dash_world, tmp_path):
    _srv, c, _home, _pid, _ws = dash_world
    status, payload, _ = c.call("GET", "/api/plugin/projects/proj_nope")
    assert status == 404 and payload == {"detail": "Project not found"}
    empty = tmp_path / "home" / "work" / "empty"
    empty.mkdir()
    FileRoute(paths.app_data_dir()).import_folders([str(empty)])
    time.sleep(5.1)    # the setup cache
    pid = next(p["project_id"] for p in FileRoute(paths.app_data_dir()).projects()
               if p["workspace"] == str(empty))
    body = _ready(c, f"/api/plugin/projects/{pid}")
    assert body["memory"]["exists"] is False and body["memory"]["loads"] == 0
    assert all(not f["exists"] and f["entries"] == [] for f in body["memory"]["files"])
    assert body["sessions"] == [] and body["artifacts"] == []


def test_the_project_page_does_not_rescan(dash_world, monkeypatch):
    srv, c, _home, pid, _ws = dash_world
    from orbital_plugin.core.live import LiveHistory
    calls = []
    monkeypatch.setattr(LiveHistory, "refresh", lambda self: calls.append("refresh"))
    monkeypatch.setattr(LiveHistory, "refresh_tokens", lambda self, *a: calls.append("tokens"))
    for _ in range(3):
        _ready(c, f"/api/plugin/projects/{pid}")
    assert calls == []


def test_artifact_page_lineage(dash_world):
    _srv, c, _home, pid, _ws = dash_world
    a = _ready(c, f"/api/plugin/projects/{pid}/artifact?path=README.md")
    assert a["is_artifact"] and a["rel"] == "README.md" and len(a["lineage"]) == 2
    code = _ready(c, f"/api/plugin/projects/{pid}/artifact?path=src/app.py")
    assert code["is_artifact"] is False and code["exists"]
    other = _ready(c, f"/api/plugin/projects/{pid}/artifact?path=notes.txt")
    assert other["is_artifact"] is False and other["lineage"] == [] and other["exists"]


# --------------------------------------------------------------------------
# The session page
# --------------------------------------------------------------------------


def test_session_page_conversation_artifacts_and_memory(dash_world):
    _srv, c, _home, pid, _ws = dash_world
    ref = f"claude-code:{CC_SID}"
    body = _ready(c, f"/api/plugin/projects/{pid}/sessions/{ref}")
    conv = body["conversation"]
    assert conv["total"] == 2 and not conv["truncated"] and conv["start"] == 0
    assert not conv["earlier"]
    user, agent = conv["messages"]
    assert user == {"role": "user", "text": "Build the app", "tools": None,
                    "at": "2026-11-15T09:00:00+00:00", "index": 0}
    assert agent["role"] == "agent" and agent["text"] == "Done: wrote the app."
    assert agent["tools"] == "(tools: Write ×2, Edit ×2)"
    assert [a["rel"] for a in body["artifacts"]] == ["README.md"]
    # the session's other files, after its artifacts (orbital/ is memory: not here)
    assert [(a["rel"], a["created"]) for a in body["touched"]] == [("src/app.py", True)]
    (m,) = body["memory"]
    assert m["file"] == "decisions" and m["id"] == "use-plain-files"
    # its own agent reopens it, Codex lands it; MiniMax Code needs typed words (core/handover.py)
    assert body["continue_in"] == ["claude-code", "codex"]
    assert body["session"]["id"] == ref


def test_a_long_session_is_paged_newest_first(dash_world):
    _srv, c, _home, pid, _ws = dash_world
    ref = f"claude-code:{CC_LONG}"
    first = _ready(c, f"/api/plugin/projects/{pid}/sessions/{ref}?limit=50")
    conv = first["conversation"]
    assert conv["total"] == 240 and conv["start"] == 190 and conv["earlier"]
    assert [m["index"] for m in conv["messages"]] == list(range(190, 240))
    assert conv["messages"][-1]["text"] == "Last reply"
    assert conv["messages"][-1]["tools"] == "(tools: Bash ×2)"
    seen = [m["index"] for m in conv["messages"]]
    before = conv["start"]
    while before:
        nxt = c.get(f"/api/plugin/projects/{pid}/sessions/{ref}?limit=50&before={before}")
        seen = [m["index"] for m in nxt["conversation"]["messages"]] + seen
        before = nxt["conversation"]["start"]
    assert seen == list(range(240))
    status, _, _ = c.call("GET", f"/api/plugin/projects/{pid}/sessions/{ref}?limit=0")
    assert status == 422
    status, _, _ = c.call("GET", f"/api/plugin/projects/{pid}/sessions/codex:nope")
    assert status == 404


def test_the_apps_caps_show_as_truncated(tmp_path):
    from orbital_plugin.core import agents
    from orbital_plugin.dashboard.session import shape
    ws = str(tmp_path / "w")
    recs = []
    for i in range(405):
        recs.append(cc("s", ws, f"2026-11-14T08:00:{i % 60:02d}Z", "user", text=f"t{i}"))
        recs.append(cc("s", ws, f"2026-11-14T08:00:{i % 60:02d}Z", "assistant", text=f"r{i}",
                       mid=f"x{i}"))
    path = _write(str(tmp_path / "s.jsonl"), recs)
    out = shape(agents.get("claude-code").conversation(path))
    assert out["truncated"] is True and len(out["messages"]) == 800
    assert out["messages"][0]["text"] == "t5" and "earlier messages not imported" in out["header"]


# --------------------------------------------------------------------------
# Starting an agent
# --------------------------------------------------------------------------


CC_EDITS = ["--permission-mode", "acceptEdits"]
CX_EDITS = ["--sandbox", "workspace-write", "--ask-for-approval", "on-request"]


@pytest.fixture
def agent_home(tmp_path, monkeypatch):
    """The agents' own stores a landed session is written to: scratch."""
    root = tmp_path / "agent-home"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(root / ".claude"))
    monkeypatch.setenv("CODEX_HOME", str(root / ".codex"))
    return root


def test_start_builds_one_fixed_command(dash_world, agent_home, monkeypatch):
    """The launcher's request (an agent and maybe a session, no message, no
    level): the agent only opens, with nothing sent and no permission flag."""
    _srv, c, _home, pid, ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    ref = f"codex:{CX_TID}"
    ran = []
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda f, a, state, **k: ran.append((f, a)))
    # Another agent's session, dry: the short session is made, nothing is landed.
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "claude-code", "session": ref, "dry_run": True})
    assert status == 200 and not body["launched"] and ran == []
    assert body["how"] == "short" and body["permission"] is None and body["sent"] is None
    assert body["argv"] == ["/fake/bin/claude", "--resume", "<new session>"]
    assert body["short"]["turns"] == 1 and body["short"]["collapsed"] == 0
    assert 0 < body["short"]["bytes"] < body["short"]["original_bytes"] * 2
    title = shlex.quote(f"{os.path.basename(ws)} · claude")
    # Every session's marks unset (core/session_env.py; the lines are
    # test_session_env.py's), then the folder and the agent's bare resume.
    lines = MACOS.terminal_script(ws, ["/x"], session_env.unset_names()).splitlines(True)
    UNSET = "".join(ln for ln in lines if ln.startswith(("unset ", "case ")))
    assert UNSET.startswith("unset CLAUDECODE ") and "CLAUDE_CODE_CHILD_SESSION" in UNSET
    assert body["script"] == (f"#!/bin/sh\nrm -f -- \"$0\"; rmdir -- \"${{0%/*}}\" 2>/dev/null\n"
                              f"{UNSET}"
                              f"export {hostos.OPENED_ENV}=1\n"
                              f"cd -- {shlex.quote(ws)} || exit 1\n"
                              f"printf '\\033]0;%s\\007\\033[3J\\033[H\\033[2J' {title}\n"
                              f"exec /fake/bin/claude --resume '<new session>'\n")
    assert body["place"] == "cli" and body["terminal"] == "terminal"
    assert not (agent_home / ".claude").exists()
    # A new session: the agent's bare command.
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start", {"agent": "codex"})
    assert status == 200 and body["argv"] == ["/fake/bin/codex"] and body["launched"]
    assert body["how"] == "start" and ran == [(ws, ["/fake/bin/codex"])]
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start", {"agent": "claude-code"})
    assert ran[-1] == (ws, ["/fake/bin/claude"]) and body["sent"] is None


def test_start_with_a_message_and_a_level(dash_world, agent_home, monkeypatch):
    """The start box's request: its message and its level, as given."""
    _srv, c, _home, pid, ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    ran = []
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda f, a, state, **k: ran.append(a))
    msg = "-rf; $(touch /tmp/pwned) add tests"
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "claude-code", "message": f"  {msg}\n", "permission": "ask"})
    assert status == 200 and ran == [["/fake/bin/claude", "--", msg]] and body["sent"] == msg
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "codex", "message": "go", "permission": "full"})
    assert ran[-1] == ["/fake/bin/codex", "--dangerously-bypass-approvals-and-sandbox", "--", "go"]
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "claude-code", "message": "go", "permission": "edits"})
    assert ran[-1] == ["/fake/bin/claude", *CC_EDITS, "--", "go"] and body["permission"] == "edits"


def test_continuing_the_same_agent_is_its_own_resume(dash_world, agent_home, monkeypatch):
    _srv, c, _home, pid, ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    ran = []
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda f, a, state, **k: ran.append(a))
    # From the launcher: the agent's own resume of that session, nothing
    # sent, no permission flag.
    for slug, ref, want in (("codex", f"codex:{CX_TID}", ["/fake/bin/codex", "resume", "--", CX_TID]),
                            ("claude-code", f"claude-code:{CC_SID}",
                             ["/fake/bin/claude", "--resume", CC_SID])):
        status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                                 {"agent": slug, "session": ref})
        assert status == 200 and body["how"] == "own" and "short" not in body
        assert ran[-1] == want and body["sent"] is None and body["permission"] is None
    # From the start box: its message and level.
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "codex", "session": f"codex:{CX_TID}", "message": "and docs",
                              "permission": "edits"})
    assert ran[-1] == ["/fake/bin/codex", "resume", *CX_EDITS, "--", CX_TID, "and docs"]
    # The start box's empty line: the box sends "continue" itself.
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "claude-code", "session": f"claude-code:{CC_SID}",
                              "message": "continue", "permission": "edits"})
    assert ran[-1] == ["/fake/bin/claude", *CC_EDITS, "--resume", CC_SID, "--", "continue"]
    assert not agent_home.exists()


def test_continuing_another_agents_session_lands_it_first(dash_world, agent_home, monkeypatch):
    _srv, c, home, pid, ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    ran = []
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda f, a, state, **k: ran.append(a))
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "claude-code", "session": f"codex:{CX_TID}"})
    assert status == 200 and body["how"] == "short" and body["launched"]
    sid = body["short"]["native_id"]
    # Opened on the landed session, nothing typed or sent.
    assert ran == [["/fake/bin/claude", "--resume", sid]] and body["sent"] is None
    # Into the home the scan reads (the dashboard's), never the agent's own
    # home outside it.
    written = list((type(agent_home)(home) / ".claude" / "projects").glob(f"*/{sid}.jsonl"))
    assert len(written) == 1 and "Tidy the app" in written[0].read_text()
    assert not (agent_home / ".claude").exists()
    # Into Codex: its own import makes the thread (a stand-in here), run by
    # the command line the terminal runs, in the person's own environment,
    # never the host's, into the store the scan reads.
    from orbital_plugin.core.agents import codex_list
    got = []

    def fake_land(short, folder, **k):
        got.append((folder, short, k))
        return "thread-9"
    monkeypatch.setattr(codex_list, "land", fake_land)
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_CHILD_SESSION", "1")
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "codex", "session": f"claude-code:{CC_SID}"})
    assert status == 200 and body["short"]["native_id"] == "thread-9"
    assert ran[-1] == ["/fake/bin/codex", "resume", "--", "thread-9"]
    folder, short, k = got[0]
    assert folder == ws and k["cmd"] == "/fake/bin/codex"
    assert "Build the app" in short.text() and "[Write src/app.py]" in short.text()
    env = k["env"]
    assert "CLAUDECODE" not in env and "CLAUDE_CODE_CHILD_SESSION" not in env
    assert env["CODEX_HOME"] == k["codex_home"] == os.path.join(home, ".codex")
    assert not any(k.startswith("ORBITAL_PLUGIN_") for k in env)
    # The start box's message and level go to the landed session.
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "codex", "session": f"claude-code:{CC_SID}",
                              "message": "next step", "permission": "ask"})
    assert ran[-1] == ["/fake/bin/codex", "resume", "--sandbox", "read-only",
                       "--ask-for-approval", "on-request", "--", "thread-9", "next step"]


def test_a_failed_landing_opens_nothing(dash_world, agent_home, monkeypatch):
    _srv, c, _home, pid, _ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    ran = []
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda *a, **k: ran.append(a))
    from orbital_plugin.core.agents import codex_list, codex_short

    def fail(*_a, **_k):
        raise codex_short.AppServerError("its import failed: not a session file")
    monkeypatch.setattr(codex_list, "land", fail)
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "codex", "session": f"claude-code:{CC_SID}"})
    assert (status, body) == (502, {"detail": "Codex could not take the session: "
                                              "its import failed: not a session file",
                                    "kind": "land_failed"})
    assert ran == []
    # Where no terminal is built, nothing is landed at all.
    monkeypatch.setattr(hostos, "_current", hostos.for_platform("linux"))
    status, _body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                              {"agent": "claude-code", "session": f"codex:{CX_TID}"})
    assert status == 501 and not (agent_home / ".claude").exists()


def test_a_receiver_that_cannot_land_gets_the_recap(dash_world, agent_home, monkeypatch):
    _srv, c, _home, pid, _ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    monkeypatch.setattr(type(agents_mod.get("claude-code")), "lands_short_sessions", False)
    ref = f"codex:{CX_TID}"
    # With the start box's words: the recap's first message (the words are not sent).
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "claude-code", "session": ref, "dry_run": True,
                              "message": "go on", "permission": "edits"})
    assert body["how"] == "recap" and body["argv"] == ["/fake/bin/claude", *CC_EDITS, "--",
                                                       f"continue {ref}"]
    assert body["sent"] == f"continue {ref}"
    # From the launcher, nothing typed: the plugin could not know the
    # session, and a new empty session is not a continue. Refused.
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                             {"agent": "claude-code", "session": ref, "dry_run": True})
    assert (status, body) == (409, {"detail": "Claude Code cannot continue this session with "
                                              "nothing typed", "kind": "needs_words"})


@pytest.mark.parametrize("payload,detail", [
    ({"agent": "codex", "permission": "root"}, "unknown permission level"),
    ({"agent": "codex", "permission": ["full"]}, "unknown permission level"),
    ({"agent": "codex", "message": {"text": "x"}}, "the message must be text"),
    ({"agent": "codex", "message": "x" * 20_001}, "the message is too long"),
])
def test_start_refuses_a_bad_message_or_level(dash_world, monkeypatch, payload, detail):
    _srv, c, _home, pid, _ws = dash_world
    ran = []
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda *a, **k: ran.append(a))
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start", payload)
    assert (status, body, ran) == (400, {"detail": detail, "kind": "bad_request"}, [])


@pytest.mark.parametrize("payload,status", [
    ({"agent": "claude-code; touch /tmp/pwned"}, 400),
    ({"agent": "$(touch /tmp/pwned)"}, 400),
    ({"agent": ["claude-code"]}, 400),
    ({"agent": "goose"}, 400),                        # known, cannot be started
    ({"agent": "claude-code", "session": "codex:x'; touch /tmp/pwned; '"}, 404),
    ({"agent": "claude-code", "session": f"codex:{CX_TID} && touch /tmp/pwned"}, 404),
    ({"agent": "claude-code", "session": {"agent": "codex"}}, 404),
    ({"agent": "codex", "session": "claude-code:../../etc"}, 404),
])
def test_start_refuses_anything_but_a_known_agent_and_session(dash_world, monkeypatch, payload, status):
    _srv, c, _home, pid, _ws = dash_world
    ran = []
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda *a, **k: ran.append(a))
    got, _body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start", payload)
    assert got == status and ran == []


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_start_where_no_terminal_is_built_is_a_501(dash_world, monkeypatch, platform):
    _srv, c, _home, pid, _ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    monkeypatch.setattr(hostos, "_current", hostos.for_platform(platform))
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start", {"agent": "codex"})
    assert (status, body) == (501, {"detail": "starting an agent is not built for this platform",
                                    "kind": "not_built"})


def test_start_when_terminal_does_not_open_is_a_500(dash_world, monkeypatch):
    _srv, c, _home, pid, _ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")

    def fail(*_a, **_k):
        raise hostos.TerminalDidNotOpen("Terminal did not open")
    monkeypatch.setattr(hostos.current(), "open_terminal", fail)
    status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start", {"agent": "codex"})
    assert (status, body) == (500, {"detail": "Terminal did not open", "kind": "terminal_failed"})


def test_the_script_quotes_hostile_values(tmp_path):
    folder = "/tmp/it's a \"folder\" $(rm -rf ~); `x`"
    argv = ["/bin/agent", "continue codex:a'b;c$(d)`e`\n"]
    text = MACOS.terminal_script(folder, argv)
    head = text.split("\n", 5)
    assert head[:3] == ["#!/bin/sh", 'rm -f -- "$0"; rmdir -- "${0%/*}" 2>/dev/null',
                        f"export {hostos.OPENED_ENV}=1"]
    assert shlex.split(head[3]) == ["cd", "--", folder, "||", "exit", "1"]
    assert shlex.split(head[4])[0] == "printf"
    assert shlex.split(head[5]) == ["exec", *argv]
    # Run it for real with a stand-in "agent" that only echoes its arguments.
    out_dir = tmp_path / "it's a \"dir\" $(x)"
    out_dir.mkdir()
    probe = tmp_path / "echo-args.sh"
    probe.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$@" > "$OUT"\n')
    probe.chmod(0o755)
    script_path = tmp_path / "s.command"
    script_path.write_text(MACOS.terminal_script(str(out_dir), [str(probe), argv[1]]))
    script_path.chmod(0o700)
    import subprocess
    result = tmp_path / "result.txt"
    subprocess.run([str(script_path)], env={**os.environ, "OUT": str(result)}, check=True)
    got = result.read_text().split("\n")
    assert os.path.realpath(got[0]) == os.path.realpath(out_dir)
    assert "\n".join(got[1:]).rstrip("\n") == argv[1].rstrip("\n")
    assert not script_path.exists()      # the script removed itself


def test_macos_terminal_launcher_writes_a_script_and_opens_it(tmp_path):
    calls = []

    class Done:
        returncode = 0

    def run(argv, **kw):
        calls.append(argv)
        return Done()

    MACOS.open_terminal("/w", ["/bin/agent", "continue x:y"], state=str(tmp_path), run=run)
    (argv,) = calls
    assert argv[:3] == ["open", "-a", "Terminal"] and argv[3].endswith(".command")
    with open(argv[3]) as fh:
        assert fh.read() == MACOS.terminal_script("/w", ["/bin/agent", "continue x:y"])
    assert os.stat(argv[3]).st_mode & 0o777 == 0o700


# --------------------------------------------------------------------------
# The centre page
# --------------------------------------------------------------------------

SECRETS = ("S3CRET", "hunter2", "tok-123", "Bearer", "API_KEY", "--api-key", "argval", "envval",
           "query=1", "frag", "SECRETVAR", "pw")


@pytest.fixture
def you_home(dash_world):
    srv, c, home, pid, ws = dash_world
    with open(os.path.join(home, ".claude.json"), "w") as fh:
        json.dump({"mcpServers": {
            "remote": {"type": "http", "url": "https://user:hunter2@mcp.example.com:8443/v1/S3CRET?query=1#frag",
                       "headers": {"Authorization": "Bearer tok-123"}},
            "local": {"type": "stdio", "command": "/opt/S3CRET/bin/tool-x",
                      "args": ["--api-key", "argval"], "env": {"API_KEY": "envval"}},
            "bare": {"type": "stdio"},
        }, "projects": {ws: {"mcpServers": {"perproject": {"command": "nope"}}}}}, fh)
    os.makedirs(os.path.join(home, ".codex"), exist_ok=True)
    with open(os.path.join(home, ".codex", "config.toml"), "w") as fh:
        fh.write('[mcp_servers.pg]\ncommand = "npx"\nargs = ["-y", "S3CRET-pkg"]\n'
                 'env = { TOKEN = "envval" }\n\n'
                 '[mcp_servers.web]\nurl = "https://u:pw@mcp.example.org/p?k=S3CRET"\n'
                 'bearer_token_env_var = "SECRETVAR"\nhttp_headers = { X = "tok-123" }\n')
    os.makedirs(os.path.join(home, ".claude"), exist_ok=True)
    with open(os.path.join(home, ".claude", "CLAUDE.md"), "w") as fh:
        fh.write("# Global\n\n- Invented rule.\n")
    for root, name in ((".agents", "shared-skill"), (".codex", "codex-skill")):
        d = os.path.join(home, root, "skills", name)
        os.makedirs(d)
        with open(os.path.join(d, "SKILL.md"), "w") as fh:
            fh.write(f"---\nname: {name}\ndescription: Does {name}.\n---\nBody.\n")
    os.makedirs(os.path.join(ws, ".claude", "skills", "project-skill"))
    with open(os.path.join(ws, ".claude", "skills", "project-skill", "SKILL.md"), "w") as fh:
        fh.write("---\nname: project-skill\ndescription: Project only.\n---\n")
    um = os.environ[paths.USER_MEMORY_ENV]
    os.makedirs(os.path.dirname(um), exist_ok=True)
    with open(um, "w") as fh:
        fh.write("- Reply in English. <!--from:proj 2026-11-10-->\n- Uses uv.\n")
    return srv, c, home, pid, ws


def test_the_centre_page(you_home):
    _srv, c, home, pid, _ws = you_home
    body = c.get("/api/plugin/you")
    assert set(body) == {"preferences", "skills", "connectors", "instructions", "agents"}
    prefs = body["preferences"]
    assert prefs["enabled"] and prefs["exists"] and prefs["lines"] == 2
    assert prefs["max_lines"] == 60 and prefs["max_chars"] == 6000 and prefs["tokens"] > 0
    assert prefs["entries"][0] == {"line": 0, "text": "Reply in English.", "bullet": True,
                                   "project": "proj", "date": "2026-11-10", "project_id": pid}
    assert prefs["entries"][1]["project"] is None
    assert sorted(k["name"] for k in body["skills"]) == ["codex-skill", "shared-skill"]
    conns = {(x["agent"], x["name"]): (x["kind"], x["target"]) for x in body["connectors"]}
    assert conns == {
        ("claude-code", "remote"): ("url", "https://mcp.example.com:8443"),
        ("claude-code", "local"): ("command", "tool-x"),
        ("claude-code", "bare"): ("command", None),
        ("codex", "pg"): ("command", "npx"),
        ("codex", "web"): ("url", "https://mcp.example.org"),
    }
    raw = json.dumps(body["connectors"])
    for s in SECRETS:
        assert s not in raw, s
    ins = {x["agent"]: x for x in body["instructions"]}
    assert ins["claude-code"]["exists"] and ins["claude-code"]["size"] > 0
    assert ins["codex"]["exists"] is False
    f = c.get("/api/plugin/you/instructions/claude-code")
    assert f["content"].startswith("# Global") and not f["truncated"]
    assert c.call("GET", "/api/plugin/you/instructions/codex")[1]["exists"] is False
    assert c.call("GET", "/api/plugin/you/instructions/nobody")[0] == 404


def test_preferences_save_backup_undo_and_caps(you_home):
    _srv, c, _home, _pid, _ws = you_home
    um = os.environ[paths.USER_MEMORY_ENV]
    before = open(um, "rb").read()
    prefs = c.get("/api/plugin/you")["preferences"]
    status, _b, _ = c.call("PUT", "/api/plugin/you/preferences", {"content": "x"})
    assert status == 422                                  # no revision named
    status, b, _ = c.call("PUT", "/api/plugin/you/preferences",
                          {"content": "- Only this.\n", "revision": "0000"})
    assert status == 409 and open(um, "rb").read() == before
    status, b, _ = c.call("PUT", "/api/plugin/you/preferences",
                          {"content": "- Only this.\n", "revision": prefs["revision"]})
    assert status == 200 and b["undo"] and open(um).read() == "- Only this.\n"
    saved = b
    too_many = "".join(f"- fact {i}\n" for i in range(61))
    status, b, _ = c.call("PUT", "/api/plugin/you/preferences",
                          {"content": too_many, "revision": saved["preferences"]["revision"]})
    assert status == 413 and open(um).read() == "- Only this.\n"
    status, u, _ = c.call("POST", f"/api/plugin/undo/{saved['undo']}")
    assert status == 200 and open(um, "rb").read() == before
    assert u["preferences"]["content"] == before.decode()
    # Kept outside the file's folder, in the plugin's state.
    assert os.path.isdir(os.path.join(paths.state_dir(), "backups", "user", saved["undo"]))
    assert c.call("POST", f"/api/plugin/undo/{saved['undo']}")[0] == 409


def test_preferences_respect_the_apps_switch(you_home):
    _srv, c, _home, _pid, _ws = you_home
    with open(os.path.join(paths.app_data_dir(), "settings.json"), "w") as fh:
        json.dump({"user_memory_enabled": False}, fh)
    prefs = c.get("/api/plugin/you")["preferences"]
    assert prefs["enabled"] is False and prefs["tokens"] == 0 and prefs["content"]
    status, _b, _ = c.call("PUT", "/api/plugin/you/preferences",
                           {"content": "x", "revision": prefs["revision"]})
    assert status == 409


def test_the_real_user_file_cannot_be_resolved(monkeypatch):
    monkeypatch.delenv(paths.USER_MEMORY_ENV)
    with pytest.raises(AssertionError, match="user_memory.md"):
        paths.user_memory_path()
