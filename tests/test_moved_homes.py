# SPDX-License-Identifier: GPL-3.0-or-later
"""An agent's folder moved by its own variable (``CODEX_HOME``,
``CLAUDE_CONFIG_DIR``) is where every reader of Orbit looks while the home
read is the person's own: the scan, the first read, the search index and
the adapters' own lookups all ask the adapter (``agent_home``), never build
``~/.codex`` or ``~/.claude`` themselves. An invented home
(``ORBITAL_PLUGIN_SCAN_HOME``) still wins over the variables, as before."""

from __future__ import annotations

import os
import shutil

import pytest

from conftest import NOW


@pytest.fixture
def moved(world, tmp_path, monkeypatch):
    """The invented stores moved out of the person's home: ``HOME`` is an
    empty folder, ``CODEX_HOME`` and ``CLAUDE_CONFIG_DIR`` name the stores,
    and no invented home is set (the person's own home is read)."""
    home, state = world
    real = tmp_path / "person"
    real.mkdir()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    shutil.move(os.path.join(home, ".codex"), str(elsewhere / "codex-data"))
    shutil.move(os.path.join(home, ".claude"), str(elsewhere / "claude-config"))
    monkeypatch.setenv("HOME", str(real))
    monkeypatch.delenv("ORBITAL_PLUGIN_SCAN_HOME", raising=False)
    monkeypatch.setenv("CODEX_HOME", str(elsewhere / "codex-data"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(elsewhere / "claude-config"))
    return str(real), str(elsewhere), state


def test_the_scan_reads_the_moved_codex_and_claude_folders(moved):
    from orbital_plugin.core.scan import scan
    result = scan(now=NOW)
    assert result["sessions"]["codex"]["found"] == 6
    assert result["sessions"]["claude-code"]["found"] == 6


def test_the_first_read_and_the_index_read_the_moved_folders(moved):
    # The first read lists each reader's files with the scanner's home (the
    # person's own, as a string): the moved folders are still the ones read.
    from agent_os.onboarding.history import HistoryScanner

    from orbital_plugin.core.scan import SOURCES
    real, elsewhere, state = moved
    scanner = HistoryScanner(state, home=None, sources=list(SOURCES))
    files = {src.agent: src.session_files(scanner.home()) for src in SOURCES}
    assert len(files["codex"]) == 6
    assert all(f.startswith(os.path.join(elsewhere, "codex-data")) for f in files["codex"])
    assert len(files["claude-code"]) == 6
    assert all(f.startswith(os.path.join(elsewhere, "claude-config")) for f in files["claude-code"])


def test_the_adapters_own_lookups_honour_the_variables_for_the_persons_home(moved):
    from orbital_plugin.core import agents, paths
    real, elsewhere, _state = moved
    codex, claude = agents.get("codex"), agents.get("claude-code")
    # Asked with the person's home spelled out, as most callers do
    # (``paths.home()``), or with nothing.
    for home in (None, paths.home(), real):
        assert codex.agent_home(home) == os.path.join(elsewhere, "codex-data")
        assert claude.agent_home(home) == os.path.join(elsewhere, "claude-config")
    assert codex.global_instructions(paths.home()) == os.path.join(elsewhere, "codex-data", "AGENTS.md")
    assert claude.global_instructions(paths.home()) == os.path.join(elsewhere, "claude-config",
                                                                    "CLAUDE.md")


def test_an_invented_home_still_wins_over_the_variables(world, monkeypatch, tmp_path):
    # ORBITAL_PLUGIN_SCAN_HOME is a scratch run: the person's CODEX_HOME must
    # not pull it back to their real sessions.
    home, _state = world
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "nowhere-codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "nowhere-claude"))
    from orbital_plugin.core import agents
    from orbital_plugin.core.scan import scan
    result = scan(now=NOW)
    assert result["sessions"]["codex"]["found"] == 6
    assert result["sessions"]["claude-code"]["found"] == 6
    assert agents.get("codex").agent_home(home) == os.path.join(home, ".codex")
    assert agents.get("claude-code").agent_home(home) == os.path.join(home, ".claude")
