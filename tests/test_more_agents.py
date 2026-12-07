# SPDX-License-Identifier: GPL-3.0-or-later
"""Every agent installed on the owner's machine is known, and every one with
a command line (or an app that opens on a folder) can be started from the
launcher: its own interactive screen opened in the folder, nothing typed.
No reader, no plug-in side, and never offered a session to continue unless
the session can reach it (landed there, or Orbit plugged in).

Found: by its command (in a scratch path) or its app (in a scratch
Applications folder); started: the exact bare command; named nowhere but in
its own module."""

from __future__ import annotations

import ast
import os
import re
import time

import pytest

from orbital_plugin.core import agents, hostos, places
from orbital_plugin.core.agents import antigravity, base
from orbital_plugin.dashboard import start as start_mod
from test_feed import LOOSE_CC, LOOSE_CX, MACOS, feed_world  # noqa: F401  (the fixture)

# Each adapter's own ``find_command``, taken before the autouse fixture
# (conftest ``no_agent_commands``) replaces them.
_OWN_FIND = {a.slug: type(a).find_command for a in agents.ALL}

# (slug, module, the command line names it is found by, the exact start argv)
COMMAND_LINES = [
    ("pi", "pi", ("pi",), ("pi",)),
    ("kimi-code", "kimi_code", ("kimi",), ("kimi",)),
    ("cursor", "cursor", ("agent",), ("agent",)),
    ("antigravity", "antigravity", ("agy",), ("agy",)),
    ("cline", "cline", ("cline",), ("cline",)),
    ("codebuddy", "codebuddy", ("codebuddy",), ("codebuddy",)),
    ("gemini-cli", "gemini_cli", ("gemini",), ("gemini",)),
    ("copilot-cli", "copilot_cli", ("copilot",), ("copilot",)),
    ("opencode", "opencode", ("opencode",), ("opencode",)),
    ("kilo-code", "kilo_code", ("kilo", "kilocode"), ("kilo",)),
    ("openclaw", "openclaw", ("openclaw",), ("openclaw", "tui")),
    ("hermes", "hermes", ("hermes",), ("hermes",)),
    ("doubao", "doubao", ("doubao",), ("doubao",)),
]
# (slug, module, bundle, whether it opens on the folder: else only the app itself)
APPS = [
    ("codebuddy-cn", "codebuddy_cn", "CodeBuddy CN.app", True),
    ("workbuddy", "workbuddy", "WorkBuddy.app", False),
    ("qwenwork", "qwenwork", "QwenWorkCN.app", False),
    ("doubao-work", "doubao_work", "DoubaoWork.app", False),
    ("grok-bot", "grok_bot", "Grok Bot.app", False),
]
NEW = [row[:2] for row in COMMAND_LINES[8:]] + [row[:2] for row in APPS]
# The apps whose sessions are read (by a reader of their own module's).
READ_APPS = ("workbuddy",)
# The command lines that reopen a session of their own (their sessions are read).
REOPENS = ("pi", "kimi-code", "cursor", "antigravity", "opencode", "kilo-code", "hermes")
# The command lines that take a typed first message, and what follows the
# command for "hello": the form each one's run proved
# (docs/evidence/send-probe/REPORT.md §3).
FIRST_MESSAGE = {"pi": ("hello",), "opencode": ("--prompt", "hello"),
                 "kilo-code": ("--prompt", "hello")}


@pytest.fixture
def scratch_machine(tmp_path, monkeypatch):
    """A machine with nothing installed: an empty path, no usual command
    folders, an empty Applications folder; each adapter's own lookup."""
    bin_dir, apps = tmp_path / "bin", tmp_path / "Applications"
    bin_dir.mkdir()
    apps.mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(base, "COMMAND_DIRS", ())
    monkeypatch.setattr(base, "APP_DIRS", (str(apps),))
    # the app manifests' own install places, and Antigravity's app
    monkeypatch.setattr(base, "_auto_detect_candidates", lambda raw: [])
    monkeypatch.setattr(antigravity, "APP_PATHS", ())
    for a in agents.ALL:
        monkeypatch.setattr(type(a), "find_command", _OWN_FIND[a.slug])
    return bin_dir, apps


def _exe(folder, name):
    p = folder / name
    p.write_text("#!/bin/sh\n")
    p.chmod(0o755)
    return str(p)


@pytest.mark.parametrize("slug,module,names,argv", COMMAND_LINES)
def test_found_when_its_command_is_there(scratch_machine, tmp_path, slug, module, names, argv):
    bin_dir, _apps = scratch_machine
    a = agents.get(slug)
    home = str(tmp_path / "home")
    assert not a.installed(home) and a.find_command() is None
    for name in names:                        # each name it is installed under
        path = _exe(bin_dir, name)
        assert a.installed(home) and a.find_command() == path
        assert a.slug in {x.slug for x in agents.found(home)}
        os.remove(path)
    assert a.slug not in {x.slug for x in agents.found(home)}


@pytest.mark.parametrize("slug,module,names,argv", COMMAND_LINES)
def test_started_bare_with_nothing_typed(slug, module, names, argv):
    a = agents.get(slug)
    assert a.starts and a.takes_message is (slug in FIRST_MESSAGE) and a.command == argv[0]
    assert a.interactive_command() == agents.Launch(argv, False)
    assert a.open_command(None) == agents.Launch(argv, False)
    # a message only where proven, as proven; elsewhere refused, never
    # dropped; a session of its own reopened only by its own resume
    # (tests/test_reopen.py), never with a message
    if slug in FIRST_MESSAGE:
        assert a.open_command("hello") == agents.Launch((*argv, *FIRST_MESSAGE[slug]), False)
    else:
        assert a.open_command("hello") is None
    assert a.open_command("hello", session="x") is None
    assert (a.open_command(None, session="x") is None) is (slug not in REOPENS)
    # nothing to continue in it, and nothing else of Orbit's
    assert not a.receives and not a.plugs and a.headless_command("x") is None
    assert a.capabilities()["start"] and not a.capabilities()["continue_into"]


@pytest.mark.parametrize("slug,module,bundle,at_folder", APPS)
def test_an_app_is_found_by_its_bundle(scratch_machine, tmp_path, slug, module, bundle, at_folder):
    _bin, apps = scratch_machine
    a = agents.get(slug)
    home = str(tmp_path / "home")
    assert a.command is None and not a.installed(home)
    (apps / bundle).mkdir()
    assert a.installed(home) and a.find_command() == str(apps / bundle)
    # every app found starts (no skip list): on the folder, or only as itself
    assert a.starts and a.opens_in_app is at_folder and a.app_only is not at_folder
    assert a.app_opens == (agents.APP_AT_FOLDER if at_folder else agents.APP_ONLY)
    assert a.interactive_command() is None and not a.receives and not a.plugs
    assert a.reads is (slug in READ_APPS)
    assert not a.starts_in_terminal and not a.app_sessions and not a.reopens
    # an app that opens on a folder takes the folder itself; the others have no link
    assert a.app_link("/w/x") == ("/w/x" if at_folder else None)
    assert [d.label for d in a.desktop_apps()] == [a.name]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(type(a), "desktop_app", lambda self: str(apps / bundle))
        places.forget()
        assert places.found(a) == [hostos.APP] and places.choose(a, sessions=[]) == hostos.APP
        assert places.app_name(a) == bundle[:-4]


def test_an_app_bundle_is_never_a_terminal_s_program(scratch_machine):
    _bin, apps = scratch_machine
    (apps / "Antigravity.app").mkdir()
    ag = agents.get("antigravity")
    # its module finds the app when the command line is not there (so it is
    # found), and the terminal place is not offered for it
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(type(ag), "find_command", lambda self: str(apps / "Antigravity.app"))
        places.forget()
        assert places.program(ag) is None and places.found(ag) == []


def test_codebuddy_cn_opens_its_app_on_the_folder(scratch_machine):
    _bin, apps = scratch_machine
    (apps / "CodeBuddy CN.app").mkdir()
    a = agents.get("codebuddy-cn")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(type(a), "desktop_app", lambda self: str(apps / "CodeBuddy CN.app"))
        places.forget()
        assert places.found(a) == [hostos.APP]
        assert places.choose(a, sessions=[]) == hostos.APP


def _string_constants(path: str) -> list[str]:
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    docs = {id(n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
            and isinstance(n.value.value, str)}
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def test_each_new_agent_is_named_only_in_its_own_module():
    """Outside core/agents the general guard holds (tests/test_agents.py);
    inside it, no other module's code names a new agent (its slug, name or
    command), the registry's list of module names and the agent's own
    reader module (``reader_module``) aside. Another agent's own name is
    taken out first ("CodeBuddy CN" is not "CodeBuddy")."""
    folder = os.path.dirname(base.__file__)
    by_module = {}
    for a in agents.ALL:
        by_module.setdefault(type(a).__module__.rsplit(".", 1)[-1], []).append(a)
    for slug, module in NEW:
        a = agents.get(slug)
        assert type(a).__module__.rsplit(".", 1)[-1] == module
        words = [w for w in (a.slug, a.name, a.command) if w]
        rx = re.compile("|".join(rf"(?<![A-Za-z0-9_]){re.escape(w)}(?![A-Za-z0-9_])" for w in words))
        for name in sorted(os.listdir(folder)):
            other = name[:-3]
            reader = (a.reader_module or "").rsplit(".", 1)[-1]
            if not name.endswith(".py") or other in (module, reader, "__init__"):
                continue
            own = [w for x in by_module.get(other, [])
                   for w in (x.name, x.slug, x.command, getattr(x, "bundle_id", None),
                             getattr(x, "bundle", None)) if w]
            for text in _string_constants(os.path.join(folder, name)):
                for w in sorted(own, key=len, reverse=True):
                    text = text.replace(w, "")
                assert not rx.search(text), (slug, name, text[:60])


# --------------------------------------------------------------------------
# The launcher: the picker's agents, in the order the person uses them, and
# never a session continued where it cannot reach
# --------------------------------------------------------------------------


def test_the_launcher_lists_them_used_first_and_never_offers_a_session(feed_world, monkeypatch):
    c, _home, _pid, _proj, loose, state = feed_world
    monkeypatch.setattr(hostos, "_current", MACOS)
    monkeypatch.setattr(start_mod.shutil, "which", lambda cmd: f"/fake/bin/{cmd}")
    oc, kilo = agents.get("opencode"), agents.get("kilo-code")
    monkeypatch.setattr(type(oc), "find_command", lambda self: "/fake/bin/opencode")
    monkeypatch.setattr(type(kilo), "find_command", lambda self: "/fake/bin/kilo")
    # Orbit opened OpenCode a moment ago: it is the one the person used last
    places.note_launch(state, agent="opencode", folder=loose, place=hostos.CLI, picked=False,
                       at=time.time())
    got = c.get("/api/plugin/launcher/agents")["agents"]
    # used first (OpenCode's launch, then Codex's and Claude Code's newest
    # sessions), then the rest in the registry's order
    assert [a["slug"] for a in got] == ["opencode", "codex", "claude-code", "kilo-code"]
    by = {a["slug"]: a for a in got}
    assert by["opencode"]["starts"] and by["opencode"]["places"] == [hostos.CLI]
    assert by["opencode"]["receives"] is False and by["kilo-code"]["receives"] is False
    assert by["codex"]["receives"] is True and by["claude-code"]["receives"] is True
    url = "/api/plugin/launcher/start"
    # a new session: the bare command in the folder, nothing sent
    status, body, _ = c.call("POST", url, {"agent": "opencode", "folder": loose, "dry_run": True})
    assert status == 200 and body["how"] == "start" and body["sent"] is None
    assert body["argv"] == ["/fake/bin/opencode"]
    assert body["script"].rstrip().endswith("exec /fake/bin/opencode")
    # a session is never continued in it: refused, nothing opened
    for ref in (f"claude-code:{LOOSE_CC}", f"codex:{LOOSE_CX}"):
        status, body, _ = c.call("POST", url, {"agent": "opencode", "folder": loose,
                                               "session": ref, "dry_run": True})
        assert status == 409 and "cannot continue" in body["detail"]


def test_codebuddy_cn_from_the_launcher_opens_the_app_on_the_folder(feed_world, monkeypatch):
    c, _home, _pid, _proj, loose, _state = feed_world
    monkeypatch.setattr(hostos, "_current", MACOS)
    cb = agents.get("codebuddy-cn")
    app = "/Applications/CodeBuddy CN.app"
    monkeypatch.setattr(type(cb), "find_command", lambda self: app)
    monkeypatch.setattr(type(cb), "desktop_app", lambda self: app)
    by = {a["slug"]: a for a in c.get("/api/plugin/launcher/agents")["agents"]}
    assert by["codebuddy-cn"]["places"] == [hostos.APP] and by["codebuddy-cn"]["place"] == hostos.APP
    assert by["codebuddy-cn"]["receives"] is False
    opened = []
    monkeypatch.setattr(MACOS, "open_link", lambda url, app=None, run=None: opened.append((url, app)))
    status, body, _ = c.call("POST", "/api/plugin/launcher/start",
                             {"agent": "codebuddy-cn", "folder": loose, "dry_run": True})
    assert status == 200 and body["place"] == hostos.APP and body["link"] == loose
    assert opened == [] and not body["launched"]
    status, body, _ = c.call("POST", "/api/plugin/launcher/start",
                             {"agent": "codebuddy-cn", "folder": loose})
    # ``open -a <app> <folder>``: the folder handed to the app, nothing typed
    assert status == 200 and body["launched"] and opened == [(loose, app)]


@pytest.mark.parametrize("slug,module,bundle,at_folder", [x for x in APPS if not x[3]])
def test_an_app_with_no_way_to_a_folder_has_a_line_that_opens_the_app(feed_world, monkeypatch, slug,
                                                                       module, bundle, at_folder):
    """No skip list: an agent that is only its app, which nothing opens at a
    folder, has its line; the line opens the app itself (``open -a``),
    nothing handed to it, and says so (``app.opens`` "only"). Never a
    message, never a continue."""
    c, _home, _pid, _proj, loose, _state = feed_world
    monkeypatch.setattr(hostos, "_current", MACOS)
    a = agents.get(slug)
    app = f"/Applications/{bundle}"
    monkeypatch.setattr(type(a), "find_command", lambda self: app)
    monkeypatch.setattr(type(a), "desktop_app", lambda self: app)
    monkeypatch.setattr(MACOS, "app_icon", lambda app, px, run=None: None)
    places.forget()
    by = {x["slug"]: x for x in c.get("/api/plugin/launcher/agents")["agents"]}
    assert by[slug]["starts"] and by[slug]["places"] == [hostos.APP] and by[slug]["place"] == hostos.APP
    assert by[slug]["app"] == {"name": bundle[:-4], "opens": "only", "sessions": False}
    assert by[slug]["receives"] is False
    # after the agents the person uses (the registry's order puts it last)
    order = [x["slug"] for x in c.get("/api/plugin/launcher/agents")["agents"]]
    assert order.index(slug) > order.index("claude-code") and order.index(slug) > order.index("codex")
    opened, links = [], []
    monkeypatch.setattr(MACOS, "open_app", lambda app, run=None: opened.append(app))
    monkeypatch.setattr(MACOS, "open_link", lambda url, app=None, run=None: links.append(url))
    url = "/api/plugin/launcher/start"
    status, body, _ = c.call("POST", url, {"agent": slug, "folder": loose, "dry_run": True})
    assert status == 200 and body["place"] == hostos.APP and body["link"] is None
    assert body["opens"] == "only" and not body["launched"] and opened == []
    status, body, _ = c.call("POST", url, {"agent": slug, "folder": loose})
    assert status == 200 and body["launched"] and body["opens"] == "only" and body["sent"] is None
    assert opened == [app] and links == []
    # never a terminal place (asked for, the one place it has), never a continue
    status, body, _ = c.call("POST", url, {"agent": slug, "folder": loose, "place": hostos.CLI})
    assert status == 200 and body["place"] == hostos.APP and opened == [app, app]
    status, body, _ = c.call("POST", url, {"agent": slug, "folder": loose,
                                           "session": f"claude-code:{LOOSE_CC}"})
    assert status == 409 and "cannot continue" in body["detail"] and opened == [app, app]


def test_open_app_is_open_a_with_nothing_handed_to_it(monkeypatch):
    ran = []

    def run(argv, **kw):
        ran.append((argv, sorted(kw["env"]) == sorted(MACOS.launch_env())))
        return type("Done", (), {"returncode": 0})()
    MACOS.open_app("/Applications/WorkBuddy.app", run=run)
    assert ran == [(["open", "-a", "/Applications/WorkBuddy.app"], True)]
    with pytest.raises(hostos.AppDidNotOpen):
        MACOS.open_app("/Applications/WorkBuddy.app", run=lambda argv, **kw: type("D", (), {"returncode": 1})())
