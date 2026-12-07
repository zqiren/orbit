# SPDX-License-Identifier: GPL-3.0-or-later
"""Day one: what a new user gets from the first paste on, with invented
sessions only.

* continue and search in a folder that is in no project (reading only:
  nothing written to the registry or into the folder);
* ``orbital setup --defaults``: the setup page's default import, no window;
* ``orbit init``: this folder made a project, by the same import;
* ``orbital install``, ``orbital status`` and ``orbital first-run``, against
  stand-ins for the agents' own commands;
* Codex's hook trust, by Codex's own hash.
"""

from __future__ import annotations

import io
import json
import os
import sys

import pytest

from agent_side import event, make_project, register, run_hook
from conftest import NOW, snapshot
from orbital_plugin import cli, firstrun, hooks, mcp_server
from orbital_plugin.core import agents, events, install, paths, route
from orbital_plugin.core.agents import Launch, package
from orbital_plugin.core.agents.codex import hook_trust_hash

from test_recap import claude_session, proj  # noqa: F401  (the fixture)


def _context(out) -> str:
    return out["hookSpecificOutput"]["additionalContext"]


def _registry() -> str:
    return os.path.join(paths.app_data_dir(), "projects.json")


# --------------------------------------------------------------------------
# 1. Continue and search with no project
# --------------------------------------------------------------------------


@pytest.mark.parametrize("slug,init", [("claude-code", "/orbit:init"),
                                       ("codex", "$orbit:init")])
def test_the_bare_word_continues_in_a_folder_in_no_project(proj, slug, init):  # noqa: F811
    home, folder, f = proj
    before = snapshot(folder)
    out = run_hook(slug, event("prompt", folder, prompt="continue", session_id="new-1",
                               transcript_path=os.path.join(home, "none-yet.jsonl")))
    ctx = _context(out)
    assert "You are continuing a" in ctx and "from this folder" in ctx
    assert "Conversation so far" in ctx
    assert out["systemMessage"].startswith("Continuing · ")
    assert out["systemMessage"].endswith(f" · not an Orbit project yet · {init}")
    # Chinese: the notice's tail in Chinese.
    out = run_hook(slug, event("prompt", folder, prompt="继续", session_id="new-2",
                               transcript_path=os.path.join(home, "none-yet.jsonl")))
    assert out["systemMessage"].endswith(f" · 还不是 Orbit 项目 · {init}")
    ev = [e for e in events.read() if e["event"] == "continue"]
    assert len(ev) == 2 and all(e["project"] is False and e["workspace"] == folder for e in ev)
    # Nothing in the registry, nothing in the folder.
    assert not os.path.exists(_registry())
    assert snapshot(folder) == before


def test_no_load_and_no_record_step_in_a_folder_in_no_project(proj):  # noqa: F811
    home, folder, f = proj
    for slug, nothing in (("claude-code", ""), ("codex", {})):
        assert run_hook(slug, event("start", folder, session_id="s-1")) == nothing
        assert run_hook(slug, event("stop", folder, session_id="s-1",
                                    transcript_path=f["own"])) == nothing
        assert run_hook(slug, event("prompt", folder, prompt="fix the parser",
                                    transcript_path=f["own"])) == nothing
    assert [e["event"] for e in events.read()] == []
    assert not os.path.exists(os.path.join(paths.state_dir(), "pending"))
    # The start is noted in the plugin's own state (the tool server's
    # session), and nowhere else.
    assert route.last_session_start("codex", folder) == "s-1"
    assert not os.path.exists(_registry())


def test_other_messages_outside_a_project_cost_no_folder_lookup(proj, monkeypatch):  # noqa: F811
    home, folder, f = proj

    def boom(*_a, **_k):
        raise AssertionError("worked out a stand-in for an ordinary message")
    monkeypatch.setattr(route, "folder_only", boom)
    for prompt in ("fix the parser", "continue with the tests", "go on"):
        assert run_hook("codex", event("prompt", folder, prompt=prompt)) == {}


def test_container_temporary_and_silenced_folders_still_get_nothing(proj, tmp_path):  # noqa: F811
    home, folder, f = proj
    from orbital_plugin.core import settings
    desktop = os.path.join(home, "Desktop")
    os.makedirs(desktop, exist_ok=True)
    assert route.folder_only(home) is None and route.folder_only(desktop) is None
    assert route.folder_only("/tmp") is None
    doctor = os.path.join(paths.state_dir(), "doctor", "x")
    assert route.folder_only(doctor) is None
    settings.set_route(folder, None)
    assert route.folder_only(folder) is None
    assert run_hook("claude-code", event("prompt", folder, prompt="continue",
                                         transcript_path=os.path.join(home, "no.jsonl"))) == ""
    settings.remove_route(folder)
    loose = route.folder_only(folder)
    assert loose.workspace == folder and loose.is_project is False and loose.name == "proj"


def test_the_tool_server_in_a_folder_in_no_project(proj):  # noqa: F811
    home, folder, f = proj
    from test_mcp import Wire
    w = Wire("codex", folder)
    assert [t["name"] for t in w.call("tools/list")["result"]["tools"]] == ["search", "continue"]
    got = w.call("tools/call", {"name": "continue", "arguments": {}})["result"]
    text = got["content"][0]["text"]
    assert got["isError"] is False
    assert text.splitlines()[0].endswith(" · not an Orbit project yet · $orbit:init")
    assert "Conversation so far" in text
    listed = w.call("tools/call", {"name": "continue", "arguments": {"list": True}})["result"]
    assert listed["content"][0]["text"].startswith("This folder · proj")
    assert all(e.get("project") is False for e in events.read())
    assert not os.path.exists(_registry())


def test_a_project_folder_is_unchanged_by_the_stand_in(proj):  # noqa: F811
    home, folder, f = proj
    register([("Proj", folder)])
    out = run_hook("codex", event("prompt", folder, prompt="continue",
                                  transcript_path=os.path.join(home, "none.jsonl")))
    assert "not an Orbit project" not in out["systemMessage"]
    assert "project" not in [e for e in events.read() if e["event"] == "continue"][-1]


# --------------------------------------------------------------------------
# 2. Setup without the window, 3. init
# --------------------------------------------------------------------------


def _work_snapshot(home):
    return snapshot(os.path.join(home, "work"))


def test_setup_defaults_imports_what_the_page_ticks(world, capsys):
    home, state = world
    from orbital_plugin.core.live import LiveHistory
    from orbital_plugin.setup import routes, store
    before = _work_snapshot(home)
    # What the page offers and ticks, worked out the page's way.
    live = LiveHistory()
    live.start()
    assert live.wait(30)
    _ready, rows = routes.candidates(live, store.choose_route())
    ticked = routes.ticked_by_default(rows)
    assert sorted(os.path.basename(p) for p in ticked) == ["atlas", "鲸鱼笔记"]   # sketch: minor

    assert cli.main(["setup", "--defaults", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert sorted(result["folders"]) == sorted(ticked)
    assert sorted(c["name"] for c in result["created"]) == ["atlas", "鲸鱼笔记"]
    registry = json.load(open(_registry()))
    assert all(e["deferred_seed"] is True and e["imported"] is True for e in registry.values())
    settings = json.load(open(os.path.join(paths.app_data_dir(), "settings.json")))
    assert settings == {"setup_api_key_skipped": True}
    from orbital_plugin.setup import has_marker
    assert has_marker()
    # Nothing inside the user's folders.
    assert _work_snapshot(home) == before
    # Again: nothing more (already imported), nothing changed.
    assert cli.main(["setup", "--defaults", "--json"]) == 0
    again = json.loads(capsys.readouterr().out)
    assert again["created"] == [] and again["folders"] == []
    assert json.load(open(_registry())) == registry


def test_init_makes_this_folder_a_project_through_the_same_import(world, capsys):
    home, state = world
    sketch = os.path.join(home, "work", "sketch")
    before = _work_snapshot(home)
    assert route.route(sketch) is None
    assert cli.main(["init", sketch, "--json"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got == {"folder": sketch, "project": "sketch", "created": True, "reason": None}
    assert route.route(sketch).name == "sketch"
    (entry,) = json.load(open(_registry())).values()
    assert entry["workspace"] == sketch and entry["deferred_seed"] is True
    assert _work_snapshot(home) == before
    # Again, and from a folder inside it: already a project.
    os.makedirs(os.path.join(sketch, "sub"))
    assert cli.main(["init", os.path.join(sketch, "sub")]) == 0
    assert "already a project (sketch)" in capsys.readouterr().out
    # The home folder never is.
    assert cli.main(["init", home]) == 1
    assert "cannot be a project" in capsys.readouterr().out
    # The next session there is loaded as a project's.
    out = run_hook("claude-code", event("start", sketch))
    assert out["systemMessage"].startswith("Orbit · sketch")
    # No setup marker from init: the setup page still shows on the first view.
    from orbital_plugin.setup import has_marker
    assert not has_marker()


@pytest.mark.parametrize("slug,typed", [("claude-code", "/orbit:init"),
                                        ("codex", "$orbit:init")])
def test_each_package_has_the_init_skill(slug, typed):
    a = agents.get(slug)
    text = package.files(a)[os.path.join("skills", "init", "SKILL.md")]
    assert text.startswith("---\nname: init\n")
    assert typed in text
    assert '"$HOME/.local/bin/orbit" init' in text


# --------------------------------------------------------------------------
# 5. install and first-run, 6. status
# --------------------------------------------------------------------------

RECORDER = r"""
import json, os, sys
with open(os.environ["RECORD_TO"], "a") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\n")
if os.environ.get("RECORD_FAIL"):
    sys.stderr.write("EPERM: Operation not permitted, mkdir '/x/.claude/plugins'\n")
    sys.exit(1)
"""


@pytest.fixture
def stand_in_agents(tmp_path, monkeypatch, no_agent_commands, no_installed_orbit):
    """Each pluggable agent's install commands replaced by a script that
    records its arguments, its command found; no other agent's command
    found and no real ``orbit`` install seen: ``(record file, calls)``."""
    script = tmp_path / "recorder.py"
    script.write_text(RECORDER)
    record = tmp_path / "calls.jsonl"
    monkeypatch.setenv("RECORD_TO", str(record))
    for a in agents.pluggable():
        real = a.install_commands

        def fake(marketplace, _real=real, _slug=a.slug):
            return [Launch((sys.executable, str(script), _slug, *l.argv[1:]), True)
                    for l in _real(marketplace)]
        monkeypatch.setattr(a, "install_commands", fake)
        monkeypatch.setattr(a, "find_command", lambda: "/usr/bin/true")

    def calls():
        if not record.exists():
            return []
        return [json.loads(line) for line in record.read_text().splitlines()]
    return record, calls


def test_install_runs_the_agents_own_commands_against_the_shipped_marketplace(
        stand_in_agents, capsys):
    _record, calls = stand_in_agents
    market = install.marketplace_dir()
    assert market and os.path.isfile(os.path.join(market, ".claude-plugin", "marketplace.json"))
    assert cli.main(["install", "codex"]) == 0
    assert calls() == [["codex", "plugin", "marketplace", "add", market],
                       ["codex", "plugin", "add", "orbit@orbit-local"]]
    out = capsys.readouterr().out
    assert "Orbit is installed in Codex." in out and "Trust all and continue" in out
    assert cli.main(["install", "claude-code"]) == 0
    assert calls()[-1] == ["claude-code", "plugin", "install", "orbit", "--marketplace", market]
    assert "/reload-plugins" in capsys.readouterr().out
    assert cli.main(["install", "nobody"]) == 2


def test_install_blocked_by_a_sandbox_says_to_run_it_outside(stand_in_agents, monkeypatch,
                                                             capsys):
    monkeypatch.setenv("RECORD_FAIL", "1")
    assert cli.main(["install", "claude-code"]) == 1
    out = capsys.readouterr().out
    assert "Could not install Orbit into Claude Code" in out
    assert "Operation not permitted" in out and "outside the sandbox" in out


def test_the_marketplace_is_the_override_else_this_checkout(tmp_path, monkeypatch):
    repo_plugin = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "plugin")
    assert install.marketplace_dir() == repo_plugin
    copy = tmp_path / "m"
    for rel, text in package.marketplace_files().items():
        (copy / rel).parent.mkdir(parents=True, exist_ok=True)
        (copy / rel).write_text(text)
    monkeypatch.setenv(install.MARKETPLACE_ENV, str(copy))
    assert install.marketplace_dir() == str(copy)


def _first_run_home(home):
    """Invented sessions: the asking Claude Code session (newest of all), an
    older Claude Code one, and a Codex one in another folder."""
    from test_recap import codex_rollout
    atlas = os.path.join(home, "work", "atlas")
    tool = os.path.join(home, "work", "tool")
    os.makedirs(atlas, exist_ok=True)
    os.makedirs(tool, exist_ok=True)
    os.makedirs(os.path.join(home, ".codex"), exist_ok=True)
    with open(os.path.join(tool, "AGENTS.md"), "w") as fh:
        fh.write("# Invented\n")
    claude_session(home, atlas, "33333333-0000-4000-8000-000000000001", [
        ("2026-11-15T08:00:00Z", "Split the invented importer in two", "Split.")])
    codex_rollout(home, tool, "019a0000-0000-7000-8000-0000000000d1", "2026-11-15T12:00:00Z",
                  [("Add an invented flag to the tool", "Added the flag.")])
    claude_session(home, atlas, "33333333-0000-4000-8000-000000000009", [
        ("2026-11-15T13:20:00Z", "Set up Orbital for me with the invented prompt", "On it.")])
    return atlas, tool


def test_first_run_reports_the_facts_and_skips_the_asking_session(
        stand_in_agents, tmp_path, monkeypatch):
    _record, calls = stand_in_agents
    home = str(tmp_path / "fr-home")
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    atlas, tool = _first_run_home(home)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "33333333-0000-4000-8000-000000000009")
    code, facts = firstrun.run("claude-code", view=False, now=NOW)
    assert code == 0
    assert calls()[0][:3] == ["claude-code", "plugin", "install"]       # this agent only
    assert len(calls()) == 1
    assert facts["current_session"] == "claude-code:33333333-0000-4000-8000-000000000009"
    assert sorted(c["name"] for c in facts["import"]["created"]) == ["tool"]   # git; atlas minor
    text = firstrun.render(facts, now=NOW)
    assert "Orbit is installed in Claude Code." in text
    assert "1 project imported" in text
    assert "- Codex: orbit install codex" in text
    newest = facts["newest_other"]
    assert newest["agent"] == "codex" and newest["folder"] == tool
    assert (f"recap --session codex:019a0000-0000-7000-8000-0000000000d1 --folder {tool} "
            "--for claude-code") in text
    assert "/reload-plugins" in text
    # The asking session is never listed as unfinished, even when the scan
    # says it did not finish.
    from orbital_plugin.core import scan as scan_mod
    real = scan_mod.scan

    def scan_with_the_asking_one(**k):
        r = real(**k)
        r["unfinished"] = [{"agent": "claude-code", "session_id": sid, "user_text": "x",
                            "at": "2026-11-15T13:20:00Z", "cause": "interrupted",
                            "project_name": "atlas", "resets_at": None}
                           for sid in ("33333333-0000-4000-8000-000000000009",
                                       "33333333-0000-4000-8000-000000000001")]
        return r
    monkeypatch.setattr(scan_mod, "scan", scan_with_the_asking_one)
    _code, again = firstrun.run("claude-code", view=False, now=NOW)
    assert [u["session_id"] for u in again["unfinished"]] == ["33333333-0000-4000-8000-000000000001"]
    assert "Didn't finish: 1." in firstrun.render(again, now=NOW)
    # The printed recap command works and names the other folder.
    out = io.StringIO()
    from orbital_plugin.core import recap
    assert recap.run_cli(folder=tool, session="codex:019a0000-0000-7000-8000-0000000000d1",
                         for_agent="claude-code", out=out) == 0
    assert f"folder {tool}" in out.getvalue()


def test_first_run_stops_before_anything_else_when_the_install_fails(
        stand_in_agents, world, monkeypatch):
    monkeypatch.setenv("RECORD_FAIL", "1")
    code, facts = firstrun.run("codex", view=False, now=NOW)
    assert code == 1 and "import" not in facts
    text = firstrun.render(facts)
    assert "outside the sandbox" in text and "first-run codex" in text
    assert not os.path.exists(_registry())
    # It tells the user how to unblock it (the owner's rule), naming the
    # command to run again, never `orbit install`.
    assert "For the user to do" in text and "in a terminal of your own" in text
    assert "install codex" not in text


def test_a_failed_install_says_how_the_user_unblocks_it():
    base = {"agent": "claude-code", "name": "Claude Code", "ok": False, "output": ""}
    text = install.install_text({**base, "error": "not_found"}, prog="~/.local/bin/orbit",
                                retry="~/.local/bin/orbit first-run claude-code")
    assert text.startswith("Could not install Orbit into Claude Code: the Claude Code command "
                           "was not found.")
    assert "For the user to do" in text and "`claude`" in text
    assert "then run `~/.local/bin/orbit first-run claude-code` again" in text
    text = install.install_text({**base, "error": "failed", "output": "EACCES"}, prog="orbit")
    assert "EACCES" in text and "`orbit install claude-code`" in text
    for err in ("no_marketplace", "not_installable", "OSError"):
        assert "For the user to do" in install.install_text({**base, "error": err})


def test_an_agent_command_found_off_the_path_installs_with_its_own_folder(tmp_path, monkeypatch):
    """Codex found where its manifest says (``/opt/homebrew/bin/codex``)
    while the shell that runs the first run has no ``/opt/homebrew/bin``
    on its PATH: the command is an ``env node`` script whose ``node`` is
    beside it. Seen on 2026-11-27: "env: node: No such file or directory",
    exit 127. Its own folder goes at the end of the PATH it runs with."""
    folder = tmp_path / "brew-bin"
    folder.mkdir()
    node = folder / "fakenode-oj"
    node.write_text("#!/bin/sh\nshift\necho \"$@\" >> \"$RECORD_TO\"\n")
    node.chmod(0o755)
    cmd = folder / "agentcli"
    cmd.write_text("#!/usr/bin/env fakenode-oj\n")
    cmd.chmod(0o755)
    record = tmp_path / "calls.txt"
    monkeypatch.setenv("RECORD_TO", str(record))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    a = agents.get("codex")
    monkeypatch.setattr(a, "install_commands", lambda market: [
        Launch((str(cmd), "plugin", "marketplace", "add", market), True)])
    monkeypatch.setattr(a, "plugin_state", lambda home=None: {"installed": True})
    got = install.install_into(a, marketplace=str(tmp_path))
    assert got["ok"] is True, got
    assert record.read_text().split() == ["plugin", "marketplace", "add", str(tmp_path)]
    assert os.environ["PATH"] == "/usr/bin:/bin"          # this process's own is unchanged


def test_the_first_run_replaces_a_host_of_an_older_build_before_its_launcher(monkeypatch):
    """An upgrade in place (``install.sh`` over a running Orbit): the host
    and the launcher run the older build, their files replaced under them.
    The first run's front door replaces that host as ``orbit view`` does
    (``host.ensure_running``; the launcher then starts again on this build,
    architecture §19), then starts the launcher. Seen on 2026-11-27: the old
    host and launcher ran on, "running an older build"."""
    from orbital_plugin import host as orbit_host
    from orbital_plugin import launcher as L
    state = paths.state_dir()
    old, _ = orbit_host.ensure_running(state)
    try:
        real = orbit_host.stamp()
        monkeypatch.setattr(orbit_host, "stamp", lambda: {**real, "version": real["version"] + ".1"})
        assert not old.current()
        seen = []
        monkeypatch.setattr(L, "available", lambda: True)
        monkeypatch.setattr(firstrun, "open_launcher",
                            lambda: seen.append(orbit_host.running(state)) or True)
        assert firstrun.open_front_door() == "launcher"
        assert seen[0] is not None and seen[0].pid != old.pid      # replaced first
        # A host on this build is left as it is, and none is started here.
        monkeypatch.setattr(orbit_host, "stamp", lambda: seen[0].facts["stamp"])
        assert firstrun.open_front_door() == "launcher" and seen[1].pid == seen[0].pid
    finally:
        orbit_host.stop(state=state)
    seen.clear()
    assert firstrun.open_front_door() == "launcher" and seen == [None]


def test_the_user_s_steps_read_true_with_no_step_and_outside_orbit():
    facts = {"agent": "minimax-code", "name": "MiniMax Code", "program": "orbit",
             "install": {"ok": True}, "import": {"created": []}, "scan": {}, "known": True}
    text = firstrun.render(facts, now=NOW)
    assert "- From now on, in any folder" in text and "From then on" not in text
    facts = {**facts, "agent": "cursor", "name": "Cursor", "install": None, "reads": True,
             "others": [{"agent": "codex", "name": "Codex", "installed": False}]}
    text = firstrun.render(facts, now=NOW)
    assert "not in Cursor: open one of the agents above" in text
    text = firstrun.render({**facts, "others": []}, now=NOW)
    assert "None is on this machine; Orbit can be installed in Claude Code, Codex" in text


def test_status_reads_files_and_starts_no_agent(world, no_agent_commands, monkeypatch, tmp_path,
                                               capsys):
    home, state = world
    monkeypatch.setattr(install, "on_login_path", lambda: (True, "/x/orbital"))
    # Codex's command is found here (whatever the machine running the tests has)
    from orbital_plugin.core import places
    monkeypatch.setattr(places, "program", lambda a: f"/fake/bin/{a.command}")
    import subprocess
    real_run = subprocess.run

    def no_agents(argv, *a, **k):
        raise AssertionError(f"status ran {argv}")
    monkeypatch.setattr(subprocess, "run", no_agents)
    try:
        assert cli.main(["status", "--json"]) == 0
    finally:
        monkeypatch.setattr(subprocess, "run", real_run)
    got = json.loads(capsys.readouterr().out)
    assert got["version"] == "0.0.1" and got["on_login_path"] is True
    # The agents list: the agents found (the fixture's two stores).
    assert [a["slug"] for a in got["agents"]] == ["claude-code", "codex"]
    assert got["agents"][1] == {"slug": "codex", "name": "Codex", "reads": True, "starts": True,
                                "plugs": True, "plugged_in": False, "needs": None,
                                "sessions": got["agents"][1]["sessions"]}
    assert got["agents"][1]["sessions"] > 0
    assert got["projects"] == 0 and got["search_index"] is False and got["setup_done"] is False


def test_the_login_shell_check(tmp_path, monkeypatch):
    home = tmp_path / "h"
    (home / "bin").mkdir(parents=True)
    (home / ".profile").write_text('export PATH="$HOME/bin:$PATH"\n')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SHELL", "/bin/sh")
    assert install.on_login_path() == (False, None)
    prog = home / "bin" / "orbit"
    prog.write_text("#!/bin/sh\n")
    prog.chmod(0o755)
    assert install.on_login_path() == (True, str(prog))


def test_version(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["--version"])
    assert e.value.code == 0 and capsys.readouterr().out.strip() == "orbit 0.0.1"


# --------------------------------------------------------------------------
# Codex's hook trust and the agents' install state
# --------------------------------------------------------------------------

# Written by Codex 0.157.1 when a person picked "Trust all and continue" for
# the earlier hook text (a scratch home, 2026-11-22).
OLD_LINE = "orbital hook codex 2>/dev/null || true"
OLD_HASHES = {
    "session_start": "sha256:a339a193e2b235740b8adc993673f187be59186c6f8aebff1688830c2f268106",
    "user_prompt_submit": "sha256:0189f39ef9257af74887e04fdcd8a58aaf009a0fc85251585f87779599f45a8e",
    "stop": "sha256:43dd0bf04f3c2e0d694b98bcd4837cb8b726afc0108de4bf1ee700360c92168e",
}


def test_codex_hook_hash_is_codexs_own():
    for label, want in OLD_HASHES.items():
        assert hook_trust_hash(label, {}, {"type": "command", "command": OLD_LINE,
                                           "timeout": 30}) == want


def _codex_home(tmp_path, monkeypatch, *, trusted_line: str | None):
    root = tmp_path / "codex-home"
    a = agents.get("codex")
    pkg = root / "plugins" / "cache" / "orbit-local" / "orbit" / "0.0.1"
    package.write(a, str(pkg))
    lines = ['[plugins."orbit@orbit-local"]', "enabled = true", ""]
    if trusted_line is not None:
        for label in OLD_HASHES:
            h = hook_trust_hash(label, {}, {"command": trusted_line, "timeout": 30})
            lines += [f'[hooks.state."orbit@orbit-local:hooks/hooks.json:{label}:0:0"]',
                      f'trusted_hash = "{h}"', ""]
    (root / "config.toml").write_text("\n".join(lines))
    monkeypatch.setenv("CODEX_HOME", str(root))
    return a


def test_codex_trust_matches_only_the_hooks_as_installed(tmp_path, monkeypatch):
    current = package.hooks_json(agents.get("codex"))["hooks"]["Stop"][0]["hooks"][0]["command"]
    a = _codex_home(tmp_path, monkeypatch, trusted_line=current)
    assert a.plugin_state() == {"installed": True, "enabled": True}
    assert a.hook_trust() == {"hooks": 3, "trusted": 3, "matches": True}
    a = _codex_home(tmp_path, monkeypatch, trusted_line=OLD_LINE)       # trusted, then changed
    assert a.hook_trust() == {"hooks": 3, "trusted": 0, "matches": False}
    a = _codex_home(tmp_path, monkeypatch, trusted_line=None)           # never trusted
    assert a.hook_trust()["matches"] is False


def test_claude_code_install_state(tmp_path, monkeypatch):
    root = tmp_path / "claude-home"
    (root / "plugins").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(root))
    a = agents.get("claude-code")
    assert a.plugin_state() == {"installed": False, "enabled": False}
    (root / "plugins" / "installed_plugins.json").write_text(json.dumps(
        {"version": 2, "plugins": {"orbit@orbit-local": [{"scope": "user"}]}}))
    assert a.plugin_state() == {"installed": True, "enabled": False}
    (root / "settings.json").write_text(json.dumps({"enabledPlugins":
                                                    {"orbit@orbit-local": True}}))
    assert a.plugin_state() == {"installed": True, "enabled": True}
    assert a.hook_trust() is None                       # Claude Code asks no trust


def test_each_agent_says_which_session_runs_a_command(monkeypatch):
    assert agents.get("claude-code").current_session_id({"CLAUDE_CODE_SESSION_ID": "a"}) == "a"
    assert agents.get("codex").current_session_id({"CODEX_THREAD_ID": "t"}) == "t"
    assert agents.get("codex").current_session_id({}) is None


def test_the_start_text_names_the_plugins_tool_server(tmp_path):
    """The app's dispatch line names the app's own server (``orbital``); in
    the plugin's start text it is the plugin's (``orbit``)."""
    ws = make_project(str(tmp_path))
    out = run_hook("claude-code", event("start", ws))
    text = _context(out)
    assert "`orbit` MCP server" in text and "`orbital` MCP server" not in text
    assert "`orbit` tool server" in text
