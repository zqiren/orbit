# SPDX-License-Identifier: GPL-3.0-or-later
"""``orbital scan``: the person's view and the ``--json`` object."""

from __future__ import annotations

import json

import pytest
from conftest import NOW

from orbital_plugin import cli
from orbital_plugin.cli import cell_width, fit


@pytest.fixture(autouse=True)
def _hundred_columns(monkeypatch):
    monkeypatch.setenv("COLUMNS", "100")


def _run(capsys, *argv) -> str:
    assert cli.main(list(argv), now=NOW) == 0
    return capsys.readouterr().out


def test_json_shape(world, capsys):
    data = json.loads(_run(capsys, "scan", "--json"))
    assert set(data) == {"schema", "scanned_at", "home", "seconds", "files", "sessions",
                         "unplaced_sessions", "unfinished", "projects", "latest"}
    assert data["schema"] == 1
    # Each agent's newest kept session, wherever it ran (orbital first-run).
    assert set(data["latest"]) == {"claude-code", "codex"}
    for item in data["latest"].values():
        assert set(item) == {"session_id", "folder", "at", "user_text", "session_file"}
    assert isinstance(data["seconds"], float)
    assert set(data["files"]) == {"listed", "parsed"}
    # Every agent Orbit reads has its counts, zero included.
    assert set(data["sessions"]) == {"claude-code", "codex", "pi", "kimi-code", "minimax-code",
                                      "cursor", "antigravity", "dsh", "opencode", "kilo-code",
                                      "hermes", "workbuddy"}
    for counts in data["sessions"].values():
        assert set(counts) == {"found", "kept"}
    assert data["unfinished"]
    for u in data["unfinished"]:
        assert set(u) == {"agent", "session_id", "session_file", "user_text", "at", "cause",
                          "detail", "resets_at", "project", "project_name"}
    assert data["projects"]
    for p in data["projects"]:
        assert set(p) == {"name", "folder", "sessions", "last_activity", "is_git",
                          "has_instructions", "minor"}
        assert set(p["sessions"]) == {"claude-code", "codex", "pi", "kimi-code", "minimax-code",
                                          "cursor", "antigravity", "dsh", "opencode", "kilo-code",
                                          "hermes", "workbuddy"}


def test_text_view(world, capsys):
    out = _run(capsys, "scan")
    lines = out.splitlines()
    assert lines[0].startswith("6 Claude Code and 6 Codex sessions · 2 projects")
    assert "Didn't finish" in lines
    assert "Projects" in lines
    unfinished = [ln for ln in lines[lines.index("Didn't finish") + 1:lines.index("Projects")]
                  if ln.strip()]
    # Two lines each: agent, the user's last words, when; then project and cause.
    assert unfinished[0].lstrip().startswith("Claude Code  Split the importer")
    assert unfinished[0].endswith("30m ago")
    assert "atlas · Usage limit · back at" in unfinished[1]
    assert unfinished[2].lstrip().startswith("Codex")
    assert "把标签页改成侧边栏" in unfinished[2]
    assert "鲸鱼笔记 · Stopped" in unfinished[3]
    projects = lines[lines.index("Projects") + 1:]
    assert projects[0].lstrip().startswith("atlas")
    assert "Claude Code 2 · Codex 1" in projects[0]
    assert projects[1].lstrip().startswith("鲸鱼笔记")
    assert any("1 more folder with one or two conversations" in ln for ln in projects)
    assert all(cell_width(ln) <= 100 for ln in lines)


def test_rows_line_up_with_chinese_text(world, capsys):
    out = _run(capsys, "scan")
    lines = out.splitlines()
    unfinished = [ln for ln in lines[lines.index("Didn't finish") + 1:lines.index("Projects")]
                  if ln.strip()]
    # The "when" column ends every first line at the same display width, with
    # English and Chinese words alike; so do the project rows.
    assert {cell_width(ln) for ln in unfinished[0::2]} == {100}
    projects = [ln for ln in lines[lines.index("Projects") + 1:] if "Codex" in ln]
    assert {cell_width(ln) for ln in projects} == {100}


def test_fit_truncates_by_display_width():
    assert fit("abcdef", 4) == "abc…"
    assert cell_width(fit("把标签页改成侧边栏", 9)) <= 9
    assert fit("把标签页改成侧边栏", 9).endswith("…")
    assert cell_width(fit("short", 9)) == 9  # padded
