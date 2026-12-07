# SPDX-License-Identifier: GPL-3.0-or-later
"""``orbital hook``: route and load at session start, the "continue"
shortcut, silence outside projects, and the rule that anything going wrong
gives the agent's "do nothing" answer. Invented projects and transcripts
only."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from agent_side import (
    PROGRAM, RULE, claude_say, claude_user, codex, codex_user, event, make_project, register,
    run_hook, run_hook_process, write_jsonl,
)
from orbital_plugin import hooks
from orbital_plugin.core import agents, events, paths, settings

SLUGS = ("claude-code", "codex")
NOTHING = {"claude-code": "", "codex": {}}


def context_of(out) -> str:
    return out["hookSpecificOutput"]["additionalContext"]


# --------------------------------------------------------------------------
# Load
# --------------------------------------------------------------------------


@pytest.mark.parametrize("slug", SLUGS)
def test_a_session_in_a_project_is_told_its_memory(slug, tmp_path):
    ws = make_project(str(tmp_path))
    out = run_hook(slug, event("start", os.path.join(ws, "src")))
    text = context_of(out)
    assert RULE in text                                   # a rule only the project's files hold
    assert "The invented parser reads two formats." in text   # the state file
    assert "<!--mem" not in text and "<!--format" not in text
    assert "[Orbital memory]" in text                     # the app's write contract
    assert "## About the User" not in text                # no user file in the test home
    assert out["systemMessage"] == "Orbit · Demo · 2 decisions · 1 lesson"
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    logged = [e for e in events.read() if e["event"] == "load"]
    assert logged and logged[-1]["agent"] == slug and logged[-1]["decisions"] == 2
    assert logged[-1]["session"] == f"{slug}:sess-1"


def test_the_user_file_is_added_to_every_session(tmp_path):
    ws = make_project(str(tmp_path))
    user = paths.user_memory_path()                   # the test's own file (conftest)
    os.makedirs(os.path.dirname(user), exist_ok=True)
    with open(user, "w", encoding="utf-8") as fh:
        fh.write("- The invented user writes in short sentences.\n")
    text = context_of(run_hook("codex", event("start", ws)))
    assert "## About the User" in text and "short sentences" in text
    # The app's switch turns it off.
    with open(os.path.join(paths.app_data_dir(), "settings.json"), "w") as fh:
        json.dump({"user_memory_enabled": False}, fh)
    assert "About the User" not in context_of(run_hook("codex", event("start", ws)))


def test_a_project_with_no_orbital_folder_gets_the_notice_and_instructions(tmp_path):
    ws = make_project(str(tmp_path), memory=False)
    out = run_hook("claude-code", event("start", ws))
    text = context_of(out)
    assert out["systemMessage"] == "Orbit · Demo · no memory yet"
    assert "This is the project's memory" not in text
    assert "[Orbital memory]" in text and '"continue"' in text
    assert not os.path.exists(os.path.join(ws, "orbital"))      # load never creates it


def test_a_dispatched_session_gets_the_unpinned_contract(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    monkeypatch.setenv("ORBITAL_PLUGIN_DISPATCHED", "codex")
    text = context_of(run_hook("claude-code", event("start", ws)))
    assert text.count("You are a sub-agent dispatched") == 1
    assert "Do NOT modify these orbital-managed files" in text
    assert "`dispatch`" not in text


# Day one: what a project with no memory files, or only some, is told. The
# measurement on plain repositories (docs/evidence/cold-continue-plain-repo)
# found every receiver reading files the start text named and that did not
# exist.


def _read_pointers(ws: str) -> dict[str, str]:
    orb = os.path.join(ws, "orbital")
    return {"state": os.path.join(orb, "PROJECT_STATE.md"),
            "decisions": os.path.join(orb, "DECISIONS.md"),
            "lessons": os.path.join(orb, "LESSONS.md"),
            "index": os.path.join(orb, "INDEX.md"),
            "instructions": os.path.join(orb, "instructions") + os.sep,
            "skills": os.path.join(orb, "skills") + os.sep}


def _bullet(path: str) -> str:
    return f"- {path} "


@pytest.mark.parametrize("slug", SLUGS)
def test_day_one_says_there_is_no_memory_yet_and_where_it_will_be_written(slug, tmp_path):
    ws = make_project(str(tmp_path), memory=False)
    text = context_of(run_hook(slug, event("start", ws)))
    orb = os.path.join(ws, "orbital")
    assert "no memory yet" in text and orb in text
    for p in _read_pointers(ws).values():
        assert _bullet(p) not in text               # nothing to read is pointed at
    assert "authoritative" not in text and "read the ones the task needs" not in text
    assert "Available skills" not in text and "MEMORY.md" not in text
    assert "ASKS.md" not in text and "PINNED MODE" not in text
    assert "[Orbital memory]" in text                # when and how memory gets written
    assert len(text) < 2500
    assert not os.path.exists(orb)                   # load never creates it


def test_day_one_with_recording_off_promises_no_writing(tmp_path):
    ws = make_project(str(tmp_path), memory=False)
    settings.set_record(ws, False)
    text = context_of(run_hook("codex", event("start", ws)))
    assert "no memory yet" in text
    assert "[Orbital memory]" not in text and "off" in text


def test_an_empty_orbital_folder_is_still_day_one(tmp_path):
    ws = make_project(str(tmp_path), memory=False)
    os.makedirs(os.path.join(ws, "orbital"))
    out = run_hook("claude-code", event("start", ws))
    assert out["systemMessage"] == "Orbit · Demo · no memory yet"
    text = context_of(out)
    assert "no memory yet" in text and "authoritative" not in text


def test_a_dispatched_session_on_day_one_is_told_not_to_write(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path), memory=False)
    monkeypatch.setenv("ORBITAL_PLUGIN_DISPATCHED", "codex")
    text = context_of(run_hook("claude-code", event("start", ws)))
    assert "no memory yet" in text
    for p in _read_pointers(ws).values():
        assert _bullet(p) not in text
    assert "[Orbital memory]" not in text and "authoritative" not in text


def test_a_project_with_some_files_is_told_only_about_those(tmp_path):
    # make_project writes the state, decisions, lessons and instructions/,
    # and no INDEX.md, skills/ or the agent's own MEMORY.md.
    ws = make_project(str(tmp_path))
    text = context_of(run_hook("codex", event("start", ws)))
    ptr = _read_pointers(ws)
    for key in ("state", "decisions", "lessons", "instructions"):
        assert _bullet(ptr[key]) in text
    for key in ("index", "skills"):
        assert _bullet(ptr[key]) not in text
    assert "Available skills" not in text
    assert os.path.join(ws, "orbital", "sub_agents") not in text   # no own MEMORY.md yet
    assert "authoritative" in text and "[Orbital memory]" in text
    # Without instructions/ its "read them" line goes too.
    shutil.rmtree(os.path.join(ws, "orbital", "instructions"))
    text = context_of(run_hook("codex", event("start", ws)))
    assert ptr["instructions"] not in text


def test_a_project_with_every_file_gets_the_apps_contract_unchanged(tmp_path):
    from agent_os.agent.sub_agent_prompt import render_sub_agent_prompt
    ws = make_project(str(tmp_path))
    orb = os.path.join(ws, "orbital")
    os.makedirs(os.path.join(orb, "skills"))
    os.makedirs(os.path.join(orb, "sub_agents", "codex"))
    for f in ("INDEX.md", os.path.join("sub_agents", "codex", "MEMORY.md")):
        with open(os.path.join(orb, f), "w", encoding="utf-8") as fh:
            fh.write("# invented\n")
    text = context_of(run_hook("codex", event("start", ws)))
    app = render_sub_agent_prompt(ws, None, "codex", ["claude-code", "codex"], pinned=True)
    assert app.partition("\n")[2].strip() in text


def test_a_resumed_session_is_not_loaded_again(tmp_path):
    ws = make_project(str(tmp_path))
    assert run_hook("claude-code", event("start", ws, source="resume")) == ""
    assert context_of(run_hook("claude-code", event("start", ws, source="compact")))


def test_load_shrinks_to_the_agent_s_cap(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    with open(os.path.join(ws, "orbital", "DECISIONS.md"), "a", encoding="utf-8") as fh:
        for i in range(300):
            fh.write(f"- Invented decision number {i} about a widget, kept for size.\n"
                     f"  detail line for {i}\n")
    a = agents.get("codex")
    monkeypatch.setattr(type(a), "context_limit", 6000)
    text = context_of(run_hook("codex", event("start", ws)))
    assert len(text) <= 6000
    assert "The invented parser reads two formats." in text      # the state file stays
    assert "[Orbital memory]" in text                            # and the contract
    load = [e for e in events.read() if e["event"] == "load"][-1]
    assert load["trimmed"] is True


# --------------------------------------------------------------------------
# Route
# --------------------------------------------------------------------------


@pytest.mark.parametrize("slug", SLUGS)
def test_a_folder_in_no_project_gets_nothing_at_all(slug, tmp_path):
    make_project(str(tmp_path))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    for kind in ("start", "prompt", "stop"):
        assert run_hook(slug, event(kind, str(elsewhere), prompt="continue")) == NOTHING[slug]
    assert events.read() == []
    assert not os.path.exists(os.path.join(paths.state_dir(), "pending"))


def test_scratch_and_container_folders_are_never_projects(tmp_path):
    ws = make_project(str(tmp_path), register_it=False)
    home = paths.home()
    register([("Quick", ws), ("Home", home)], scratch=[ws])
    assert run_hook("claude-code", event("start", ws)) == ""
    os.makedirs(os.path.join(home, "Desktop", "x"), exist_ok=True)
    assert run_hook("claude-code", event("start", os.path.join(home, "Desktop", "x"))) == ""


def test_a_folder_route_wins_and_can_silence(tmp_path):
    a = make_project(str(tmp_path), "Alpha", register_it=False)
    b = make_project(str(tmp_path), "Beta", register_it=False)
    register([("Alpha", a), ("Beta", b)])
    side = tmp_path / "side" / "deep"
    side.mkdir(parents=True)
    assert run_hook("codex", event("start", str(side))) == {}
    settings.set_route(str(tmp_path / "side"), b)
    assert run_hook("codex", event("start", str(side)))["systemMessage"].startswith("Orbit · Beta")
    settings.set_route(os.path.join(a, "src"), None)          # a subfolder sent nowhere
    assert run_hook("codex", event("start", os.path.join(a, "src"))) == {}
    assert run_hook("codex", event("start", a))["systemMessage"].startswith("Orbit · Alpha")


@pytest.mark.skipif(shutil.which("git") is None, reason="no git")
def test_a_worktree_belongs_to_its_repository(tmp_path):
    ws = make_project(str(tmp_path))
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run([*git, "init", "-q", ws], check=True)
    subprocess.run([*git, "-C", ws, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    wt = str(tmp_path / "wt")
    subprocess.run([*git, "-C", ws, "worktree", "add", "-q", wt], check=True)
    out = run_hook("claude-code", event("start", wt))
    assert out["systemMessage"].startswith("Orbit · Demo")


def test_an_agent_turned_off_in_setup_gets_nothing(tmp_path):
    ws = make_project(str(tmp_path))
    with open(os.path.join(paths.app_data_dir(), "settings.json"), "w") as fh:
        json.dump({"sub_agents_hidden": ["codex"]}, fh)
    assert run_hook("codex", event("start", ws)) == {}
    assert context_of(run_hook("claude-code", event("start", ws)))


# --------------------------------------------------------------------------
# Anything wrong: the agent's "do nothing"
# --------------------------------------------------------------------------


@pytest.mark.parametrize("slug", SLUGS)
@pytest.mark.parametrize("payload", ["", "not json", "[]", "null", "{}",
                                     '{"hook_event_name": "Other"}',
                                     '{"hook_event_name": "SessionStart"}',
                                     '{"hook_event_name": "SessionStart", "cwd": 5}',
                                     '{"hook_event_name": "SessionStart", "cwd": "relative"}'])
def test_broken_input_gets_nothing(slug, payload, tmp_path):
    make_project(str(tmp_path))
    assert run_hook(slug, payload) == NOTHING[slug]


@pytest.mark.parametrize("damage", ["garbage", "list", "directory"])
def test_an_unreadable_registry_gets_nothing(damage, tmp_path):
    ws = make_project(str(tmp_path))
    reg = os.path.join(paths.app_data_dir(), "projects.json")
    os.remove(reg)
    if damage == "garbage":
        open(reg, "w").write("{not json")
    elif damage == "list":
        open(reg, "w").write("[]")
    else:
        os.makedirs(reg)
    assert run_hook("codex", event("start", ws)) == {}


def test_a_failure_inside_gives_nothing_and_logs_only_where(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    from orbital_plugin.core import load

    def boom(*a, **k):
        raise RuntimeError("secret words from a session")
    monkeypatch.setattr(load, "build", boom)
    assert run_hook("claude-code", event("start", ws)) == ""
    with open(os.path.join(paths.state_dir(), hooks.LOG_FILE), encoding="utf-8") as fh:
        log = fh.read()
    assert "RuntimeError" in log and "secret" not in log


def test_an_unknown_agent_prints_nothing(tmp_path):
    make_project(str(tmp_path))
    assert run_hook("nobody", event("start", str(tmp_path))) == ""
    assert run_hook("", event("start", str(tmp_path))) == ""


def test_the_watchdog_answers_nothing_when_the_hook_hangs(tmp_path):
    code = ("import sys, time\nfrom orbital_plugin import hooks\nhooks.WATCHDOG_S = 0.3\n"
            "hooks.handle = lambda slug, text: time.sleep(5)\nsys.exit(hooks.main(['codex']))\n")
    t = time.monotonic()
    out = subprocess.run([sys.executable, "-c", code], input=b"{}", capture_output=True,
                         timeout=10)
    assert time.monotonic() - t < 3
    assert out.returncode == 0 and out.stdout == b"{}"


# --------------------------------------------------------------------------
# As a process: the registered command line, time, imports
# --------------------------------------------------------------------------


@pytest.mark.skipif(not os.path.exists(PROGRAM), reason="no .venv/bin/orbital")
def test_the_hook_as_a_whole_process_is_fast(tmp_path):
    ws = make_project(str(tmp_path))
    times = {}
    for name, payload in (("start", event("start", ws)), ("outside", event("start", "/"))):
        best = 9.0
        for _ in range(5):
            t = time.perf_counter()
            out = run_hook_process("claude-code", payload)
            best = min(best, time.perf_counter() - t)
            assert out.returncode == 0 and out.stderr == b""
        times[name] = best
    print(f"hook as a process: start {times['start']:.3f} s, outside {times['outside']:.3f} s")
    assert times["start"] < 0.5 and times["outside"] < 0.5


def test_the_hook_imports_nothing_heavy(tmp_path):
    ws = make_project(str(tmp_path))
    code = ("import io, sys, os\nfrom orbital_plugin import hooks\n"
            f"print(hooks.handle('codex', {event('start', ws)!r})[1].__class__.__name__)\n"
            f"print(hooks.handle('claude-code', {event('prompt', ws, prompt='hello')!r})[1]"
            ".__class__.__name__)\n"
            "import json\nprint(json.dumps(sorted(sys.modules)))\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         check=True, env=dict(os.environ))
    lines = out.stdout.strip().splitlines()
    assert lines[0] == "AddContext"
    mods = json.loads(lines[-1])
    heavy = ("webview", "agent_os.onboarding.history", "agent_os.onboarding.session_import",
             "orbital_plugin.core.scan", "orbital_plugin.core.tokens", "orbital_plugin.core.live",
             "orbital_plugin.core.firstread", "orbital_plugin.core.readworker", "orbital_plugin.core.search", "orbital_plugin.server", "orbital_plugin.dashboard",
             "orbital_plugin.setup", "orbital_plugin.app")
    # (``sqlite3`` does load: the app's ``agent_os/onboarding/__init__.py``
    # imports its import scanner module, about 6 ms; nothing of it runs.)
    assert [m for m in mods if any(m == h or m.startswith(h + ".") for h in heavy)] == []


# --------------------------------------------------------------------------
# The "continue" shortcut (against a stand-in for the recap)
# --------------------------------------------------------------------------


class _Ref:
    def __init__(self, agent="codex", native_id="abc"):
        self.agent, self.native_id = agent, native_id
        self.path, self.title, self.last_activity = "/x.jsonl", "Invented title", None

    @property
    def ref(self):
        return f"{self.agent}:{self.native_id}"


@pytest.fixture
def stand_in_recap(monkeypatch):
    from orbital_plugin.core import recap
    calls = []

    def pick_and_build(workspace, *, for_agent, ref=None, not_session=None, hidden=(),
                       folder=None):
        calls.append({"workspace": workspace, "for": for_agent, "ref": ref,
                      "not": not_session, "folder": folder})
        return _Ref(*(ref.split(":", 1) if ref else ())), "RECAP TEXT"
    monkeypatch.setattr(recap, "pick_and_build", pick_and_build)
    monkeypatch.setattr(recap, "notice", lambda s, lang="en", now=None:
                        f"{'继续' if lang == 'zh' else 'Continuing'} · {s.ref}")
    return calls


@pytest.mark.parametrize("slug", SLUGS)
def test_continue_as_the_first_message_adds_the_recap(slug, tmp_path, stand_in_recap):
    ws = make_project(str(tmp_path))
    out = run_hook(slug, event("prompt", ws, prompt="continue",
                               transcript_path=str(tmp_path / "none-yet.jsonl")))
    assert context_of(out) == "RECAP TEXT"
    assert out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert out["systemMessage"] == "Continuing · codex:abc"
    assert stand_in_recap[-1] == {"workspace": ws, "for": slug, "ref": None, "not": "sess-1",
                                  "folder": ws}
    ev = [e for e in events.read() if e["event"] == "continue"][-1]
    assert ev["from"] == {"agent": "codex", "session": "codex:abc"}
    assert ev["to"]["agent"] == slug and ev["via"] == "shortcut"


def test_continue_with_a_ref_and_in_chinese(tmp_path, stand_in_recap):
    ws = make_project(str(tmp_path))
    fresh = str(tmp_path / "not-written-yet.jsonl")
    out = run_hook("codex", event("prompt", ws, prompt="继续 claude-code:xyz-1",
                                  transcript_path=fresh))
    assert out["systemMessage"] == "继续 · claude-code:xyz-1"
    assert stand_in_recap[-1]["ref"] == "claude-code:xyz-1"
    assert run_hook("codex", event("prompt", ws, prompt="Continue.",
                                   transcript_path=fresh))["systemMessage"]
    # No transcript path at all: the hook cannot tell it is the first message.
    assert run_hook("codex", event("prompt", ws, prompt="continue")) == {}


@pytest.mark.parametrize("prompt", ["continue with the tests", "please continue", "continue a b",
                                    "continue nobody:1", "continuer", "go on"])
def test_other_messages_are_not_the_shortcut(prompt, tmp_path, stand_in_recap):
    ws = make_project(str(tmp_path))
    assert run_hook("claude-code", event("prompt", ws, prompt=prompt)) == ""
    assert stand_in_recap == []


def test_continue_later_in_a_session_means_go_on(tmp_path, stand_in_recap):
    ws = make_project(str(tmp_path))
    cl = write_jsonl(str(tmp_path / "c.jsonl"), [claude_user("fix the parser"),
                                                 claude_say("done"), claude_user("continue")])
    assert run_hook("claude-code", event("prompt", ws, prompt="continue", transcript_path=cl)) == ""
    cx = write_jsonl(str(tmp_path / "x.jsonl"), [codex("session_meta", {"id": "t", "cwd": ws}),
                                                 codex_user("fix the parser")])
    assert run_hook("codex", event("prompt", ws, prompt="continue", transcript_path=cx)) == {}
    assert stand_in_recap == []


def test_continue_already_written_as_the_first_message_still_counts(tmp_path, stand_in_recap):
    ws = make_project(str(tmp_path))
    cl = write_jsonl(str(tmp_path / "c.jsonl"), [claude_user("continue")])
    assert context_of(run_hook("claude-code", event("prompt", ws, prompt="continue",
                                                    transcript_path=cl))) == "RECAP TEXT"
    cx = write_jsonl(str(tmp_path / "x.jsonl"), [
        codex("session_meta", {"id": "t", "cwd": ws}),
        codex("response_item", {"type": "message", "role": "user", "content": [
            {"type": "input_text", "text": "<environment_context>\n<cwd>/x</cwd>\n"
                                           "</environment_context>"}]}),
        codex_user("continue")])
    assert context_of(run_hook("codex", event("prompt", ws, prompt="continue",
                                              transcript_path=cx))) == "RECAP TEXT"


def test_continue_with_nothing_to_carry_or_no_recap_module_does_nothing(tmp_path, monkeypatch):
    ws = make_project(str(tmp_path))
    from orbital_plugin.core import recap
    fresh = str(tmp_path / "not-written-yet.jsonl")
    monkeypatch.setattr(recap, "pick_and_build", lambda *a, **k: (None, ""))
    assert run_hook("codex", event("prompt", ws, prompt="continue", transcript_path=fresh)) == {}
    monkeypatch.setitem(sys.modules, "orbital_plugin.core.recap", None)   # import fails
    assert run_hook("codex", event("prompt", ws, prompt="continue", transcript_path=fresh)) == {}


def test_continue_request_parsing():
    assert hooks.continue_request("continue") == (True, None, "en")
    assert hooks.continue_request("  CONTINUE!  ") == (True, None, "en")
    assert hooks.continue_request("继续。") == (True, None, "zh")
    assert hooks.continue_request("continue codex:a-b") == (True, "codex:a-b", "en")
    assert hooks.continue_request("continue codex:")[0] is False
    assert hooks.continue_request("continue later")[0] is False
    assert hooks.continue_request(None)[0] is False


def test_a_recap_over_the_agent_s_cap_is_built_smaller(tmp_path, stand_in_recap, monkeypatch):
    from orbital_plugin.core import recap
    ws = make_project(str(tmp_path))
    monkeypatch.setattr(recap, "pick_and_build", lambda w, **k: (_Ref(), "x" * 20_000))
    budgets = []

    def build(session, *, for_agent, budget_bytes=None):
        budgets.append(budget_bytes)
        return "y" * (budget_bytes or 12_000)
    monkeypatch.setattr(recap, "build", build)
    a = agents.get("claude-code")
    monkeypatch.setattr(type(a), "context_limit", 9_500)
    out = run_hook("claude-code", event("prompt", ws, prompt="continue",
                                        transcript_path=str(tmp_path / "new.jsonl")))
    assert context_of(out) == "y" * 8_000 and budgets == [8_000]


# --------------------------------------------------------------------------
# What an agent cuts: the plugin stays under it, in the agent's own measure
# --------------------------------------------------------------------------
#
# Codex 0.157.1 cuts what one hook adds at 10,000 UTF-8 bytes, on the start
# hook and the prompt hook alike: 10,000 bytes reach the model whole, 10,001
# lose their middle (docs/build/continue-codex-limit-and-subfolder-report.md).
# Claude Code's limit is in characters.


def test_each_agent_says_how_it_measures_what_a_hook_adds():
    codex_a, claude = agents.get("codex"), agents.get("claude-code")
    for kind in (agents.SESSION_START, agents.PROMPT):
        limit = codex_a.context_limit_for(kind)
        assert limit is not None and 9_000 <= limit < 10_000
        assert claude.context_limit_for(kind) == claude.context_limit == 9_500
    assert codex_a.context_size("甲a") == 4          # UTF-8 bytes
    assert claude.context_size("甲a") == 2           # characters


def test_a_codex_recap_over_its_byte_limit_is_built_smaller(tmp_path, stand_in_recap,
                                                            monkeypatch):
    """Under 9,500 characters but over 9,500 bytes (Chinese): Codex would cut
    it, so the plugin rebuilds it smaller first."""
    from orbital_plugin.core import recap
    ws = make_project(str(tmp_path))
    monkeypatch.setattr(recap, "pick_and_build", lambda w, **k: (_Ref(), "甲" * 4_000))
    budgets = []

    def build(session, *, for_agent, budget_bytes=None):
        budgets.append(budget_bytes)
        return "乙" * ((budget_bytes or 12_000) // 3)
    monkeypatch.setattr(recap, "build", build)
    out = run_hook("codex", event("prompt", ws, prompt="continue",
                                  transcript_path=str(tmp_path / "new.jsonl")))
    text = context_of(out)
    # The first rebuild takes off what was over and a little more, so as
    # much as fits is kept: 12,000 bytes over a 9,500 limit, built at 9,300.
    assert budgets == [9_300] and text == "乙" * (9_300 // 3)
    assert len(text.encode()) <= agents.get("codex").context_limit_for(agents.PROMPT)


def test_a_codex_load_stays_under_its_byte_limit(tmp_path):
    ws = make_project(str(tmp_path))
    with open(os.path.join(ws, "orbital", "DECISIONS.md"), "a", encoding="utf-8") as fh:
        for i in range(300):
            fh.write(f"- 决定 {i}：导入器按流式读取，每行一个记录，保留原有的错误信息。\n")
    with open(os.path.join(ws, "orbital", "PROJECT_STATE.md"), "a", encoding="utf-8") as fh:
        fh.write("\n" + "当前状态：导入器正在改写。" * 400 + "\n")
    text = context_of(run_hook("codex", event("start", ws)))
    assert len(text.encode()) <= agents.get("codex").context_limit_for(agents.SESSION_START)
    assert "[Orbital memory]" in text                            # the contract stays
    load = [e for e in events.read() if e["event"] == "load"][-1]
    assert load["trimmed"] is True


def test_a_codex_pick_from_the_list_stays_under_its_byte_limit(tmp_path, monkeypatch):
    from orbital_plugin.core import recap
    ws = make_project(str(tmp_path))
    monkeypatch.setattr(recap, "pending_list", lambda agent, w: {"session": "sess-1"})
    picked = _Ref()
    picked.workspace = None
    monkeypatch.setattr(recap, "resolve_pick", lambda answer, w, **k: picked)
    monkeypatch.setattr(recap, "forget_list", lambda agent, w: None)
    budgets = []

    def build(session, *, for_agent, budget_bytes=None):
        budgets.append(budget_bytes)
        return "丙" * ((budget_bytes or 12_000) // 3)
    monkeypatch.setattr(recap, "build", build)
    monkeypatch.setattr(recap, "notice", lambda s, **k: "Continuing · codex:abc")
    out = run_hook("codex", event("prompt", ws, prompt="1"))
    text = context_of(out)
    assert budgets[0] is None and len(budgets) == 2 and 8_000 < budgets[1] < 9_500
    assert len(text.encode()) <= agents.get("codex").context_limit_for(agents.PROMPT)
