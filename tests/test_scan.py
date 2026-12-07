# SPDX-License-Identifier: GPL-3.0-or-later
"""The scan on the invented stores: projects, "Didn't finish", noise, and
that it writes nothing but its cache under the plugin's state folder."""

from __future__ import annotations

import os

from conftest import NOW, snapshot

from orbital_plugin.core.scan import scan

ATLAS_LIMIT = "0a1b2c3d-0000-4000-8000-000000000002"
ATLAS_SDK = "0a1b2c3d-0000-4000-8000-000000000003"
TMP_SESSION = "0a1b2c3d-0000-4000-8000-000000000004"
HOME_SESSION = "0a1b2c3d-0000-4000-8000-000000000006"
WHALE_ABORTED = "019a0000-0000-7000-8000-00000000b003"
WHALE_OLD = "019a0000-0000-7000-8000-00000000b004"
SHORT_CHINESE = "019a0000-0000-7000-8000-00000000b005"


def test_sessions_found_and_kept_per_agent(world):
    result = scan(now=NOW)
    # Found: every file that holds a conversation. Kept: without Orbital's own
    # runs (the sdk-py session) and the temp-folder session. The one-turn
    # Chinese chat with no space in it is kept (core/noise.py).
    # Every agent Orbit reads has its counts; the fixture has no store of
    # the others.
    assert result["sessions"] == {
        "claude-code": {"found": 6, "kept": 4},
        "codex": {"found": 6, "kept": 6},
        "pi": {"found": 0, "kept": 0},
        "kimi-code": {"found": 0, "kept": 0},
        "minimax-code": {"found": 0, "kept": 0},
        "cursor": {"found": 0, "kept": 0},
        "antigravity": {"found": 0, "kept": 0},
        "dsh": {"found": 0, "kept": 0},
        "opencode": {"found": 0, "kept": 0},
        "kilo-code": {"found": 0, "kept": 0},
        "hermes": {"found": 0, "kept": 0},
        "workbuddy": {"found": 0, "kept": 0},
    }


def test_a_short_chinese_chat_is_kept_while_the_vendored_rule_stays_the_apps(world):
    # The app's is_probe_text counts words by spaces, so a short Chinese
    # session read as a one-word probe and was dropped everywhere. The
    # vendored file is unchanged (its own function still says so); the
    # plugin's rule, put in its place, keeps such a session.
    from agent_os.onboarding import history
    from orbital_plugin.core import noise
    assert noise.APP_IS_PROBE_TEXT("导出成表格") is True
    assert history.is_probe_text is noise.is_probe_text
    assert noise.is_probe_text("导出成表格") is False
    assert noise.is_probe_text("帮我给这个库加一个命令行工具，并写测试") is False
    for probe in ("继续", "你好", "continue", "PING", "Reply with exactly OK", "", None):
        assert noise.is_probe_text(probe) is True, probe
    assert noise.is_probe_text("fix the parser") is False
    result = scan(now=NOW)
    whale = next(p for p in result["projects"] if p["name"] == "鲸鱼笔记")
    assert whale["sessions"]["codex"] == 5


def test_the_vendored_history_file_is_the_apps_byte_for_byte():
    # The fix is the plugin's own layer: the manifest's hash of the vendored
    # file still matches the file on disk.
    import hashlib
    import json
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor")
    manifest = json.load(open(os.path.join(root, "MANIFEST.json")))
    entries = manifest.get("files") or manifest
    rel = "agent_os/onboarding/history.py"
    want = entries[rel] if isinstance(entries, dict) else next(
        e for e in entries if e.get("path") == rel)
    want = want.get("sha256") if isinstance(want, dict) else want
    with open(os.path.join(root, rel), "rb") as fh:
        assert hashlib.sha256(fh.read()).hexdigest() == want


def test_projects_by_folder_ranked_by_recent_activity(world):
    home, _ = world
    projects = scan(now=NOW)["projects"]
    assert [p["name"] for p in projects] == ["atlas", "鲸鱼笔记", "sketch"]
    atlas, whale, sketch = projects
    # Both agents in one project; the Orbital-started run is not counted.
    assert atlas["folder"] == os.path.join(home, "work", "atlas")
    assert atlas["sessions"] == {"claude-code": 2, "codex": 1, "pi": 0, "kimi-code": 0,
                                 "minimax-code": 0, "cursor": 0, "antigravity": 0, "dsh": 0,
                                 "opencode": 0, "kilo-code": 0,
                                 "hermes": 0, "workbuddy": 0}
    assert atlas["has_instructions"] is True and atlas["minor"] is False
    assert atlas["last_activity"] == "2026-11-15T13:00:00+00:00"
    # A folder with no git and no CLAUDE.md is a project by having 3+ sessions.
    assert whale["sessions"] == {"claude-code": 0, "codex": 5, "pi": 0, "kimi-code": 0,
                                 "minimax-code": 0, "cursor": 0, "antigravity": 0, "dsh": 0,
                                 "opencode": 0, "kilo-code": 0,
                                 "hermes": 0, "workbuddy": 0}
    assert whale["minor"] is False
    # One session and nothing else: a small folder.
    assert sketch["sessions"] == {"claude-code": 1, "codex": 0, "pi": 0, "kimi-code": 0,
                                  "minimax-code": 0, "cursor": 0, "antigravity": 0, "dsh": 0,
                                 "opencode": 0, "kilo-code": 0,
                                 "hermes": 0, "workbuddy": 0}
    assert sketch["minor"] is True


def test_temp_folder_and_home_sessions_are_not_projects(world):
    home, _ = world
    result = scan(now=NOW)
    folders = {p["folder"] for p in result["projects"]}
    assert not any(f.startswith("/tmp") or f.startswith("/private/tmp") for f in folders)
    assert home not in folders
    # The session started in the home folder is kept but belongs to no project.
    assert result["unplaced_sessions"] == 1


def test_didnt_finish(world):
    home, _ = world
    unfinished = scan(now=NOW)["unfinished"]
    ids = [u["session_id"] for u in unfinished]
    # Newest first. Not the Orbital-started run, not the temp-folder session,
    # not the home-folder session (no project), not the one older than 30 days.
    assert ids == [ATLAS_LIMIT, WHALE_ABORTED]
    limit, aborted = unfinished
    assert limit["agent"] == "claude-code"
    assert limit["cause"] == "usage_limit"
    assert limit["resets_at"] == "2026-11-15T14:00:00+00:00"
    assert limit["user_text"].startswith("Split the importer into a reader and a writer")
    assert limit["project_name"] == "atlas"
    assert limit["project"] == os.path.join(home, "work", "atlas")
    assert limit["session_file"].endswith(ATLAS_LIMIT + ".jsonl")
    assert aborted["agent"] == "codex"
    assert aborted["cause"] == "interrupted"
    assert aborted["resets_at"] is None
    assert aborted["user_text"].startswith("把标签页改成侧边栏")
    assert aborted["project_name"] == "鲸鱼笔记"
    assert WHALE_OLD not in ids and ATLAS_SDK not in ids
    assert TMP_SESSION not in ids and HOME_SESSION not in ids


def test_a_passed_reset_is_not_shown(world):
    later = NOW.replace(hour=15)
    limit = scan(now=later)["unfinished"][0]
    assert limit["cause"] == "usage_limit" and limit["resets_at"] is None


def test_compressed_codex_rollout_is_read(world):
    home, _ = world
    zst = [f for f, _ in snapshot(home).items() if f.endswith(".jsonl.zst")]
    assert len(zst) == 1
    assert scan(now=NOW)["projects"][1]["sessions"]["codex"] == 5


def test_scan_changes_nothing_in_the_home_and_writes_only_its_state(world, tmp_path):
    home, state = world
    before_home = snapshot(home)
    before_all = snapshot(str(tmp_path))
    scan(now=NOW)
    scan(now=NOW)  # the second run reads the cache
    assert snapshot(home) == before_home
    created = set(snapshot(str(tmp_path))) - set(before_all)
    assert created, "the scan should keep a cache"
    assert all(os.path.join(str(tmp_path), f).startswith(state + os.sep) for f in created)


def test_second_scan_reads_from_the_cache(world):
    first = scan(now=NOW)
    second = scan(now=NOW)
    assert first["files"]["parsed"] == first["files"]["listed"] == 12
    assert second["files"]["parsed"] == 0
    assert second["projects"] == first["projects"]
    assert second["unfinished"] == first["unfinished"]
