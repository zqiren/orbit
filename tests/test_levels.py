# SPDX-License-Identifier: GPL-3.0-or-later
"""The three levels per agent (read, start, plug in) and "found", as the
plugin uses them (docs/architecture.md §17): an agent Orbit only reads (pi,
in an invented store) is in the scan, search's sources, the dashboard and
the agents list, with no token figure and nothing started or installed; an
agent Orbit does not plug into gets no hook, no tool server project and no
install; ``orbit agents`` and ``GET /api/plugin/agents`` give one list; and
``orbit first-run`` works for any name."""

from __future__ import annotations

import io
import json
import os
import sys

import pytest

from conftest import NOW
from orbital_plugin import app as plugin_app
from orbital_plugin import cli, firstrun, hooks
from orbital_plugin.core import agent_list, agents, dispatch, install, paths, places
from orbital_plugin.core.agents import package
from orbital_plugin.setup.store import FileRoute
from test_server import Client, _wait_ready

PI_ID = "0b1c2d3e-0000-4000-8000-0000000000a1"


def pi_session(home: str, folder: str, sid: str = PI_ID, at: str = "2026-11-15T11:00:00Z") -> str:
    """An invented pi session (pi's documented layout, ``sources/pi.py``)."""
    d = os.path.join(home, ".pi", "agent", "sessions", "--" + folder.strip("/").replace("/", "-")
                     + "--")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{at.replace(':', '-')}_{sid}.jsonl")
    recs = [{"type": "session", "version": 3, "id": sid, "timestamp": at, "cwd": folder},
            {"type": "message", "timestamp": at,
             "message": {"role": "user", "content": [
                 {"type": "text", "text": "Write the invented changelog for atlas"}]}},
            {"type": "message", "timestamp": at.replace(":00Z", ":30Z"),
             "message": {"role": "assistant", "stopReason": "stop",
                         "content": [{"type": "text", "text": "Wrote it."}]}}]
    with open(path, "w", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r) + "\n")
    return path


@pytest.fixture
def pi_world(world):
    home, state = world
    atlas = os.path.join(home, "work", "atlas")
    pi_session(home, atlas)
    return home, state, atlas


# --------------------------------------------------------------------------
# Read: pi's sessions are read, with no token figure
# --------------------------------------------------------------------------


def test_a_read_only_agent_is_scanned(pi_world):
    from orbital_plugin.core.scan import SOURCES, scan
    home, _state, atlas = pi_world
    assert [s.agent for s in SOURCES] == list(agents.readable_slugs())
    result = scan(now=NOW)
    assert result["sessions"]["pi"] == {"found": 1, "kept": 1}
    atlas_row = next(p for p in result["projects"] if p["folder"] == atlas)
    assert atlas_row["sessions"]["pi"] == 1
    assert result["latest"]["pi"]["session_id"] == PI_ID
    # Every agent Orbit reads is in the scan, with no store here.
    assert result["sessions"]["kimi-code"] == {"found": 0, "kept": 0}


def test_a_read_only_agent_on_the_dashboard_has_no_token_figure(pi_world, tmp_path, monkeypatch):
    _home, _state, atlas = pi_world
    route = FileRoute(paths.app_data_dir())
    pid = route.import_folders([atlas])["created"][0]["project_id"]
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    try:
        live.wait(30)
        c = Client(srv)
        front = _wait_ready(c, "/api/plugin/front")
        # Shown: read, on this machine (its store), not hidden. Kimi Code and
        # MiniMax Code have no store here.
        assert front["agents"] == ["claude-code", "codex", "pi"]
        assert [i["slug"] for i in front["agents_info"]] == front["agents"]
        p = front["projects"][0]
        assert p["sessions"]["pi"] == 1
        assert "pi" not in p["tokens"] and "pi" not in front["totals"]["tokens"]
        assert set(p["tokens"]) == {"claude-code", "codex"}
        pi_rows = [s for s in front["sessions"] if s["agent"] == "pi"]
        assert len(pi_rows) == 1 and pi_rows[0]["tokens"] is None
        page = _wait_ready(c, f"/api/plugin/projects/{pid}")
        assert page["by_agent"]["pi"]["sessions"] == 1
        assert page["by_agent"]["pi"]["tokens"] is None             # never zero
        assert page["by_agent"]["codex"]["tokens"] is not None
        # Its session opens as a conversation, and "Continue in" offers what
        # opens it with one click: the agents that land it, and Pi itself,
        # which reopens its own session (core/handover.py ``offered``).
        sess = _wait_ready(c, f"/api/plugin/projects/{pid}/sessions/pi:{PI_ID}")
        assert sess["conversation"]["total"] >= 2
        assert sess["continue_in"] == ["claude-code", "codex", "pi"]
        # Pi opens bare, or with a typed first message (its own argument),
        # never with anything of another session.
        monkeypatch.setattr(places, "program", lambda a: f"/fake/bin/{a.command}")
        status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                                 {"agent": "pi", "dry_run": True})
        assert status == 200 and body["argv"] == ["/fake/bin/pi"] and body["sent"] is None
        status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                                 {"agent": "pi", "message": "hello", "dry_run": True})
        assert status == 200 and body["argv"] == ["/fake/bin/pi", "hello"]
        assert body["sent"] == "hello"
        # Its own session reopens with its own resume, by the session's file
        # (core/agents/pi.py), in its folder, nothing sent.
        status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                                 {"agent": "pi", "session": f"pi:{PI_ID}", "dry_run": True})
        pi_file = agents.get("pi").reader().session_files(_home)[0]
        assert status == 200 and body["how"] == "own" and body["sent"] is None
        assert body["argv"] == ["/fake/bin/pi", "--session", pi_file] and body["folder"] == atlas
        # Another agent's session is never continued in it.
        other = next(s["id"] for s in front["sessions"] if s["agent"] == "codex")
        status, body, _ = c.call("POST", f"/api/plugin/projects/{pid}/start",
                                 {"agent": "pi", "session": other, "dry_run": True})
        assert status == 409 and "cannot continue" in str(body)
        # The agents list, from the open window's history.
        listed = _wait_ready(c, "/api/plugin/agents")
        by = {e["slug"]: e for e in listed["agents"]}
        assert list(by) == ["claude-code", "codex", "pi"]
        assert by["pi"] == {"slug": "pi", "name": "Pi", "reads": True, "starts": True,
                            "plugs": False, "plugged_in": None, "needs": None, "sessions": 1}
        assert by["codex"]["plugged_in"] is False and by["codex"]["sessions"] == 6
    finally:
        srv.shutdown()


# --------------------------------------------------------------------------
# Start and plug in: only where the adapter can
# --------------------------------------------------------------------------


def test_dispatch_goes_only_to_agents_orbit_can_start_headless():
    assert dispatch.targets("claude-code") == ["codex"]
    assert dispatch.targets("pi") == ["claude-code", "codex"]
    assert dispatch.targets("codex", hidden=["claude-code"]) == []


def test_no_hook_and_no_tool_server_project_where_orbit_does_not_plug_in(monkeypatch, capsys):
    assert agents.for_hook("pi") is None and agents.for_hook("cursor") is None
    assert agents.for_hook("codex") is not None
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"hook_event_name": "SessionStart", "cwd": "/w", "session_id": "s"})))
    assert hooks.main(["pi"]) == 0 and capsys.readouterr().out == ""
    from orbital_plugin import mcp_server
    server = mcp_server.Server("pi", io.StringIO(), folder="/")
    assert server.adapter is None and server.project is None


def test_install_only_into_an_agent_orbit_plugs_into(capsys):
    assert cli.main(["install", "pi"]) == 2
    known = ", ".join(agents.pluggable_slugs())
    assert f"Orbit cannot be installed in pi (one of: {known})" in capsys.readouterr().out
    assert cli.main(["install", "nobody"]) == 2
    assert "Unknown agent: nobody" in capsys.readouterr().out
    # The packages rendered are the pluggable agents', and nobody else's.
    shapes = {a.install.marketplace for a in agents.pluggable() if a.install.marketplace}
    assert set(package.marketplace_files()) == shapes


# --------------------------------------------------------------------------
# The agents list
# --------------------------------------------------------------------------


def test_the_agents_list_from_the_command(pi_world, monkeypatch, capsys):
    monkeypatch.setattr(agents.get("goose"), "find_command", lambda: "/x/goose")
    # every agent's command is there (whatever the machine running the tests has)
    monkeypatch.setattr(places, "program", lambda a: f"/fake/bin/{a.command}")
    assert cli.main(["agents", "--json"]) == 0
    got = json.loads(capsys.readouterr().out)["agents"]
    assert [e["slug"] for e in got] == ["claude-code", "codex", "pi", "goose"]
    by = {e["slug"]: e for e in got}
    assert by["goose"] == {"slug": "goose", "name": "Goose", "reads": False, "starts": False,
                           "plugs": False, "plugged_in": None, "needs": None, "sessions": None}
    assert by["claude-code"]["sessions"] == 4 and by["pi"]["sessions"] == 1
    assert set(by["codex"]) == {"slug", "name", "reads", "starts", "plugs", "plugged_in",
                                "needs", "sessions"}
    assert cli.main(["agents"]) == 0
    text = capsys.readouterr().out
    assert "Pi: sessions read (1), can be started, Orbit cannot be installed in it" in text
    assert "Goose: sessions not read, Orbit cannot be installed in it" in text
    assert "Codex: sessions read (6), can be started, Orbit not installed yet" in text


def test_the_list_says_can_be_started_only_where_the_launcher_would_start_it(pi_world, monkeypatch,
                                                                           capsys):
    # Codex's module can start it, but on this machine no way to open it is found (no command, no
    # app): the launcher answers ``starts: false`` for it, and so do the list, ``orbit agents``
    # and ``orbit status``, in the words they have for an agent that cannot be started.
    here = {"claude-code", "pi"}
    monkeypatch.setattr(places, "program",
                        lambda a: f"/fake/bin/{a.command}" if a.slug in here else None)
    assert agents.get("codex").starts and places.found(agents.get("codex")) == []
    assert cli.main(["agents", "--json"]) == 0
    by = {e["slug"]: e for e in json.loads(capsys.readouterr().out)["agents"]}
    assert {s: e["starts"] for s, e in by.items()} == {
        s: bool(places.found(agents.get(s))) for s in by} == {
        "claude-code": True, "codex": False, "pi": True}
    assert cli.main(["agents"]) == 0
    text = capsys.readouterr().out
    assert "Codex: sessions read (6), Orbit not installed yet" in text
    assert "Claude Code: sessions read (4), can be started, Orbit not installed yet" in text
    monkeypatch.setattr(install, "on_login_path", lambda: (True, "/x/orbit"))
    assert cli.main(["status", "--json"]) == 0
    got = {e["slug"]: e["starts"] for e in json.loads(capsys.readouterr().out)["agents"]}
    assert got == {"claude-code": True, "codex": False, "pi": True}
    assert cli.main(["status"]) == 0
    assert "Codex: sessions read (6), Orbit not installed yet" in capsys.readouterr().out
    # Found once it is there: a desktop app that opens at the folder is a way too.
    monkeypatch.setattr(type(agents.get("codex")), "desktop_app", lambda self: "/Applications/X.app")
    places.forget()
    assert agent_list.entry(agents.get("codex"))["starts"] is True


def test_the_list_says_what_the_user_must_still_do(world):
    home, _ = world
    codex = agents.get("codex")
    root = os.path.join(home, ".codex")
    package.write(codex, os.path.join(root, "plugins", "cache", "orbit-local", "orbit", "0.0.1"))
    with open(os.path.join(root, "config.toml"), "w") as fh:
        fh.write('[plugins."orbit@orbit-local"]\nenabled = true\n')
    e = agent_list.entry(codex, home=home)
    assert e["plugged_in"] is True and e["needs"] == codex.install.next_step   # hooks not trusted
    with open(os.path.join(root, "config.toml"), "w") as fh:
        fh.write('[plugins."orbit@orbit-local"]\nenabled = false\n')
    e = agent_list.entry(codex, home=home)
    assert e["plugged_in"] is False and "switched off" in e["needs"]
    # Not installed at all: installing is Orbit's step, not the user's.
    assert agent_list.entry(agents.get("claude-code"), home=home)["needs"] is None


# --------------------------------------------------------------------------
# orbit first-run <any name>
# --------------------------------------------------------------------------


@pytest.fixture
def stand_ins(tmp_path, monkeypatch, no_installed_orbit):
    """The pluggable agents' install commands recorded, never run."""
    calls = []
    for a in agents.pluggable():
        monkeypatch.setattr(a, "install_commands",
                            lambda m, _s=a.slug: calls.append(_s) or [])
        monkeypatch.setattr(a, "find_command", lambda: "/usr/bin/true")
    return calls


def test_first_run_in_an_agent_orbit_reads_but_cannot_be_installed_in(pi_world, stand_ins):
    home, _state, atlas = pi_world
    code, facts = firstrun.run("Pi", view=False, now=NOW)
    assert code == 0 and stand_ins == []                   # nothing installed anywhere
    assert facts["agent"] == "pi" and facts["install"] is None and facts["reads"] is True
    assert facts["import"]["created"]                      # imported, scanned, reported
    text = firstrun.render(facts, now=NOW)
    assert "Orbit is not installed inside Pi (Orbit cannot be installed in it)" in text
    assert "Pi's sessions are read" in text
    assert "Agents on this machine Orbit can be installed in. Ask the user once" in text
    assert "- Claude Code: orbit install claude-code" in text
    assert "- Codex: orbit install codex" in text
    assert "- Orbit is installed in" not in text
    newest = facts["newest_other"]
    assert newest["agent"] != "pi"
    assert f"--session {newest['agent']}:{newest['session_id']}" in text and "--for pi" in text


def test_first_run_in_an_agent_orbit_does_not_know(world, stand_ins):
    code, facts = firstrun.run("Some Other Agent", view=False, now=NOW)
    assert code == 0 and stand_ins == [] and facts["known"] is False
    text = firstrun.render(facts, now=NOW)
    assert "Orbit is not installed inside Some Other Agent (Orbit does not know this agent)" in text
    assert "Orbit does not read Some Other Agent's sessions." in text
    assert "- Codex: orbit install codex" in text
    assert "recap --session" in text and "--for" not in text


def test_first_run_matches_the_name_leniently(world, stand_ins):
    for given in ("Claude Code", "claude", "CLAUDE-CODE"):
        stand_ins.clear()
        _code, facts = firstrun.run(given, view=False, now=NOW)
        assert facts["agent"] == "claude-code" and stand_ins == ["claude-code"], given


def test_first_run_names_the_program_where_the_installer_put_it(world, stand_ins, tmp_path,
                                                                monkeypatch):
    prog = tmp_path / "bin" / "orbit"
    prog.parent.mkdir()
    prog.write_text("#!/bin/sh\n")
    monkeypatch.setattr(install, "installed", lambda: str(prog))
    _code, facts = firstrun.run("pi", view=False, now=NOW)
    text = firstrun.render(facts, now=NOW)
    assert f"- Codex: {prog} install codex" in text and f"{prog} recap --session" in text


def test_first_run_opens_the_front_door(world, stand_ins, monkeypatch):
    opened = []
    from orbital_plugin import launcher
    monkeypatch.setattr(launcher, "available", lambda: False)       # no launcher here: the dashboard
    monkeypatch.setattr(firstrun, "open_dashboard", lambda: opened.append(1) or True)
    _code, facts = firstrun.run("pi", view=True, now=NOW)
    assert opened == [1] and facts["dashboard"] is True
    assert "The dashboard is opening" in firstrun.render(facts, now=NOW)
