# SPDX-License-Identifier: GPL-3.0-or-later
"""MiniMax Code's data folder moved by its own variable (``MINIMAX_DATA_DIR``)
is where Orbit reads while the home read is the person's own, as with
``CODEX_HOME`` and ``CLAUDE_CONFIG_DIR`` (``tests/test_moved_homes.py``): the
scan lists its sessions there and the adapter's own lookups follow it. An
invented home (``ORBITAL_PLUGIN_SCAN_HOME``) still wins."""

from __future__ import annotations

import os
import shutil
import sqlite3

from conftest import NOW
from test_reopen import mm_session


def _moved(world, tmp_path, monkeypatch):
    home, _state = world
    work = os.path.join(home, "work", "receipts")
    os.makedirs(work, exist_ok=True)
    path = mm_session(home, work)
    # the runtime row names its folder, as MiniMax writes it (the folder list reads it)
    v2 = os.path.join(home, ".minimax", "v2")
    rel = os.path.relpath(os.path.dirname(path), os.path.join(v2, "sessions")).replace(os.sep, "/")
    con = sqlite3.connect(os.path.join(v2, "sqlite", "runtime-state.sqlite"))
    con.execute("UPDATE local_runtime_sessions SET history_relative_dir=?", (rel,))
    con.commit()
    con.close()
    real = tmp_path / "person"
    real.mkdir()
    data = tmp_path / "elsewhere" / "minimax-data"
    data.parent.mkdir()
    shutil.move(os.path.join(home, ".minimax"), str(data))
    monkeypatch.setenv("HOME", str(real))
    monkeypatch.delenv("ORBITAL_PLUGIN_SCAN_HOME", raising=False)
    monkeypatch.setenv("MINIMAX_DATA_DIR", str(data))
    return str(real), str(data)


def test_the_scan_reads_minimax_s_moved_data_folder(world, tmp_path, monkeypatch):
    from orbital_plugin.core.scan import scan
    _real, _data = _moved(world, tmp_path, monkeypatch)
    assert scan(now=NOW)["sessions"]["minimax-code"]["found"] == 1


def test_minimax_s_own_lookups_follow_its_variable_for_the_persons_home(world, tmp_path, monkeypatch):
    from orbital_plugin.core import agents, paths
    real, data = _moved(world, tmp_path, monkeypatch)
    mm = agents.get("minimax-code")
    for home in (None, paths.home(), real):
        assert mm.agent_home(home) == data
    files = mm.reader().session_files(real)
    assert len(files) == 1 and files[0].startswith(os.path.join(data, "v2", "sessions"))


def test_an_invented_home_still_wins_over_minimax_s_variable(world, tmp_path, monkeypatch):
    from orbital_plugin.core import agents
    from orbital_plugin.core.scan import scan
    home, _state = world
    work = os.path.join(home, "work", "receipts")
    os.makedirs(work, exist_ok=True)
    mm_session(home, work)
    monkeypatch.setenv("MINIMAX_DATA_DIR", str(tmp_path / "nowhere-minimax"))
    assert scan(now=NOW)["sessions"]["minimax-code"]["found"] == 1
    assert agents.get("minimax-code").agent_home(home) == os.path.join(home, ".minimax")


def test_a_folder_s_own_list_reads_minimax_s_moved_data_folder(world, tmp_path, monkeypatch):
    """``/orbit:continue``'s list of a folder (``native.list_sessions``, the
    app's per-agent listings) finds the session where MiniMax keeps it."""
    from orbital_plugin.core.agents import native
    home, _state = world
    _real, data = _moved(world, tmp_path, monkeypatch)
    work = os.path.join(home, "work", "receipts")
    found = native.list_sessions(work, ["minimax-code"], home=None)
    assert [x.native.agent for x in found] == ["minimax-code"]
    assert found[0].native.path.startswith(os.path.join(data, "v2", "sessions"))
