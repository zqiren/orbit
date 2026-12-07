# SPDX-License-Identifier: GPL-3.0-or-later
"""``/continue``: the list of every local session (this project's first,
then every other set-up project's from the search index), its pages and
words, and the pick by number or ref, through the hook and the ``continue``
tool. The bare word "continue" is unchanged (tests/test_hooks.py). Invented
sessions only."""

from __future__ import annotations

import io
import json
import os
import re
import time

import pytest

from agent_side import event, register, run_hook
from orbital_plugin import hooks, mcp_server
from orbital_plugin.core import agents, events, recap, search
from orbital_plugin.core.agents import package
from orbital_plugin.core.search import Placed

from test_recap import claude_session, proj  # noqa: F401  (the fixture)

OTHER_SID = "22222222-0000-4000-8000-0000000000{:02d}"


@pytest.fixture
def machine(proj, tmp_path):  # noqa: F811
    """``proj``'s folder plus a second set-up project, "Beta", with 13
    sessions in the search index (the newest stopped at a usage limit)."""
    home, folder, f = proj
    other = os.path.join(home, "work", "other")
    placed = []
    for i in range(13):
        at = f"2026-11-{17 + i // 10:02d}T{8 + i % 10:02d}:00:00Z"
        path = claude_session(home, other, OTHER_SID.format(i), [
            (at, f"Beta task number {i} about the lighthouse", f"Beta reply {i}.")],
            title=f"Beta task {i}")
        placed.append(Placed("claude-code", OTHER_SID.format(i), path, f"Beta task {i}",
                             "proj_beta", other, at, stopped="usage_limit" if i == 12 else None))
    register([("Proj", folder), ("Beta", other)])
    r = search.refresh(sessions=placed, projects=[
        {"id": "proj_0", "name": "Proj", "workspace": folder},
        {"id": "proj_beta", "name": "Beta", "workspace": other}])
    assert r["indexed"] == 13
    return home, folder, other, f


def _lines(text: str) -> list[str]:
    return text.splitlines()


def test_the_list_is_this_project_first_then_the_others_newest_first(machine):
    home, folder, other, f = machine
    listing, text = recap.list_text(folder, project="Proj", agent="codex", command="/continue")
    lines = _lines(text)
    assert lines[0] == "This project · Proj"
    here = [s for _n, s in listing.items[:listing.here]]
    assert [s.agent for s in here][:1] == ["codex"] and all(s.workspace is None for s in here)
    i = lines.index("Other projects")
    assert lines[i + 1].startswith(f"{listing.here + 1}. Claude Code · Beta task 12 · Beta · ")
    assert lines[i + 1].endswith(" · did not finish")
    assert "did not finish" not in lines[i + 2] and len(lines) - i - 2 == 10   # 10 others + footer
    assert lines[-1] == ("More: /continue more · Words: /continue <words> · "
                         "Answer: a number or <agent>:<id>")       # the command given
    assert all(" · Proj · " not in ln for ln in lines[1:i])      # this project is not named


def test_more_numbers_on_and_words_narrow(machine):
    home, folder, other, f = machine
    first, _ = recap.list_text(folder, project="Proj", agent="codex", command="/continue")
    nxt, text = recap.list_text(folder, project="Proj", agent="codex", command="/continue",
                                more=True)
    assert nxt.page == 2
    assert nxt.items[0][0] == len(first.items) + 1
    assert [s.title for _n, s in nxt.items] == ["Beta task 2", "Beta task 1", "Beta task 0"]
    # The numbers of both pages are kept for the answer.
    assert recap.resolve_pick("1", folder, agent="codex").ref == first.items[0][1].ref
    assert recap.resolve_pick(str(nxt.items[-1][0]), folder, agent="codex").title == "Beta task 0"
    narrow, text = recap.list_text(folder, project="Proj", agent="codex", command="/continue",
                                   words="number 7")
    assert [s.title for _n, s in narrow.items] == ["Beta task 7"]


def test_the_list_needs_no_session_file_of_the_other_projects(machine, monkeypatch):
    home, folder, other, f = machine
    calls = []
    real = recap.project_sessions
    monkeypatch.setattr(recap, "project_sessions",
                        lambda ws, **kw: calls.append(ws) or real(ws, **kw))
    t = time.perf_counter()
    listing, _ = recap.list_text(folder, project="Proj", agent="codex", command="/continue")
    seconds = time.perf_counter() - t
    assert calls == [folder]                   # only this folder is listed from the stores
    assert len(listing.items) == listing.here + 10 and seconds < 1.0


def test_the_hook_shows_the_list_then_continues_a_pick_from_another_project(machine):
    home, folder, other, f = machine
    out = run_hook("claude-code", event("prompt", folder, prompt="/orbit:continue",
                                        session_id="ask-1", transcript_path=""))
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert ctx.startswith(hooks.LIST_LEAD) and "Other projects" in ctx and "systemMessage" not in out
    n = next(ln.split(".")[0] for ln in ctx.splitlines() if "Beta task 11 " in ln)
    out = run_hook("claude-code", event("prompt", folder, prompt=n, session_id="ask-1",
                                        transcript_path=""))
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert ctx.startswith(hooks.PICK_LEAD)
    assert f"from the project Beta, folder {other}" in ctx and "Beta task number 11" in ctx
    notice = out["systemMessage"]
    assert notice.startswith("Continuing · Claude Code · Beta task 11 · ")
    assert notice.endswith(" · Beta · " + recap.short_folder(other))
    last = [e for e in events.read() if e["event"] == "continue"][-1]
    assert last["via"] == "list" and last["from"]["workspace"] == other
    assert recap.pending_list("claude-code", folder) is None        # answered: forgotten
    # The same number again is an ordinary message now.
    assert run_hook("claude-code", event("prompt", folder, prompt=n, session_id="ask-1",
                                         transcript_path="")) == ""


def test_another_message_closes_the_list_and_other_sessions_ignore_it(machine):
    home, folder, other, f = machine
    run_hook("claude-code", event("prompt", folder, prompt="/orbit:continue Beta",
                                  session_id="ask-2", transcript_path=""))
    assert recap.pending_list("claude-code", folder)["words"] == "Beta"
    # Another session in the same folder answering "1" is not a pick.
    assert run_hook("claude-code", event("prompt", folder, prompt="1", session_id="other",
                                         transcript_path="")) == ""
    assert recap.pending_list("claude-code", folder) is not None
    run_hook("claude-code", event("prompt", folder, prompt="thanks, never mind",
                                  session_id="ask-2", transcript_path=""))
    assert recap.pending_list("claude-code", folder) is None


def test_the_tool_lists_and_picks_by_number_or_by_ref(machine):
    home, folder, other, f = machine
    server = mcp_server.Server("codex", io.BytesIO(), folder=folder)
    text, err = server._continue({"list": True})
    assert not err and text.splitlines()[0] == "This project · Proj"
    text, err = server._continue({"list": True, "more": True})
    assert not err and "Beta task 0" in text
    n = next(ln.split(".")[0] for ln in text.splitlines() if "Beta task 0 " in ln)
    text, err = server._continue({"session": n})
    assert not err and text.startswith("Continuing · Claude Code · Beta task 0 · ")
    text, err = server._continue({"session": f"claude-code:{OTHER_SID.format(5)}"})
    assert not err and "Beta task number 5" in text and " · Beta · " in text.splitlines()[0]
    assert server._continue({"session": "99"}) == ("No such number in the last list.", True)
    text, err = server._continue({"words": "lighthouse"})
    assert not err and "Other projects" in text
    schema = next(t for t in server.tools() if t["name"] == "continue")["inputSchema"]
    assert set(schema["properties"]) == {"session", "list", "more", "words"}


def test_the_bare_word_still_continues_the_latest_here(machine):
    home, folder, other, f = machine
    out = run_hook("claude-code", event("prompt", folder, prompt="continue", session_id="s-9",
                                        transcript_path=os.path.join(home, "none.jsonl")))
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert "from this folder" in ctx and "Beta" not in out["systemMessage"]


def test_outside_a_project_the_list_is_this_folders_and_says_it_is_not_a_project(machine):
    home, folder, other, f = machine
    loose = os.path.join(home, "work", "loose")
    os.makedirs(loose)
    out = run_hook("claude-code", event("prompt", loose, prompt="/orbit:continue",
                                        transcript_path=""))
    lines = _lines(out["hookSpecificOutput"]["additionalContext"])
    assert out["systemMessage"] == "Orbit · not a project yet · /orbit:init"
    assert "Other projects" in lines and "This project" not in " ".join(lines)
    ev = [e for e in events.read() if e["event"] == "continue_list"][-1]
    assert ev["project"] is False and ev["workspace"] == loose
    # In the home folder (a container): nothing.
    assert run_hook("claude-code", event("prompt", home, prompt="/orbit:continue",
                                         transcript_path="")) == ""


def test_without_an_index_the_list_says_the_others_are_still_being_read(proj):  # noqa: F811
    home, folder, f = proj
    listing, text = recap.list_text(folder, project="Proj", agent="codex", command="$continue")
    assert not listing.index_ready and "Other projects: still being read" in text
    assert "$continue more" in text


@pytest.mark.parametrize("slug", ["claude-code", "codex"])
def test_each_package_has_the_continue_skill_with_its_command(slug):
    a = agents.get(slug)
    files = package.files(a)
    skill = files[os.path.join(a.install.skills, "continue", "SKILL.md")]
    assert skill.startswith("---\nname: continue\n")
    assert a.continue_commands and a.continue_commands[0] in skill
    assert "list: true" in skill and "resume" not in skill.replace('never "resume"', "")


@pytest.mark.parametrize("slug,typed", [("claude-code", "/orbit:view"),
                                        ("codex", "$orbit:view")])
def test_each_package_has_the_view_skill_named_as_the_agent_types_it(slug, typed):
    """The skill is ``view``, which an agent lists under the plugin's name:
    ``/orbit:view`` and ``$orbit:view`` (a skill named ``orbital`` was
    ``/orbit:orbital``). Its text names that command, never the bare
    ``/orbital``, and still says when to pick it."""
    a = agents.get(slug)
    files = package.files(a)
    assert os.path.join(a.install.skills, "orbit", "SKILL.md") not in files
    skill = files[os.path.join(a.install.skills, "view", "SKILL.md")]
    assert skill.startswith("---\nname: view\n")
    assert a.view_commands[0] == typed
    description = skill.split("\n")[2]
    assert description.startswith("description: Open the Orbit dashboard")
    assert typed in description and "asks to see Orbit or its dashboard" in description
    assert a.continue_commands[0] in skill and '"$HOME/.local/bin/orbit" view >/dev/null 2>&1 &' in skill
    for text in files.values():
        # Never the bare plugin command, and never the old name.
        assert not re.search(r"(?<!bin)[/$]orbit(?![:\w-])", text), text
        assert "orbital:" not in text and "orbital hook" not in text, text


def test_list_and_pick_requests():
    cmds = ("/continue", "/orbit:continue")
    assert hooks.list_request("/continue", cmds) == (False, None, "en")
    assert hooks.list_request("/orbit:continue more", cmds) == (True, None, "en")
    assert hooks.list_request("/continue lighthouse notes", cmds) == (False, "lighthouse notes", "en")
    assert hooks.list_request("/continue 灯塔", cmds) == (False, "灯塔", "zh")
    assert hooks.list_request("continue", cmds) is None
    assert hooks.list_request("/continued", cmds) is None
    assert hooks.pick_request("12") == "12" and hooks.pick_request("12.") == "12"
    assert hooks.pick_request("codex:abc") == "codex:abc"
    assert hooks.pick_request("nope:abc") is None and hooks.pick_request("12 please") is None


def test_an_old_index_gets_the_stopped_column_in_place(tmp_path):
    import sqlite3
    state = str(tmp_path / "s")
    search.refresh(sessions=[], projects=[], state=state)
    con = sqlite3.connect(search.index_path(state))
    con.execute("ALTER TABLE sessions DROP COLUMN stopped")
    con.commit()
    con.close()
    assert search.recent(state=state) == []                       # readable before
    search.refresh(sessions=[], projects=[], state=state)
    con = sqlite3.connect(search.index_path(state))
    assert "stopped" in {r[1] for r in con.execute("PRAGMA table_info(sessions)")}
    con.close()


# --------------------------------------------------------------------------
# A session in a subfolder of the project (docs/evidence/day-one-path §4)
# --------------------------------------------------------------------------
#
# The route finds the nearest parent that is a project; "continue" then
# offers that subfolder's own sessions together with the project folder's,
# newest first, so the user gets the session they were just in.

SUB_SID = "44444444-0000-4000-8000-000000000001"
SUB_CX = "019a0000-0000-7000-8000-0000000000d1"


@pytest.fixture
def sub(proj):  # noqa: F811
    """``proj`` registered as "Proj", plus its subfolder ``web/`` with two
    sessions newer than any of the project folder's: Claude Code's
    (2026-11-18) and Codex's (2026-11-17); and a session in ``web/deep``,
    newest of all, which is not ``web``'s."""
    import sqlite3

    from agent_os.onboarding import session_import

    from test_recap import _epoch, codex_rollout
    home, folder, f = proj
    web = os.path.join(folder, "web")
    deep = os.path.join(web, "deep")
    os.makedirs(deep)
    f["web"] = claude_session(home, web, SUB_SID, [
        ("2026-11-18T09:00:00Z", "Make the web page show the atlas", "The page shows it.")],
        title="Web atlas page")
    f["web-codex"] = codex_rollout(home, web, SUB_CX, "2026-11-17T09:00:00Z",
                                   [("给网页加一个搜索框", "已经加好了。")])
    f["deep"] = claude_session(home, deep, "44444444-0000-4000-8000-000000000002", [
        ("2026-11-19T09:00:00Z", "Deep folder work", "Done deep.")])
    con = sqlite3.connect(os.path.join(home, ".codex", "state_5.sqlite"))
    con.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,0)",
                (SUB_CX, f["web-codex"], web, "网页搜索框", "给网页加一个搜索框",
                 _epoch("2026-11-17T09:00:00Z"), "cli", "", "codex_cli_rs"))
    con.commit()
    con.close()
    session_import.clear_cache()
    register([("Proj", folder)])
    return home, folder, web, f


def test_a_subfolders_sessions_join_the_projects_newest_first(sub):
    home, folder, web, f = sub
    assert [s.path for s in recap.project_sessions(folder, folder=web)] == [
        f["web"], f["web-codex"], f["codex"], f["bookkeeping"], f["orbital"], f["own"]]
    # The project folder itself, a folder elsewhere, or none: only the project's.
    only = [f["codex"], f["bookkeeping"], f["orbital"], f["own"]]
    assert [s.path for s in recap.project_sessions(folder)] == only
    assert [s.path for s in recap.project_sessions(folder, folder=folder)] == only
    assert [s.path for s in recap.project_sessions(folder, folder=os.path.join(home, "work",
                                                                                "other"))] == only
    assert recap.pick(folder, folder=web).path == f["web"]
    assert recap.pick(folder).path == f["codex"]
    # A ref to the subfolder's session resolves from there.
    assert recap.pick(folder, ref=f"claude-code:{SUB_SID}", folder=web).path == f["web"]
    s, text = recap.pick_and_build(folder, for_agent="codex", folder=web)
    assert s.path == f["web"] and "user: Make the web page show the atlas" in text
    assert recap.notice(s).startswith("Continuing · Claude Code · Web atlas page · ")


@pytest.mark.parametrize("slug", ["claude-code", "codex"])
def test_continue_in_a_subfolder_picks_the_session_just_had_there(sub, slug):
    home, folder, web, f = sub
    out = run_hook(slug, event("prompt", web, prompt="continue", session_id="s-sub",
                               transcript_path=os.path.join(home, "none.jsonl")))
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert "Make the web page show the atlas" in ctx and json.dumps(f["web"]) in ctx
    assert out["systemMessage"].startswith("Continuing · Claude Code · Web atlas page · ")
    last = [e for e in events.read() if e["event"] == "continue"][-1]
    assert last["workspace"] == folder                       # the project's, as before
    assert last["from"] == {"agent": "claude-code", "session": f"claude-code:{SUB_SID}",
                            "workspace": web}                # where that session ran
    # In the project folder itself the pick is as before.
    out = run_hook(slug, event("prompt", folder, prompt="continue", session_id="s-root",
                               transcript_path=os.path.join(home, "none.jsonl")))
    assert "把导入器改成流式读取" in out["hookSpecificOutput"]["additionalContext"]


def test_the_list_in_a_subfolder_has_its_sessions_and_a_pick_resolves(sub):
    home, folder, web, f = sub
    listing, text = recap.list_text(folder, project="Proj", agent="codex", command="$continue",
                                    folder=web)
    here = [s.path for _n, s in listing.items[:listing.here]]
    assert here[:3] == [f["web"], f["web-codex"], f["codex"]]
    assert _lines(text)[1].startswith("1. Claude Code · Web atlas page · ")
    # The hook's list and the answer to it.
    out = run_hook("claude-code", event("prompt", web, prompt="/orbit:continue",
                                        session_id="ask-sub", transcript_path=""))
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert "2. Codex · 网页搜索框 · " in ctx
    n = next(ln.split(".")[0] for ln in ctx.splitlines() if "网页搜索框" in ln)
    out = run_hook("claude-code", event("prompt", web, prompt=n, session_id="ask-sub",
                                        transcript_path=""))
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert ctx.startswith(hooks.PICK_LEAD) and "给网页加一个搜索框" in ctx
    assert "from this folder" in ctx                    # this project's, not another's
    last = [e for e in events.read() if e["event"] == "continue"][-1]
    assert last["via"] == "list" and last["from"]["workspace"] == web


def test_the_tool_in_a_subfolder_agrees_with_the_shortcut(sub):
    home, folder, web, f = sub
    server = mcp_server.Server("codex", io.BytesIO(), folder=web)
    text, err = server._continue({})
    assert not err and text.startswith("Continuing · Claude Code · Web atlas page · ")
    text, err = server._continue({"list": True})
    assert not err and text.splitlines()[1].startswith("1. Claude Code · Web atlas page · ")
    text, err = server._continue({"session": f"codex:{SUB_CX}"})
    assert not err and "给网页加一个搜索框" in text
    # From the project folder the tool is as before.
    root = mcp_server.Server("codex", io.BytesIO(), folder=folder)
    assert "Web atlas page" not in root._continue({})[0]


def test_a_long_session_continued_in_codex_fits_its_cut_and_keeps_the_decisions(proj):  # noqa: F811
    """Case C of the day-one measurement, invented: a recap over Codex's
    10,000-byte cut is rebuilt by the plugin under its limit, using the room
    (not 8,000 bytes regardless), with the user's decisions and the session
    file kept."""
    home, folder, f = proj
    sid = "55555555-0000-4000-8000-000000000001"
    decisions = "Thanks. My decisions:\n" + "\n".join(
        f"- DECISION-{i}: keep rule {i} exactly as agreed." for i in range(1, 6))
    path = claude_session(home, folder, sid, [
        ("2026-11-20T09:00:00Z", "FIRST-REQUEST: add the hook, test it, document it.",
         "PLAN " + "the plan in detail. " * 60),
        ("2026-11-20T09:10:00Z", decisions + "\nNow implement the parser change only.",
         "PARSER-DONE: the parser change is in and the suite passes. " + "detail " * 150),
        ("2026-11-20T09:20:00Z", "Review every error message.", "REVIEW " + "| row | x | " * 400),
        ("2026-11-20T09:30:00Z", "Show the five diffs.", "LAST-WORDS " + "diff line " * 500),
    ])
    register([("Proj", folder)])
    out = run_hook("codex", event("prompt", folder, prompt="continue", session_id="c-long",
                                  transcript_path=os.path.join(home, "none.jsonl")))
    ctx = out["hookSpecificOutput"]["additionalContext"]
    codex = agents.get("codex")
    full = recap.build(recap.pick(folder, ref=f"claude-code:{sid}"), for_agent="codex")
    assert len(full.encode()) > 10_000                       # Codex would have cut it
    assert 9_000 < len(ctx.encode()) <= codex.context_limit_for(agents.PROMPT)
    assert "FIRST-REQUEST" in ctx and json.dumps(path) in ctx
    assert all(f"DECISION-{i}:" in ctx for i in range(1, 6))
    assert "PARSER-DONE" in ctx and "LAST-WORDS" in ctx


def test_on_a_tie_the_subfolders_own_session_comes_first(proj):  # noqa: F811
    from agent_os.onboarding import session_import
    home, folder, f = proj
    web = os.path.join(folder, "web")
    os.makedirs(web)
    at = "2026-11-14T10:00:00Z"                      # the project's newest, to the second
    mine = claude_session(home, web, "44444444-0000-4000-8000-000000000009",
                          [(at, "Same moment, in web", "ok")])
    session_import.clear_cache()
    got = recap.project_sessions(folder, folder=web)
    assert got[0].path == mine and got[0].last_activity == got[1].last_activity


def test_a_deeper_folder_offers_every_folder_on_the_way_up_newest_first(sub):
    # From repo/web/deep: deep's own sessions, web's, and the project's,
    # newest first; a sibling folder and a folder below deep are not offered.
    from agent_os.onboarding import session_import
    home, folder, web, f = sub
    deep = os.path.join(web, "deep")
    os.makedirs(os.path.join(deep, "below"))
    os.makedirs(os.path.join(folder, "side"))
    claude_session(home, os.path.join(deep, "below"), "44444444-0000-4000-8000-000000000003",
                   [("2026-11-20T09:00:00Z", "Below deep", "ok")])
    claude_session(home, os.path.join(folder, "side"), "44444444-0000-4000-8000-000000000004",
                   [("2026-11-20T09:00:00Z", "A sibling folder", "ok")])
    session_import.clear_cache()
    got = recap.project_sessions(folder, folder=deep)
    assert [s.path for s in got] == [f["deep"], f["web"], f["web-codex"], f["codex"],
                                     f["bookkeeping"], f["orbital"], f["own"]]
    # Each session says the folder it ran in when that is not the project's.
    assert [s.folder for s in got[:3]] == [deep, web, web] and got[3].folder is None
    assert recap.pick(folder, folder=deep).path == f["deep"]
    assert recap.pick(folder, ref=f"claude-code:{SUB_SID}", folder=deep).path == f["web"]
    # The bare word from deep, past its own session: the hook names web's.
    out = run_hook("codex", event("prompt", deep, prompt="continue", session_id="s-deep",
                                  transcript_path=os.path.join(home, "none.jsonl")))
    assert "Deep folder work" in out["hookSpecificOutput"]["additionalContext"]


def test_on_a_tie_the_deeper_folder_comes_first(proj):  # noqa: F811
    from agent_os.onboarding import session_import
    home, folder, f = proj
    web = os.path.join(folder, "web")
    src = os.path.join(web, "src")
    os.makedirs(src)
    at = "2026-11-14T10:00:00Z"                      # the project's newest, to the second
    up = claude_session(home, web, "44444444-0000-4000-8000-000000000010", [(at, "In web", "ok")])
    mine = claude_session(home, src, "44444444-0000-4000-8000-000000000011",
                          [(at, "In web/src", "ok")])
    session_import.clear_cache()
    got = recap.project_sessions(folder, folder=src)
    assert [s.path for s in got[:2]] == [mine, up]
