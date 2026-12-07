# SPDX-License-Identifier: GPL-3.0-or-later
"""An agent Orbit opens gets the person's own environment, never the host's
(core/session_env.py): a host started from inside another agent's session,
or by the Orbital app, hands none of that session's marks on."""

from __future__ import annotations

import ast
import os
import shlex
import subprocess

import pytest

from orbital_plugin.core import agents, app_session, session_env
from orbital_plugin.core.hostos import macos, posix
from orbital_plugin.core.hostos.macos import MacOS

# What the owner's host carried (2026-11-26), and the app's and Codex's own.
POLLUTED = {
    "CLAUDECODE": "1", "CLAUDE_CODE_CHILD_SESSION": "1", "CLAUDE_CODE_SESSION_ID": "s-1",
    "CLAUDE_CODE_MESSAGING_SOCKET": "/tmp/sock", "CLAUDE_CODE_MESSAGING_TOKEN": "tok",
    "CLAUDE_CODE_SESSION_ATTENDED": "0", "CLAUDE_PID": "123", "CLAUDE_EFFORT": "high",
    "CLAUDE_AGENT_SDK_VERSION": "0.1", "CLAUDE_CODE_ENTRYPOINT": "sdk-py",
    "CODEX_THREAD_ID": "t-1", "CODEX_SANDBOX": "seatbelt",
    "AGENT_OS_DATA_DIR": "/x", "ORBITAL_PROJECT_ID": "p", "ORBITAL_SESSION_ID": "s",
    "GIT_EDITOR": "true", "AI_AGENT": "claude-code_2-1-332_agent", "_PYI_ARCHIVE_FILE": "/a",
    "VIRTUAL_ENV": "/host/venv",
}
# What a family or a prefix marks: dropped from what is handed on, but a
# script cannot unset a family by name after the person's shell ran.
FAMILY_ONLY = {"AGENT_OS_DATA_DIR", "VIRTUAL_ENV"}


@pytest.fixture
def polluted(monkeypatch):
    for k, v in POLLUTED.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("SHELL", "/bin/zsh")
    return POLLUTED


def test_the_marks_are_each_agents_own_fact():
    """Claude Code's and Codex's marks come from their adapters, the app's
    from app_session; no other module names one."""
    cc, cx = agents.get("claude-code"), agents.get("codex")
    assert {"CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_*", "CLAUDE_PID",
            "CLAUDE_EFFORT", "CLAUDE_AGENT_SDK_VERSION"} <= set(cc.session_env)
    assert "CODEX_THREAD_ID" in cx.session_env and "CODEX_HOME" not in cx.session_env
    got = session_env.markers()
    assert set(cc.session_env) | set(cx.session_env) | set(app_session.APP_ENV) <= set(got)
    names = {n for a in agents.ALL for n in a.session_env}
    src = os.path.dirname(os.path.dirname(session_env.__file__))
    for dirpath, _dirs, files in os.walk(src):
        if os.path.join("core", "agents") in dirpath:
            continue
        for f in files:
            if not f.endswith(".py"):
                continue
            path = os.path.join(dirpath, f)
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and id(node) not in docs:
                    assert node.value not in names, (path, node.lineno, node.value)


def test_the_launch_base_is_the_login_sessions_own(polluted, monkeypatch):
    monkeypatch.setenv("ORBITAL_PLUGIN_HOME", "/scratch")
    monkeypatch.setenv("LC_CTYPE", "UTF-8")
    env = MacOS().launch_env()
    assert set(env) <= {*posix._BASE_ENV, "LC_CTYPE", "LC_ALL", "LANG", "SHELL", "PATH"}
    assert env["PATH"] == posix.LOGIN_PATH and env["SHELL"] == "/bin/zsh"
    assert env["HOME"] == os.environ["HOME"] and env["LC_CTYPE"] == "UTF-8"
    assert not set(POLLUTED) & set(env) and "ORBITAL_PLUGIN_HOME" not in env


def test_the_login_env_is_what_the_login_shell_builds(polluted, real_places, monkeypatch, tmp_path):
    """The login shell runs from the base and sets the rest; this process's
    environment never passes (a stand-in shell that exports one variable,
    as a person's own files would)."""
    shell = tmp_path / "zsh"
    shell.write_text('#!/bin/sh\nfor a; do last=$a; done\nexport FROM_THEIR_FILES=yes\n'
                     'exec /bin/sh -c "$last"\n')
    shell.chmod(0o755)
    monkeypatch.setenv("SHELL", str(shell))
    posix._login_env_cache.clear()
    try:
        env = MacOS().login_env()
    finally:
        posix._login_env_cache.clear()
    assert env["FROM_THEIR_FILES"] == "yes" and env["SHELL"] == str(shell)
    assert not set(POLLUTED) & set(env) and "PWD" not in env


def test_the_host_drops_the_marks_and_keeps_its_own(polluted, monkeypatch):
    environ = {**POLLUTED, "ORBITAL_PLUGIN_HOME": "/s", "CLAUDE_CONFIG_DIR": "/c",
               "CODEX_HOME": "/x", "__CFBundleIdentifier": "com.orbital.desktop", "PATH": "/p"}
    gone = session_env.scrub(environ)
    assert session_env.scrub({"GIT_EDITOR": "vim"}) == []
    assert set(gone) == set(POLLUTED) - {"VIRTUAL_ENV"} | {"__CFBundleIdentifier"}
    assert environ == {"VIRTUAL_ENV": "/host/venv", "ORBITAL_PLUGIN_HOME": "/s",
                       "CLAUDE_CONFIG_DIR": "/c", "CODEX_HOME": "/x", "PATH": "/p"}
    # A terminal's bundle id is not the app's: it stays.
    other = {"__CFBundleIdentifier": "com.mitchellh.ghostty"}
    assert session_env.scrub(other) == [] and other


def test_the_host_and_the_launcher_scrub_when_they_start(polluted, monkeypatch, tmp_path):
    from orbital_plugin import host, launcher
    from orbital_plugin.core import paths
    state = str(tmp_path / "state")
    os.makedirs(state)
    monkeypatch.setenv(paths.STATE_ENV, state)
    monkeypatch.setattr(host, "LOCK_WAIT_SECONDS", 0.05)
    lock = host.InstanceLock(state, host.HOST_LOCK)
    assert lock.acquire()
    try:
        assert host.serve(out=open(os.devnull, "w")) == 0      # one runs: it only says so
    finally:
        lock.release()
    assert not set(POLLUTED) - {"VIRTUAL_ENV"} & set(os.environ)
    for k, v in POLLUTED.items():
        monkeypatch.setenv(k, v)
    llock = host.InstanceLock(state, launcher.LAUNCHER_LOCK)
    assert llock.acquire()
    try:
        assert launcher.run(out=open(os.devnull, "w")) == 0
    finally:
        llock.release()
    assert not set(POLLUTED) - {"VIRTUAL_ENV"} & set(os.environ)
    assert os.environ[paths.STATE_ENV] == state


def _installed(monkeypatch):
    monkeypatch.setattr(macos, "find_app", lambda ids, names: f"/Applications/{names[0]}")


@pytest.mark.parametrize("tid", ["ghostty", "terminal"])
def test_the_terminal_is_opened_with_the_person_s_environment(polluted, monkeypatch, tmp_path, tid):
    """Ghostty (``open -na Ghostty.app --args … -e <shell> -l -i -c``) and
    Terminal (``open -a Terminal x.command``): ``open`` gives an app it
    starts its own environment (open(1)), so it is given the base; the
    script unsets every mark named in full."""
    _installed(monkeypatch)
    calls = []

    class Done:
        returncode = 0

    def run(argv, **kw):
        calls.append((argv, kw.get("env")))
        return Done()
    unset = session_env.unset_names()
    got = MacOS().open_terminal("/w", ["/bin/agent"], state=str(tmp_path), run=run,
                                terminal=tid, unset=unset)
    assert got == tid
    (argv, env), = calls
    assert argv[:2] == (["open", "-na"] if tid == "ghostty" else ["open", "-a"])
    assert env == MacOS().launch_env() and not set(POLLUTED) & set(env)
    script = argv[-1].split(" ", 1)[1].strip("'") if tid == "ghostty" else argv[-1]
    with open(script) as fh:
        text = fh.read()
    assert "\nunset CLAUDECODE " in text and "unset GIT_EDITOR;;" in text
    named = {u.split("=", 1)[0] for u in unset}
    assert set(POLLUTED) - FAMILY_ONLY <= named


def test_the_script_run_in_a_polluted_terminal_hands_none_on(polluted, monkeypatch, tmp_path):
    """The script for real, in a shell that has every mark (a terminal that
    was itself started from a session), a stand-in agent that prints its
    environment."""
    out = tmp_path / "env.txt"
    argv = ["/bin/sh", "-c", f"/usr/bin/env > {shlex.quote(str(out))}"]
    script = tmp_path / "s.command"
    script.write_text(MacOS().terminal_script(str(tmp_path), argv, session_env.unset_names()))
    script.chmod(0o700)
    subprocess.run([str(script)], env={**os.environ, "ORBITAL_PLUGIN_HOME": "/scratch"},
                   check=True)
    names = {ln.split("=", 1)[0] for ln in out.read_text().splitlines() if "=" in ln}
    assert not (set(POLLUTED) - FAMILY_ONLY) & names
    assert "ORBITAL_PLUGIN_HOME" not in names and "HOME" in names
    # A person's own GIT_EDITOR stays: only Claude Code's "true" is a mark.
    subprocess.run(["/bin/sh", "-c", MacOS().terminal_script(
        str(tmp_path), argv, session_env.unset_names()).split("\n", 1)[1]],
        env={**os.environ, "GIT_EDITOR": "vim", "AI_AGENT": "someone-else"}, check=True)
    kept = dict(ln.split("=", 1) for ln in out.read_text().splitlines() if "=" in ln)
    assert "GIT_EDITOR" in kept and "AI_AGENT" in kept


def test_a_desktop_app_is_opened_with_the_person_s_environment(polluted):
    seen = []

    class Done:
        returncode = 0
    MacOS().open_link("claude://code/new?folder=%2Fw", app="/Applications/Claude.app",
                      run=lambda argv, **kw: seen.append(kw.get("env")) or Done())
    assert seen == [MacOS().launch_env()] and not set(POLLUTED) & set(seen[0])


def test_the_script_unsets_names_only():
    text = MacOS().terminal_script("/w", ["/bin/a"], ["OK_1", "bad name", "$(x)", "A*",
                                                      "V=it's", "W=a b*", "$(y)=1"])
    assert "unset OK_1\n" in text and "$(x)" not in text and "bad" not in text
    assert 'case "${V-}" in ' + "'it'\"'\"'s') unset V;; esac\n" in text
    assert 'case "${W-}" in ' + "'a b'*) unset W;; esac\n" in text and "$(y)" not in text
    assert "unset" not in MacOS().terminal_script("/w", ["/bin/a"])
