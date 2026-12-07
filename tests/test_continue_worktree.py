# SPDX-License-Identifier: GPL-3.0-or-later
""""Continue" in a git worktree that sits outside its project's folder
(``git worktree add ../proj-wt``): the folder is routed to the project
through git, and the worktree's own sessions are offered with the
project's, by the subfolder rule (from a deeper folder, every folder on
the way up to the worktree's root). A worktree inside the project, a
folder in no repository and a worktree of a repository that is no project
are as before. Real ``git worktree add`` in a temporary folder; invented
sessions of both agents."""

from __future__ import annotations

import io
import os
import shutil
import sqlite3
import subprocess

import pytest

from agent_side import event, register, run_hook
from orbital_plugin import hooks, mcp_server
from orbital_plugin.core import events, recap, route

from test_recap import _epoch, claude_session, codex_rollout, proj  # noqa: F401  (the fixture)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="no git")

GIT = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
WT_SID = "66666666-0000-4000-8000-000000000001"
WT_CX = "019a0000-0000-7000-8000-0000000000e1"
WEB_SID = "66666666-0000-4000-8000-000000000002"
DEEP_SID = "66666666-0000-4000-8000-000000000003"
OTHER_WT_SID = "66666666-0000-4000-8000-000000000004"


def _repo(folder: str) -> None:
    subprocess.run([*GIT, "init", "-q", folder], check=True)
    subprocess.run([*GIT, "-C", folder, "commit", "-q", "--allow-empty", "-m", "x"], check=True)


def _worktree(repo: str, at: str) -> str:
    subprocess.run([*GIT, "-C", repo, "worktree", "add", "-q", at], check=True)
    return at


def _codex_thread(home: str, folder: str, tid: str, at: str, text: str, title: str) -> str:
    path = codex_rollout(home, folder, tid, at, [(text, "好的。")])
    con = sqlite3.connect(os.path.join(home, ".codex", "state_5.sqlite"))
    con.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,0)",
                (tid, path, folder, title, text, _epoch(at), "cli", "", "codex_cli_rs"))
    con.commit()
    con.close()
    return path


@pytest.fixture
def wt(proj):  # noqa: F811
    """``proj``'s folder made a git repository and registered as "Proj",
    with a worktree beside it (``work/proj-wt``) holding an afternoon's
    sessions newer than any of the project folder's: Claude Code's in its
    root (2026-11-20) and Codex's (2026-11-19); a Claude Code session in
    ``proj-wt/web`` (2026-11-21) and one in ``proj-wt/web/src``
    (2026-11-22); and a second worktree (``work/proj-wt2``) with the newest
    session of all, which is never the first one's."""
    from agent_os.onboarding import session_import
    home, folder, f = proj
    _repo(folder)
    work = os.path.dirname(folder)
    tree = _worktree(folder, os.path.join(work, "proj-wt"))
    other = _worktree(folder, os.path.join(work, "proj-wt2"))
    web = os.path.join(tree, "web")
    src = os.path.join(web, "src")
    os.makedirs(src)
    f["wt"] = claude_session(home, tree, WT_SID, [
        ("2026-11-20T15:00:00Z", "Afternoon in the worktree: fix the loader", "Fixed it.")],
        title="Afternoon in the worktree")
    f["wt-codex"] = _codex_thread(home, tree, WT_CX, "2026-11-19T15:00:00Z",
                                  "在工作树里修好导出", "工作树里的导出")
    f["web"] = claude_session(home, web, WEB_SID, [
        ("2026-11-21T15:00:00Z", "Worktree web page", "Done.")])
    f["deep"] = claude_session(home, src, DEEP_SID, [
        ("2026-11-22T15:00:00Z", "Deep in the worktree", "Done deep.")])
    f["other-wt"] = claude_session(home, other, OTHER_WT_SID, [
        ("2026-11-23T15:00:00Z", "The other worktree's work", "Done.")])
    session_import.clear_cache()
    register([("Proj", folder)])
    return home, folder, tree, f


PROJECTS = ["codex", "bookkeeping", "orbital", "own"]


def test_a_worktree_outside_the_project_offers_its_own_sessions_first(wt):
    home, folder, tree, f = wt
    p = route.route(tree)
    assert p.via == "git" and p.workspace == folder
    assert os.path.realpath(p.checkout) == os.path.realpath(tree)
    got = recap.project_sessions(folder, folder=tree)
    assert [s.path for s in got] == [f["wt"], f["wt-codex"], *[f[k] for k in PROJECTS]]
    assert [s.folder for s in got[:2]] == [tree, tree] and got[2].folder is None
    # A folder below the worktree's root, and the other worktree, are not its.
    assert f["web"] not in [s.path for s in got] and f["other-wt"] not in [s.path for s in got]
    # From the project folder, as before: no worktree's sessions.
    assert [s.path for s in recap.project_sessions(folder, folder=folder)] == \
        [f[k] for k in PROJECTS]


def test_the_bare_word_in_a_worktree_continues_its_afternoon_in_either_agent(wt):
    home, folder, tree, f = wt
    out = run_hook("codex", event("prompt", tree, prompt="continue", session_id="cx-new",
                                  transcript_path=os.path.join(home, "none.jsonl")))
    assert "Afternoon in the worktree: fix the loader" in out["hookSpecificOutput"]["additionalContext"]
    assert out["systemMessage"].startswith("Continuing · Claude Code · Afternoon in the worktree")
    last = [e for e in events.read() if e["event"] == "continue"][-1]
    assert last["from"]["workspace"] == tree and last["workspace"] == folder
    # Claude Code, asking from the afternoon's own session: Codex's, in the worktree.
    out = run_hook("claude-code", event("prompt", tree, prompt="继续", session_id=WT_SID,
                                        transcript_path=os.path.join(home, "none.jsonl")))
    assert "在工作树里修好导出" in out["hookSpecificOutput"]["additionalContext"]


def test_the_continue_list_in_a_worktree_has_its_sessions_and_a_pick_resolves(wt):
    home, folder, tree, f = wt
    for slug, command in (("claude-code", "/orbit:continue"), ("codex", "$orbit:continue")):
        out = run_hook(slug, event("prompt", tree, prompt=command, session_id=f"ask-{slug}",
                                   transcript_path=""))
        ctx = out["hookSpecificOutput"]["additionalContext"]
        lines = ctx[len(hooks.LIST_LEAD):].splitlines()
        assert lines[0] == "This project · Proj"
        assert lines[1].startswith("1. Claude Code · Afternoon in the worktree · ")
        assert lines[2].startswith("2. Codex · 工作树里的导出 · ")
        assert not any("other worktree" in ln for ln in lines)
        out = run_hook(slug, event("prompt", tree, prompt="2", session_id=f"ask-{slug}",
                                   transcript_path=""))
        ctx = out["hookSpecificOutput"]["additionalContext"]
        assert ctx.startswith(hooks.PICK_LEAD) and "在工作树里修好导出" in ctx
        assert "from this folder" in ctx
    # The tool server in the worktree agrees.
    server = mcp_server.Server("codex", io.BytesIO(), folder=tree)
    text, err = server._continue({})
    assert not err and text.startswith("Continuing · Claude Code · Afternoon in the worktree · ")
    text, err = server._continue({"list": True})
    assert not err and text.splitlines()[1].startswith("1. Claude Code · Afternoon in the worktree")


def test_a_deeper_folder_of_a_worktree_offers_every_folder_up_to_its_root(wt):
    home, folder, tree, f = wt
    src = os.path.join(tree, "web", "src")
    got = recap.project_sessions(folder, folder=src)
    assert [s.path for s in got] == [f["deep"], f["web"], f["wt"], f["wt-codex"],
                                     *[f[k] for k in PROJECTS]]
    assert [s.folder for s in got[:4]] == [src, os.path.join(tree, "web"), tree, tree]
    out = run_hook("codex", event("prompt", src, prompt="continue", session_id="cx-deep",
                                  transcript_path=os.path.join(home, "none.jsonl")))
    assert "Deep in the worktree" in out["hookSpecificOutput"]["additionalContext"]
    assert recap.pick(folder, ref=f"claude-code:{WT_SID}", folder=src).path == f["wt"]


def test_a_worktree_inside_the_project_is_still_a_subfolder(wt):
    from agent_os.onboarding import session_import
    home, folder, tree, f = wt
    inner = _worktree(folder, os.path.join(folder, ".claude", "worktrees", "agent-1"))
    mine = claude_session(home, inner, "66666666-0000-4000-8000-000000000010", [
        ("2026-11-24T15:00:00Z", "Inside the project's worktree", "Done.")])
    session_import.clear_cache()
    p = route.route(inner)
    assert p.via == "folder" and p.checkout is None
    got = recap.project_sessions(folder, folder=inner)
    assert [s.path for s in got] == [mine, *[f[k] for k in PROJECTS]]


def test_a_worktree_of_a_repository_that_is_no_project_is_as_before(wt):
    # A folder in no project reads its git main root's sessions only (the
    # stand-in's folder), never the worktree's own.
    from agent_os.onboarding import session_import
    home, folder, tree, f = wt
    work = os.path.dirname(folder)
    loose = os.path.join(work, "loose")
    os.makedirs(loose)
    _repo(loose)
    loose_wt = _worktree(loose, os.path.join(work, "loose-wt"))
    main = claude_session(home, loose, "66666666-0000-4000-8000-000000000020", [
        ("2026-11-10T15:00:00Z", "Loose main work", "Done.")])
    claude_session(home, loose_wt, "66666666-0000-4000-8000-000000000021", [
        ("2026-11-24T15:00:00Z", "Loose worktree work", "Done.")])
    session_import.clear_cache()
    assert route.route(loose_wt) is None
    stand_in = route.folder_only(loose_wt)
    assert os.path.realpath(stand_in.workspace) == os.path.realpath(loose)
    assert [s.path for s in recap.project_sessions(stand_in.workspace, folder=loose_wt)] == [main]
    out = run_hook("codex", event("prompt", loose_wt, prompt="continue", session_id="cx-loose",
                                  transcript_path=os.path.join(home, "none.jsonl")))
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert "Loose main work" in ctx and "Loose worktree work" not in ctx


def test_a_folder_in_no_repository_is_as_before(wt):
    from agent_os.onboarding import session_import
    home, folder, tree, f = wt
    plain = os.path.join(os.path.dirname(folder), "plain")
    os.makedirs(os.path.join(plain, "web"))
    register([("Proj", folder), ("Plain", plain)])
    mine = claude_session(home, os.path.join(plain, "web"), "66666666-0000-4000-8000-000000000030",
                          [("2026-11-24T15:00:00Z", "Plain web work", "Done.")])
    top = claude_session(home, plain, "66666666-0000-4000-8000-000000000031",
                         [("2026-11-23T15:00:00Z", "Plain work", "Done.")])
    session_import.clear_cache()
    assert route.route(os.path.join(plain, "web")).via == "folder"
    assert [s.path for s in recap.project_sessions(plain, folder=os.path.join(plain, "web"))] == \
        [mine, top]
    alone = os.path.join(os.path.dirname(folder), "alone")
    os.makedirs(alone)
    solo = claude_session(home, alone, "66666666-0000-4000-8000-000000000032",
                          [("2026-11-24T15:00:00Z", "Alone work", "Done.")])
    session_import.clear_cache()
    assert route.route(alone) is None and route.folder_only(alone).workspace == alone
    assert [s.path for s in recap.project_sessions(alone, folder=alone)] == [solo]
