# SPDX-License-Identifier: GPL-3.0-or-later
"""A dispatched Claude Code run's file (``ClaudeCode.headless_session_file``,
read by ``core/dispatch.py`` when the run ends) is looked up in the project
folder Claude Code itself names for the working folder
(``claude_short.project_dir_name``, ``tests/test_claude_project_name.py``):
for a folder with an emoji in its path, or a path whose name is over 200
characters, the app's older rule names another folder and the run's file
was never found."""

from __future__ import annotations

import os

import pytest

from orbital_plugin.core import agents
from orbital_plugin.core.agents import claude_short

NATIVE = "5d1c0000-0000-4000-8000-0000000000ab"


def _folders(tmp_path):
    rocket = tmp_path / "work" / "rocket-🚀"
    long = tmp_path / "work" / "/".join("a-rather-long-folder-name-%02d" % i for i in range(9))
    plain = tmp_path / "work" / "atlas-api"
    return [plain, rocket, long]


@pytest.mark.parametrize("which", ["plain", "emoji", "over 200"])
def test_a_headless_run_s_file_is_found_where_claude_code_wrote_it(tmp_path, monkeypatch, which):
    folder = _folders(tmp_path)[["plain", "emoji", "over 200"].index(which)]
    folder.mkdir(parents=True)
    root = tmp_path / "claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(root))
    adapter = agents.get("claude-code")
    assert adapter.agent_home() == str(root)
    name = claude_short.project_dir_name(str(folder))
    if which == "over 200":
        assert len(name) > 200
    run = root / "projects" / name / f"{NATIVE}.jsonl"
    run.parent.mkdir(parents=True)
    run.write_text('{"type":"user"}\n', encoding="utf-8")
    assert adapter.headless_session_file(NATIVE, str(folder)) == str(run)
    # by the folder's real path, as Claude Code records it
    link = tmp_path / "link"
    os.symlink(folder, link)
    assert adapter.headless_session_file(NATIVE, str(link)) == str(run)
    # nothing for another session, or an id that is a path
    assert adapter.headless_session_file("5d1c0000-0000-4000-8000-0000000000ff", str(folder)) is None
    assert adapter.headless_session_file("../" + NATIVE, str(folder)) is None
