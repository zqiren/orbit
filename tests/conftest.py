# SPDX-License-Identifier: GPL-3.0-or-later
"""A fake home with invented Claude Code and Codex stores.

``tests/fixtures/home/`` is copied into the test's tmp folder with ``{HOME}``
replaced by that folder, so the sessions' recorded folders exist. A template
ending ``.zst.src`` is written zstandard-compressed without the ``.src``
(Codex compresses older rollouts). No real session text anywhere.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import datetime, timezone

import pytest

FIXTURE_HOME = os.path.join(os.path.dirname(__file__), "fixtures", "home")

# The clock the fixture's "Didn't finish" window is measured against: half an
# hour after the usage-limit stop, before its 22:00 Shanghai reset.
NOW = datetime(2026, 11, 15, 13, 30, tzinfo=timezone.utc)

# Variables the app's readers honour that would point them at real stores.
_LEAKY_ENV = ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "ORBITAL_CODEX_HOME", "ORBITAL_HISTORY_HOME")
# What marks a session the Orbital app started (core/app_session.py and the
# adapters): a test run from inside such a session must not inherit them.
_APP_SESSION_ENV = ("AGENT_OS_DATA_DIR", "AGENT_OS_PORT", "AGENT_OS_SPA_DIR",
                    "__CFBundleIdentifier", "CLAUDE_CODE_ENTRYPOINT", "ORBITAL_PROJECT_ID",
                    "ORBITAL_SESSION_ID", "ORBITAL_PLUGIN_DISPATCHED")


def install_home(dest: str) -> str:
    for dirpath, _dirs, files in os.walk(FIXTURE_HOME):
        rel = os.path.relpath(dirpath, FIXTURE_HOME)
        out_dir = os.path.normpath(os.path.join(dest, rel))
        os.makedirs(out_dir, exist_ok=True)
        for name in files:
            src = os.path.join(dirpath, name)
            if not name.endswith((".jsonl", ".zst.src")):
                shutil.copyfile(src, os.path.join(out_dir, name))
                continue
            with open(src, encoding="utf-8") as fh:
                text = fh.read().replace("{HOME}", json.dumps(dest)[1:-1])
            if name.endswith(".zst.src"):
                import zstandard
                with open(os.path.join(out_dir, name[:-len(".src")]), "wb") as fh:
                    fh.write(zstandard.ZstdCompressor().compress(text.encode("utf-8")))
            else:
                with open(os.path.join(out_dir, name), "w", encoding="utf-8") as fh:
                    fh.write(text)
    return dest


def snapshot(root: str) -> dict[str, tuple[str, int]]:
    """Every file under ``root``: relative path -> (sha256, mtime_ns)."""
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(dirpath, name)
            with open(path, "rb") as fh:
                digest = hashlib.sha256(fh.read()).hexdigest()
            out[os.path.relpath(path, root)] = (digest, os.stat(path).st_mtime_ns)
    return out


@pytest.fixture
def world(tmp_path, monkeypatch):
    """``(home, state)``: the fake home and the plugin's state folder, with the
    plugin's environment pointed at them."""
    for name in _LEAKY_ENV:
        monkeypatch.delenv(name, raising=False)
    home = install_home(str(tmp_path / "home"))
    state = str(tmp_path / "state")
    monkeypatch.setenv("ORBITAL_PLUGIN_SCAN_HOME", home)
    monkeypatch.setenv("ORBITAL_PLUGIN_HOME", state)
    return home, state


# --------------------------------------------------------------------------
# The Orbital app's real data: never touched by a test
# --------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _never_the_real_app(tmp_path, monkeypatch):
    """Every test gets its own app data folder and app PID folder, and any
    code that would resolve the real ones fails the test instead."""
    from orbital_plugin.core import paths
    from orbital_plugin.setup import store

    def refuse(*_a, **_k):
        raise AssertionError("a test resolved the real Orbital app folder")

    def refuse_user_memory(*_a, **_k):
        raise AssertionError("a test resolved the real ~/orbital/user_memory.md")

    monkeypatch.setattr(paths, "default_app_data_dir", refuse)
    monkeypatch.setattr(paths, "default_app_pid_dir", refuse)
    monkeypatch.setattr(paths, "default_user_memory_path", refuse_user_memory)
    # The user's preferences file: a scratch one per test.
    monkeypatch.setenv(paths.USER_MEMORY_ENV, str(tmp_path / "user-orbital" / "user_memory.md"))
    monkeypatch.setenv(paths.APP_DATA_ENV, str(tmp_path / "app-data"))
    monkeypatch.setenv(paths.APP_PID_DIR_ENV, str(tmp_path / "app-pid"))
    # Nor the real Orbital app's bundle (core/orbital_app.py): none unless a test names one.
    monkeypatch.delenv("ORBITAL_PLUGIN_APP_BUNDLE", raising=False)
    monkeypatch.setenv(paths.STATE_ENV, str(tmp_path / "plugin-state"))
    # Nor the real home: a test that needs agent stores uses ``world``.
    (tmp_path / "empty-home").mkdir(exist_ok=True)
    monkeypatch.setenv(paths.SCAN_HOME_ENV, str(tmp_path / "empty-home"))
    for name in _LEAKY_ENV + _APP_SESSION_ENV:
        monkeypatch.delenv(name, raising=False)
    # Nor any other mark of the agent session the tests may run in.
    from orbital_plugin.core import session_env
    for name in [k for k, v in os.environ.items() if session_env.matches(k, v, session_env.markers())]:
        monkeypatch.delenv(name, raising=False)
    store._reset_backups()
    yield
    store._reset_backups()


@pytest.fixture(autouse=True)
def no_agent_commands(monkeypatch):
    """No agent's command is found on this machine (``find_command`` None
    for every adapter), so what is "found" is only what the test's stores
    hold, whatever is installed on the machine running the tests. A test of
    ``find_command`` itself asks for ``real_find_command``."""
    from orbital_plugin.core import agents
    for a in agents.known():
        monkeypatch.setattr(type(a), "find_command", lambda self: None)


@pytest.fixture(autouse=True)
def no_background_agents(tmp_path, monkeypatch):
    """No task is ever handed to a real agent's background (docs/
    architecture.md §39): Claude Code's ``claude --bg`` is never run, and
    Codex's shared server is looked for where none listens. A test of that
    route gives its own stand-ins."""
    from orbital_plugin.core.agents import claude_code

    def refuse(*_a, **_k):
        raise OSError("no Claude Code is started in a test")
    monkeypatch.setattr(claude_code, "_run_bg", refuse)
    monkeypatch.setenv("ORBITAL_CODEX_SOCKET", str(tmp_path / "no-codex-server.sock"))


@pytest.fixture(autouse=True)
def no_machine_places(monkeypatch):
    """Where an agent opens is this machine's business (``core/places.py``):
    in a test no desktop app is installed, the login shell finds nothing
    (the test's ``shutil.which`` stand-in decides), and macOS's only
    terminal is Terminal, whatever this machine has; a session runs in a
    terminal, whether or not the tests do (``real_places`` gives the
    kernel's answer back). What was kept is forgotten between tests."""
    from orbital_plugin.core import places
    from orbital_plugin.core.agents.base import AgentAdapter
    from orbital_plugin.core.hostos.macos import MacOS
    from orbital_plugin.core.hostos.posix import Posix
    places.forget()
    _REAL_PLACES.setdefault("login_path", Posix.__dict__["login_path"])
    _REAL_PLACES.setdefault("login_env", Posix.__dict__["login_env"])
    _REAL_PLACES.setdefault("terminals", MacOS.__dict__["terminals"])
    _REAL_PLACES.setdefault("in_terminal", MacOS.__dict__["in_terminal"])
    monkeypatch.setattr(MacOS, "in_terminal", lambda self, pid=None: True)
    monkeypatch.setattr(AgentAdapter, "desktop_app", lambda self: None)
    monkeypatch.setattr(Posix, "login_path", lambda self, timeout=0: None)
    # The login shell is never run: its environment is the base it starts from.
    monkeypatch.setattr(Posix, "login_env", lambda self, timeout=0: self.launch_env())
    monkeypatch.setattr(MacOS, "terminals", lambda self: [{"id": "terminal", "name": "Terminal"}])
    yield
    places.forget()


_REAL_PLACES: dict = {}


@pytest.fixture
def real_places(monkeypatch):
    """Undo ``no_machine_places`` for the login shell's path, the terminals
    and whether a session runs in one (a test then gives them a machine of
    its own)."""
    from orbital_plugin.core.hostos.macos import MacOS
    from orbital_plugin.core.hostos.posix import Posix
    monkeypatch.setattr(Posix, "login_path", _REAL_PLACES["login_path"])
    monkeypatch.setattr(Posix, "login_env", _REAL_PLACES["login_env"])
    monkeypatch.setattr(MacOS, "terminals", _REAL_PLACES["terminals"])
    monkeypatch.setattr(MacOS, "in_terminal", _REAL_PLACES["in_terminal"])


@pytest.fixture
def real_find_command(monkeypatch):
    """Undo ``no_agent_commands``: each adapter's own ``find_command``."""
    from orbital_plugin.core import agents
    from orbital_plugin.core.agents.base import AgentAdapter
    for a in agents.known():
        monkeypatch.setattr(type(a), "find_command", AgentAdapter.find_command)


@pytest.fixture
def no_installed_orbit(tmp_path, monkeypatch):
    """No ``orbit`` where the installer puts it (``core/install.py``
    ``installed``), so every printed command names the program ``orbit``,
    whether or not this machine has a real install."""
    from orbital_plugin.core import install
    monkeypatch.setattr(install, "installed", lambda: str(tmp_path / "no-install" / "orbit"))
