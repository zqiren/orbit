# SPDX-License-Identifier: GPL-3.0-or-later
"""An agent's status in the launcher's picker (the owner's option A, 27 Nov
2026), from what is on disk only:

* **Its last session needs a fix** (``fault``): the agent's newest session
  Orbit read ended, within ``feed.ERROR_DAYS``, on something the person must
  fix, in Orbit's own finer kinds (``core/agents/endings.py``): not signed
  in, no balance, the plan, a usage limit with no known back time, the model.
  A failure that is only the network, or that cannot be told apart from it,
  is no status. What clears a session's error clears it: a later reply in
  it, a newer session that did not end so, the agent running now.
* **It cannot be started here** (``missing``): its sessions are on disk, its
  command (named) or its desktop app is not found.

The agents' error wording below is invented on the wording their readers,
their tests and ``docs/evidence/`` show. No agent is started."""

from __future__ import annotations

import json
import os
import time

import pytest
from agent_os.onboarding.history_types import StopInfo, classify_error_text

from orbital_plugin import app as plugin_app
from orbital_plugin.core import agents, events, paths, search
from orbital_plugin.core.agents import endings
from orbital_plugin.dashboard import feed as feed_mod
from test_dash_pages import cc, cc_path
from test_feed import _dead_pid, _status_file, cx_event, cx_reply
from test_front import _write, codex_path, cx_meta, cx_user
from test_levels import pi_session
from test_server import Client

NOW = "2026-11-17T06:00:00Z"
AT = "2026-11-16T10:00:04Z"


def _stop(text: str, fallback: str = "interrupted") -> StopInfo:
    """The stop a reader makes of an error's text (``_common.TurnState.
    error``): the app's classifier, else ``fallback`` with the text."""
    return classify_error_text(text, at=AT) or StopInfo(fallback, " ".join(text.split())[:200])


# (agent whose wording it is, the error's text, the reader's fallback, the kind shown)
WORDING = [
    # Claude Code (an API error row; ``error`` gives the fallback)
    ("claude-code", "Invalid API key · Please run /login", "network_auth", "signed_out"),
    ("claude-code", 'API Error: 401 {"type":"error","error":{"type":"authentication_error","message":'
                    '"OAuth token has expired. Please obtain a new token or refresh your existing token."}}'
                    " · Please run /login", "network_auth", "signed_out"),
    ("claude-code", "Credit balance is too low", "usage_limit", "no_balance"),
    ("claude-code", "Claude AI usage limit reached|1794906000", "usage_limit", "usage_limit"),
    # a back time in the text: out until a time, which the room says (no fault of its own)
    ("claude-code", "You've hit your session limit · resets 10pm (Asia/Shanghai)", "usage_limit", None),
    ("claude-code", "API Error: Connection error.", "interrupted", None),
    ("claude-code", "API Error: Request timed out.", "interrupted", None),
    ("claude-code", 'API Error: 403 {"error":{"type":"forbidden","message":"Request not allowed"}}',
     "interrupted", None),
    ("claude-code", "There's an issue with the selected model (claude-x). It may not exist or you may not "
                    "have access to it. Run /model to pick a different model.", "interrupted", None),
    # Codex (an ``error`` event's message)
    ("codex", "You've hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro), visit "
              "https://chatgpt.com/codex/settings/usage to purchase more credits or try again at 3:05 PM.",
     "interrupted", "usage_limit"),
    ("codex", "The 'gpt-6.1-sol' model is not supported when using Codex with a ChatGPT account.",
     "interrupted", "model"),
    ("codex", "unexpected status 401 Unauthorized: Missing bearer or basic authentication in header",
     "interrupted", "signed_out"),
    ("codex", "You exceeded your current quota, please check your plan and billing details.",
     "interrupted", "usage_limit"),
    ("codex", "stream disconnected before completion: error sending request for url "
              "(https://chatgpt.com/backend-api/codex/responses)", "interrupted", None),
    ("codex", "exceeded retry limit, last status: 429 Too Many Requests", "interrupted", None),
    ("codex", "To use Codex with your ChatGPT plan, upgrade to Plus: https://openai.com/chatgpt/pricing.",
     "interrupted", None),
    ("codex", "Your access token could not be refreshed because your refresh token was already used. "
              "Please log out and sign in again.", "interrupted", None),
    # Cursor, Kimi Code, MiniMax Code, DeepSeek Harness, Antigravity
    ("cursor", "Model unavailable on Free: pick another model", "interrupted", "model"),
    ("cursor", "Authentication required. Please run 'agent login' first.", "interrupted", "signed_out"),
    ("kimi-code", "403 Your current subscription does not have access to Kimi Code right now",
     "interrupted", "plan"),
    ("kimi-code", "403 Your current subscription does not have access to this model", "interrupted", "model"),
    ("kimi-code", "401 Invalid Authentication", "interrupted", "signed_out"),
    ("kimi-code", 'LLM not set, send "/login" to login', "interrupted", None),
    ("minimax-code", "insufficient balance (1008)", "interrupted", "no_balance"),
    ("minimax-code", 'Model "minimax/MiniMax-M3" is not available for the managed_token_plan route',
     "interrupted", "model"),
    ("dsh", "Insufficient Balance", "interrupted", "no_balance"),
    ("antigravity", "You are currently not signed in", "interrupted", "signed_out"),
    ("antigravity", "403 Forbidden: no valid license", "interrupted", "plan"),
    # only the network, or not told apart from it: no status
    ("any", "read ECONNRESET", "interrupted", None),
    ("any", "getaddrinfo ENOTFOUND api.example.com", "interrupted", None),
    ("any", "socket hang up", "interrupted", None),
    ("any", "connection refused", "interrupted", None),
    ("any", "403 Forbidden", "interrupted", None),
    ("any", "Network error", "interrupted", None),
]


@pytest.mark.parametrize("agent,text,fallback,want", WORDING, ids=[f"{w[0]}-{i}" for i, w in enumerate(WORDING)])
def test_each_agents_wording_gives_its_finer_kind_or_none(agent, text, fallback, want):
    assert endings.kind(_stop(text, fallback)) == want


def test_a_stop_that_is_no_failure_is_no_kind():
    for stop in (None, StopInfo("interrupted", "interrupted by user"), StopInfo("no_reply"),
                 StopInfo("interrupted", "Invalid API key · Please run /login")):
        assert endings.kind(stop) is None


def test_the_kinds_are_the_five_the_page_has_words_for():
    assert endings.KINDS == ("signed_out", "no_balance", "plan", "usage_limit", "model")


# --------------------------------------------------------------------------
# The agent's newest session, through its own reader
# --------------------------------------------------------------------------


def _cc_error(sid, cwd, at, text, error="authentication_failed"):
    return {"type": "assistant", "sessionId": sid, "cwd": cwd, "timestamp": at, "entrypoint": "cli",
            "message": {"role": "assistant", "model": "<synthetic>", "content": [{"type": "text", "text": text}]},
            "isApiErrorMessage": True, "error": error}


CC_OLD = "55555555-0000-4000-8000-000000000001"
CC_NEW = "55555555-0000-4000-8000-000000000002"
CX_NEW = "019a0000-0000-7000-8000-0000000000d1"


def _read(slug, path):
    return agents.get(slug).reader().read(path)


def _aged(path: str) -> str:
    """The file not written for an hour (a session that ended yesterday; a
    file written a moment ago with an open turn is a running one)."""
    old = time.time() - 3600
    os.utime(path, (old, old))
    return path


def _same(got, kind, at):
    from datetime import datetime
    when = lambda v: datetime.fromisoformat(v.replace("Z", "+00:00"))  # noqa: E731
    return got is not None and got["kind"] == kind and when(got["at"]) == when(at)


def _newest_first(*sessions):
    return sorted(sessions, key=lambda s: s.ended_at or s.last_user_at or "", reverse=True)


def test_the_newest_session_decides_and_what_clears_an_error_clears_it(tmp_path, monkeypatch):
    home = str(tmp_path / "home")
    work = os.path.join(home, "work")
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    from datetime import datetime
    now = datetime.fromisoformat(NOW.replace("Z", "+00:00"))
    cc_a = agents.get("claude-code")
    old = _write(cc_path(home, work, CC_OLD), [
        cc(CC_OLD, work, "2026-11-16T09:00:00Z", "user", text="Tidy the readme"),
        cc(CC_OLD, work, "2026-11-16T09:00:05Z", "assistant", text="Tidied.")])
    new = _write(cc_path(home, work, CC_NEW), [
        cc(CC_NEW, work, "2026-11-16T10:00:00Z", "user", text="Rename the photos"),
        _cc_error(CC_NEW, work, AT, "Invalid API key · Please run /login")])
    s_old, s_new = _read("claude-code", old), _read("claude-code", new)
    got = endings.last_fault(cc_a, _newest_first(s_old, s_new), now, days=30)
    assert _same(got, "signed_out", AT)
    # a newer session that did not end so clears it
    assert endings.last_fault(cc_a, _newest_first(s_new, _read("claude-code", _write(
        cc_path(home, work, CC_OLD), [
            cc(CC_OLD, work, "2026-11-16T11:00:00Z", "user", text="Again"),
            cc(CC_OLD, work, "2026-11-16T11:00:05Z", "assistant", text="Done.")]))), now, days=30) is None
    # older than the error window: none
    assert endings.last_fault(cc_a, [s_new], datetime.fromisoformat("2026-12-30T00:00:00+00:00"), days=30) is None
    # the agent running now (its live state, a live process) clears it; a dead one does not
    _status_file(home, _dead_pid(), CC_NEW, "busy")
    assert _same(endings.last_fault(cc_a, [s_new], now, days=30), "signed_out", AT)
    _status_file(home, os.getpid(), CC_NEW, "busy")
    assert endings.last_fault(cc_a, [s_new], now, days=30) is None
    os.remove(os.path.join(home, ".claude", "sessions", f"{os.getpid()}.json"))
    # a later reply in the same session clears it
    with open(new, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(cc(CC_NEW, work, "2026-11-16T10:05:00Z", "user", text="Signed in, go on")) + "\n")
        fh.write(json.dumps(cc(CC_NEW, work, "2026-11-16T10:05:09Z", "assistant", text="Renamed.")) + "\n")
    assert endings.last_fault(cc_a, [_read("claude-code", new)], now, days=30) is None


def test_codex_ending_on_each_kind_and_on_the_network(tmp_path, monkeypatch):
    home = str(tmp_path / "home")
    work = os.path.join(home, "work")
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    from datetime import datetime
    now = datetime.fromisoformat(NOW.replace("Z", "+00:00"))
    cx_a = agents.get("codex")
    cases = [
        ("The 'gpt-6.1-sol' model is not supported when using Codex with a ChatGPT account.", "model"),
        ("unexpected status 401 Unauthorized: Missing bearer or basic authentication in header", "signed_out"),
        ("You've hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro) or try again later.",
         "usage_limit"),
        ("stream disconnected before completion: error sending request for url (https://chatgpt.com/x)", None),
        ("read ECONNRESET", None),
    ]
    for i, (text, want) in enumerate(cases):
        path = _aged(_write(codex_path(home, CX_NEW, f"2026/11/{10 + i}"), [
            cx_meta(CX_NEW, work, "2026-11-16T11:00:00Z"),
            cx_event("2026-11-16T11:00:00Z", "task_started", turn_id="t1"),
            cx_user("2026-11-16T11:00:00Z", "Collect the open questions"),
            cx_event("2026-11-16T11:00:04Z", "error", message=text),
        ]))
        got = endings.last_fault(cx_a, [_read("codex", path)], now, days=30)
        assert (got and got["kind"]) == want, (text, got)
        assert got is None or _same(got, want, "2026-11-16T11:00:04Z")
    # a reply after the error in the same session: cleared
    with open(path, "w", encoding="utf-8") as fh:
        for r in [cx_meta(CX_NEW, work, "2026-11-16T11:00:00Z"),
                  cx_event("2026-11-16T11:00:00Z", "task_started", turn_id="t1"),
                  cx_user("2026-11-16T11:00:00Z", "Collect the open questions"),
                  cx_event("2026-11-16T11:00:04Z", "error", message=cases[1][0]),
                  cx_event("2026-11-16T11:01:00Z", "task_started", turn_id="t2"),
                  cx_user("2026-11-16T11:01:00Z", "Signed in now"),
                  cx_reply("2026-11-16T11:01:08Z", "The questions are in notes.md."),
                  cx_event("2026-11-16T11:01:09Z", "task_complete", turn_id="t2")]:
            fh.write(json.dumps(r) + "\n")
    assert endings.last_fault(cx_a, [_read("codex", _aged(path))], now, days=30) is None


# --------------------------------------------------------------------------
# On the launcher's agents route
# --------------------------------------------------------------------------


@pytest.fixture
def status_world(tmp_path, monkeypatch):
    """``(client, home, state, present)``: Claude Code's newest session
    ended not signed in, Codex's on a model it cannot use, a pi session
    whose command is gone; the host's routes on it, the first read done.
    ``present``: the commands found (changed in place by a test)."""
    home = str(tmp_path / "home")
    work = os.path.join(home, "work", "atlas")
    os.makedirs(work)
    _write(cc_path(home, work, CC_OLD), [
        cc(CC_OLD, work, "2026-11-16T09:00:00Z", "user", text="Tidy the readme"),
        cc(CC_OLD, work, "2026-11-16T09:00:05Z", "assistant", text="Tidied.")])
    _write(cc_path(home, work, CC_NEW), [
        cc(CC_NEW, work, "2026-11-16T10:00:00Z", "user", text="Rename the photos"),
        _cc_error(CC_NEW, work, AT, "Invalid API key · Please run /login")])
    _aged(_write(codex_path(home, CX_NEW, "2026/11/16"), [
        cx_meta(CX_NEW, work, "2026-11-16T11:00:00Z"),
        cx_event("2026-11-16T11:00:00Z", "task_started", turn_id="t1"),
        cx_user("2026-11-16T11:00:00Z", "Collect the open questions"),
        cx_event("2026-11-16T11:00:04Z", "error",
                 message="The 'gpt-6.1-sol' model is not supported when using Codex with a ChatGPT account."),
    ]))
    pi_session(home, work, at="2026-11-15T08:00:00Z")
    present = {"claude", "codex"}
    monkeypatch.setattr("shutil.which", lambda cmd, path=None: f"/fake/bin/{cmd}" if cmd in present else None)
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    monkeypatch.setenv(events.NOW_ENV, NOW)
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    state = paths.state_dir()
    try:
        assert live.wait(30)
        end = time.monotonic() + 30
        while time.monotonic() < end and not search.status(state)["complete"]:
            time.sleep(0.05)
        yield Client(srv), home, state, present
    finally:
        srv.shutdown()


def _by(c, fresh=False):
    return {a["slug"]: a for a in c.get("/api/plugin/launcher/agents" + ("?fresh=1" if fresh else ""))["agents"]}


def test_the_agents_route_says_each_agents_fault_and_why_it_cannot_start(status_world):
    c, _home, _state, _present = status_world
    by = _by(c)
    assert _same(by["claude-code"]["fault"], "signed_out", AT)
    assert _same(by["codex"]["fault"], "model", "2026-11-16T11:00:04Z")
    assert by["claude-code"]["starts"] and "missing" not in by["claude-code"]
    # pi: its session is on disk, its command is not found here
    assert by["pi"]["starts"] is False and by["pi"]["missing"] == {"command": "pi"}
    assert "fault" not in by["pi"]


def test_an_agent_with_no_fault_has_no_field_and_the_fresh_read_sees_a_fix(status_world):
    c, home, _state, present = status_world
    work = os.path.join(home, "work", "atlas")
    assert "fault" in _by(c)["claude-code"]
    _status_file(home, os.getpid(), CC_NEW, "busy")      # running now: the stop is behind it
    assert "fault" not in _by(c, fresh=True)["claude-code"]
    os.remove(os.path.join(home, ".claude", "sessions", f"{os.getpid()}.json"))
    present.add("pi")                                    # its command found again
    by = _by(c, fresh=True)
    assert by["pi"]["starts"] is True and "missing" not in by["pi"]
    assert os.path.isdir(work)


def test_the_status_reads_no_index_so_an_index_from_before_changes_nothing(status_world):
    """The status comes from the sessions Orbit read, not the search index: an
    index from before (here: none at all, then one with no ``stopped``
    column) leaves the agents' answer as it was, and no rebuild is asked."""
    c, _home, state, _present = status_world
    before = _by(c, fresh=True)
    path = search.index_path(state)
    os.remove(path)
    import sqlite3
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE sessions (id INTEGER PRIMARY KEY, ref TEXT, agent TEXT, at TEXT)")
    con.commit()
    con.close()
    after = _by(c, fresh=True)
    assert {k: v.get("fault") for k, v in after.items()} == {k: v.get("fault") for k, v in before.items()}
    assert after["claude-code"]["fault"]["kind"] == "signed_out"
    assert feed_mod.ERROR_DAYS == 30
