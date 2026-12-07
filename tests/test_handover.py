# SPDX-License-Identifier: GPL-3.0-or-later
"""Launch with context, one seam (core/handover.py; docs/architecture.md
§32): "Continue in" is one click, the same launch as the launcher's
continue; from a file page the file goes with the session; what a click
offers is what opens with nothing typed. No agent is run: commands are
built dry or handed to stand-ins, a Codex landing is a stand-in."""

from __future__ import annotations

import json
import os

from orbital_plugin.core import agents, handover, hostos, short_session
from orbital_plugin.core.agents import codex_short
from orbital_plugin.dashboard import start as start_mod
from test_dash_pages import (CC_SID, CX_TID, _ready, agent_home, dash_world)  # noqa: F401  (fixtures)
from test_feed import LOOSE_CX, feed_world  # noqa: F401  (fixtures)
from test_places import CODEX_APP, app_sessions, placed  # noqa: F401  (fixtures)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _start(c, pid, **body):
    status, answer, _ = c.call("POST", f"/api/plugin/projects/{pid}/start", body)
    return status, answer


# --------------------------------------------------------------------------
# What a click offers
# --------------------------------------------------------------------------


def test_continue_in_offers_only_what_opens_with_nothing_typed(dash_world):
    """The session page and each lineage row: the session's own agent (it
    reopens it) and the agents Orbit lands a session in. MiniMax Code, only
    plugged in, needs a typed first message: not offered (it was)."""
    _srv, c, _home, pid, _ws = dash_world
    sess = _ready(c, f"/api/plugin/projects/{pid}/sessions/claude-code:{CC_SID}")
    assert sess["continue_in"] == ["claude-code", "codex"]
    art = _ready(c, f"/api/plugin/projects/{pid}/artifact?path=README.md")
    rows = {r["session"]: r["continue_in"] for r in art["lineage"]}
    assert rows == {f"claude-code:{CC_SID}": ["claude-code", "codex"],
                    f"codex:{CX_TID}": ["claude-code", "codex"]}
    # the rule itself: a Pi session whose file Pi cannot reopen, Codex hidden:
    # only Claude Code (an agent that only starts, like Cline, never)
    fake = type("S", (), {"agent": "pi", "native_id": "x", "path": None})()
    assert handover.offered(fake, hidden={"codex"}) == ["claude-code"]


# --------------------------------------------------------------------------
# One click: no message, no level
# --------------------------------------------------------------------------


def test_the_dashboard_s_continue_in_sends_no_message_and_no_level():
    """The page's request for a click on an agent's mark (web
    ContinueIn.tsx): the agent, the session, the file from a file page;
    never a message, never a level, and no start box anywhere near it."""
    src = open(os.path.join(REPO, "web", "src", "dashboard", "session", "ContinueIn.tsx"),
               encoding="utf-8").read()
    call = src[src.index("client.start("):]
    call = call[:call.index(");")]
    assert "message" not in call and "permission" not in call and "artifacts: [file]" in call
    assert "StartBox" not in src.replace("from '../../shared/StartBox'", "").replace("shownCommand", "")
    lineage = open(os.path.join(REPO, "web", "src", "dashboard", "file", "Lineage.tsx"),
                   encoding="utf-8").read()
    assert "StartBox" not in lineage and "continue_in" in lineage
    box = open(os.path.join(REPO, "web", "src", "shared", "StartBox.tsx"), encoding="utf-8").read()
    assert "session" not in box.split("export function StartBox", 1)[1].split("=>", 1)[0]


def test_continue_in_from_a_session_page_is_the_launcher_s_launch(dash_world, agent_home,
                                                                    monkeypatch):
    """What that request does: its own agent's plain resume, another agent's
    landed copy opened with nothing typed; no flag, nothing sent."""
    _srv, c, home, pid, ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    ran = []
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda f, a, state, **k: ran.append(a))
    status, body = _start(c, pid, agent="claude-code", session=f"claude-code:{CC_SID}")
    assert status == 200 and body["how"] == "own" and ran[-1] == ["/fake/bin/claude", "--resume", CC_SID]
    assert body["sent"] is None and body["permission"] is None and "prefilled" not in body
    status, body = _start(c, pid, agent="claude-code", session=f"codex:{CX_TID}")
    assert status == 200 and body["how"] == "short" and body["sent"] is None
    assert ran[-1] == ["/fake/bin/claude", "--resume", body["short"]["native_id"]]
    assert "about" not in body["short"]


# --------------------------------------------------------------------------
# From a file page: the file goes with the session
# --------------------------------------------------------------------------


def test_a_copy_landed_from_a_file_page_names_the_file(dash_world, agent_home, monkeypatch):
    _srv, c, home, pid, ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    ran = []
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda f, a, state, **k: ran.append(a))
    readme = os.path.join(ws, "README.md")
    line = f'The person continued it from the file "README.md" ({readme}), which this conversation worked on.'
    # Into Claude Code: the landed session file's opening (Orbit's own words) names it.
    status, body = _start(c, pid, agent="claude-code", session=f"codex:{CX_TID}", artifacts=[readme])
    assert status == 200 and body["how"] == "short" and body["sent"] is None
    assert body["permission"] is None and body["artifacts"] == [readme] and body["short"]["about"] == line
    sid = body["short"]["native_id"]
    assert ran[-1] == ["/fake/bin/claude", "--resume", sid]           # nothing typed
    (written,) = list((type(agent_home)(home) / ".claude" / "projects").glob(f"*/{sid}.jsonl"))
    first = written.read_text().splitlines()[0]
    assert line.replace('"', '\\"') in first and "carried over from Codex by Orbit" in first
    # Into Codex: the thread's first turn, Orbit's opening as Codex's import
    # makes it (a stand-in app server), names it too.
    from test_listed import AppServer
    monkeypatch.setattr(codex_short, "_Rpc", AppServer)
    for name, value in (("started", []), ("programs", []), ("calls", []), ("seen", {}),
                        ("projects", []), ("import_fails", None)):
        monkeypatch.setattr(AppServer, name, value)
    status, body = _start(c, pid, agent="codex", session=f"claude-code:{CC_SID}", artifacts=[readme])
    assert status == 200 and body["how"] == "short" and body["sent"] is None
    thread = body["short"]["native_id"]
    assert ran[-1][-1] == thread
    from orbital_plugin.core.agents import codex_list
    rollout = codex_list.rollout_of(os.path.join(home, ".codex"), thread)
    said = [json.loads(r)["payload"] for r in open(rollout, encoding="utf-8")]
    said = [p["content"][0]["text"] for p in said if p.get("role") == "user"]
    assert said[0].startswith("This conversation is carried over from Claude Code by Orbit")
    assert said[0].endswith(line)                                       # in Orbit's opening
    assert not [m for m, _p in AppServer.calls if m in ("thread/start", "turn/start")]


def test_only_a_file_the_session_wrote_goes_with_it(dash_world, agent_home, monkeypatch):
    _srv, c, _home, pid, ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    base = {"agent": "claude-code", "session": f"codex:{CX_TID}", "dry_run": True}
    for artifacts, code in (([os.path.join(ws, "notes.txt")], 400),     # it never wrote it
                            (["README.md"], 400),                          # not a full path
                            ("README.md", 400), ([1], 400),
                            ([os.path.join(ws, "README.md")] * 11, 400)):
        assert _start(c, pid, **base, artifacts=artifacts)[0] == code, artifacts
    # a file with no session to go with: not a continue (dropping files into a
    # new session is sharing's, not built)
    status, _ = _start(c, pid, agent="claude-code", artifacts=[os.path.join(ws, "README.md")],
                       dry_run=True)
    assert status == 400
    status, body = _start(c, pid, **base, artifacts=[os.path.join(ws, "README.md")])
    assert status == 200 and "README.md" in body["short"]["about"]


def test_a_reopen_from_a_file_page_puts_nothing_in_the_input_box(placed):
    """The session's own agent, from a file page: the session as it is (it
    wrote the file itself). Nothing is put in any agent's input box: the
    Codex app's thread link has no ``prompt``, Claude's session links take
    none, no command line is given any, and the answer names no such text
    (the owner's rule, 2026-11-28; it was the file's path in the Codex
    app's composer)."""
    readme = os.path.join(placed.ws, "README.md")
    status, body = placed.c.call("POST", f"/api/plugin/projects/{placed.pid}/start",
                                 {"agent": "codex", "session": f"codex:{CX_TID}", "place": "app",
                                  "artifacts": [readme]})[:2]
    assert status == 200 and body["how"] == "own" and body["place"] == "app"
    assert placed.opened[-1] == (f"codex://threads/{CX_TID}", CODEX_APP)
    assert body["link"] == f"codex://threads/{CX_TID}" and "prompt" not in body["link"]
    assert "prefilled" not in body and body["sent"] is None
    # the same in Codex's command line: its plain resume
    status, body = placed.c.call("POST", f"/api/plugin/projects/{placed.pid}/start",
                                 {"agent": "codex", "session": f"codex:{CX_TID}", "place": "cli",
                                  "artifacts": [readme]})[:2]
    assert placed.terminals[-1][0] == ["/fake/bin/codex", "resume", "--", CX_TID]
    # Claude Code, in its app and on its command line: the session as it is
    for place in ("app", "cli"):
        status, body = placed.c.call("POST", f"/api/plugin/projects/{placed.pid}/start",
                                     {"agent": "claude-code", "session": f"claude-code:{CC_SID}",
                                      "place": place, "artifacts": [readme]})[:2]
        assert status == 200 and "prefilled" not in body and body["sent"] is None
    assert "?" not in placed.opened[-1][0].split("session=", 1)[1]
    assert placed.terminals[-1][0] == ["/fake/bin/claude", "--resume", CC_SID]


# --------------------------------------------------------------------------
# One seam
# --------------------------------------------------------------------------


def test_every_launch_goes_through_the_one_seam(dash_world, monkeypatch):
    """The launcher's continue, "Continue in" and Start all reach
    ``handover.launch``, each with its bundle."""
    _srv, c, _home, pid, ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    seen = []
    real = handover.launch

    def spy(bundle, adapter, **kw):
        seen.append((bundle.origin, bundle.ref, [a.path for a in bundle.artifacts], kw["words"]))
        return real(bundle, adapter, **kw)
    monkeypatch.setattr(handover, "launch", spy)
    readme = os.path.join(ws, "README.md")
    calls = ({"agent": "codex", "session": f"codex:{CX_TID}"},                     # a continue
             {"agent": "claude-code", "session": f"codex:{CX_TID}", "artifacts": [readme]},
             {"agent": "codex", "message": "add tests"})                            # Start
    for body in calls:
        assert _start(c, pid, **body, dry_run=True)[0] == 200
    assert seen == [(handover.CONTINUE, f"codex:{CX_TID}", [], ""),
                        (handover.FILE_PAGE, f"codex:{CX_TID}", [readme], ""),
                        (handover.START, None, [], "add tests")]


def test_the_launcher_s_folder_route_goes_through_the_seam(feed_world, monkeypatch):
    c, _home, _pid, _proj, loose, _state = feed_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    seen = []
    real = handover.launch
    monkeypatch.setattr(handover, "launch", lambda bundle, adapter, **kw:
                        seen.append((bundle.origin, bundle.ref)) or real(bundle, adapter, **kw))
    status, body, _ = c.call("POST", "/api/plugin/launcher/start",
                             {"agent": "claude-code", "folder": loose,
                              "session": f"codex:{LOOSE_CX}", "dry_run": True})
    assert status == 200 and body["how"] == "short" and body["sent"] is None
    assert seen == [(handover.CONTINUE, f"codex:{LOOSE_CX}")]


def test_a_received_bundle_is_shaped_but_not_built(tmp_path):
    """A bundle with the short session itself and no local record lands
    as a copy; a file that arrived inside it has no place here yet."""
    short = short_session.build([short_session.Item(short_session.USER, text="hi")],
                                agent="codex", agent_name="Codex", native_id="t1", title="Hi",
                                folder="/somewhere/else")
    b = handover.Bundle(short=short, artifacts=(handover.Artifact(name="plan.md"),),
                        origin=handover.RECEIVED)
    assert b.ref is None
    try:
        handover.launch(b, agents.get("claude-code"), folder=str(tmp_path), state=str(tmp_path),
                        dry=True)
    except handover.Refused as exc:
        assert exc.status == 501
    else:
        raise AssertionError("a file with no place here was launched")
    named = handover.of_files([str(tmp_path / "plan.md")], origin=handover.RECEIVED)
    assert handover.about(named, str(tmp_path)).startswith('It was sent with the file "plan.md"')


def test_the_generic_seam_names_no_agent_s_flag():
    text = open(handover.__file__, encoding="utf-8").read()
    for flag in ("--session", "--resume", "--conversation", "--prefill", "mcode", "kimi", "agy",
                 "codex://", "claude://"):
        assert flag not in text, flag
