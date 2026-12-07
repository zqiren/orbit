# SPDX-License-Identifier: GPL-3.0-or-later
"""Where a start or a continue lands (core/places.py, docs/architecture.md
§25): the command line in a terminal or the agent's desktop app, learned
from where the person's sessions were started; which terminal, learned
from the session-start hook, overruled in the launcher's menu; each
terminal opened its own way (core/hostos), Terminal when one does not open;
the desktop apps opened by their own links, nothing typed. Invented
sessions only; no terminal, app or agent is opened."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from types import SimpleNamespace

import pytest

from agent_side import event, make_project, run_hook
from orbital_plugin import launcher as L
from orbital_plugin.core import agents, hostos, paths, places, settings
from orbital_plugin.core.agents.base import AgentAdapter
from orbital_plugin.core.hostos import macos
from orbital_plugin.core.hostos.linux import Linux
from orbital_plugin.core.hostos.macos import MacOS
from orbital_plugin.core.hostos.posix import Posix
from orbital_plugin.core.hostos.windows import Windows
from orbital_plugin.dashboard import start as start_mod
from test_dash_pages import CC_SID, CX_TID, agent_home, cc, cc_path, dash_world  # noqa: F401  (fixtures)
from test_front import _write, codex_path, cx_meta, cx_user

CC = agents.get("claude-code")
CX = agents.get("codex")
CC_APP = "33333333-0000-4000-8000-0000000000a1"     # a Claude desktop-app session, newest
CX_APP = "019a0000-0000-7000-8000-0000000000a2"     # a Codex desktop-app thread, newest
THREAD = "019a0000-0000-7000-8000-0000000000b3"     # the thread a landing makes
CLAUDE_APP = "/Applications/Claude.app"
CODEX_APP = "/Applications/ChatGPT.app"


# --------------------------------------------------------------------------
# Where a session ran: each agent's own file
# --------------------------------------------------------------------------


def test_where_a_claude_code_session_ran(tmp_path):
    def place(entrypoint):
        rec = {**cc(CC_SID, "/w", "2026-11-15T09:00:00Z", "user", text="hi"), "entrypoint": entrypoint}
        return CC.session_place(_write(str(tmp_path / f"{entrypoint}.jsonl"), [rec]))
    assert place("cli") == hostos.CLI
    assert place("claude-desktop") == hostos.APP
    assert place("sdk-py") is None and place("sdk-cli") is None
    assert CC.session_place(str(tmp_path / "gone.jsonl")) is None


def test_where_a_codex_session_ran(tmp_path):
    def place(**meta):
        path = _write(str(tmp_path / f"{len(os.listdir(tmp_path))}.jsonl"),
                      [cx_meta(CX_TID, "/w", "2026-11-15T09:00:00Z", **meta)])
        return CX.session_place(path)
    assert place() == hostos.CLI                                    # codex_cli_rs, cli
    assert place(originator="codex_work_desktop", source="vscode") == hostos.APP
    assert place(originator="Codex Desktop", source="vscode") == hostos.APP
    assert place(originator="orbital", source="vscode") is None     # the Orbital app
    assert place(originator="codex_exec", source="exec") is None
    assert place(originator="orbit", source="vscode") is None       # Orbit's own landing


def _session(agent, path, at, native_id="", cwd=None, started=None):
    return SimpleNamespace(agent=agent, path=path, ended_at=at, last_user_at=None, started_at=started,
                           native_id=native_id, cwd=cwd)


def test_sessions_that_say_no_place_or_are_another_agent_s_do_not_count(tmp_path):
    def cc_file(name, entrypoint):
        rec = {**cc(CC_SID, "/w", "2026-11-15T09:00:00Z", "user", text="hi"), "entrypoint": entrypoint}
        return _write(str(tmp_path / name), [rec])
    sessions = [_session("claude-code", cc_file("a", "claude-desktop"), "2026-11-15T08:00:00Z"),
                _session("claude-code", cc_file("b", "cli"), "2026-11-15T09:00:00Z"),
                _session("claude-code", cc_file("c", "sdk-py"), "2026-11-15T10:00:00Z"),
                _session("codex", cc_file("d", "claude-desktop"), "2026-11-15T11:00:00Z")]
    assert places.learned(CC, sessions) == hostos.CLI           # sdk-py says none; codex's not counted
    sessions[0].ended_at = "2026-11-15T09:30:00Z"
    assert places.learned(CC, sessions) == hostos.APP
    assert places.learned(CC, []) is None


def test_the_rule(monkeypatch, tmp_path):
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    monkeypatch.setattr(AgentAdapter, "desktop_app", lambda self: CLAUDE_APP)
    app = _write(str(tmp_path / "app.jsonl"), [
        {**cc(CC_APP, "/w", "2026-11-15T09:00:00Z", "user", text="hi"), "entrypoint": "claude-desktop"}])
    cli = _write(str(tmp_path / "cli.jsonl"), [cc(CC_SID, "/w", "2026-11-15T09:00:00Z", "user", text="hi")])
    sessions = [_session("claude-code", app, "2026-11-15T10:00:00Z"),
                _session("claude-code", cli, "2026-11-15T09:00:00Z")]
    assert places.found(CC) == [hostos.CLI, hostos.APP]
    assert places.choose(CC, sessions=sessions) == hostos.APP                 # where last used
    assert places.choose(CC, sessions=sessions, session=sessions[1]) == hostos.CLI  # where it ran
    assert places.choose(CC, sessions=sessions, words=True) == hostos.CLI     # words to send
    assert places.choose(CC, sessions=sessions, asked=hostos.CLI) == hostos.CLI
    assert places.choose(CC, sessions=[]) == hostos.CLI                       # nothing learned
    places.forget()
    monkeypatch.setattr(AgentAdapter, "desktop_app", lambda self: None)
    assert places.choose(CC, sessions=sessions) == hostos.CLI                 # no app here
    assert places.choose(CC, sessions=sessions, asked=hostos.APP) == hostos.CLI
    # An agent with no desktop link is never looked for in the apps.
    looked = []
    monkeypatch.setattr(AgentAdapter, "desktop_app", lambda self: looked.append(self) or "/x.app")
    places.forget()
    assert hostos.APP not in places.found(agents.get("pi")) and looked == []


def test_the_program_is_the_one_the_login_shell_finds(monkeypatch):
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd, path=None:
                        f"/login/bin/{cmd}" if path == "/login/bin" else f"/host/bin/{cmd}")
    monkeypatch.setattr(Posix, "login_path", lambda self, timeout=0: "/login/bin")
    assert places.program(CX) == "/login/bin/codex"
    places.forget()
    monkeypatch.setattr(Posix, "login_path", lambda self, timeout=0: None)
    assert places.program(CX) == "/host/bin/codex"
    places.forget()
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd, path=None: None)
    monkeypatch.setattr(type(CX), "find_command", lambda self: "/Applications/ChatGPT.app/codex")
    assert places.program(CX) == "/Applications/ChatGPT.app/codex"


def test_the_login_shell_s_path_is_read_past_what_its_files_print(tmp_path, monkeypatch,
                                                                 real_places):
    """A shell that prints a banner and changes its path in its own files:
    the path it ends up with, read once and kept."""
    from orbital_plugin.core.hostos import posix
    shell = tmp_path / "fake-shell"
    count = tmp_path / "count"
    shell.write_text('#!/bin/sh\necho "Welcome!"\necho x >> "%s"\nPATH="/login/bin:$PATH"\n'
                     'for last; do :; done\neval "$last"\n' % count)
    shell.chmod(0o755)
    monkeypatch.setenv("SHELL", str(shell))
    monkeypatch.setattr(posix, "_login_path_cache", {})
    got = MacOS().login_path()
    assert got.startswith("/login/bin:") and "Welcome" not in got
    assert MacOS().login_path() == got and count.read_text().count("x") == 1     # kept
    assert MacOS().login_which("sh") == "/bin/sh"


def _history(tmp_path, places_newest_first, *, folder="/w/proj"):
    """Sessions of Claude Code, newest first, one an hour back from 12:00,
    each in ``folder`` and started when it ended."""
    out = []
    for i, place in enumerate(places_newest_first):
        sid = f"33333333-0000-4000-8000-{i:012d}"
        rec = {**cc(sid, folder, "2026-11-20T09:00:00Z", "user", text="hi"),
               "entrypoint": {"app": "claude-desktop", "cli": "cli"}[place]}
        at = f"2026-11-20T{12 - i:02d}:00:00+00:00"
        out.append(_session("claude-code", _write(str(tmp_path / f"{sid}.jsonl"), [rec]), at,
                            native_id=sid, cwd=folder, started=at))
    return out


def test_most_of_the_person_s_sessions_decide_not_the_newest(tmp_path):
    """Nine in the desktop app and one newest on the command line: the app
    (the rule before took the newest one's place)."""
    state = str(tmp_path / "state")
    assert places.learned(CC, _history(tmp_path, ["cli"] + ["app"] * 9), state=state) == hostos.APP
    assert places.learned(CC, _history(tmp_path, ["app"] + ["cli"] * 4), state=state) == hostos.CLI
    # Only the person's ten newest decide: older ones are not counted.
    assert places.learned(CC, _history(tmp_path, ["cli"] * 6 + ["app"] * 4 + ["app"] * 20),
                          state=state) == hostos.CLI


def test_sessions_that_say_no_place_never_crowd_out_the_person_s_own(tmp_path):
    """Fifty newer sessions of the Orbital app's (no place, as on the
    owner's machine, where they filled the 40 newest Codex sessions) and
    three of the person's own in the app, a month older: the app. One of the
    person's own two months before the agent's newest is too old to count."""
    state = str(tmp_path / "state")
    noise = []
    for i in range(50):
        sid = f"44444444-0000-4000-8000-{i:012d}"
        rec = {**cc(sid, "/w/proj", "2026-11-20T09:00:00Z", "user", text="hi"), "entrypoint": "sdk-py"}
        noise.append(_session("claude-code", _write(str(tmp_path / f"{sid}.jsonl"), [rec]),
                              f"2026-11-20T{i % 24:02d}:{i // 24:02d}:00+00:00", native_id=sid))
    own = _history(tmp_path, ["app"] * 3)
    for s in own:
        s.ended_at = s.ended_at.replace("2026-11-20", "2026-10-20")
    assert places.learned(CC, noise + own, state=state) == hostos.APP
    for s in own:
        s.ended_at = s.ended_at.replace("2026-10-20", "2026-09-10")
    assert places.learned(CC, noise + own, state=state) is None


def test_a_tie_goes_to_the_newest_session_s_place(tmp_path):
    state = str(tmp_path / "state")
    assert places.learned(CC, _history(tmp_path, ["cli", "app"] * 5), state=state) == hostos.CLI
    assert places.learned(CC, _history(tmp_path, ["app", "cli"] * 5), state=state) == hostos.APP


def test_a_session_orbit_started_does_not_flip_where_the_person_works(tmp_path):
    """Two of the person's own in the app; three newer ones Orbit opened on
    the command line without the person picking it: still the app. Picked
    in the picker, they count."""
    from datetime import datetime
    state = str(tmp_path / "state")
    hist = _history(tmp_path, ["cli", "cli", "cli", "app", "app"])
    old = places.learned(CC, hist[:1], state=state)
    assert old == hostos.CLI                     # (a single session decides alone)

    def launch(i, picked, *, by_ref=False):
        s = hist[i]
        places.note_launch(state, agent="claude-code", folder=s.cwd, place=hostos.CLI, picked=picked,
                           ref=f"claude-code:{s.native_id}" if by_ref else None,
                           at=datetime.fromisoformat(s.started_at).timestamp() - 2)
    launch(0, False)                              # a new session: matched by folder and time
    launch(1, False, by_ref=True)                 # a continue: matched by its ref
    launch(2, False)
    assert places.learned(CC, hist, state=state) == hostos.APP
    with open(os.path.join(state, places.LAUNCH_FILE)) as fh:
        assert [x["picked"] for x in json.load(fh)] == [False, False, False]
    for i in range(3):
        launch(i, True)                           # the newest launch decides: picked
    places.forget()
    assert places.learned(CC, hist, state=state) == hostos.CLI


def test_launches_seen_json_noted_before_cannot_say_so_they_do_not_count(tmp_path):
    state = str(tmp_path / "state")
    hist = _history(tmp_path, ["cli", "app"])
    os.makedirs(state)
    with open(os.path.join(state, "seen.json"), "w") as fh:
        json.dump({"since": "2026-11-01T00:00:00+00:00", "seen": {}, "launched": [
            {"agent": "claude-code", "folder": "/w/proj", "ref": f"claude-code:{hist[0].native_id}",
             "at": "2026-11-20T11:59:00+00:00"}]}, fh)
    assert places.learned(CC, hist, state=state) == hostos.APP
    # seen.json read only, no placed.json made: only what was learned is kept
    assert sorted(os.listdir(state)) == ["learned.json", "seen.json"]


def test_the_start_route_notes_each_launch_and_whether_the_place_was_picked(placed):
    from orbital_plugin.core import paths as P
    _start(placed, agent="claude-code")                          # Enter: not picked
    _start(placed, agent="claude-code", place="cli")             # the picker's line, two places
    _start(placed, agent="codex", session=f"codex:{CX_APP}", place="app")
    got = places._read_launches(P.state_dir())
    assert [(x["agent"], x["place"], x["picked"], x["ref"]) for x in got] == [
        ("claude-code", "app", False, None), ("claude-code", "cli", True, None),
        ("codex", "app", True, f"codex:{CX_APP}")]


def test_one_line_per_agent_its_other_place_is_the_person_s_pick(placed):
    """The picker's one line per agent (web/src/launcher/logic.ts
    ``lineAsk``): Enter asks no place and lands where the line says, the
    host's rule, not a pick; → (the line's control) asks the other place,
    which is the person's pick. The feed names each agent's app, how it
    opens, whether it opens a session, and the terminal by its name."""
    from orbital_plugin.core import paths as P
    got = placed.c.get("/api/plugin/launcher/agents")
    by = {a["slug"]: a for a in got["agents"]}
    assert by["claude-code"]["places"] == ["cli", "app"] and by["claude-code"]["place"] == "app"
    assert by["claude-code"]["app"] == {"name": "Claude", "opens": "folder", "sessions": True}
    assert by["codex"]["app"] == {"name": "ChatGPT", "opens": "folder", "sessions": True}
    assert "terminal" in got
    _start(placed, agent="claude-code")                           # Enter on the line: its app
    _start(placed, agent="claude-code", place="cli")              # →: the other place
    got = places._read_launches(P.state_dir())
    assert [(x["place"], x["picked"]) for x in got] == [("app", False), ("cli", True)]
    assert len(placed.opened) == 1 and placed.terminals[0][0][:1] == ["/fake/bin/claude"]


def test_a_new_session_with_no_project(placed, monkeypatch):
    """The Sessions tab's "New session" (POST /api/plugin/launcher/new): the
    agent opened plainly, no project. The command line: the bare command in
    the person's terminal in the home folder, nothing sent, no flag. A
    desktop app: its plain new-session link, no folder. No path from the
    page is taken; the launch is noted with no folder."""
    from orbital_plugin.core import paths as P
    seen = []
    monkeypatch.setattr(hostos.current(), "open_terminal",
                        lambda f, a, state, terminal=None, **k: seen.append((f, a)) or "terminal")
    url = "/api/plugin/launcher/new"
    status, body, _ = placed.c.call("POST", url, {"agent": "claude-code", "place": "cli"})
    assert status == 200 and body["how"] == "start" and body["place"] == "cli" and body["launched"]
    assert body["sent"] is None and body["permission"] is None and body["folder"] is None
    assert seen == [(os.path.normpath(P.home()), ["/fake/bin/claude"])]
    status, body, _ = placed.c.call("POST", url, {"agent": "codex", "place": "app"})
    assert status == 200 and body["place"] == "app" and body["link"] == "codex://new"
    status, body, _ = placed.c.call("POST", url, {"agent": "claude-code", "place": "app"})
    assert body["link"] == "claude://code/new"
    assert placed.opened == [("codex://new", CODEX_APP), ("claude://code/new", CLAUDE_APP)]
    # dry: the script for the home folder, nothing opened
    status, body, _ = placed.c.call("POST", url, {"agent": "claude-code", "place": "cli", "dry_run": True})
    assert status == 200 and body["argv"] == ["/fake/bin/claude"] and len(seen) == 1
    # no folder, session or level from the page (a message is the text area's send, opened
    # behind and never with a level: tests/test_launcher_send.py)
    for extra in ({"folder": "/etc"}, {"folder": placed.ws}, {"session": f"claude-code:{CC_SID}"},
                  {"permission": "full"}, {"message": "hi", "permission": "full"}):
        status, body, _ = placed.c.call("POST", url, {"agent": "claude-code", **extra})
        assert status == 400, extra
    assert placed.c.call("POST", url, {"agent": "nope"})[0] == 400
    got = places._read_launches(P.state_dir())
    assert [(x["agent"], x["folder"], x["place"], x["picked"]) for x in got] == [
        ("claude-code", None, "cli", True), ("codex", None, "app", True), ("claude-code", None, "app", True)]


def test_a_start_answers_the_application_it_opened(placed, monkeypatch):
    """The host, a background program, cannot bring what it opened to the
    front: a real launch names it (``front``, the app's id), for the
    launcher or the dashboard window, which have the person's click. The
    terminal's is the one that opened; a dry run names none."""
    host = hostos.current()
    monkeypatch.setattr(host, "app_id", lambda app: {CODEX_APP: "com.openai.codex"}.get(app))
    monkeypatch.setattr(host, "terminal_app_id", lambda t: {"ghostty": "com.mitchellh.ghostty"}.get(t))
    monkeypatch.setattr(host, "open_terminal", lambda f, a, state, terminal=None, **k: "ghostty")
    url = "/api/plugin/launcher/new"
    assert placed.c.call("POST", url, {"agent": "codex", "place": "app"})[1]["front"] == "com.openai.codex"
    assert placed.c.call("POST", url, {"agent": "claude-code", "place": "cli"})[1]["front"] == "com.mitchellh.ghostty"
    assert "front" not in placed.c.call("POST", url, {"agent": "codex", "place": "app", "dry_run": True})[1]


def test_each_application_s_id_on_macos(tmp_path):
    """A desktop app's bundle id from its Info.plist; a terminal's from the
    table (the one LaunchServices gives its windows' shells)."""
    import plistlib
    app = tmp_path / "Some.app"
    (app / "Contents").mkdir(parents=True)
    with open(app / "Contents" / "Info.plist", "wb") as fh:
        plistlib.dump({"CFBundleIdentifier": "com.example.some"}, fh)
    assert MacOS().app_id(str(app)) == "com.example.some"
    assert MacOS().app_id(str(tmp_path / "none.app")) is None and MacOS().app_id("") is None
    assert MacOS().terminal_app_id("terminal") == "com.apple.Terminal"
    assert MacOS().terminal_app_id("ghostty") == "com.mitchellh.ghostty"
    assert MacOS().terminal_app_id("nope") is None
    assert Windows().app_id(str(app)) is None


def test_a_launch_with_no_folder_is_matched_in_the_home_folder(tmp_path, monkeypatch):
    """Its session runs in the home folder: the launch is Orbit's (so a
    place the person did not pick does not count as theirs)."""
    from orbital_plugin.core import paths as P
    state = str(tmp_path / "state")
    places.note_launch(state, agent="claude-code", folder=None, place=hostos.CLI, picked=False, at=1000.0)
    got = places._read_launches(state)
    assert got[0]["folder"] is None
    s = _session("claude-code", None, None, native_id="n1", cwd=P.home(),
                 started="1970-01-01T00:17:00+00:00")
    assert places._orbit_launch(s, got) is got[0]
    s.cwd = "/somewhere/else"
    assert places._orbit_launch(s, got) is None


# --------------------------------------------------------------------------
# The terminal: learned by the hook, overruled in the menu
# --------------------------------------------------------------------------


@pytest.mark.parametrize("env,tid", [
    ({"TERM_PROGRAM": "ghostty"}, "ghostty"),
    ({"TERM_PROGRAM": "Apple_Terminal", "__CFBundleIdentifier": "com.apple.Terminal"}, "terminal"),
    ({"TERM_PROGRAM": "tmux", "__CFBundleIdentifier": "com.googlecode.iterm2"}, "iterm"),
    ({"TERM_PROGRAM": "WezTerm"}, "wezterm"),
    ({"TERM": "xterm-kitty", "KITTY_WINDOW_ID": "1"}, "kitty"),
    ({"ALACRITTY_WINDOW_ID": "7"}, "alacritty"),
    ({"TERM_PROGRAM": "WarpTerminal"}, "warp"),
    ({"TERM_PROGRAM": "vscode", "__CFBundleIdentifier": "com.microsoft.VSCode"}, None),
    ({"__CFBundleIdentifier": "com.anthropic.claudefordesktop"}, None),
    ({}, None),
])
def test_which_terminal_a_session_runs_in(env, tid):
    assert MacOS().terminal_of_env(env) == tid
    assert Linux().terminal_of_env(env) is None and Windows().terminal_of_env(env) is None


def test_before_anything_is_seen_the_one_third_party_terminal_else_terminal():
    m = MacOS()
    assert m.default_terminal(["terminal", "ghostty"]) == "ghostty"
    assert m.default_terminal(["terminal"]) == "terminal"
    assert m.default_terminal(["terminal", "ghostty", "kitty"]) == "terminal"
    assert m.default_terminal(["terminal", "warp"]) == "terminal"       # Warp is not opened


def test_the_terminal_rule(tmp_path, monkeypatch):
    state = str(tmp_path / "state")
    found = [{"id": "terminal", "name": "Terminal"}, {"id": "ghostty", "name": "Ghostty"},
             {"id": "kitty", "name": "kitty"}]
    monkeypatch.setattr(MacOS, "terminals", lambda self: found)
    monkeypatch.setattr(hostos, "_current", MacOS())
    assert places.terminal(state) == "terminal"                 # two third-party ones
    assert places.note_terminal(state, {"TERM_PROGRAM": "ghostty"}) == "ghostty"
    assert places.terminal(state) == "ghostty"                  # where the person last worked
    settings.set_terminal("kitty", state)
    assert places.terminal(state) == "kitty"                    # the person's pick wins
    settings.set_terminal("iterm", state)                       # picked, then removed
    assert places.terminal(state) == "ghostty"
    settings.set_terminal(None, state)
    assert "terminal" not in settings.read(state)
    found[:] = found[:2]
    places.forget()
    assert places.note_terminal(state, {"TERM_PROGRAM": "vscode"}) is None
    assert places.recorded_terminal(state) == "ghostty"         # an unknown one changes nothing


def test_the_hook_notes_the_terminal_once_and_only_in_a_terminal(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    path = os.path.join(paths.state_dir(), places.TERMINAL_FILE)
    monkeypatch.setenv("TERM_PROGRAM", "ghostty")
    monkeypatch.setattr(hostos, "_current", MacOS())
    run_hook("claude-code", event("start", ws))
    with open(path) as fh:
        got = json.load(fh)
    assert got["terminal"] == "ghostty" and [n["terminal"] for n in got["noted"]] == ["ghostty"]
    run_hook("codex", event("start", ws))
    run_hook("claude-code", event("prompt", ws, prompt="hello"))    # a prompt notes nothing
    with open(path) as fh:
        assert [n["terminal"] for n in json.load(fh)["noted"]] == ["ghostty", "ghostty"]
    monkeypatch.setenv("TERM_PROGRAM", "WezTerm")
    for _ in range(3):
        run_hook("claude-code", event("start", "/"))            # a folder in no project too
    assert places.recorded_terminal(paths.state_dir()) == "wezterm"
    # The Orbital app's own sessions: nothing at all.
    monkeypatch.setenv("TERM_PROGRAM", "iTerm.app")
    monkeypatch.setattr(agents.get("codex"), "app_started", lambda env, event, under_app: True)
    run_hook("codex", event("start", ws))
    assert places.recorded_terminal(paths.state_dir()) == "wezterm"


def _own(state, tid, at):
    return places.note_terminal(state, {"TERM_PROGRAM": tid}, now=at)


def test_one_session_in_another_terminal_never_flips_it(tmp_path, monkeypatch):
    """The night of 2026-11-29: a run of the owner's own sessions in Ghostty,
    then one real session a test started in Apple's Terminal. The answer
    stays Ghostty; only most of the recent ones move it."""
    state = str(tmp_path / "state")
    monkeypatch.setattr(MacOS, "terminals", lambda self: [{"id": "terminal", "name": "Terminal"},
                                                          {"id": "ghostty", "name": "Ghostty"}])
    monkeypatch.setattr(hostos, "_current", MacOS())
    for i in range(4):
        _own(state, "ghostty", 1000.0 + i)
    assert places.terminal(state) == "ghostty"
    assert _own(state, "Apple_Terminal", 2000.0) == "terminal"     # where that session ran
    assert places.terminal(state) == "ghostty"                     # the answer did not change
    # The person moving: once most of the last handful ran in Terminal.
    _own(state, "Apple_Terminal", 2001.0)
    assert places.terminal(state) == "ghostty"                     # 3 to 2 in the last five
    _own(state, "Apple_Terminal", 2002.0)
    assert places.terminal(state) == "terminal"                    # 3 to 2 the other way
    with open(os.path.join(state, places.TERMINAL_FILE)) as fh:
        got = json.load(fh)
    assert len(got["noted"]) == places.TERMINAL_KEEP and got["noted"][-1]["at"] == 2002.0


def test_a_session_orbit_opened_never_teaches_the_terminal(tmp_path, monkeypatch):
    """Orbit's own terminal script marks the session it starts
    (``hostos.OPENED_ENV``); the hook sees the mark and notes nothing, so
    the terminal Orbit chose never reinforces itself."""
    state = str(tmp_path / "state")
    monkeypatch.setattr(hostos, "_current", MacOS())
    _own(state, "ghostty", 1000.0)
    for i in range(5):
        assert places.note_terminal(state, {"TERM_PROGRAM": "Apple_Terminal",
                                            hostos.OPENED_ENV: "1"}, now=2000.0 + i) is None
    assert places.recorded_terminal(state) == "ghostty"
    with open(os.path.join(state, places.TERMINAL_FILE)) as fh:
        assert [n["terminal"] for n in json.load(fh)["noted"]] == ["ghostty"]
    # Through the hook, with the mark in the session's environment.
    ws = make_project(str(tmp_path / "w"))
    monkeypatch.setenv("TERM_PROGRAM", "Apple_Terminal")
    monkeypatch.setenv(hostos.OPENED_ENV, "1")
    run_hook("claude-code", event("start", ws))
    assert not os.path.exists(os.path.join(paths.state_dir(), places.TERMINAL_FILE))
    # The script every terminal Orbit opens runs sets the mark, after the
    # unsets, for the agent it starts; and nothing the host hands on keeps it.
    script = MacOS().terminal_script("/w", ["/bin/a"], [hostos.OPENED_ENV])
    assert script.index(f"unset {hostos.OPENED_ENV}") < script.index(
        f"export {hostos.OPENED_ENV}=1\n") < script.index("exec ")
    out = tmp_path / "env.txt"
    path = tmp_path / "s.command"
    path.write_text(MacOS().terminal_script(str(tmp_path), ["/bin/sh", "-c", f"env > {out}"]))
    path.chmod(0o700)
    subprocess.run([str(path)], env={"PATH": os.environ["PATH"]}, check=True)
    assert f"{hostos.OPENED_ENV}=1" in out.read_text().splitlines()
    assert hostos.OPENED_ENV not in MacOS().launch_env()


# What Codex's shared server carried on the owner's Mac on 2026-11-30: started
# from Apple's Terminal four days before, no terminal of its own.
STALE_TERMINAL = {"TERM_PROGRAM": "Apple_Terminal", "__CFBundleIdentifier": "com.apple.Terminal"}


def _noted(state) -> list[str]:
    try:
        with open(os.path.join(state, places.TERMINAL_FILE)) as fh:
            return [n["terminal"] for n in json.load(fh)["noted"]]
    except FileNotFoundError:
        return []


def test_a_session_in_no_terminal_never_teaches_the_terminal(tmp_path, monkeypatch):
    """The send of 2026-11-30, 12:23: a task Orbit sent with no window ran
    in a long-lived agent server whose environment still named Apple's
    Terminal, and its session-start hook noted Terminal for an owner who
    works in Ghostty; three such would flip it. A session whose process and
    agent have no terminal (``HostOS.in_terminal``) notes nothing, whatever
    its environment names; one in a terminal still does."""
    state = str(tmp_path / "state")
    monkeypatch.setattr(MacOS, "terminals", lambda self: [{"id": "terminal", "name": "Terminal"},
                                                          {"id": "ghostty", "name": "Ghostty"}])
    monkeypatch.setattr(hostos, "_current", MacOS())
    for i in range(4):
        _own(state, "ghostty", 1000.0 + i)
    monkeypatch.setattr(MacOS, "in_terminal", lambda self, pid=None: False)
    for i in range(5):
        assert places.note_terminal(state, STALE_TERMINAL, now=2000.0 + i) is None
    assert places.terminal(state) == "ghostty"
    assert _noted(state) == ["ghostty"] * 4
    # Through the hook, with the stale variables in the session's own
    # environment, in a project and in a folder in no project.
    ws = make_project(str(tmp_path / "w"))
    for key, value in STALE_TERMINAL.items():
        monkeypatch.setenv(key, value)
    for _ in range(3):
        run_hook("codex", event("start", ws))
        run_hook("claude-code", event("start", "/"))
    assert _noted(paths.state_dir()) == []
    # The same session in a terminal: noted, as before.
    monkeypatch.setattr(MacOS, "in_terminal", lambda self, pid=None: True)
    run_hook("codex", event("start", ws))
    assert _noted(paths.state_dir()) == ["terminal"]
    assert places.note_terminal(state, {"TERM_PROGRAM": "ghostty"}, now=3000.0) == "ghostty"
    assert _noted(state) == ["ghostty"] * 5


def test_the_terminal_check_is_asked_only_when_the_environment_names_one(tmp_path, monkeypatch):
    """The hook stays cheap: no process is looked at for a session whose
    environment names no terminal Orbit knows, nor for one Orbit opened."""
    state = str(tmp_path / "state")
    asked = []
    monkeypatch.setattr(MacOS, "in_terminal", lambda self, pid=None: asked.append(pid) or True)
    monkeypatch.setattr(hostos, "_current", MacOS())
    assert places.note_terminal(state, {}) is None
    assert places.note_terminal(state, {"TERM_PROGRAM": "vscode"}) is None
    assert places.note_terminal(state, {**STALE_TERMINAL, hostos.OPENED_ENV: "1"}) is None
    assert asked == []
    assert places.note_terminal(state, {"TERM_PROGRAM": "ghostty"}) == "ghostty"
    assert asked == [None]                  # this process, once


@pytest.mark.parametrize("failure", ["raises", "not built", "unreadable"])
def test_a_terminal_check_that_cannot_answer_notes_nothing_and_never_raises(
        failure, tmp_path, monkeypatch, real_places):
    state = str(tmp_path / "state")
    monkeypatch.setattr(hostos, "_current", MacOS())
    if failure == "raises":
        def check(self, pid=None):
            raise OSError("no")
        monkeypatch.setattr(MacOS, "in_terminal", check)
    elif failure == "not built":
        monkeypatch.setattr(MacOS, "in_terminal", Linux.in_terminal)
    else:                                   # the kernel's record cannot be read
        def broken(pid):
            raise OSError("libproc")
        monkeypatch.setattr(macos, "_bsd_info", broken)
        assert MacOS().in_terminal() is False
    assert places.note_terminal(state, STALE_TERMINAL) is None
    assert not os.path.exists(os.path.join(state, places.TERMINAL_FILE))
    with pytest.raises(hostos.NotBuiltForPlatform):
        Linux().in_terminal()
    with pytest.raises(hostos.NotBuiltForPlatform):
        Windows().in_terminal()


def test_the_walk_from_the_hook_to_the_agent(monkeypatch, real_places):
    """``MacOS.in_terminal`` from the process up, as the runs of 2026-11-30
    showed the processes: the hook (no terminal: its agent starts it in a
    session of its own), its shell, the agent (the window's terminal, or
    none for a server), at most ``TERMINAL_ANCESTORS`` steps up, never
    asking about launchd."""
    table: dict[int, tuple[int, int | None]] = {}
    asked = []

    def info(pid):
        asked.append(pid)
        return table.get(pid)
    monkeypatch.setattr(macos, "_bsd_info", info)
    m = MacOS()
    # A terminal window: hook -> sh -> the agent (on ttys002) -> its shell.
    table.update({300: (200, None), 200: (100, None), 100: (50, 0x10000002), 50: (40, 0x10000002)})
    assert m.in_terminal(300) is True and asked == [300, 200, 100]
    # An agent's server: hook -> zsh -> the server, started by launchd.
    asked.clear()
    table.clear()
    table.update({300: (200, None), 200: (100, None), 100: (1, None)})
    assert m.in_terminal(300) is False and asked == [300, 200, 100]
    # A terminal further up than the agent's parent is not this session's.
    asked.clear()
    table.clear()
    table.update({5: (4, None), 4: (3, None), 3: (2, None), 2: (7, None), 7: (8, 0x10000002)})
    assert m.in_terminal(5) is False and asked == [5, 4, 3, 2]
    # A process that cannot be read ends the walk.
    asked.clear()
    table.clear()
    table.update({300: (200, None)})
    assert m.in_terminal(300) is False and asked == [300, 200]


_IN_PTY = """
import os, subprocess, sys
from orbital_plugin.core.hostos.macos import MacOS
HOOK = '''
import os
from orbital_plugin.core.hostos.macos import MacOS
try:
    os.close(os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY))
    own = "tty"
except OSError:
    own = "none"
print(own, MacOS().in_terminal())
'''
hook = subprocess.run([sys.executable, "-c", HOOK], start_new_session=True,
                      stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout.split()
with open(sys.argv[1], "w") as fh:
    fh.write(" ".join([str(MacOS().in_terminal()), *hook]))
"""

_DETACHED = """
import os, sys, time
if os.fork():
    os._exit(0)
os.setsid()
end = time.time() + 5
while os.getppid() != 1 and time.time() < end:
    time.sleep(0.01)
from orbital_plugin.core import places
from orbital_plugin.core.hostos.macos import MacOS
got = [os.getppid() == 1, MacOS().in_terminal(),
       places.note_terminal(sys.argv[2], {"TERM_PROGRAM": "Apple_Terminal"})]
with open(sys.argv[1] + ".tmp", "w") as fh:
    fh.write(" ".join(map(str, got)))
os.replace(sys.argv[1] + ".tmp", sys.argv[1])
"""


@pytest.mark.skipif(not hasattr(os, "fork") or os.uname().sysname != "Darwin", reason="macOS")
def test_the_kernel_tells_a_terminal_session_from_a_detached_one(tmp_path):
    """The real check, in child processes (no agent, no window): a process
    in a pseudo-terminal is in one; a child it starts in a session of its
    own, as an agent starts its hook, has no terminal of its own but is in
    one through its parent; a process detached from every terminal, as a
    server started at login is, is in none, and notes nothing."""
    import sys
    import time
    out = tmp_path / "pty.txt"
    subprocess.run(["script", "-q", "/dev/null", sys.executable, "-c", _IN_PTY, str(out)],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=30, check=True)
    assert out.read_text().split() == ["True", "none", "True"]
    out = tmp_path / "detached.txt"
    state = tmp_path / "state"
    subprocess.run([sys.executable, "-c", _DETACHED, str(out), str(state)],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   start_new_session=True, timeout=30, check=True)
    end = time.time() + 10
    while not out.exists() and time.time() < end:
        time.sleep(0.05)
    assert out.read_text().split() == ["True", "False", "None"]
    assert not (state / places.TERMINAL_FILE).exists()


def test_the_old_one_value_terminal_file_still_answers(tmp_path, monkeypatch):
    """``{"terminal": "ghostty"}``, as the owner's file holds it before the
    change: it still answers Ghostty, and one session in another terminal
    after it does not flip it either."""
    state = str(tmp_path / "state")
    os.makedirs(state)
    with open(os.path.join(state, places.TERMINAL_FILE), "w") as fh:
        json.dump({"terminal": "ghostty"}, fh)
    monkeypatch.setattr(MacOS, "terminals", lambda self: [{"id": "terminal", "name": "Terminal"},
                                                          {"id": "ghostty", "name": "Ghostty"},
                                                          {"id": "kitty", "name": "kitty"}])
    monkeypatch.setattr(hostos, "_current", MacOS())
    assert places.recorded_terminal(state) == "ghostty"
    assert places.terminal(state) == "ghostty"          # not the system's rule (two third-party)
    _own(state, "Apple_Terminal", 2000.0)
    assert places.terminal(state) == "ghostty"
    _own(state, "Apple_Terminal", 2001.0)
    assert places.terminal(state) == "terminal"
    for bad in ("[]", "{", '{"terminal": 3}', '{"noted": "x"}', '{"noted": [{"terminal": 1}]}'):
        with open(os.path.join(state, places.TERMINAL_FILE), "w") as fh:
            fh.write(bad)
        assert places.recorded_terminal(state) is None
        assert _own(state, "ghostty", 3000.0) == "ghostty"   # a broken file is started again
        assert places.recorded_terminal(state) == "ghostty"


def test_a_tie_goes_to_the_terminal_answered_before_else_the_newest(tmp_path, monkeypatch):
    state = str(tmp_path / "state")
    monkeypatch.setattr(hostos, "_current", MacOS())
    _own(state, "ghostty", 1000.0)
    _own(state, "Apple_Terminal", 1001.0)
    assert places.recorded_terminal(state) == "ghostty"     # one each: it stays
    _own(state, "WezTerm", 1002.0)
    assert places.recorded_terminal(state) == "ghostty"     # one each of three: it stays
    _own(state, "WezTerm", 1003.0)
    assert places.recorded_terminal(state) == "wezterm"
    # Where what was answered before is not among the tied (it is gone from
    # the last handful): the newest of them.
    assert places._answer(["a", "b", "c", "b", "c"], before="a") == "c"
    assert places._answer(["a", "b", "c", "c", "b"], before=None) == "b"
    assert places._answer([], before="a") is None


def test_the_launcher_s_terminal_menu(tmp_path, monkeypatch):
    state = str(tmp_path / "state")
    monkeypatch.setattr(MacOS, "terminals", lambda self: [{"id": "terminal", "name": "Terminal"},
                                                          {"id": "ghostty", "name": "Ghostty"}])
    monkeypatch.setattr(hostos, "_current", MacOS())
    monkeypatch.setattr(L, "starts_at_login", lambda: False)
    place = {"form": "float", "x": None, "y": None, "login_set": True}
    for lang, title, auto in (("zh", "终端", "自动"), ("en", "Terminal", "Automatic")):
        c = L.Launcher(state, None, place, lang=lang)
        (menu,) = [i for i in c.menu_items() if i[0] == "terminal"]
        assert menu == ("terminal", title, None, [("terminal:auto", auto, True),
                                                  ("terminal:terminal", "Terminal", False),
                                                  ("terminal:ghostty", "Ghostty", False)])
    c.menu("terminal:ghostty")
    assert settings.terminal(state) == "ghostty"
    (menu,) = [i for i in c.menu_items() if i[0] == "terminal"]
    assert [t for _k, _n, t in menu[3]] == [False, False, True]
    c.menu("terminal:kitty")                                    # not installed: ignored
    assert settings.terminal(state) == "ghostty"
    c.menu("terminal:auto")
    assert settings.terminal(state) is None
    places.forget()
    monkeypatch.setattr(MacOS, "terminals", lambda self: [])
    assert not [i for i in c.menu_items() if i[0] == "terminal"]


# --------------------------------------------------------------------------
# Opening each terminal (core/hostos/macos.py), with stand-ins
# --------------------------------------------------------------------------


class _Done:
    def __init__(self, code=0):
        self.returncode = code


@pytest.fixture
def installed(monkeypatch):
    """Every terminal installed at /Applications/<its app>."""
    def find_app(ids, names):
        return f"/Applications/{names[0]}"
    monkeypatch.setattr(macos, "find_app", find_app)
    monkeypatch.setenv("SHELL", "/bin/zsh")


def _open(tid, tmp_path, codes=(0,), spawned=None):
    calls = []

    def run(argv, **kw):
        assert kw["env"] == MacOS().launch_env()
        calls.append(argv)
        return _Done(codes[min(len(calls) - 1, len(codes) - 1)])

    class Proc:
        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("wezterm", timeout)

    def spawn(argv, env=None):
        assert env == MacOS().launch_env()
        (spawned if spawned is not None else []).append(argv)
        return Proc()
    got = MacOS().open_terminal("/w/my proj", ["/bin/agent", "go on"], state=str(tmp_path),
                                run=run, terminal=tid, spawn=spawn)
    return got, calls


def _shell_of(script):
    return ["/bin/zsh", "-l", "-i", "-c", f"exec {shlex.quote(script)}"]


def test_ghostty_opens_a_window_of_its_own_in_the_folder(installed, tmp_path):
    got, calls = _open("ghostty", tmp_path)
    (argv,) = calls
    script = argv[-1].split(" ", 1)[1].strip("'")
    assert got == "ghostty" and argv == ["open", "-na", "/Applications/Ghostty.app", "--args",
                                         "--working-directory=/w/my proj", "-e",
                                         *_shell_of(script)]
    assert script.endswith("/my-proj.command") and os.stat(script).st_mode & 0o777 == 0o700
    with open(script) as fh:
        assert fh.read() == MacOS().terminal_script("/w/my proj", ["/bin/agent", "go on"])


@pytest.mark.parametrize("tid,head", [
    ("kitty", ["open", "-na", "/Applications/kitty.app", "--args", "--directory", "/w/my proj"]),
    ("alacritty", ["open", "-na", "/Applications/Alacritty.app", "--args", "--working-directory",
                   "/w/my proj", "-e"]),
])
def test_kitty_and_alacritty_by_their_own_options(installed, tmp_path, tid, head):
    got, (argv,) = _open(tid, tmp_path)
    assert got == tid and argv[:len(head)] == head and argv[len(head):len(head) + 4] == \
        ["/bin/zsh", "-l", "-i", "-c"]


def test_iterm2_by_its_scripting_and_wezterm_by_its_start(installed, tmp_path):
    got, (argv,) = _open("iterm", tmp_path)
    assert got == "iterm" and argv[:2] == ["osascript", "-e"]
    assert argv[2].startswith('tell application id "com.googlecode.iterm2" to create window with '
                              'default profile command "/bin/zsh -l -i -c ')
    spawned = []
    got, calls = _open("wezterm", tmp_path, spawned=spawned)
    assert got == "wezterm" and calls == []
    assert spawned[0][:5] == ["/Applications/WezTerm.app/Contents/MacOS/wezterm", "start", "--cwd",
                              "/w/my proj", "--"]


def test_a_terminal_that_does_not_open_falls_back_to_terminal(installed, tmp_path):
    got, calls = _open("ghostty", tmp_path, codes=(1, 0))
    assert got == "terminal" and calls[0][:2] == ["open", "-na"]
    assert calls[1][:3] == ["open", "-a", "Terminal"] and calls[1][3].endswith(".command")
    got, calls = _open("warp", tmp_path)                       # documented no way: Terminal
    assert got == "terminal" and len(calls) == 1 and calls[0][:3] == ["open", "-a", "Terminal"]
    with pytest.raises(hostos.TerminalDidNotOpen):
        _open("ghostty", tmp_path, codes=(1, 1))
    left = [f for _d, _s, fs in os.walk(os.path.join(tmp_path, macos.LAUNCH_DIR)) for f in fs
            if f.endswith(".command")]
    assert len(left) == 2              # the two that opened; the one that did not is removed


def test_installed_terminals_are_found_by_their_bundle_id(tmp_path, monkeypatch, real_places):
    import plistlib
    apps = tmp_path / "Applications"
    for name, bid in (("Ghostty.app", "com.mitchellh.ghostty"), ("kitty.app", "not.kitty"),
                      ("Warp.app", "dev.warp.Warp-Stable")):
        (apps / name / "Contents").mkdir(parents=True)
        with open(apps / name / "Contents" / "Info.plist", "wb") as fh:
            plistlib.dump({"CFBundleIdentifier": bid}, fh)
    monkeypatch.setattr(macos, "_APP_DIRS", (str(apps),))
    got = [t["id"] for t in MacOS().terminals()]
    assert got == ["ghostty"]       # not Terminal (not here), kitty's id is wrong, Warp not opened


def test_a_desktop_app_is_handed_its_link(tmp_path):
    calls = []
    MacOS().open_link("claude://code/new?folder=%2Fw", app=CLAUDE_APP,
                      run=lambda argv, **kw: calls.append(argv) or _Done())
    assert calls == [["open", "-a", CLAUDE_APP, "claude://code/new?folder=%2Fw"]]
    with pytest.raises(hostos.AppDidNotOpen):
        MacOS().open_link("codex://new?path=%2Fw", app=CODEX_APP, run=lambda argv, **kw: _Done(1))


@pytest.mark.parametrize("system", [Windows(), Linux()])
def test_windows_and_linux_name_what_is_not_built(system, tmp_path):
    for call in (lambda: system.terminals(), lambda: system.default_terminal([]),
                 lambda: system.open_link("x://y"),
                 lambda: system.open_terminal("/w", ["/bin/a"], state=str(tmp_path), terminal="x")):
        with pytest.raises(hostos.NotBuiltForPlatform):
            call()
    if isinstance(system, Windows):
        with pytest.raises(hostos.NotBuiltForPlatform):
            system.login_which("codex")
        assert Windows.login_which.__doc__.startswith("Stub.")


# --------------------------------------------------------------------------
# The desktop apps' links
# --------------------------------------------------------------------------


def test_the_claude_desktop_app_s_links(tmp_path, monkeypatch):
    home = str(tmp_path / "home")
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    assert CC.app_link("/w/my proj") == "claude://code/new?folder=%2Fw%2Fmy%20proj"
    assert CC.app_link("/w", session=CC_SID) == f"claude://resume?session={CC_SID}"
    index = os.path.join(hostos.current().app_support_dir(home), "Claude", "claude-code-sessions",
                         "acct", "org")
    os.makedirs(index)
    for name, rec in (("local_1.json", {"sessionId": "local_abc-1", "cliSessionId": CC_SID}),
                      ("local_2.json", {"sessionId": "local_old", "cliSessionId": CC_APP,
                                        "isArchived": True}),
                      ("local_3.json", {"sessionId": "local_rotated", "cliSessionId": "x",
                                        "priorCliSessionIds": [CC_APP]})):
        with open(os.path.join(index, name), "w") as fh:
            json.dump(rec, fh)
    assert CC.app_link("/w", session=CC_SID) == "claude://code/continue?session=local_abc-1"
    assert CC.app_link("/w", session=CC_APP) == "claude://code/continue?session=local_rotated"
    assert CC.app_link("/w", session="not-a-uuid'; x") is None


def test_the_codex_desktop_app_s_links():
    assert CX.app_link("/w/a b") == "codex://new?path=%2Fw%2Fa%20b"
    assert CX.app_link("/w", session=CX_TID) == f"codex://threads/{CX_TID}"
    assert CX.app_link("/w", session="../x") is None
    assert agents.get("pi").app_link("/w") is None


# --------------------------------------------------------------------------
# The start route lands there
# --------------------------------------------------------------------------


@pytest.fixture
def app_sessions(tmp_path):
    """Before the dashboard's world is read: three Claude desktop-app
    sessions (the command-line ones are two) and a Codex desktop-app thread,
    newer than its one command-line thread (a tie: the newest)."""
    home = str(tmp_path / "home")
    ws = os.path.join(home, "work", "proj")
    _write(cc_path(home, ws, CC_APP), [
        {**cc(CC_APP, ws, "2026-11-16T10:00:00Z", "user", text="Plan the docs"),
         "entrypoint": "claude-desktop"},
        {**cc(CC_APP, ws, "2026-11-16T10:00:05Z", "assistant", text="Planned."),
         "entrypoint": "claude-desktop"}])
    for n in (2, 3):        # most of the person's Claude Code sessions: the app
        sid = f"33333333-0000-4000-8000-0000000000a{n}"
        _write(cc_path(home, ws, sid), [
            {**cc(sid, ws, f"2026-11-16T0{n}:00:00Z", "user", text="Read the notes"),
             "entrypoint": "claude-desktop"}])
    _write(codex_path(home, CX_APP, "2026/11/16"), [
        cx_meta(CX_APP, ws, "2026-11-16T11:00:00Z", originator="codex_work_desktop", source="vscode"),
        cx_user("2026-11-16T11:00:00Z", "Check the docs")])


@pytest.fixture
def placed(app_sessions, dash_world, monkeypatch):  # noqa: F811
    _srv, c, home, pid, ws = dash_world
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd, path=None: f"/fake/bin/{cmd}")
    apps = {"claude-code": CLAUDE_APP, "codex": CODEX_APP}
    monkeypatch.setattr(AgentAdapter, "desktop_app", lambda self: apps.get(self.slug))
    # the apps' icons are never read from this computer's bundles here
    monkeypatch.setattr(hostos.current(), "app_icon", lambda app, px, run=None: None)
    opened, terminals = [], []
    monkeypatch.setattr(hostos.current(), "open_link",
                        lambda url, app=None, run=None: opened.append((url, app)))
    monkeypatch.setattr(hostos.current(), "open_terminal",
                        lambda f, a, state, terminal=None, **k: terminals.append((a, terminal))
                        or "terminal")
    places.forget()
    return SimpleNamespace(c=c, home=home, pid=pid, ws=ws, opened=opened, terminals=terminals)


def _start(w, **body):
    return w.c.call("POST", f"/api/plugin/projects/{w.pid}/start", body)[:2]


def test_a_desktop_app_session_continues_in_the_desktop_app(placed):
    status, body = _start(placed, agent="claude-code", session=f"claude-code:{CC_APP}")
    assert status == 200 and body["how"] == "own" and body["place"] == "app" and body["launched"]
    assert placed.opened == [(f"claude://resume?session={CC_APP}", CLAUDE_APP)]
    assert placed.terminals == [] and "argv" not in body


def test_a_command_line_session_continues_in_the_terminal(placed):
    status, body = _start(placed, agent="claude-code", session=f"claude-code:{CC_SID}")
    assert status == 200 and body["place"] == "cli" and body["terminal"] == "terminal"
    assert placed.opened == [] and placed.terminals[0][0][:1] == ["/fake/bin/claude"]
    assert placed.terminals[0][1] == "terminal"


def test_a_new_session_lands_where_the_agent_was_last_used(placed):
    status, body = _start(placed, agent="claude-code")
    from urllib.parse import quote
    assert status == 200 and body["place"] == "app"
    assert placed.opened == [(f"claude://code/new?folder={quote(placed.ws, safe='')}", CLAUDE_APP)]
    # Words to send go to the command line; the person's choice wins.
    status, body = _start(placed, agent="claude-code", message="add tests")
    assert body["place"] == "cli" and placed.terminals[-1][0][-2:] == ["--", "add tests"]
    status, body = _start(placed, agent="claude-code", place="cli")
    assert body["place"] == "cli" and len(placed.opened) == 1
    status, body = _start(placed, agent="claude-code", place="desktop")
    assert (status, body) == (400, {"detail": "unknown place", "kind": "bad_request"})


def test_another_agent_s_session_lands_in_the_desktop_app(placed, monkeypatch, tmp_path):
    """Landed by the Codex that opens it: the desktop app's own bundled
    command line for the app, the terminal's command line for the
    terminal (it was always the first Codex found, an older one here)."""
    from orbital_plugin.core.agents import codex_list
    app = tmp_path / "ChatGPT.app"
    inner = app.joinpath(*CX.APP_CODEX)
    inner.parent.mkdir(parents=True)
    inner.write_text("#!/bin/sh\n")
    inner.chmod(0o755)
    monkeypatch.setattr(AgentAdapter, "desktop_app",
                        lambda self: {"claude-code": CLAUDE_APP, "codex": str(app)}.get(self.slug))
    places.forget()
    landed = []
    monkeypatch.setattr(codex_list, "land",
                        lambda short, folder, **k: landed.append((folder, k["cmd"])) or THREAD)
    status, body = _start(placed, agent="codex", session=f"claude-code:{CC_SID}")
    assert status == 200 and body["how"] == "short" and body["place"] == "app"
    assert body["short"]["native_id"] == THREAD and landed == [(placed.ws, str(inner))]
    assert placed.opened == [(f"codex://threads/{THREAD}", str(app))] and placed.terminals == []
    # Picked for the terminal: the command line the terminal runs makes it.
    status, body = _start(placed, agent="codex", session=f"claude-code:{CC_SID}", place="cli")
    assert body["place"] == "cli" and placed.terminals[-1][0][0] == "/fake/bin/codex"
    assert landed[-1] == (placed.ws, "/fake/bin/codex")


def test_a_dry_run_says_where_and_opens_nothing(placed, agent_home):  # noqa: F811
    status, body = _start(placed, agent="codex", session=f"codex:{CX_APP}", dry_run=True)
    assert status == 200 and body["place"] == "app" and body["link"] == f"codex://threads/{CX_APP}"
    status, body = _start(placed, agent="claude-code", session=f"codex:{CX_TID}", dry_run=True)
    assert body["how"] == "short" and body["place"] == "app" and body["link"] is None
    assert placed.opened == [] and placed.terminals == [] and not (agent_home / ".claude").exists()


def test_an_app_that_does_not_open_falls_back_to_the_terminal(placed, monkeypatch):
    def fail(url, app=None, run=None):
        raise hostos.AppDidNotOpen("no")
    monkeypatch.setattr(hostos.current(), "open_link", fail)
    status, body = _start(placed, agent="codex", session=f"codex:{CX_APP}")
    assert status == 200 and body["place"] == "cli" and body["launched"]
    assert placed.terminals[0][0] == ["/fake/bin/codex", "resume", "--", CX_APP]


def test_the_launcher_s_agents_and_a_session_s_place(placed):
    _status, got = placed.c.call("GET", "/api/plugin/launcher/agents")[:2]
    by = {a["slug"]: a for a in got["agents"]}
    assert by["claude-code"]["places"] == ["cli", "app"] and by["claude-code"]["place"] == "app"
    assert by["codex"]["places"] == ["cli", "app"] and by["codex"]["place"] == "app"
    place = lambda ref: placed.c.call("GET", f"/api/plugin/launcher/place?session={ref}")[1]["place"]  # noqa: E731
    assert place(f"claude-code:{CC_APP}") == "app" and place(f"claude-code:{CC_SID}") == "cli"
    assert place(f"codex:{CX_APP}") == "app" and place("codex:nope") is None


# --------------------------------------------------------------------------
# Before the host's first read is done
# --------------------------------------------------------------------------


def _not_read(monkeypatch):
    from orbital_plugin.core.live import LiveHistory
    monkeypatch.setattr(LiveHistory, "ready", lambda self: False)


def _indexed(c, timeout=30):
    import time
    end = time.monotonic() + timeout
    while not c.get("/api/plugin/launcher/sessions")["complete"] and time.monotonic() < end:
        time.sleep(0.1)


def _agents_place(c) -> dict:
    return {a["slug"]: a["place"] for a in c.get("/api/plugin/launcher/agents")["agents"]
            if "place" in a}


def test_before_the_first_read_a_start_lands_where_it_was_last_learned(placed, monkeypatch,
                                                                       tmp_path):
    assert _agents_place(placed.c) == {"claude-code": "app", "codex": "app"}     # learned, kept
    with open(os.path.join(paths.state_dir(), places.LEARNED_FILE), encoding="utf-8") as fh:
        assert json.load(fh) == {"claude-code": "app", "codex": "app"}
    _indexed(placed.c)
    # The host starts again: nothing kept in memory, the history not read yet
    # (what was found dropped: the agents list is made again).
    places.forget()
    _not_read(monkeypatch)
    assert _agents_place(placed.c) == {"claude-code": "app", "codex": "app"}
    status, body = _start(placed, agent="codex", dry_run=True)
    assert status == 200 and body["place"] == "app"
    # One session's place: its own file, as the index has it.
    place = lambda ref: placed.c.get(f"/api/plugin/launcher/place?session={ref}")["place"]  # noqa: E731
    assert place(f"claude-code:{CC_APP}") == "app" and place(f"claude-code:{CC_SID}") == "cli"
    assert place(f"codex:{CX_APP}") == "app" and place("codex:nope") is None
    # Nothing ever learned: the command line, as before.
    assert places.choose(CC, sessions=None, state=str(tmp_path / "fresh")) == hostos.CLI


def test_an_answer_made_before_the_first_read_is_not_reused_once_read(placed, monkeypatch):
    with monkeypatch.context() as m:
        _not_read(m)
        assert _agents_place(placed.c) == {"claude-code": "cli", "codex": "cli"}   # nothing learned
        assert _agents_place(placed.c) == {"claude-code": "cli", "codex": "cli"}
    assert _agents_place(placed.c) == {"claude-code": "app", "codex": "app"}       # read: made again


# --------------------------------------------------------------------------
# The desktop app's own icon, for the picker's desktop-app line
# --------------------------------------------------------------------------

ICON = b"\x89PNG\r\n\x1a\n" + b"icon"


def test_the_desktop_app_s_icon_is_its_own_and_only_for_its_agent(placed, monkeypatch):
    asked = []

    def icon(app, px, run=None):
        asked.append((app, px))
        return ICON if app == CODEX_APP else None
    monkeypatch.setattr(hostos.current(), "app_icon", icon)
    places.forget()
    status, body, resp = placed.c.call("GET", "/api/plugin/launcher/app-icon?agent=codex")
    assert status == 200 and body == ICON and resp.getheader("Content-Type") == "image/png"
    assert placed.c.call("GET", "/api/plugin/launcher/app-icon?agent=codex")[1] == ICON
    assert asked.count((CODEX_APP, places.ICON_PX)) == 1                      # kept: read once
    # an app with no icon, an agent with no app here, a name that is no agent, a path: nothing
    assert placed.c.call("GET", "/api/plugin/launcher/app-icon?agent=claude-code")[0] == 404
    assert placed.c.call("GET", "/api/plugin/launcher/app-icon?agent=pi")[0] == 404
    assert placed.c.call("GET", "/api/plugin/launcher/app-icon?agent=nope")[0] == 404
    assert placed.c.call("GET", "/api/plugin/launcher/app-icon?path=/Applications/ChatGPT.app")[0] == 404
    assert all(app in (CLAUDE_APP, CODEX_APP) for app, _px in asked)


def test_listing_the_agents_reads_their_apps_icons_ahead(placed, monkeypatch):
    import time
    asked = []
    monkeypatch.setattr(hostos.current(), "app_icon", lambda app, px, run=None: asked.append(app) or ICON)
    places.forget()
    placed.c.get("/api/plugin/launcher/agents")
    end = time.monotonic() + 5
    while len(set(asked)) < 2 and time.monotonic() < end:
        time.sleep(0.02)
    assert set(asked) == {CLAUDE_APP, CODEX_APP}
    assert placed.c.call("GET", "/api/plugin/launcher/app-icon?agent=claude-code")[1] == ICON
    assert len(asked) == 2                                                    # each read once


def test_the_icon_is_drawn_by_a_child_from_the_bundle(tmp_path):
    app = tmp_path / "Some.app"
    (app / "Contents").mkdir(parents=True)
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout=ICON)
    assert MacOS().app_icon(str(app), 66, run=run) == ICON
    assert calls[0][1:3] == ["-I", "-c"] and calls[0][3] == macos.ICON_SCRIPT and calls[0][4:] == [str(app), "66"]
    assert MacOS().app_icon(str(app), 66, run=lambda argv, **kw: SimpleNamespace(returncode=1, stdout=b"")) is None
    assert MacOS().app_icon(str(app), 66, run=lambda argv, **kw: SimpleNamespace(returncode=0, stdout=b"nope")) is None
    assert MacOS().app_icon(str(tmp_path / "not-an-app"), 66, run=run) is None and len(calls) == 1
    for system in (Windows(), Linux()):
        with pytest.raises(hostos.NotBuiltForPlatform):
            system.app_icon(str(app), 66)
