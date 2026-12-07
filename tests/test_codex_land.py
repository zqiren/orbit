# SPDX-License-Identifier: GPL-3.0-or-later
"""Continuing a session in Codex (``codex_list.land``, through
``Codex.land_short_session``): Codex's own import of a Claude Code-shaped
copy with no model turn, the file the person came from in Orbit's opening;
the same session again opens the copy nobody continued, beside the list's
copies; the thread in the Codex project of its folder; the Codex that will
open it makes it; a failed import is a refusal in Codex's words. Through
the stand-in app server of ``test_listed.py``; no Codex is started."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from types import SimpleNamespace

import pytest

from orbital_plugin.core import agents, carried, handover, hostos, places, short_session as ss
from orbital_plugin.core.agents import codex_list, codex_short

from test_front import _append, cx_user
from test_listed import AppServer, calls, claude_session, home, run, threads, turn_on  # noqa: F401
from test_listed import listed

CC = agents.get("claude-code")
CX = agents.get("codex")


@pytest.fixture(autouse=True)
def server(monkeypatch):
    for name, value in (("started", []), ("programs", []), ("calls", []), ("seen", {}),
                        ("clock", [0]), ("projects", []), ("import_fails", None)):
        monkeypatch.setattr(AppServer, name, value)
    monkeypatch.setattr(codex_short, "_Rpc", AppServer)
    # Never the Codex of the machine running the tests.
    monkeypatch.setattr(places, "program", lambda adapter: "/fake/bin/codex")
    return AppServer


def original(h, n=1):
    """A Claude Code session in the folder and its record, as the reader gives it."""
    src = claude_session(h.home, h.folder, n, "2026-11-20")
    return SimpleNamespace(agent="claude-code", native_id=os.path.basename(src)[:-len(".jsonl")],
                           path=src, cwd=h.folder, title=f"Add --top {n}",
                           ended_at="2026-11-20T09:00:04Z")


def short_of(h, rec, about=None):
    short = ss.for_session(CC, rec)
    return replace(short, about=about) if about else short


def methods():
    return [m for m, _p in AppServer.calls]


def first_user_text(rollout):
    for line in open(rollout, encoding="utf-8"):
        p = json.loads(line).get("payload") or {}
        if p.get("type") == "message" and p.get("role") == "user":
            return p["content"][0]["text"]
    return None


def person_continues(rollout, text="Now add a --json flag"):
    _append(rollout, [cx_user("2026-11-28T10:00:00.000Z", text)])
    carried._cache.clear()


# --------------------------------------------------------------------------
# A. By Codex's own import, no model turn
# --------------------------------------------------------------------------


def test_a_session_lands_as_codex_s_own_turns_with_no_model_turn(home):
    rec = original(home)
    about = 'The person continued it from the file "README.md", which this conversation worked on.'
    short = short_of(home, rec, about)
    thread = CX.land_short_session(short, home.folder, place=hostos.CLI)
    # One app server: detect, import, read, name, the projects; never a
    # thread started or a turn run, and memory left as Codex has it.
    assert methods() == ["initialize", "externalAgentConfig/detect", "externalAgentConfig/import",
                         "thread/read", "thread/name/set", "project/list"]
    (cwd, env), = AppServer.started
    assert env["HOME"] == cwd == codex_list.staging_home(home.state)
    assert env["CODEX_HOME"] == os.path.join(home.home, ".codex")
    assert calls("thread/name/set") == [{"threadId": thread, "name": "Add --top 1"}]
    # Staged under a landed copy's own name, not the list's.
    ref = f"claude-code:{rec.native_id}"
    sp = codex_list.landed_path(codex_list.staging_home(home.state), ref, home.folder)
    assert os.path.isfile(sp)
    assert not os.path.exists(codex_list.staged_path(codex_list.staging_home(home.state), ref,
                                                     home.folder))
    # Orbit's opening is the thread's first turn, naming the file; the
    # carried conversation follows as Codex's own turns.
    rollout = threads(home.home)[thread]
    first = first_user_text(rollout)
    assert first.startswith("This conversation is carried over from Claude Code by Orbit")
    assert first.endswith(about)
    rows = [json.loads(line) for line in open(rollout, encoding="utf-8")]
    turns = [r["payload"]["turn_id"] for r in rows if r["payload"].get("type") == "task_started"]
    assert turns == ["external-import-turn-1", "external-import-turn-2"]
    # A copy, read as one: its original in Orbit's event log.
    copy = carried.of("codex", rollout)
    assert copy.mark.how == "import" and copy.mark.source == ref and not copy.continued
    assert codex_short.landed_source(thread) == ref


# --------------------------------------------------------------------------
# A. A second click
# --------------------------------------------------------------------------


def test_the_same_session_again_opens_the_copy_nobody_continued(home):
    rec = original(home)
    thread = CX.land_short_session(short_of(home, rec), home.folder)
    AppServer.started.clear()
    # Again, unchanged: the same thread, and no app server at all.
    assert CX.land_short_session(short_of(home, rec), home.folder) == thread
    assert AppServer.started == []
    # From a file page: the opening differs (it names the file), so a copy of its own.
    with_file = CX.land_short_session(short_of(home, rec, "The person continued it from x."),
                                      home.folder)
    assert with_file != thread and len(AppServer.started) == 1
    # Once the person spoke in it, a click makes a new copy, under the next name.
    person_continues(threads(home.home)[thread])
    fresh = CX.land_short_session(short_of(home, rec), home.folder)
    assert fresh not in (thread, with_file)
    staging = codex_list.staging_home(home.state)
    ref = f"claude-code:{rec.native_id}"
    assert os.path.isfile(codex_list.landed_path(staging, ref, home.folder, 1))
    # The person deleted it: the next click makes another, never a stale id.
    os.remove(threads(home.home)[fresh])
    again = CX.land_short_session(short_of(home, rec), home.folder)
    assert again not in (thread, with_file, fresh) and again in threads(home.home)


def test_a_copy_the_list_already_made_is_opened_not_made_twice(home, monkeypatch):
    monkeypatch.setattr(listed, "receivers", lambda: (CX,))
    rec = original(home)
    turn_on(home.state)
    assert run(home)["written"] == 1
    (listed_thread,) = threads(home.home)
    AppServer.started.clear()
    # Exactly that session: the list's untouched copy opens.
    assert CX.land_short_session(short_of(home, rec), home.folder) == listed_thread
    assert AppServer.started == []
    # From a file page it is not the same copy: one of its own, the list's left as it was.
    before = open(threads(home.home)[listed_thread], "rb").read()
    landed = CX.land_short_session(short_of(home, rec, "The person continued it from x."),
                                   home.folder)
    assert landed != listed_thread
    assert open(threads(home.home)[listed_thread], "rb").read() == before


# --------------------------------------------------------------------------
# B. Its Codex project
# --------------------------------------------------------------------------


def test_the_thread_goes_into_the_codex_project_whose_root_is_the_folder(home, tmp_path):
    link = str(tmp_path / "tally-link")
    os.symlink(home.folder, link)
    AppServer.projects = [{"id": "p-other", "name": "ledger", "roots": [{"path": home.other}]},
                          {"id": "p-tally", "name": "tally", "roots": [{"path": link + "/"}]}]
    thread = CX.land_short_session(short_of(home, original(home)), home.folder)
    assert calls("thread/metadata/update") == [{"threadId": thread, "projectId": "p-tally"}]


def test_no_project_of_the_folder_leaves_it_as_it_was_and_none_is_made(home):
    AppServer.projects = [{"id": "p-other", "name": "ledger", "roots": [{"path": home.other}]}]
    thread = CX.land_short_session(short_of(home, original(home, 1)), home.folder)
    assert thread and calls("thread/metadata/update") == []
    assert not [m for m in methods() if m.startswith("project/") and m != "project/list"]
    # A Codex too old to know projects: landed all the same.
    AppServer.projects = None
    assert CX.land_short_session(short_of(home, original(home, 2)), home.folder)
    assert calls("thread/metadata/update") == []


# --------------------------------------------------------------------------
# C. The Codex that will open it makes it
# --------------------------------------------------------------------------


def test_the_desktop_app_s_own_codex_lands_what_the_app_opens(home, tmp_path, monkeypatch):
    app = tmp_path / "ChatGPT.app"
    inner = app.joinpath(*CX.APP_CODEX)
    inner.parent.mkdir(parents=True)
    inner.write_text("#!/bin/sh\n")
    inner.chmod(0o755)
    monkeypatch.setattr(places, "app_path", lambda adapter: str(app))
    assert CX.landing_program(hostos.APP) == str(inner)
    assert CX.landing_program(hostos.CLI) == "/fake/bin/codex"      # what the terminal runs
    CX.land_short_session(short_of(home, original(home, 1)), home.folder, place=hostos.APP)
    CX.land_short_session(short_of(home, original(home, 2)), home.folder, place=hostos.CLI)
    assert AppServer.programs == [str(inner), "/fake/bin/codex"]
    # An app with no Codex of its own inside, or none at all: the command line.
    inner.unlink()
    assert CX.landing_program(hostos.APP) == "/fake/bin/codex"
    monkeypatch.setattr(places, "app_path", lambda adapter: None)
    assert CX.landing_program(hostos.APP) == "/fake/bin/codex"


def test_the_launch_tells_the_landing_where_it_opens(home, monkeypatch):
    got = []
    monkeypatch.setattr(type(CX), "land_short_session",
                        lambda self, short, folder, place=None: got.append(place) or None)
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda *a, **k: "terminal")
    rec = original(home)
    with pytest.raises(handover.Refused):         # the stand-in lands nothing
        handover.launch(handover.Bundle(session=rec), CX, folder=home.folder, state=home.state,
                        place=hostos.CLI)
    assert got == [hostos.CLI]
    # Another adapter's landing takes the place too (and needs nothing of it).
    sid = CC.land_short_session(short_of(home, rec), home.folder, place=hostos.APP)
    assert sid


# --------------------------------------------------------------------------
# D. No silent failure
# --------------------------------------------------------------------------


def test_a_failed_import_is_refused_in_codex_s_words_and_nothing_stays(home, monkeypatch):
    AppServer.import_fails = "the session file could not be parsed"
    rec = original(home)
    with pytest.raises(codex_short.AppServerError,
                       match="its import failed: the session file could not be parsed"):
        CX.land_short_session(short_of(home, rec), home.folder)
    staging = codex_list.staging_home(home.state)
    assert not [f for _d, _x, fs in os.walk(staging) for f in fs if f.endswith(".jsonl")]
    assert threads(home.home) == {}
    # Through the launch: a refusal that opens nothing.
    opened = []
    monkeypatch.setattr(hostos.current(), "open_terminal", lambda *a, **k: opened.append(a))
    monkeypatch.setattr(hostos.current(), "open_link", lambda *a, **k: opened.append(a))
    with pytest.raises(handover.Refused) as err:
        handover.launch(handover.Bundle(session=rec), CX, folder=home.folder, state=home.state,
                        place=hostos.CLI)
    assert err.value.kind == "land_failed" and err.value.status == 502
    assert err.value.words == ("Codex could not take the session: its import failed: "
                               "the session file could not be parsed")
    assert opened == []


def test_an_import_that_does_not_see_the_session_is_refused(home, monkeypatch):
    real = AppServer.call

    def blind(self, method, params, timeout=30):
        if method == "externalAgentConfig/detect":
            AppServer.calls.append((method, params))
            return {"items": []}
        return real(self, method, params, timeout)
    monkeypatch.setattr(AppServer, "call", blind)
    with pytest.raises(codex_short.AppServerError, match="its import did not take the session"):
        CX.land_short_session(short_of(home, original(home)), home.folder)
    assert threads(home.home) == {}
