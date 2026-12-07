# SPDX-License-Identifier: GPL-3.0-or-later
"""Starting and continuing an agent with the inputs a real person has
(core/handover.py, core/places.py, core/hostos): folders and ids with
spaces, quotes, ``$``, backticks, ``;``, ``&``, a leading ``-``, Chinese and
emoji; damaged state files; a launch that cannot happen. No agent and no
terminal is run: the terminal's script is run through ``/bin/sh`` with the
agent replaced by a stand-in that records what it was given."""

from __future__ import annotations

import json
import os
import shlex
import stat
import subprocess
import sys

import pytest

from orbital_plugin.core import agents, handover, hostos, paths, places, session_env
from orbital_plugin.core.hostos.macos import MacOS
from test_dash_pages import CC_SID, CX_TID, dash_world  # noqa: F401  (fixtures)
from test_feed import LOOSE_CX, feed_world  # noqa: F401  (fixtures)
from test_places import CODEX_APP, app_sessions, placed  # noqa: F401  (fixtures)

AWKWARD = ["with space", "Sam's notes", 'say "hi"', "$HOME", "`touch PWNED`", "a;touch PWNED",
           "a&b", "-leading", "中文目录", "emoji 🚀", "$(touch PWNED)", "a\\b", "100%",
           "#hash?x&y", "tab\there", "\x1b]0;title\x07"]

STAND_IN = """#!/bin/sh
{
  printf 'cwd=%s\\n' "$(pwd -P)"
  for a in "$@"; do printf 'arg=%s\\n' "$a"; done
  env | grep -E '^(CLAUDECODE|AI_AGENT|GIT_EDITOR|ORBITAL_PLUGIN_HOME|CODEX_THREAD_ID)=' | sort
} > "$STAND_IN_OUT"
"""


@pytest.fixture
def stand_in(tmp_path):
    p = tmp_path / "bin" / "stand-in"
    p.parent.mkdir()
    p.write_text(STAND_IN)
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return str(p)


def _run_script(text: str, tmp_path, env_extra=None) -> str:
    assert subprocess.run(["/bin/sh", "-n"], input=text, text=True).returncode == 0
    d = tmp_path / "scripts" / os.urandom(4).hex()
    d.mkdir(parents=True)
    script = d / "s.command"
    script.write_text(text)
    out = tmp_path / "record"
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "STAND_IN_OUT": str(out),
           **(env_extra or {})}
    subprocess.run(["/bin/sh", str(script)], cwd="/", env=env, check=True)
    assert not script.exists()          # it removed itself
    return out.read_text()


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX shell script")
def test_the_terminal_script_runs_in_any_folder_with_any_argument(tmp_path, stand_in):
    """Every awkward folder and argument reaches the agent as it is, and no
    text in them runs: the stand-in records its folder and arguments."""
    host = MacOS()
    for name in AWKWARD:
        folder = tmp_path / "work" / name
        folder.mkdir(parents=True)
        for given in (str(folder), str(folder) + "/"):
            argv = [stand_in, "--resume", name, "--", f"continue {name}"]
            got = _run_script(host.terminal_script(given, argv, session_env.unset_names()),
                              tmp_path)
            lines = got.split("\n")
            assert lines[0] == f"cwd={os.path.realpath(folder)}"
            assert [ln[4:] for ln in lines if ln.startswith("arg=")] == argv[1:]
    assert not list(tmp_path.rglob("PWNED"))


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX shell script")
def test_the_terminal_script_unsets_every_session_mark(tmp_path, stand_in):
    """Started from a terminal that carries Claude Code's, Codex's and
    Orbit's marks, the agent sees none of them; a person's own
    ``GIT_EDITOR`` stays."""
    host = MacOS()
    marks = {"CLAUDECODE": "1", "AI_AGENT": "claude-code/2.1", "ORBITAL_PLUGIN_HOME": "/x",
             "CODEX_THREAD_ID": "t", "GIT_EDITOR": "true"}
    got = _run_script(host.terminal_script(str(tmp_path), [stand_in], session_env.unset_names()),
                      tmp_path, marks)
    assert [ln for ln in got.splitlines() if "=" in ln and not ln.startswith(("cwd=", "arg="))] == []
    got = _run_script(host.terminal_script(str(tmp_path), [stand_in], session_env.unset_names()),
                      tmp_path, {"GIT_EDITOR": "vim"})
    assert "GIT_EDITOR=vim" in got


# --------------------------------------------------------------------------
# Damaged state files
# --------------------------------------------------------------------------

DAMAGED = ["", "{", '{"claude-code": "ap', "[]", "null", "5", '"text"',
           '{"claude-code": ["cli"], "codex": {"x": 1}}',
           '[1, "x", {"at": "yesterday"}, {"at": null}, {"agent": 5, "at": 1, "folder": [], "ref": {}}]']


def test_damaged_state_files_never_fail_a_start(placed):
    """``learned.json``, ``placed.json``, ``terminal.json``, ``seen.json``
    and ``settings.json`` missing, empty, half-written or of the wrong
    shape: every start still opens, and the launch is noted afresh."""
    state = paths.state_dir()
    os.makedirs(state, exist_ok=True)
    names = (places.LEARNED_FILE, places.LAUNCH_FILE, places.TERMINAL_FILE, "seen.json",
             "settings.json")
    for text in DAMAGED:
        for name in names:
            with open(os.path.join(state, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        places.forget()
        for body in ({"agent": "claude-code"}, {"agent": "codex", "place": "cli"},
                     {"agent": "claude-code", "session": f"codex:{CX_TID}"},
                     {"agent": "codex", "session": f"codex:{CX_TID}"}):
            status, answer = placed.c.call("POST", f"/api/plugin/projects/{placed.pid}/start",
                                           body)[:2]
            assert status == 200 and answer["launched"], (text, body, answer)
        with open(os.path.join(state, places.LAUNCH_FILE), encoding="utf-8") as fh:
            noted = json.load(fh)
        assert isinstance(noted, list) and len([x for x in noted if isinstance(x, dict)
                                                and x.get("place")]) >= 4


# --------------------------------------------------------------------------
# The terminal's script file
# --------------------------------------------------------------------------


class _Done:
    returncode = 0


def test_a_folder_with_a_long_name_opens_in_the_terminal(tmp_path):
    """A folder name may be 255 bytes; the script is named after it and
    was written as ``<name>.command``, longer than a file name may be, so
    the start failed with the system's error (a 500). Its name is cut."""
    host = MacOS()
    for name in ("y" * 250, "Sam's notes " + "z" * 240, "中" * 80):
        folder = tmp_path / name
        folder.mkdir()
        calls = []
        got = host.open_terminal(str(folder), ["/bin/agent"], state=str(tmp_path / "state"),
                                 run=lambda argv, **k: calls.append(argv) or _Done(),
                                 terminal="terminal")
        script = calls[-1][-1]
        assert got == "terminal" and os.path.isfile(script) and len(os.path.basename(script)) <= 255
        with open(script, encoding="utf-8") as fh:
            assert f"cd -- {shlex.quote(str(folder))} " in fh.read()


def test_iterm_is_handed_the_shell_as_one_command_it_can_split(tmp_path, monkeypatch):
    """iTerm2 splits the command it is given as a shell would: the login
    shell's own path is quoted too (it was put in bare: a shell in a folder
    with a space in its name was cut there)."""
    from orbital_plugin.core.hostos import macos
    monkeypatch.setattr(macos, "find_app", lambda ids, names: f"/Applications/{names[0]}")
    monkeypatch.setenv("SHELL", "/Users/x/my tools/fish")
    calls = []
    MacOS().open_terminal("/w/Sam's notes", ["/bin/agent"], state=str(tmp_path),
                          run=lambda argv, **k: calls.append(argv) or _Done(), terminal="iterm")
    text = calls[0][2]
    inner = text.split(' command "', 1)[1][:-1].replace('\\"', '"').replace("\\\\", "\\")
    words = shlex.split(inner)
    assert words[:4] == ["/Users/x/my tools/fish", "-l", "-i", "-c"]
    assert words[4].startswith("exec ") and shlex.split(words[4])[1].endswith(".command")


# --------------------------------------------------------------------------
# A message is never read as a flag
# --------------------------------------------------------------------------


def test_a_first_message_is_never_read_as_a_flag():
    """The Start box's message is one argument that no option parser reads
    as an option, in every agent that takes one (``dashboard/start.py``):
    after ``--``, or joined to the agent's message flag (``--prompt=…``,
    where the flag takes it). MiniMax Code put it bare, so "--help" or
    "-m x" was read as its own option."""
    for a in agents.known():
        if not a.takes_message:
            continue
        launch = a.open_command("--help me")
        assert launch is not None, a.slug
        argv = list(launch.argv)
        assert (argv[-1] == "--help me" and argv[-2] == "--") \
            or (argv[-1].startswith("--") and argv[-1].endswith("=--help me")), (a.slug, argv)
        # nothing typed: no "--" or message flag left dangling
        bare = a.open_command(None).argv
        assert "--" not in bare and not any(p.startswith("-") for p in bare[1:]), a.slug


# --------------------------------------------------------------------------
# The seam itself
# --------------------------------------------------------------------------


def test_a_launch_with_no_folder_is_noted_without_failing(tmp_path, monkeypatch):
    """``launch(folder=None)`` (no project: the command line runs in the
    home folder) with words, or with a session: the launch is opened and
    noted, never failed afterwards by the note (it raised a TypeError
    once the terminal was open)."""
    state = str(tmp_path / "state")
    ran = []
    host = hostos.current()
    monkeypatch.setattr(host, "opens_terminal", True)
    monkeypatch.setattr(host, "open_terminal",
                        lambda f, a, state, **k: ran.append((f, a)) or "terminal")
    monkeypatch.setattr(places, "program", lambda adapter: f"/fake/bin/{adapter.command}")
    cc = agents.get("claude-code")
    out = handover.launch(handover.Bundle(origin=handover.START), cc, folder=None, state=state,
                          place=hostos.CLI, words="hello")
    assert out["launched"] and out["folder"] is None and ran[-1][1][-2:] == ["--", "hello"]
    sid = "11111111-0000-4000-8000-000000000001"
    s = type("S", (), {"agent": "claude-code", "native_id": sid, "path": None, "cwd": None})()
    out = handover.launch(handover.Bundle(session=s), cc, folder=None, state=state,
                          place=hostos.CLI)
    assert out["launched"] and out["how"] == "own" and ran[-1][1][-2:] == ["--resume", sid]
    assert ran[-1][0] == os.path.normpath(paths.home())


# --------------------------------------------------------------------------
# A launch that cannot happen: a refusal the page can show
# --------------------------------------------------------------------------


def test_the_launcher_s_routes_refuse_what_cannot_open(feed_world, monkeypatch):
    """No agent installed, a folder gone, a session that is not there, a
    request of the wrong shape: each a refusal with its words, nothing
    opened, never a 500 and never a success."""
    from test_feed import LOOSE_CC
    c, _home, _pid, _proj, loose, _state = feed_world
    opened = []
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda *a, **k: opened.append(a))
    monkeypatch.setattr(hostos.current(), "open_link", lambda *a, **k: opened.append(a))
    monkeypatch.setattr(hostos.current(), "open_app", lambda *a, **k: opened.append(a))
    monkeypatch.setattr("shutil.which", lambda cmd, path=None: None)

    def call(route, body):
        status, answer, _ = c.call("POST", f"/api/plugin/launcher/{route}", body)
        return status, answer.get("detail") if isinstance(answer, dict) else answer

    # nothing installed: a new session, a continue
    assert call("new", {"agent": "claude-code"}) == (409, "Claude Code is not installed on this computer")
    assert call("start", {"agent": "claude-code", "folder": loose,
                          "session": f"claude-code:{LOOSE_CC}"})[0] == 409
    assert call("start", {"agent": "claude-code", "folder": loose,
                          "session": f"codex:{LOOSE_CX}"})[0] == 409
    # wrong shapes
    for body in ({"agent": ["claude-code"]}, {"agent": "claude-code", "place": ["cli"]},
                 {"agent": "nobody"}, {"agent": "claude-code", "folder": "/x"}):
        assert call("new", body)[0] == 400, body
    for body in ({"agent": "claude-code", "folder": 5}, {"agent": "claude-code", "folder": "rel"},
                 {"agent": "claude-code", "folder": loose, "session": 5},
                 {"agent": "claude-code", "folder": loose, "session": "claude-code:nope"},
                 {"agent": "claude-code", "folder": loose + "\x00"}):
        assert call("start", body)[0] in (400, 404), body
    # the folder gone
    os.rename(loose, loose + "-gone")
    assert call("start", {"agent": "claude-code", "folder": loose,
                          "session": f"claude-code:{LOOSE_CC}"}) == (404, "the folder does not exist")
    assert opened == []


def test_an_app_bundle_is_never_run_as_the_command_line(tmp_path, monkeypatch):
    """An agent whose command line is not installed but whose app is
    (Antigravity: its module finds the app's folder): the start was a
    terminal told to run that folder, which fails there. Refused instead:
    the command line is not installed."""
    app = tmp_path / "Applications" / "Antigravity.app"
    app.mkdir(parents=True)
    a = agents.get("antigravity")
    monkeypatch.setattr(type(a), "find_command", lambda self: str(app))
    monkeypatch.setattr("shutil.which", lambda cmd, path=None: None)
    assert places.found(a) == []
    with pytest.raises(handover.Refused) as got:
        handover.launch(handover.Bundle(origin=handover.START), a, folder=str(tmp_path),
                        state=str(tmp_path / "state"), dry=True)
    assert got.value.status == 409 and got.value.words == "Antigravity is not installed on this computer"


def test_two_starts_at_the_same_moment_are_both_noted(tmp_path):
    """The host answers requests on threads: launches noted at once are
    all kept, none lost to another's write."""
    import threading
    state = str(tmp_path / "state")
    go = threading.Barrier(12)

    def one(i):
        go.wait()
        places.note_launch(state, agent="claude-code", folder=f"/w/{i}", place=hostos.CLI,
                           picked=False)
    ts = [threading.Thread(target=one, args=(i,)) for i in range(12)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    places.forget()
    assert sorted(x["folder"] for x in places.launched(state)) == sorted(f"/w/{i}" for i in range(12))
