# SPDX-License-Identifier: GPL-3.0-or-later
"""The launcher's text area sends a task (docs/architecture.md §35): ``POST
/api/plugin/launcher/new`` takes the typed words and a project, nothing
else new. A send is a new session of the chosen agent with the words as its
first message, on the command line in the person's terminal, opened behind
the person (no ``front``; ``open -g`` where the terminal allows); a launch
with nothing typed comes to the front as before. Only an agent whose module
takes a message can be sent to; the agents list says which. Invented
sessions only; no terminal, app or agent is opened."""

from __future__ import annotations

import json
import os

import pytest

from orbital_plugin.core import hostos, paths, places
from orbital_plugin.core.hostos.macos import MacOS
from test_dash_pages import CC_SID, dash_world  # noqa: F401  (fixtures)
from test_places import _Done, _open, app_sessions, installed, placed  # noqa: F401  (fixtures)

URL = "/api/plugin/launcher/new"


@pytest.fixture
def sent(placed, monkeypatch):
    """``placed``, the terminal opened recording its folder, command and
    options, the terminal's id named for ``front``."""
    host = hostos.current()
    calls = []
    monkeypatch.setattr(host, "open_terminal",
                        lambda f, a, state, **k: calls.append((f, a, k)) or "terminal")
    monkeypatch.setattr(host, "terminal_app_id", lambda t: "com.apple.Terminal")
    placed.calls = calls
    return placed


def _call(w, body):
    return w.c.call("POST", URL, body)[:2]


def _seen_launches():
    with open(os.path.join(paths.state_dir(), "seen.json"), encoding="utf-8") as fh:
        return json.load(fh).get("launched") or []


def test_a_send_is_a_new_session_with_the_words_on_the_command_line_behind(sent):
    # Claude Code is learned at its desktop app here (app_sessions): words go to the command line.
    status, body = _call(sent, {"agent": "claude-code", "message": "  add tests\nand docs  "})
    assert status == 200, body
    assert body["how"] == "start" and body["place"] == "cli" and body["launched"]
    assert body["sent"] == "add tests\nand docs" and body["permission"] is None
    assert body["folder"] is None and "front" not in body
    ((folder, argv, opts),) = sent.calls
    assert folder == os.path.normpath(paths.home())
    assert argv == ["/fake/bin/claude", "--", "add tests\nand docs"]     # no permission flag
    assert opts.get("behind") is True
    assert sent.opened == []
    # noted as launches are: where the person works, and the unread rule (a launch that sent words)
    got = places._read_launches(paths.state_dir())
    assert [(x["agent"], x["folder"], x["place"], x["picked"]) for x in got] == [
        ("claude-code", None, "cli", False)]
    assert [(x["agent"], x["folder"], x["ref"]) for x in _seen_launches()] == [
        ("claude-code", os.path.normpath(paths.home()), None)]


def test_a_send_in_a_project_runs_in_its_folder(sent):
    status, body = _call(sent, {"agent": "codex", "message": "fix the build", "project": sent.pid})
    assert status == 200, body
    assert body["folder"] == os.path.normpath(sent.ws) and body["place"] == "cli" and "front" not in body
    ((folder, argv, opts),) = sent.calls
    assert folder == os.path.normpath(sent.ws) and argv[-1] == "fix the build" and opts.get("behind")
    got = places._read_launches(paths.state_dir())
    assert [(x["agent"], x["folder"]) for x in got] == [("codex", os.path.normpath(sent.ws))]
    assert [(x["agent"], x["folder"]) for x in _seen_launches()] == [("codex", os.path.normpath(sent.ws))]


def test_a_launch_with_nothing_typed_comes_to_the_front_as_before(sent):
    for body_in in ({"agent": "claude-code", "place": "cli"},
                    {"agent": "claude-code", "place": "cli", "message": "   "}):
        status, body = _call(sent, body_in)
        assert status == 200 and body["sent"] is None and body["front"] == "com.apple.Terminal"
    assert [(a, k.get("behind", False)) for _f, a, k in sent.calls] == [
        (["/fake/bin/claude"], False), (["/fake/bin/claude"], False)]
    # in a project, nothing typed: the bare command in its folder, in front
    status, body = _call(sent, {"agent": "claude-code", "place": "cli", "project": sent.pid})
    assert status == 200 and body["folder"] == os.path.normpath(sent.ws) and body["front"]


def test_a_dry_run_says_the_command_and_opens_nothing(sent):
    status, body = _call(sent, {"agent": "minimax-code", "message": "--help me", "dry_run": True})
    assert status == 200, body
    assert body["argv"][-2:] == ["--", "--help me"] and body["sent"] == "--help me"
    assert body["launched"] is False and "front" not in body and "script" in body
    assert sent.calls == [] and places._read_launches(paths.state_dir()) == []


@pytest.mark.parametrize("agent,argv", [
    # The forms the send probe ran (docs/evidence/send-probe/REPORT.md §3).
    ("opencode", ["/fake/bin/opencode", "--prompt", "add tests"]),
    ("kilo-code", ["/fake/bin/kilo", "--prompt", "add tests"]),
    ("pi", ["/fake/bin/pi", "add tests"]),
])
def test_the_proven_first_message_of_each_agent_that_takes_one(sent, agent, argv):
    status, body = _call(sent, {"agent": agent, "message": "add tests", "dry_run": True})
    assert status == 200, body
    assert body["how"] == "start" and body["argv"] == argv and body["sent"] == "add tests"
    # nothing typed: the bare command, as before
    status, body = _call(sent, {"agent": agent, "dry_run": True})
    assert status == 200 and body["argv"] == argv[:1] and body["sent"] is None
    # a task that starts with "-" is never read as an option
    status, body = _call(sent, {"agent": agent, "message": "-v please", "dry_run": True})
    assert status == 200 and body["argv"][-1].endswith("-v please")
    assert body["argv"][-2:] != ["--prompt", "-v please"] and body["argv"][-2:] != argv[:1] + ["-v please"]
    assert sent.calls == []


def test_an_agent_that_cannot_take_a_task_is_refused_by_its_kind(sent):
    status, body = _call(sent, {"agent": "kimi-code", "message": "add tests"})
    assert status == 409 and body["kind"] == "opens_bare"
    # its desktop app is only opened: words are never dropped there
    status, body = _call(sent, {"agent": "claude-code", "message": "add tests", "place": "app"})
    assert status == 409 and body["kind"] == "opens_bare"
    assert sent.calls == [] and sent.opened == []
    # with nothing typed the same agent opens as before
    assert _call(sent, {"agent": "kimi-code", "dry_run": True})[0] == 200


def test_the_route_takes_a_message_and_a_project_and_nothing_else_new(sent):
    for extra in ({"folder": "/etc"}, {"folder": sent.ws}, {"session": f"claude-code:{CC_SID}"},
                  {"permission": "full"}, {"permission": None}, {"artifacts": []}, {"model": "x"}):
        status, body = _call(sent, {"agent": "claude-code", "message": "hi", **extra})
        assert (status, body.get("kind")) == (400, "bad_request"), extra
    for bad in ({"message": 3}, {"message": "x" * 20_001}, {"project": 3}, {"project": ""}):
        status, body = _call(sent, {"agent": "claude-code", **bad})
        assert (status, body.get("kind")) == (400, "bad_request"), bad
    status, body = _call(sent, {"agent": "claude-code", "message": "hi", "project": "no-such-project"})
    assert (status, body.get("kind")) == (404, "project_gone")
    assert sent.calls == []


def test_the_agents_list_says_which_agents_take_a_task(placed):
    got = {a["slug"]: a for a in placed.c.get("/api/plugin/launcher/agents")["agents"]}
    assert got["claude-code"]["takes_message"] is True and got["codex"]["takes_message"] is True
    # every other agent shown here opens bare; one that cannot be started here takes none either
    assert {s for s, a in got.items() if a["takes_message"]} == {"claude-code", "codex"}, sorted(got)
    assert all(a["takes_message"] is False for a in got.values() if not a["starts"])


def test_an_agent_found_only_at_its_desktop_app_takes_no_task(placed, monkeypatch):
    """Its desktop app is only opened: nothing typed goes in."""
    monkeypatch.setattr(places, "found", lambda a: [hostos.APP] if a.slug == "claude-code" else [hostos.CLI])
    got = {a["slug"]: a for a in placed.c.get("/api/plugin/launcher/agents")["agents"]}
    assert got["claude-code"]["starts"] and got["claude-code"]["takes_message"] is False
    assert got["codex"]["takes_message"] is True


# --------------------------------------------------------------------------
# The terminal opened behind (core/hostos/macos.py)
# --------------------------------------------------------------------------


def _open_behind(tid, tmp_path, spawned=None):
    calls = []

    class Proc:
        def wait(self, timeout=None):
            import subprocess
            raise subprocess.TimeoutExpired("wezterm", timeout)

    def spawn(argv, env=None):
        (spawned if spawned is not None else []).append(argv)
        return Proc()
    got = MacOS().open_terminal("/w/p", ["/bin/agent", "go on"], state=str(tmp_path),
                                run=lambda argv, **kw: calls.append(argv) or _Done(),
                                terminal=tid, spawn=spawn, behind=True)
    return got, calls


@pytest.mark.parametrize("tid,head", [
    ("terminal", ["open", "-g", "-a", "Terminal"]),
    ("ghostty", ["open", "-g", "-na", "/Applications/Ghostty.app", "--args"]),
    ("kitty", ["open", "-g", "-na", "/Applications/kitty.app", "--args"]),
    ("alacritty", ["open", "-g", "-na", "/Applications/Alacritty.app", "--args"]),
])
def test_a_terminal_opened_through_open_is_opened_behind(installed, tmp_path, tid, head):
    got, (argv,) = _open_behind(tid, tmp_path)
    assert got == tid and argv[:len(head)] == head
    # in front, as before
    got, (argv,) = _open(tid, tmp_path)
    assert "-g" not in argv[:3]


def test_iterm2_and_wezterm_have_no_way_to_open_behind(installed, tmp_path):
    """iTerm2's scripting and ``wezterm start`` are run as before: nothing
    here brings them forward, and nothing keeps them back."""
    _got, (argv,) = _open_behind("iterm", tmp_path)
    assert argv[:2] == ["osascript", "-e"] and "activate" not in argv[2]
    spawned = []
    _open_behind("wezterm", tmp_path, spawned=spawned)
    assert spawned[0][1:3] == ["start", "--cwd"]
