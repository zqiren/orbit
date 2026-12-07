# SPDX-License-Identifier: GPL-3.0-or-later
"""The page builders' harness (docs/build/pages-dev.md): the static folder
override the window serves, and the invented home of
``tools/make_front_fixture.py --pages`` (what every page needs to show)."""

from __future__ import annotations

import importlib.util
import os
import sys
import urllib.request

import pytest

from orbital_plugin import app as plugin_app
from orbital_plugin.core import agents, memory, paths

TOOLS = os.path.join(os.path.dirname(__file__), os.pardir, "tools")


def _static(folder, marker: str) -> str:
    folder.mkdir(parents=True)
    (folder / "index.html").write_text(f"<!doctype html><title>{marker}</title>")
    return str(folder)


def _get(srv, path: str) -> str:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(f"http://127.0.0.1:{srv.port}{path}",
                                 headers={"Cookie": f"orbital_plugin_{srv.port}={srv.token}"})
    with opener.open(req, timeout=10) as resp:
        return resp.read().decode()


def test_the_static_folder_override(world, tmp_path, monkeypatch):
    assert paths.static_dir("/pkg/static") == "/pkg/static"
    scratch = _static(tmp_path / "scratch-static", "scratch build")
    monkeypatch.setenv(paths.STATIC_ENV, scratch)
    assert paths.static_dir("/pkg/static") == scratch
    srv, live = plugin_app.build_server()
    srv.start()
    try:
        assert "scratch build" in _get(srv, "/")
    finally:
        srv.shutdown()
    # An explicit folder still wins over the variable (the tests' own servers).
    own = _static(tmp_path / "own", "own build")
    srv, live = plugin_app.build_server(static_dir=own)
    srv.start()
    try:
        assert "own build" in _get(srv, "/")
    finally:
        srv.shutdown()


@pytest.fixture(scope="module")
def pages_home(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("make_front_fixture", os.path.join(TOOLS, "make_front_fixture.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["make_front_fixture"] = mod
    spec.loader.exec_module(mod)
    return mod.make(str(tmp_path_factory.mktemp("fx")), None, pages=True)


RICH = ("atlas-api", "data-pipeline-migration-2026-warehouse-to-lakehouse", "订单对账脚本与月度财务报表自动生成工具")


def test_the_invented_projects_have_all_four_memory_files_marked_by_both_agents_and_the_user(pages_home):
    for name in RICH:
        mem = memory.read_memory(os.path.join(pages_home, "work", name))
        assert [f["exists"] for f in mem["files"]] == [True] * 4, name
        entries = [e for f in mem["files"] for e in f["entries"]]
        assert {e["by"] for e in entries} >= {"claude-code", "codex", None}, name
        assert any(e["edited"] and not e["by"] for e in entries), name
        assert all(e["session"].startswith(e["by"] + ":") for e in entries if e["by"]), name
        assert any(e["detail"] for e in entries), name


@pytest.mark.parametrize("name", RICH)
def test_the_invented_memory_takes_the_plugins_own_writes(pages_home, name, tmp_path):
    """The hidden line sits right under its bullet, as the app writes it, so
    add, edit and remove are not refused and every other entry stays once,
    with its marks and detail (the plugin's state folder is the test's own)."""
    import shutil
    ws = str(tmp_path / "ws")
    shutil.copytree(os.path.join(pages_home, "work", name), ws)
    keep = ("id", "text", "detail", "by", "session", "edited", "created")
    for key in memory.ENTRY_FILES:
        before = [{k: e[k] for k in keep} for e in memory.read_file(ws, key)["entries"]]
        assert len(before) >= 3, (name, key)
        memory.add_entry(ws, key, f"A new {key} entry.", detail="  - its detail")
        memory.edit_entry(ws, key, before[0]["id"], before[0]["text"] + " (reworded)")
        memory.remove_entry(ws, key, before[-1]["id"])
        after = {e["text"]: {k: e[k] for k in keep} for e in memory.read_file(ws, key)["entries"]}
        assert len(after) == len(before) + 1 - 1, (name, key)   # no entry read twice
        for e in before[1:-1]:
            assert after[e["text"]] == e, (name, key)
        edited = after[before[0]["text"] + " (reworded)"]
        same = ("detail", "by", "session") + (("id",) if key != "state" else ())   # a reworded state line gets a new id
        assert [edited[k] for k in same] == [before[0][k] for k in same], (name, key)
        assert before[-1]["text"] not in after and after[f"A new {key} entry."]["detail"] == "- its detail"


def test_the_invented_projects_are_repositories_with_files_of_every_previewed_type(pages_home):
    folder = os.path.join(pages_home, "work", RICH[0])
    assert os.path.isdir(os.path.join(folder, ".git"))
    exts = {os.path.splitext(f)[1] for _, _, fs in os.walk(folder) for f in fs}
    assert exts >= {".md", ".py", ".tsx", ".json", ".yaml", ".csv", ".sql", ".txt", ".svg", ".png", ".html",
                    ".pdf", ".docx", ".xlsx"}
    with open(os.path.join(folder, "docs", "img", "dashboard.png"), "rb") as fh:
        assert fh.read(8) == b"\x89PNG\r\n\x1a\n"


def test_the_invented_user_level(pages_home):
    lines = memory.preference_lines(open(os.path.join(pages_home, "orbital", "user_memory.md"), encoding="utf-8").read())
    assert len(lines) >= 4 and any(x["project"] for x in lines) and any(not x["project"] for x in lines)
    for slug in ("claude-code", "codex"):
        a = agents.get(slug)
        cons = a.connectors(pages_home)
        assert {c["kind"] for c in cons} == {"command", "url"}, slug
        assert not any("invented" in str(c["target"]) for c in cons), slug   # keys never reach the answer
        assert os.path.isfile(a.global_instructions(pages_home)), slug
    for root in (".agents/skills", ".claude/skills", ".codex/skills"):
        assert any(os.path.isfile(os.path.join(pages_home, root, d, "SKILL.md"))
                   for d in os.listdir(os.path.join(pages_home, root)))


def test_the_invented_sessions_are_conversations_of_both_agents(pages_home):
    import json
    claude = [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(pages_home, ".claude", "projects"))
              for f in fs if f.endswith(".jsonl") and "subagents" not in dp]
    codex = [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(pages_home, ".codex", "sessions")) for f in fs]
    rich = [p for p in claude if "atlas-api" in p]
    turns = [sum(1 for ln in open(p, encoding="utf-8") if '"type": "user"' in ln and '"content": "' in ln) for p in rich]
    assert max(turns) >= 3
    limited = [p for p in rich if "rate_limit" in open(p, encoding="utf-8").read()]
    assert len(limited) == 1
    cx_turns = [sum(1 for ln in open(p, encoding="utf-8") if json.loads(ln).get("payload", {}).get("role") == "user")
                for p in codex]
    assert max(cx_turns) >= 3


# --pi: a third agent's sessions (pi: read, never started), behind the flag

@pytest.fixture(scope="module")
def pages_home_pi(tmp_path_factory, pages_home):
    mod = sys.modules["make_front_fixture"]
    return mod.make(str(tmp_path_factory.mktemp("fxpi")), None, pages=True, pi=True)


def _store(home: str, *parts: str) -> dict[str, bytes]:
    """The files under ``home/parts``, the home's own path (and its encoded form in folder names) taken out."""
    root, enc = os.path.join(home, *parts), home.strip("/").replace("/", "-")
    return {os.path.relpath(os.path.join(dp, f), root).replace(enc, "~"):
            open(os.path.join(dp, f), "rb").read().replace(home.encode(), b"~")
            for dp, _, fs in os.walk(root) for f in fs}


def test_without_the_flag_there_is_no_pi_store(pages_home):
    assert not os.path.exists(os.path.join(pages_home, ".pi"))


def test_the_flag_adds_pi_sessions_and_changes_nothing_else(pages_home, pages_home_pi):
    # the two agents' stores and the memory files are the same files as without the flag
    for store in ((".claude", "projects"), (".codex", "sessions")):
        assert _store(pages_home, *store) == _store(pages_home_pi, *store)
    for name in RICH:
        assert _store(pages_home, "work", name, "orbital") == _store(pages_home_pi, "work", name, "orbital")


def test_the_pi_sessions_are_read_by_pis_reader_in_six_projects(pages_home_pi):
    from agent_os.onboarding.sources.pi import SOURCE
    files = SOURCE.session_files(pages_home_pi)
    sessions = [SOURCE.read(p) for p in files]
    assert len(files) == 21 and all(sessions)
    work = os.path.join(pages_home_pi, "work")
    by_project = {}
    for s in sessions:
        assert os.path.dirname(s.cwd) == work
        by_project.setdefault(os.path.basename(s.cwd), []).append(s)
    assert len(by_project) == 6 and set(RICH) <= set(by_project)
    # each writes files of its project, in the rich ones files on disk (so a file's lineage has pi in it)
    for s in sessions:
        written = {**s.edits, **s.creates}
        assert written and all(p.startswith(s.cwd + os.sep) for p in written)
        if os.path.basename(s.cwd) in RICH:
            assert all(os.path.isfile(p) for p in written)
    # words a search finds in all three agents' sessions of atlas-api
    assert any("webhook" in (s.title or s.first_user_text or "").lower() for s in by_project["atlas-api"])
