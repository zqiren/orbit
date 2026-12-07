# SPDX-License-Identifier: GPL-3.0-or-later
"""The launcher's one quiet line and the agents it offers (2026-11-27).

* Every refusal of the three start routes says what kind it is (``kind``)
  beside its status and its words, which stay as they were: the panel
  chooses its own words from the kind, never from the host's English.
* The agents list read with ``fresh`` looks again at what is on the machine
  (which agents are found and where, room left); the plain read answers at
  once from what is known. A start refused because the agent cannot be
  started drops what was kept about that agent, so the next read no longer
  offers it. A program or an app kept as found that is gone from the disk is
  not offered.
* The page has a line for every kind the launcher can meet.

Invented sessions only; nothing is opened and no agent is started."""

from __future__ import annotations

import ast
import os
import re
import stat

import pytest

from orbital_plugin.core import handover, hostos, live, places
from orbital_plugin.dashboard import context
from orbital_plugin.setup.store import FileRoute
from orbital_plugin.core import paths
from test_feed import LOOSE_CC, LOOSE_CX, MACOS, PROJ_CC, feed_world  # noqa: F401  (fixtures)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO, "src", "orbital_plugin")


def _which(present: set[str]):
    """A ``shutil.which`` stand-in: the commands in ``present`` (changed in
    place by a test) are found, under /fake/bin."""
    return lambda cmd, path=None: f"/fake/bin/{cmd}" if cmd in present else None


def _call(c, path, body):
    status, answer, _ = c.call("POST", path, body)
    assert isinstance(answer, dict), answer
    return status, answer.get("detail"), answer.get("kind")


# --------------------------------------------------------------------------
# A refusal says what kind it is
# --------------------------------------------------------------------------


def test_each_refusal_of_the_start_routes_says_its_kind_beside_its_words(feed_world, monkeypatch):
    c, _home, pid, proj, loose, _state = feed_world
    monkeypatch.setattr(hostos, "_current", MACOS)
    opened = []
    monkeypatch.setattr(MACOS, "open_terminal", lambda *a, **k: opened.append(a))
    monkeypatch.setattr(MACOS, "open_link", lambda *a, **k: opened.append(a))
    monkeypatch.setattr(MACOS, "open_app", lambda *a, **k: opened.append(a))
    present: set[str] = set()
    monkeypatch.setattr("shutil.which", _which(present))
    new, here, project = "/api/plugin/launcher/new", "/api/plugin/launcher/start", \
        f"/api/plugin/projects/{pid}/start"

    # the agent is not installed: a new session, a continue
    assert _call(c, new, {"agent": "codex"}) == (
        409, "Codex is not installed on this computer", "not_installed")
    assert _call(c, here, {"agent": "codex", "folder": loose, "session": f"codex:{LOOSE_CX}"}) == (
        409, "Codex is not installed on this computer", "not_installed")
    present |= {"codex", "claude"}
    # an agent Orbit does not know, one hidden in setup, one that never starts
    assert _call(c, new, {"agent": "nobody"}) == (400, "unknown agent", "unknown_agent")
    assert _call(c, new, {"agent": "goose"}) == (400, "this agent cannot be started", "cannot_start")
    # a request the page never sends
    assert _call(c, new, {"agent": "codex", "place": "moon"}) == (400, "unknown place", "bad_request")
    assert _call(c, here, {"agent": "codex", "folder": "rel"})[1:] == (
        "folder must be an absolute path", "bad_request")
    # a project gone from setup; a session that is not in this place
    assert _call(c, "/api/plugin/projects/nope/start", {"agent": "codex"}) == (
        404, "Project not found", "project_gone")
    assert _call(c, project, {"agent": "codex", "session": "codex:nope"}) == (
        404, "no such session in this project", "session_gone")
    assert _call(c, here, {"agent": "codex", "folder": loose, "session": f"claude-code:{PROJ_CC}"}) == (
        404, "no such session in this folder", "session_gone")
    assert _call(c, here, {"agent": "codex", "folder": os.path.join(loose, "docs")}) == (
        404, "no session Orbit read ran in this folder", "folder_unknown")
    # the terminal does not open; no terminal is built here
    def fail(*_a, **_k):
        raise hostos.TerminalDidNotOpen("no")
    monkeypatch.setattr(MACOS, "open_terminal", fail)
    assert _call(c, new, {"agent": "codex", "place": "cli"}) == (
        500, "Terminal did not open", "terminal_failed")
    monkeypatch.setattr(hostos, "_current", hostos.for_platform("linux"))
    assert _call(c, project, {"agent": "codex"}) == (501, handover.NOT_BUILT, "not_built")
    monkeypatch.setattr(hostos, "_current", MACOS)
    # landing another agent's session fails
    from orbital_plugin.core import agents
    cx = agents.get("codex")

    def no_landing(*_a, **_k):
        raise RuntimeError("no answer")
    monkeypatch.setattr(type(cx), "land_short_session", no_landing)
    monkeypatch.setattr(MACOS, "open_terminal", lambda *a, **k: opened.append(a))
    assert _call(c, here, {"agent": "codex", "folder": loose, "session": f"claude-code:{LOOSE_CC}"}) == (
        502, "Codex could not take the session: no answer", "land_failed")
    # the folder gone: a project's, a folder in no project
    os.rename(proj, proj + "-gone")
    assert _call(c, project, {"agent": "codex"}) == (404, "the project folder does not exist", "folder_gone")
    os.rename(loose, loose + "-gone")
    assert _call(c, here, {"agent": "codex", "folder": loose}) == (404, "the folder does not exist", "folder_gone")
    os.rename(loose + "-gone", loose)
    # hidden in setup (its words stay "unknown agent")
    monkeypatch.setattr(context, "REGISTRY_SECONDS", 0.0)
    FileRoute(paths.app_data_dir()).set_hidden_agents(["codex"])
    assert _call(c, new, {"agent": "codex"}) == (400, "unknown agent", "hidden")
    assert opened == []


def test_while_the_first_read_runs_a_continue_is_refused_as_reading(feed_world, monkeypatch):
    """Before the first read is done the panel shows the index's rows; a
    continue of one is refused with the words it had, as ``reading``, not
    as a session that is gone."""
    c, _home, pid, _proj, loose, _state = feed_world
    monkeypatch.setattr("shutil.which", _which({"codex", "claude"}))
    monkeypatch.setattr(live.LiveHistory, "ready", lambda self: False)
    assert _call(c, f"/api/plugin/projects/{pid}/start",
                 {"agent": "claude-code", "session": f"claude-code:{PROJ_CC}", "dry_run": True}) == (
        404, "no such session in this project", "reading")
    assert _call(c, "/api/plugin/launcher/start", {"agent": "codex", "folder": loose, "dry_run": True}) == (
        503, "Orbit is still reading the sessions", "reading")


# Every refusal the start routes can make, by kind. The launcher's page has a
# line for each it can meet (``LAUNCHER``); the rest only the dashboard's Start
# box can cause (a message, a level, files), or a page that sends what the
# launcher's never does, and get the page's plain line.
LAUNCHER = {"not_installed", "cannot_open", "cannot_reopen", "cannot_take", "cannot_continue",
            "needs_words", "session_file_gone", "land_failed", "not_built", "terminal_failed",
            "project_gone", "folder_gone", "folder_unknown", "session_gone", "reading",
            "unknown_agent", "hidden", "cannot_start",
            "opens_bare"}         # since the text area sends a task (docs/architecture.md §35)
START_BOX = {"bad_request"}


def _kinds_raised(path: str, name: str) -> list[tuple[int, str | None]]:
    """``(line, kind)`` of every ``name(...)`` call in ``path``'s code."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == name:
            kind = next((k.value for k in node.keywords if k.arg == "kind"), None)
            out.append((node.lineno, kind.value if isinstance(kind, ast.Constant) else
                        ("<expr>" if kind is not None else None)))
    return out


def test_every_refusal_on_the_way_to_a_start_has_a_kind():
    """Each refusal raised in the launch (core/handover.py) and in the start
    routes' own checks (dashboard/start.py) names its kind, one of the known
    ones; none is left to the page's plain line by omission."""
    for rel, name in (("core/handover.py", "Refused"), ("dashboard/start.py", "HTTPError")):
        got = _kinds_raised(os.path.join(SRC, rel), name)
        assert got, rel
        for line, kind in got:
            if kind == "<expr>":
                continue            # passed on from a Refused (start.py's except)
            assert kind in LAUNCHER | START_BOX, (rel, line, kind)
    assert set(handover.KINDS) == LAUNCHER | START_BOX


def test_the_page_has_a_line_for_every_kind_the_launcher_meets():
    with open(os.path.join(REPO, "web", "src", "launcher", "logic.ts"), encoding="utf-8") as fh:
        logic = fh.read()
    with open(os.path.join(REPO, "web", "src", "launcher", "strings.ts"), encoding="utf-8") as fh:
        strings = fh.read()
    listed = re.search(r"export const REFUSALS = \[([^\]]*)\]", logic)
    assert listed, "logic.ts lists the kinds it has words for"
    assert set(re.findall(r"'([a-z_]+)'", listed.group(1))) == LAUNCHER
    for kind in [*LAUNCHER, "other"]:
        # (an English line with an apostrophe is in double quotes)
        assert re.search(rf"""'launcher\.no\.{kind}': \{{ zh: '[^']+', en: (?:'[^']+'|"[^"]+") \}}""", strings), kind
    assert "'launcher.away': { zh: 'Orbit 正在重新启动…', en: 'Orbit is starting again…' }" in strings


# --------------------------------------------------------------------------
# The agents offered are true when the panel opens
# --------------------------------------------------------------------------


def _starts(c, fresh=False) -> dict[str, bool]:
    got = c.get("/api/plugin/launcher/agents" + ("?fresh=1" if fresh else ""))["agents"]
    return {a["slug"]: a["starts"] for a in got}


def test_a_fresh_read_finds_an_agent_installed_or_removed_since(feed_world, monkeypatch):
    """The plain read answers from what is known; the fresh one looks again:
    an agent removed a minute ago is no longer offered, one installed a
    minute ago is (even one Orbit had never found before)."""
    import shutil

    from orbital_plugin.core import agents
    c, *_rest = feed_world
    present = {"codex", "claude"}
    monkeypatch.setattr("shutil.which", _which(present))
    oc = agents.get("opencode")
    monkeypatch.setattr(type(oc), "find_command", lambda self: shutil.which(self.command))
    assert _starts(c) == {"codex": True, "claude-code": True}
    present.discard("codex")
    assert _starts(c) == {"codex": True, "claude-code": True}     # what is known, at once
    assert _starts(c, fresh=True) == {"codex": False, "claude-code": True}
    assert _starts(c) == {"codex": False, "claude-code": True}    # and that is what is known now
    present |= {"codex", "opencode"}                               # opencode: never found before
    assert _starts(c, fresh=True) == {"codex": True, "claude-code": True, "opencode": True}


def test_fresh_reads_at_the_same_moment_look_once(feed_world, monkeypatch):
    import threading
    c, *_rest = feed_world
    monkeypatch.setattr("shutil.which", _which({"codex", "claude"}))
    looked = []
    real = places.forget_found

    def counted(*a, **k):
        looked.append(1)
        return real(*a, **k)
    monkeypatch.setattr(places, "forget_found", counted)
    go = threading.Barrier(6)
    out = []

    def one():
        go.wait()
        out.append(_starts(c, fresh=True))
    ts = [threading.Thread(target=one) for _ in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(out) == 6 and all(o == out[0] for o in out)
    assert 1 <= len(looked) < 6


def test_a_start_refused_as_not_installed_drops_what_was_kept_of_that_agent(feed_world, monkeypatch):
    c, *_rest = feed_world
    monkeypatch.setattr(hostos, "_current", MACOS)
    monkeypatch.setattr(MACOS, "open_terminal", lambda *a, **k: None)
    present = {"codex", "claude"}
    monkeypatch.setattr("shutil.which", _which(present))
    assert _starts(c)["codex"] is True
    present.discard("codex")
    assert _call(c, "/api/plugin/launcher/new", {"agent": "codex", "dry_run": True})[2] == "not_installed"
    assert _starts(c) == {"codex": False, "claude-code": True}


def test_a_program_or_an_app_kept_as_found_but_gone_from_the_disk_is_not_offered(tmp_path, monkeypatch):
    """What is kept as installed (``places.FOUND_SECONDS``) is looked at
    again when its file is gone: a program removed is not started in a
    terminal that would run nothing, an app removed is not offered."""
    from orbital_plugin.core import agents
    a = agents.get("codex")
    prog = tmp_path / "bin" / "codex"
    prog.parent.mkdir()
    prog.write_text("#!/bin/sh\n")
    prog.chmod(prog.stat().st_mode | stat.S_IXUSR)
    app = tmp_path / "Applications" / "ChatGPT.app"
    app.mkdir(parents=True)
    monkeypatch.setattr("shutil.which", lambda cmd, path=None: str(prog) if cmd == "codex" and prog.exists() else None)
    monkeypatch.setattr(type(a), "desktop_app", lambda self: str(app) if app.exists() else None)
    assert places.found(a) == [hostos.CLI, hostos.APP]
    prog.unlink()
    assert places.found(a) == [hostos.APP]
    app.rmdir()
    assert places.found(a) == []
    with pytest.raises(handover.Refused) as got:
        handover.launch(handover.Bundle(origin=handover.START), a, folder=str(tmp_path),
                        state=str(tmp_path / "state"), dry=True)
    assert (got.value.status, got.value.kind) == (409, "not_installed")
