# SPDX-License-Identifier: GPL-3.0-or-later
"""Other agents' sessions in each agent's own list (core/listed.py): one
switch, off until the person turns it on, what is written and how a row
reads, the bound, a grown original, a copy the person touched or continued
left alone, removal when switched off or out of the bound, the file's
modified time, and that nothing of Orbit's own sees a copy as a session;
for Claude Code, Codex (through a stand-in for its app server), Pi and
Cline. Invented sessions only; no agent is started."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from orbital_plugin.core import agents, carried, listed, search, settings
from orbital_plugin.core.agents import claude_short

from test_front import _append, _write, codex_path, cx_meta, cx_user

CC = agents.get("claude-code")
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc).timestamp()


@pytest.fixture
def home(tmp_path, monkeypatch):
    for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "ORBITAL_CODEX_HOME", "ORBITAL_HISTORY_HOME"):
        monkeypatch.delenv(name, raising=False)
    root = os.path.realpath(str(tmp_path))
    h = os.path.join(root, "home")
    folder = os.path.join(h, "work", "tally")
    other = os.path.join(h, "work", "ledger")
    os.makedirs(folder)
    os.makedirs(other)
    os.makedirs(os.path.join(h, ".codex"))          # Codex has been run here
    monkeypatch.setenv("ORBITAL_PLUGIN_SCAN_HOME", h)
    from orbital_plugin.setup.store import FileRoute
    FileRoute(os.environ["ORBITAL_PLUGIN_APP_DATA"]).import_folders([folder])
    carried._cache.clear()
    return SimpleNamespace(home=h, folder=folder, other=other,
                           state=os.environ["ORBITAL_PLUGIN_HOME"],
                           projects=os.path.join(h, ".claude", "projects"))


def tid(n: int) -> str:
    return f"019a0000-0000-7000-8000-{n:012d}"


def codex_session(h, folder, n, day, words="Make the importer skip blank rows"):
    """A Codex session in ``folder`` whose last activity is ``day`` 09:00:05."""
    at = f"{day}T09:00:00Z"
    return _write(codex_path(h, tid(n), day.replace("-", "/")), [
        cx_meta(tid(n), folder, at),
        cx_user(at, words if words == "ok" else f"{words} (number {n})"),
        {"timestamp": f"{day}T09:00:05Z", "type": "response_item",
         "payload": {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": "Blank rows are skipped now."}]}},
    ])


def grow(path, day="2026-11-25"):
    _append(path, [
        cx_user(f"{day}T10:00:00Z", "Also skip rows that are only spaces"),
        {"timestamp": f"{day}T10:00:07Z", "type": "response_item",
         "payload": {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": "Rows of spaces are skipped too."}]}},
    ])


def turn_on(state, on=True):
    settings.set_listed(on, state)


@pytest.fixture
def claude_only(monkeypatch):
    """The receiving agents narrowed to Claude Code (the rules every route
    shares, held on its)."""
    monkeypatch.setattr(listed, "receivers", lambda: (CC,))


def run(h, **kw):
    carried._cache.clear()
    return listed.run(state=h.state, home=h.home, now=kw.pop("now", NOW), **kw)


def copies(h, folder=None):
    """``{source ref: (path, rows)}`` of the copies in Claude Code's store."""
    out = {}
    for dirpath, _dirs, files in os.walk(h.projects):
        for name in files:
            if not name.endswith(".jsonl"):
                continue
            path = os.path.join(dirpath, name)
            rows = [json.loads(line) for line in open(path, encoding="utf-8")]
            mark = next((r for r in rows if r.get("type") == claude_short.MARK_TYPE), None)
            if mark and (folder is None or rows[0]["cwd"] == folder):
                out[mark["source"]] = (path, rows)
    return out


def claude_continues(path, text="Now add a --json flag"):
    """What Claude Code appends when the person types in the copy."""
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    talk = [r for r in rows if r.get("type") in ("user", "assistant")]
    base = {k: talk[0][k] for k in ("sessionId", "cwd")}
    base.update(entrypoint="cli", gitBranch="main", version="2.1.332", userType="external",
                isSidechain=False)
    _append(path, [
        {**base, "type": "user", "uuid": "p1", "parentUuid": talk[-1]["uuid"],
         "timestamp": "2026-11-26T12:05:00.000Z", "message": {"role": "user", "content": text}},
        {**base, "type": "assistant", "uuid": "p2", "parentUuid": "p1",
         "timestamp": "2026-11-26T12:05:09.000Z",
         "message": {"role": "assistant", "model": "claude-test", "id": "msg_p2",
                     "content": [{"type": "text", "text": "Added --json; wombatreply."}]}},
    ])


def claude_opens(path):
    """What opening a session without typing adds (its title and tag again)."""
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    sid = rows[0]["sessionId"]
    _append(path, [{"type": "custom-title", "customTitle": rows[-2]["customTitle"],
                    "sessionId": sid}])


# --------------------------------------------------------------------------
# 1. The switch
# --------------------------------------------------------------------------


def test_it_is_off_until_the_person_turns_it_on(home):
    codex_session(home.home, home.folder, 1, "2026-11-20")
    assert not settings.listed_on(home.state)
    assert run(home)["written"] == 0 and copies(home) == {}
    assert not os.path.exists(listed.state_path(home.state))
    # Off is never stored; the other settings are kept as they were.
    settings.set_record(home.folder, False, home.state)
    turn_on(home.state)
    assert settings.read(home.state)["listed"] is True
    assert settings.record_on(home.folder, home.state) is False
    turn_on(home.state, False)
    assert "listed" not in settings.read(home.state)
    assert settings.record_on(home.folder, home.state) is False


def test_one_switch_for_every_agent_whose_list_can_have_them():
    assert [a.slug for a in listed.receivers()] == ["claude-code", "codex", "pi", "cline"]
    assert not any(a.lists_others for a in agents.known()
                   if a.slug not in ("claude-code", "codex", "pi", "cline"))


def test_a_person_who_had_it_on_for_claude_code_keeps_it_on(home):
    path = settings.settings_path(home.state)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"version": 1, "routes": {}, "record": {}, "listed": {"claude-code": True}}, fh)
    assert settings.listed_on(home.state)
    settings.set_record(home.folder, False, home.state)      # any change writes the new form
    assert json.load(open(path, encoding="utf-8"))["listed"] is True
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"listed": {}}, fh)
    assert not settings.listed_on(home.state)


def test_the_launchers_menu_has_one_tick_with_no_agents_name(home, monkeypatch):
    from orbital_plugin import launcher as L
    monkeypatch.setattr(L, "starts_at_login", lambda: False)
    sent = []

    class Host:
        def call(self, method, path, body=None, timeout=3.0):
            sent.append((method, path, body))
            settings.set_listed(body["on"], home.state)
            return 200, {"ok": True}

    place = {"form": "float", "x": None, "y": None, "login_set": True}
    for lang, title in (("zh", "会话互通"), ("en", "Cross-Agent Sessions")):
        c = L.Launcher(home.state, Host(), place, lang=lang)
        items = c.menu_items()
        assert [i for i in items if i[0] == "listed"] == [("listed", title, False)]
        assert not any(i[1].startswith(("列入", "List in")) for i in items)
        assert not any(a.name in title for a in agents.known())
    # No longer than the menu's other items (Chinese, the source); English
    # within a character of its longest.
    zh, en = L.words("zh"), L.words("en")
    assert len(zh["listed"]) <= max(len(zh[k]) for k in ("dashboard", "login", "toBar", "toDesk"))
    assert len(en["listed"]) <= max(len(en[k]) for k in ("login", "toBar", "toDesk")) + 1
    c.menu("listed")
    assert sent == [("POST", "/api/plugin/listed", {"on": True})]
    assert dict((k, v) for k, _t, v, *_sub in c.menu_items())["listed"] is True
    c.menu("listed")
    assert sent[-1][2] == {"on": False} and not settings.listed_on(home.state)


def test_the_host_turns_it_on_and_off_and_does_the_work(home, monkeypatch):
    from orbital_plugin import host as orbit_host
    from orbital_plugin.core import listed as mod
    kicks = []
    monkeypatch.setattr(mod.Lister, "kick", lambda self: kicks.append(1))
    server, live = orbit_host.build_server()
    try:
        status, got = _call(server, "POST", "/api/plugin/listed", {"on": True})
        assert status == 200 and got["on"] is True and settings.listed_on()
        assert _call(server, "POST", "/api/plugin/listed", {"on": "yes"})[0] == 400
        assert len(kicks) >= 2       # once at start, once for the switch
    finally:
        server.httpd.server_close()


def _call(server, method, path, body):
    import threading
    t = threading.Thread(target=server.httpd.serve_forever, daemon=True)
    t.start()
    try:
        from orbital_plugin import host as orbit_host
        return orbit_host.call(server.port, server.token, method, path, body)
    finally:
        server.httpd.shutdown()


# --------------------------------------------------------------------------
# 2. What is written, and how a row reads
# --------------------------------------------------------------------------


def test_a_copy_is_a_short_session_titled_as_the_original_tagged_and_dated_by_it(home, claude_only):
    src = codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    assert run(home)["written"] == 1
    (path, rows), = copies(home).values()
    sid = claude_short.listed_id(f"codex:{tid(1)}", home.folder)
    from agent_os.agent.transports.sdk_transport import SDKTransport
    assert path == os.path.join(home.projects, SDKTransport.claude_project_slug(home.folder),
                                sid + ".jsonl")
    from orbital_plugin.core.scan import SOURCES
    original = next(s for s in SOURCES if s.agent == "codex").read(src)
    title = original.title or original.first_user_text
    # What the list shows: the title as typed, "· #codex" on the second line.
    assert rows[-2:] == [{"type": "custom-title", "customTitle": title, "sessionId": sid},
                         {"type": "tag", "tag": "codex", "sessionId": sid}]
    mark = next(r for r in rows if r["type"] == claude_short.MARK_TYPE)
    assert mark["source"] == f"codex:{tid(1)}"
    assert rows[0]["message"]["content"].startswith(carried.LEAD)
    # Sorted and dated by the original's last activity, not "now"; the rows too.
    last = datetime(2026, 11, 20, 9, 0, 5, tzinfo=timezone.utc).timestamp()
    assert os.stat(path).st_mtime == last
    assert rows[0]["timestamp"] == "2026-11-20T09:00:05.000Z"
    # It is the kind of copy every reader already skips.
    assert carried.skipped("claude-code", path)


def test_the_bound_a_few_recent_per_folder_never_a_copy_never_noise(home, claude_only):
    for n in range(1, 11):                               # ten, the 10th to the 19th
        codex_session(home.home, home.folder, n, f"2026-11-{9 + n:02d}")
    codex_session(home.home, home.folder, 20, "2026-10-20")      # older than 30 days
    codex_session(home.home, home.other, 21, "2026-11-21")       # the other folder
    gone = os.path.join(home.home, "work", "gone")
    codex_session(home.home, gone, 22, "2026-11-22")             # its folder no longer exists
    codex_session(home.home, home.folder, 23, "2026-11-23", words="ok")   # a one-word probe
    # A Codex thread Orbit landed (a copy itself) and the person continued.
    from test_carried import codex_continues, land_in_codex
    landed = land_in_codex(home.home, home.folder)
    codex_continues(landed)
    turn_on(home.state)
    done = run(home)
    got = copies(home)
    want = {f"codex:{tid(n)}" for n in range(3, 11)} | {f"codex:{tid(21)}"}
    assert set(got) == want and done["written"] == 9
    assert len(copies(home, home.folder)) == listed.PER_FOLDER
    # Claude Code's own sessions are never copied into its own list.
    assert not any(ref.startswith("claude-code:") for ref in got)


def test_a_pass_with_nothing_new_writes_nothing(home, claude_only):
    codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    (path, _rows), = copies(home).values()
    st = os.stat(path)
    done = run(home)
    assert (done["written"], done["rewritten"], done["unchanged"]) == (0, 0, 1)
    assert os.stat(path).st_mtime_ns == st.st_mtime_ns and os.stat(path).st_ino == st.st_ino


# --------------------------------------------------------------------------
# 3. Keeping copies right
# --------------------------------------------------------------------------


def test_a_grown_original_rewrites_its_untouched_copy_in_place(home, claude_only):
    src = codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    (path, rows), = copies(home).values()
    grow(src)
    assert run(home)["rewritten"] == 1
    (path2, rows2), = copies(home).values()
    assert path2 == path and len(rows2) > len(rows)
    assert any("only spaces" in json.dumps(r) for r in rows2)
    assert os.stat(path).st_mtime == datetime(2026, 11, 25, 10, 0, 7,
                                              tzinfo=timezone.utc).timestamp()


def test_a_continued_copy_is_theirs_never_rewritten_or_removed(home, claude_only):
    src = codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    (path, _rows), = copies(home).values()
    claude_continues(path)
    before = open(path, encoding="utf-8").read()
    grow(src)
    done = run(home)
    assert done["rewritten"] == 0 and done["theirs"] == 1
    assert open(path, encoding="utf-8").read() == before
    # Out of the bound (a month on), then switched off: still there, as it was.
    assert run(home, now=NOW + 40 * 86400)["removed"] == 0
    turn_on(home.state, False)
    run(home)
    assert open(path, encoding="utf-8").read() == before
    assert listed.load(home.state) == {}
    # It is the person's Claude Code session now, counted once.
    assert not carried.skipped("claude-code", path)


def test_a_copy_opened_but_not_continued_is_not_rewritten_and_goes_when_switched_off(home, claude_only):
    src = codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    (path, _rows), = copies(home).values()
    claude_opens(path)
    before = open(path, encoding="utf-8").read()
    grow(src)
    done = run(home)
    assert done["rewritten"] == 0 and done["touched"] == 1
    assert open(path, encoding="utf-8").read() == before
    assert run(home, now=NOW + 40 * 86400)["removed"] == 0   # out of the bound: touched, kept
    turn_on(home.state, False)
    assert run(home)["removed"] == 1 and not os.path.exists(path)


def test_an_original_out_of_the_bound_takes_its_untouched_copy_with_it(home, claude_only):
    for n in range(1, 9):
        codex_session(home.home, home.folder, n, f"2026-11-{10 + n:02d}")
    turn_on(home.state)
    run(home)
    oldest = copies(home)[f"codex:{tid(1)}"][0]
    codex_session(home.home, home.folder, 9, "2026-11-25")       # a ninth, newer
    done = run(home)
    assert done["written"] == 1 and done["removed"] == 1 and not os.path.exists(oldest)
    assert len(copies(home)) == 8
    # A month on, every original is older than 30 days: every copy goes.
    assert run(home, now=NOW + 40 * 86400)["removed"] == 8 and copies(home) == {}
    assert listed.load(home.state) == {}


def test_a_folder_that_no_longer_exists_loses_its_untouched_copies(home, claude_only):
    codex_session(home.home, home.other, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    (path, _rows), = copies(home).values()
    os.rmdir(home.other)
    assert run(home)["removed"] == 1 and not os.path.exists(path)


def test_switching_off_removes_every_copy_not_continued_and_keeps_the_rest(home, claude_only):
    for n in range(1, 4):
        codex_session(home.home, home.folder, n, f"2026-11-2{n}")
    turn_on(home.state)
    run(home)
    got = copies(home)
    kept = got[f"codex:{tid(2)}"][0]
    claude_continues(kept)
    turn_on(home.state, False)
    done = run(home)
    assert done["removed"] == 2 and set(copies(home)) == {f"codex:{tid(2)}"}
    assert listed.load(home.state) == {}
    # Off with nothing recorded: a pass does nothing at all.
    assert run(home) == {"written": 0, "rewritten": 0, "kept": 0, "removed": 0,
                         "unchanged": 0, "theirs": 0, "touched": 0}


def test_a_copy_someone_removed_is_not_written_again(home, claude_only):
    src = codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    (path, _rows), = copies(home).values()
    os.remove(path)
    run(home)
    grow(src)
    assert run(home)["written"] == 0 and not os.path.exists(path)


def test_a_lost_state_file_never_makes_a_second_copy(home, claude_only):
    codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    (path, _rows), = copies(home).values()
    os.remove(listed.state_path(home.state))
    assert run(home)["written"] == 0 and len(copies(home)) == 1
    # Found there, not known untouched: never rewritten, removed when off.
    assert listed.load(home.state)[next(iter(listed.load(home.state)))]["wrote"] is None
    turn_on(home.state, False)
    assert run(home)["removed"] == 1 and copies(home) == {}


def test_a_rewrite_checks_the_copy_again_just_before_the_move(home, claude_only):
    codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    (path, _rows), = copies(home).values()
    entry = next(iter(listed.load(home.state).values()))
    claude_continues(path)                     # the person typed, between check and move
    from orbital_plugin.core import short_session as ss
    short = ss.build([ss.Item(ss.USER, text="hi")], agent="codex", agent_name="Codex",
                     native_id=tid(1), title="t")
    with pytest.raises(FileExistsError):
        CC.list_short_session(short, home.folder, home=home.home, at=NOW,
                              replace=entry["wrote"])
    assert "wombatreply" in open(path, encoding="utf-8").read()


# --------------------------------------------------------------------------
# 4. When it runs
# --------------------------------------------------------------------------


def test_nothing_an_agent_runs_loads_it():
    from test_agents import _loaded_after
    mods, _s = _loaded_after("import orbital_plugin.hooks, orbital_plugin.mcp_server")
    assert "orbital_plugin.core.listed" not in mods


def test_the_host_runs_a_pass_once_the_history_is_read_and_after_each_re_read(home, monkeypatch):
    import threading
    ran = []
    ready = threading.Event()
    monkeypatch.setattr(listed, "run", lambda sessions, env: ran.append(len(sessions)) or {})

    class Live:
        scanner = SimpleNamespace(sessions=lambda: [1, 2], env=lambda: None)

        def wait(self, timeout):
            return ready.wait(timeout)
    lister = listed.Lister(Live())
    lister.kick()
    lister.kick()                     # while waiting: one more pass after the first
    time.sleep(0.1)
    assert ran == []                  # not before the first read is done
    ready.set()
    for _ in range(100):
        if len(ran) == 2 and lister._thread is None:
            break
        time.sleep(0.02)
    assert ran == [2, 2] and lister._thread is None


# --------------------------------------------------------------------------
# 5. Nothing else sees copies as sessions
# --------------------------------------------------------------------------


def test_orbits_own_surfaces_skip_copies_and_count_a_continued_one_once(home, claude_only):
    from orbital_plugin.core import scan
    from orbital_plugin.core.agents import native
    for n in range(1, 4):
        codex_session(home.home, home.folder, n, f"2026-11-2{n}")
    turn_on(home.state)
    run(home)
    got = copies(home)
    carried._cache.clear()
    # First-run's counts, the scan, /orbit:continue's list, search, the feed.
    assert scan.kept_counts(home=home.home, state=home.state) == {
        **{a: 0 for a in scan.kept_counts(home=home.home, state=home.state)}, "codex": 3}
    refs = {(x.native.agent, x.native.native_id)
            for x in native.list_sessions(home.folder, ["claude-code", "codex"], home=home.home)}
    assert refs == {("codex", tid(n)) for n in range(1, 4)}
    assert search.refresh(state=home.state)["complete"]
    assert {r["ref"] for r in search.recent(state=home.state)} == {f"codex:{tid(n)}"
                                                                    for n in range(1, 4)}
    from orbital_plugin.core.recap import pick
    assert pick(home.folder).ref.startswith("codex:")
    result = scan.scan(home=home.home, state=home.state)         # the dashboard's sessions
    assert result["sessions"]["claude-code"] == {"found": 3, "kept": 0}
    # One continued: the person's Claude Code session, once, its original its parent.
    path = got[f"codex:{tid(2)}"][0]
    claude_continues(path)
    carried._cache.clear()
    assert scan.kept_counts(home=home.home, state=home.state)["claude-code"] == 1
    sid = os.path.basename(path)[:-len(".jsonl")]
    search.refresh(state=home.state)
    hits = search.search("wombatreply", state=home.state)["sessions"]
    assert [(h["ref"], h["parent"]) for h in hits] == [(f"claude-code:{sid}", f"codex:{tid(2)}")]
    # Its carried words (not its title) are found in the originals only.
    assert {h["ref"] for h in search.search("skipped", state=home.state)["sessions"]} == {
        f"codex:{tid(n)}" for n in range(1, 4)}


# --------------------------------------------------------------------------
# 6. Landing on demand ("continue" from the dashboard) writes where the scan reads
# --------------------------------------------------------------------------


def _short():
    from orbital_plugin.core import short_session as ss
    return ss.build([ss.Item(ss.USER, text="Make the importer skip blank rows")],
                    agent="codex", agent_name="Codex", native_id=tid(1), title="Skip blank rows")


def test_landing_in_claude_code_writes_into_the_scanned_home_never_the_real_one(home, tmp_path,
                                                                                monkeypatch):
    real = str(tmp_path / "the-real-home")         # stands for the person's own ~
    os.makedirs(real)
    monkeypatch.setenv("HOME", real)
    sid = CC.land_short_session(_short(), home.folder)
    from agent_os.agent.transports.sdk_transport import SDKTransport
    assert os.path.isfile(os.path.join(home.projects, SDKTransport.claude_project_slug(home.folder),
                                       sid + ".jsonl"))
    assert not os.path.exists(os.path.join(real, ".claude"))
    # With no scan override, the person's own home (and CLAUDE_CONFIG_DIR) as before.
    monkeypatch.delenv("ORBITAL_PLUGIN_SCAN_HOME")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "their-claude"))
    CC.land_short_session(_short(), home.folder)
    assert os.path.isdir(str(tmp_path / "their-claude" / "projects"))


def test_landing_in_codex_points_its_app_server_at_the_scanned_home(home, tmp_path, monkeypatch):
    from orbital_plugin.core.agents import codex_short
    monkeypatch.setattr(codex_short, "_Rpc", REAL_RPC)     # its Popen below raises
    CX = agents.get("codex")
    seen = []

    def popen(argv, **kw):
        seen.append(kw.get("env"))
        raise OSError("no Codex is started in a test")
    monkeypatch.setattr(codex_short.subprocess, "Popen", popen)
    real = str(tmp_path / "the-real-home")
    monkeypatch.setenv("HOME", real)
    staging = codex_list.staging_home(home.state)
    with pytest.raises(OSError):
        CX.land_short_session(_short(), home.folder)
    assert seen[-1] is not None and seen[-1]["CODEX_HOME"] == os.path.join(home.home, ".codex")
    assert seen[-1]["HOME"] == staging          # its import reads Claude Code chats from there
    monkeypatch.setenv("ORBITAL_CODEX_HOME", str(tmp_path / "scratch-codex"))
    with pytest.raises(OSError):
        CX.land_short_session(_short(), home.folder)
    assert seen[-1]["CODEX_HOME"] == str(tmp_path / "scratch-codex")
    # No scan override: the person's own environment (their login shell's,
    # here the base it starts from), Codex's own rule for its home (named,
    # as the list's import does), and nothing of this process's: no
    # session's marks, none of Orbit's own.
    monkeypatch.delenv("ORBITAL_CODEX_HOME")
    monkeypatch.delenv("ORBITAL_PLUGIN_SCAN_HOME")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CODEX_THREAD_ID", "t-1")
    with pytest.raises(OSError):
        CX.land_short_session(_short(), home.folder)
    assert seen[-1]["HOME"] == staging and seen[-1]["CODEX_HOME"] == os.path.join(real, ".codex")
    assert not {"CLAUDECODE", "CODEX_THREAD_ID", "ORBITAL_PLUGIN_HOME"} & set(seen[-1])
    # A landing that never reached Codex leaves nothing staged.
    assert not [f for _d, _x, fs in os.walk(staging) for f in fs if f.endswith(".jsonl")]


# --------------------------------------------------------------------------
# 7. Codex, by its own import, through a stand-in for its app server
# --------------------------------------------------------------------------

from orbital_plugin.core.agents import codex_list, codex_short  # noqa: E402

CX = agents.get("codex")
IMPORTED_AT = "2026-11-26T12:00:{:02d}.000Z"     # the stand-in's clock: each import a second on


class AppServer:
    """A stand-in for ``codex app-server`` over stdio, as Codex 0.157.1
    answered in scratch (docs/evidence/native-list/REPORT-2.md Part 1):
    detection reads ``$HOME/.claude/projects``; an import writes a rollout
    whose turns are ``external-import-turn-N``, keeps a record per source
    path in ``$CODEX_HOME/external_agent_session_imports.json``, takes a
    file again only when it grew by appending (only the new turns), and
    never takes a recorded path whose thread is gone; naming, memory, read
    and delete as Codex does them; the person's projects (``project/list``,
    as 0.157.1 and 0.171 answer it) and a thread put in one. Never starts
    anything."""
    started: list = []          # (cwd, env) of every start
    programs: list = []         # the program of every start
    calls: list = []
    seen: dict = {}             # source path -> the bytes last taken
    clock = [0]
    # The person's Codex projects (``{id, name, roots: [{path}]}``); None: a
    # Codex that does not know ``project/list``.
    projects: list | None = []
    # Codex's words of an import's failure (its completion message's
    # ``failures``), when set.
    import_fails: str | None = None

    def __init__(self, argv, cwd, env=None):
        AppServer.started.append((cwd, env))
        AppServer.programs.append(argv[0])
        self.home, self.codex = env["HOME"], env["CODEX_HOME"]
        self.name, self.notes = None, []

    # ---- the store -------------------------------------------------------
    def _records(self):
        try:
            return json.load(open(os.path.join(self.codex, codex_list.IMPORTS_FILE)))["records"]
        except OSError:
            return []

    def _save(self, records):
        os.makedirs(self.codex, exist_ok=True)
        json.dump({"records": records}, open(os.path.join(self.codex, codex_list.IMPORTS_FILE), "w"))

    def _staged(self):
        out = []
        for dirpath, _d, files in os.walk(os.path.join(self.home, ".claude", "projects")):
            out += [os.path.realpath(os.path.join(dirpath, f)) for f in files if f.endswith(".jsonl")]
        return out

    @staticmethod
    def _talk(data: bytes):
        rows = [json.loads(line) for line in data.decode().splitlines() if line.strip()]
        title = next((r["customTitle"] for r in rows if r.get("type") == "custom-title"), None)
        talk = [r for r in rows if r.get("type") in ("user", "assistant")]
        return talk, title

    def _turns(self, talk, n0, first):
        AppServer.clock[0] += 1
        at = IMPORTED_AT.format(AppServer.clock[0])
        out, n = [], n0
        for r in talk:
            if r["type"] == "user":
                if n > n0:
                    out.append({"timestamp": at, "type": "event_msg",
                                "payload": {"type": "task_complete", "turn_id": f"external-import-turn-{n}"}})
                n += 1
                out += [{"timestamp": at, "type": "event_msg",
                         "payload": {"type": "task_started", "turn_id": f"external-import-turn-{n}"}},
                        cx_user(at, r["message"]["content"])]
            else:
                text = "".join(b.get("text", "") for b in r["message"]["content"])
                out.append({"timestamp": at, "type": "response_item",
                            "payload": {"type": "message", "role": "assistant",
                                        "content": [{"type": "output_text", "text": text}]}})
        if first:
            out.append({"timestamp": at, "type": "event_msg", "payload": {
                "type": "agent_message", "message": codex_short.IMPORTED_CLOSING}})
        out.append({"timestamp": at, "type": "event_msg",
                    "payload": {"type": "task_complete", "turn_id": f"external-import-turn-{n}"}})
        return out, n

    def _rollout(self, tid):
        return codex_list.rollout_of(self.codex, tid)

    # ---- the protocol ----------------------------------------------------
    def call(self, method, params, timeout=30):
        AppServer.calls.append((method, params))
        if method == "initialize":
            self.name = params["clientInfo"]["name"]
            return {}
        if method == "externalAgentConfig/detect":
            assert params["includeHome"] is True
            recs = {r["source_path"]: r for r in self._records()}
            found = []
            for p in self._staged():
                data = open(p, "rb").read()
                rec = recs.get(p)
                if rec is None or rec["content_sha256"] != hashlib.sha256(data).hexdigest():
                    talk, title = self._talk(data)
                    found.append({"path": p, "cwd": talk[0]["cwd"], "title": title})
            return {"items": [{"itemType": "SESSIONS", "description": "x", "cwd": None,
                               "details": {"sessions": found}}] if found else []}
        if method == "externalAgentConfig/import":
            records, ok = self._records(), []
            if AppServer.import_fails:
                bad = [{"itemType": "SESSIONS", "failureStage": "import", "cwd": s["cwd"],
                        "source": s["path"], "message": AppServer.import_fails}
                       for s in params["migrationItems"][0]["details"]["sessions"]]
                self.notes.append({"method": "externalAgentConfig/import/completed",
                                   "params": {"importId": "i1", "itemTypeResults": [
                                       {"itemType": "SESSIONS", "successes": [], "failures": bad}]}})
                return {"importId": "i1"}
            for s in params["migrationItems"][0]["details"]["sessions"]:
                p = os.path.realpath(s["path"])
                data = open(p, "rb").read()
                rec = next((r for r in records if r["source_path"] == p), None)
                talk, title = self._talk(data)
                if rec is None:
                    tid = f"019b0000-0000-7000-8000-{len(AppServer.seen) + 1:012d}"
                    turns, _n = self._turns(talk, 0, True)
                    _write(codex_path(os.path.dirname(self.codex), tid, "2026/11/26")
                           if os.path.basename(self.codex) == ".codex" else
                           os.path.join(self.codex, "sessions", "2026", "11", "26",
                                        f"rollout-2026-11-26T12-00-00-{tid}.jsonl"),
                           [cx_meta(tid, s["cwd"], IMPORTED_AT.format(AppServer.clock[0]),
                                    originator=self.name, source="vscode"), *turns])
                    records.append({"source_path": p, "content_sha256": hashlib.sha256(data).hexdigest(),
                                    "imported_thread_id": tid, "title": title})
                else:
                    tid, old = rec["imported_thread_id"], AppServer.seen.get(p, b"")
                    if self._rollout(tid) is None or not data.startswith(old):
                        continue            # silently kept as it was
                    old_talk, _t = self._talk(old)
                    n0 = sum(1 for r in old_talk if r["type"] == "user")
                    turns, _n = self._turns(talk[len(old_talk):], n0, False)
                    _append(self._rollout(tid), turns)
                    rec["content_sha256"] = hashlib.sha256(data).hexdigest()
                AppServer.seen[p] = data
                ok.append({"itemType": "SESSIONS", "cwd": s["cwd"], "source": p, "target": tid,
                           "title": title})
            self._save(records)
            self.notes.append({"method": "externalAgentConfig/import/completed",
                               "params": {"importId": "i1", "itemTypeResults": [
                                   {"itemType": "SESSIONS", "successes": ok, "failures": []}]}})
            return {"importId": "i1"}
        if method == "thread/name/set":
            return {}
        if method == "thread/memoryMode/set":
            path = self._rollout(params["threadId"])
            first = json.loads(open(path).readline())
            first["payload"]["memory_mode"] = params["mode"]
            _append(path, [first])
            return {}
        if method == "thread/read":
            return {"thread": {"id": params["threadId"], "path": self._rollout(params["threadId"])}}
        if method == "project/list":
            if AppServer.projects is None:
                raise codex_short.AppServerError("project/list: Invalid request: unknown variant")
            return {"data": AppServer.projects, "nextCursor": None}
        if method == "thread/metadata/update":
            if not any(p["id"] == params["projectId"] for p in AppServer.projects or []):
                raise codex_short.AppServerError("thread/metadata/update: no such project")
            return {"thread": {"id": params["threadId"], "projectId": params["projectId"]}}
        if method == "thread/delete":
            path = self._rollout(params["threadId"])
            if path is None:
                raise codex_short.AppServerError("thread/delete: no such thread")
            os.remove(path)
            return {}
        raise AssertionError(f"not a call the route makes: {method}")

    def notify(self, method, params=None):
        pass

    def wait_note(self, method, match, timeout):
        for k, n in enumerate(self.notes):
            if n["method"] == method and match(n["params"]):
                return self.notes.pop(k)
        return None

    def close(self):
        pass


import hashlib  # noqa: E402


REAL_RPC = codex_short._Rpc


@pytest.fixture(autouse=True)
def stand_in(monkeypatch):
    """Every test here: Codex's app server is the stand-in (the one way
    Orbit starts it), so no Codex is ever started."""
    AppServer.started, AppServer.calls, AppServer.seen, AppServer.clock = [], [], {}, [0]
    AppServer.programs, AppServer.projects, AppServer.import_fails = [], [], None
    monkeypatch.setattr(codex_short, "_Rpc", AppServer)
    return AppServer


@pytest.fixture
def codex_only(monkeypatch):
    monkeypatch.setattr(listed, "receivers", lambda: (CX,))


def claude_session(h, folder, n, day, words="Add a --top option to tally.py"):
    """A Claude Code session in ``folder`` whose last activity is ``day`` 09:00:04."""
    from agent_os.agent.transports.sdk_transport import SDKTransport
    sid = f"cccccccc-0000-4000-8000-{n:012d}"
    path = os.path.join(h, ".claude", "projects", SDKTransport.claude_project_slug(folder),
                        sid + ".jsonl")
    base = {"sessionId": sid, "cwd": folder, "entrypoint": "cli", "gitBranch": "main",
            "version": "2.1.330", "userType": "external", "isSidechain": False}
    return _write(path, [
        {**base, "type": "user", "uuid": f"u{n}", "parentUuid": None,
         "timestamp": f"{day}T09:00:00.000Z", "message": {"role": "user", "content": f"{words} ({n})"}},
        {**base, "type": "assistant", "uuid": f"a{n}", "parentUuid": f"u{n}",
         "timestamp": f"{day}T09:00:04.000Z",
         "message": {"role": "assistant", "model": "claude-test",
                     "content": [{"type": "text", "text": "Added --top to tally.py."}]}},
        {"type": "custom-title", "customTitle": f"Add --top {n}", "sessionId": sid},
    ])


def claude_grows(path, day="2026-11-25", text="Also sort the output"):
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    talk = [r for r in rows if r.get("type") in ("user", "assistant")]
    base = {k: talk[0][k] for k in ("sessionId", "cwd", "entrypoint", "gitBranch", "version",
                                     "userType", "isSidechain")}
    _append(path, [
        {**base, "type": "user", "uuid": "g1", "parentUuid": talk[-1]["uuid"],
         "timestamp": f"{day}T10:00:00.000Z", "message": {"role": "user", "content": text}},
        {**base, "type": "assistant", "uuid": "g2", "parentUuid": "g1",
         "timestamp": f"{day}T10:00:07.000Z",
         "message": {"role": "assistant", "model": "claude-test",
                     "content": [{"type": "text", "text": "The output is sorted."}]}},
    ])


def threads(h):
    """``{thread id: rollout path}`` in the scratch Codex store."""
    out = {}
    for dirpath, _d, files in os.walk(os.path.join(h, ".codex", "sessions")):
        for f in files:
            out[codex_list.thread_of(f)] = os.path.join(dirpath, f)
    return out


def staged(h):
    return sorted(os.path.join(d, f) for d, _x, fs in os.walk(codex_list.staging_home(h.state))
                  for f in fs if f.endswith(".jsonl"))


def calls(name):
    return [p for m, p in AppServer.calls if m == name]


def test_codex_imports_a_staged_copy_names_it_switches_memory_off_and_dates_it(home, codex_only):
    src = claude_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    assert run(home)["written"] == 1
    # The app server: started once, HOME the staging home, CODEX_HOME the person's store.
    (cwd, env), = AppServer.started
    assert env["HOME"] == codex_list.staging_home(home.state) == cwd
    assert env["CODEX_HOME"] == os.path.join(home.home, ".codex")
    assert [m for m, _p in AppServer.calls] == [
        "initialize", "externalAgentConfig/detect", "externalAgentConfig/import",
        "thread/name/set", "thread/memoryMode/set", "thread/read"]
    assert calls("initialize")[0]["clientInfo"]["name"] == "orbit"
    # Staged with Orbit's own writer, in Orbit's state folder, never in a .claude of the person's.
    sp, = staged(home)
    assert sp == codex_list.staged_path(codex_list.staging_home(home.state),
                                        f"claude-code:cccccccc-0000-4000-8000-{1:012d}", home.folder)
    assert claude_short.carried(sp).source == f"claude-code:cccccccc-0000-4000-8000-{1:012d}"
    (tid, rollout), = threads(home.home).items()
    assert calls("thread/name/set") == [{"threadId": tid, "name": "Add --top 1 · Claude Code"}]
    assert calls("thread/memoryMode/set") == [{"threadId": tid, "mode": "disabled"}]
    # The one touch: the rollout's time is the original's last activity.
    assert os.stat(rollout).st_mtime == datetime(2026, 11, 20, 9, 0, 4,
                                                 tzinfo=timezone.utc).timestamp()
    # The original's ref from the completion message, in Orbit's event log.
    assert codex_short.landed_source(tid) == f"claude-code:cccccccc-0000-4000-8000-{1:012d}"
    entry, = listed.load(home.state).values()
    assert (entry["id"], entry["path"]) == (tid, rollout)
    # A copy every reader skips; its original is not counted twice.
    assert carried.skipped("codex", rollout)
    assert carried.of("codex", rollout).mark.how == "import"
    from orbital_plugin.core import scan
    assert scan.kept_counts(home=home.home, state=home.state)["codex"] == 0
    assert os.path.exists(src)


def test_codex_a_pass_with_nothing_new_starts_nothing(home, codex_only):
    claude_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    AppServer.started.clear()
    done = run(home)
    assert done["unchanged"] == 1 and AppServer.started == []


def test_codex_a_grown_original_is_appended_to_the_same_thread(home, codex_only):
    src = claude_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    sp, = staged(home)
    before = open(sp, "rb").read()
    (tid, rollout), = threads(home.home).items()
    claude_grows(src)
    assert run(home)["rewritten"] == 1
    # The staged copy only grew; Codex took the new turn into the same thread.
    assert open(sp, "rb").read().startswith(before)
    assert threads(home.home) == {tid: rollout}
    text = open(rollout, encoding="utf-8").read()
    assert "external-import-turn-3" in text and "Also sort the output" in text
    assert os.stat(rollout).st_mtime == datetime(2026, 11, 25, 10, 0, 7,
                                                 tzinfo=timezone.utc).timestamp()
    # What the import added is still Orbit's part, not the person's.
    assert carried.skipped("codex", rollout)
    # Memory was switched off once, at the first import; a grown copy keeps it.
    assert calls("thread/memoryMode/set") == [{"threadId": tid, "mode": "disabled"}]


def test_codex_a_change_that_is_not_an_append_leaves_the_copy_and_starts_nothing(home, codex_only):
    src = claude_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    sp, = staged(home)
    before = open(sp, "rb").read()
    (tid, rollout), = threads(home.home).items()
    was = open(rollout, "rb").read()
    # The original's earlier words change (as when the short session's rule
    # collapses older turns): Codex would silently keep the old copy.
    text = open(src, encoding="utf-8").read().replace("Added --top to tally.py.", "Added --top.")
    open(src, "w", encoding="utf-8").write(text)
    AppServer.started.clear()
    done = run(home)
    assert done["kept"] == 1 and done["rewritten"] == 0 and AppServer.started == []
    assert open(sp, "rb").read() == before and open(rollout, "rb").read() == was
    assert run(home)["unchanged"] == 1           # not tried again until it changes again


def test_codex_a_continued_thread_is_theirs_and_switching_off_deletes_the_rest(home, codex_only):
    claude_session(home.home, home.folder, 1, "2026-11-20")
    claude_session(home.home, home.folder, 2, "2026-11-21")
    turn_on(home.state)
    assert run(home)["written"] == 2
    got = threads(home.home)
    mine = next(p for t, p in got.items()
                if codex_short.landed_source(t).endswith(f"{2:012d}"))
    _append(mine, [
        {"timestamp": "2026-11-26T13:00:00.000Z", "type": "event_msg",
         "payload": {"type": "task_started", "turn_id": "t-person"}},
        cx_user("2026-11-26T13:00:00.000Z", "Now add a --json flag"),
    ])
    carried._cache.clear()
    assert carried.of("codex", mine).continued
    turn_on(home.state, False)
    done = run(home)
    assert done["removed"] == 1 and done["theirs"] == 1
    assert list(threads(home.home).values()) == [mine]
    assert [p["threadId"] for p in calls("thread/delete")] == [
        t for t in got if got[t] != mine]
    assert len(staged(home)) == 1                # the deleted copy's staged file went with it
    assert listed.load(home.state) == {}


def test_codex_a_copy_switched_off_and_on_again_is_imported_again_under_a_new_name(home, codex_only):
    claude_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    first = staged(home)
    turn_on(home.state, False)
    run(home)
    assert threads(home.home) == {} and staged(home) == []
    turn_on(home.state)
    assert run(home)["written"] == 1
    again = staged(home)
    assert len(threads(home.home)) == 1 and again != first     # Codex never takes a recorded path again


def test_codex_a_lost_state_file_never_imports_twice(home, codex_only):
    claude_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    os.remove(listed.state_path(home.state))
    AppServer.started.clear()
    assert run(home)["written"] == 0 and len(threads(home.home)) == 1
    assert AppServer.started == []               # found by Codex's own record: nothing to start
    assert next(iter(listed.load(home.state).values()))["wrote"] is None


def test_codex_an_import_that_does_not_take_leaves_nothing_staged(home, codex_only, monkeypatch):
    claude_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    monkeypatch.setattr(AppServer, "wait_note", lambda self, m, match, t: None)
    assert run(home)["written"] == 0
    assert staged(home) == [] and listed.load(home.state) == {}


def test_codex_with_no_store_of_its_own_starts_nothing_and_writes_nothing(home, codex_only):
    claude_session(home.home, home.folder, 1, "2026-11-20")
    os.rmdir(os.path.join(home.home, ".codex"))
    turn_on(home.state)
    assert run(home)["written"] == 0 and AppServer.started == [] and staged(home) == []


def test_codex_is_never_given_a_copy_of_a_copy(home, codex_only):
    # A Claude Code copy Orbit wrote (of a Codex session) is not imported back.
    codex_session(home.home, home.folder, 1, "2026-11-20")
    settings.set_listed(True, home.state)
    listed.run(state=home.state, home=home.home, now=NOW)       # Codex: nothing of its own to copy
    assert AppServer.started == []
    from orbital_plugin.core import short_session as ss
    short = ss.build([ss.Item(ss.USER, text="hi")], agent="codex", agent_name="Codex",
                     native_id=tid(1), title="t")
    CC.list_short_session(short, home.folder, home=home.home, at=NOW - 86400)
    carried._cache.clear()
    assert run(home)["written"] == 0 and AppServer.started == []


# --------------------------------------------------------------------------
# 8. Pi, by writing its documented session format
# --------------------------------------------------------------------------

PI = agents.get("pi")


@pytest.fixture
def pi_only(monkeypatch):
    monkeypatch.setattr(listed, "receivers", lambda: (PI,))


def pi_copies(h):
    root = os.path.join(h.home, ".pi", "agent", "sessions")
    return sorted(os.path.join(d, f) for d, _x, fs in os.walk(root) for f in fs)


def test_pi_a_copy_is_a_documented_session_file_named_marked_and_dated(home, pi_only):
    codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    assert run(home)["written"] == 1
    path, = pi_copies(home)
    sid = claude_short.listed_id(f"codex:{tid(1)}", home.folder)
    assert os.path.dirname(path) == os.path.join(home.home, ".pi", "agent", "sessions",
                                                 "--" + home.folder[1:].replace("/", "-") + "--")
    assert os.path.basename(path) == f"2026-11-20T09-00-05-000Z_{sid}.jsonl"
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    assert rows[0] == {"type": "session", "version": 3, "id": sid,
                       "timestamp": "2026-11-20T09:00:05.000Z", "cwd": home.folder}
    msgs = [r for r in rows if r["type"] == "message"]
    assert msgs[0]["message"]["content"].startswith(carried.LEAD)
    assert [m["message"]["role"] for m in msgs] == ["user", "user", "assistant"]
    assert msgs[0]["message"]["timestamp"] == int(datetime(2026, 11, 20, 9, 0, 5,
                                                           tzinfo=timezone.utc).timestamp() * 1000)
    assert all(r["parentId"] == rows[k]["id"] for k, r in enumerate(rows[2:], 1))
    mark = next(r for r in rows if r["type"] == "custom")
    assert mark["customType"] == "orbit-carried" and mark["data"]["source"] == f"codex:{tid(1)}"
    assert rows[-1]["type"] == "session_info" and rows[-1]["name"].endswith(" · Codex")
    # Pi's reader sees the name; every reader skips the copy.
    from test_carried import read
    assert read("pi", path).title == rows[-1]["name"]
    assert carried.skipped("pi", path)
    from orbital_plugin.core import scan
    assert scan.kept_counts(home=home.home, state=home.state)["pi"] == 0


def test_pi_a_grown_original_rewrites_the_copy_in_place_and_a_continued_one_is_theirs(home, pi_only):
    src = codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    path, = pi_copies(home)
    grow(src)
    assert run(home)["rewritten"] == 1 and pi_copies(home) == [path]
    assert "only spaces" in open(path, encoding="utf-8").read()
    # The person continues it in Pi: theirs, kept when switched off.
    last = json.loads(open(path, encoding="utf-8").read().splitlines()[-1])["id"]
    _append(path, [{"type": "message", "id": "p0000001", "parentId": last,
                    "timestamp": "2026-11-26T13:00:00.000Z",
                    "message": {"role": "user", "content": "Now add a --json flag",
                                "timestamp": 1795698000000}}])
    carried._cache.clear()
    assert carried.of("pi", path).continued
    turn_on(home.state, False)
    assert run(home)["theirs"] == 1 and pi_copies(home) == [path]


def test_a_continued_copy_from_the_switch_is_listed_by_the_title_the_scan_gives(home):
    """REPORT-3: a Codex copy the switch made and the person continued was
    listed (the recap, `/orbit:continue`) by Orbit's opening line, while the
    scan named it. Each agent whose copies are listed shows the scan's
    title; Cline's are in no folder listing."""
    from orbital_plugin.core import recap
    from orbital_plugin.core.agents import native
    from test_carried import read
    claude_session(home.home, home.folder, 1, "2026-11-20")
    codex_session(home.home, home.folder, 2, "2026-11-21")
    turn_on(home.state)
    run(home)
    cx = next(p for t, p in threads(home.home).items()
              if codex_short.landed_source(t).endswith(f"{1:012d}"))
    _append(cx, [
        {"timestamp": "2026-11-26T13:00:00.000Z", "type": "event_msg",
         "payload": {"type": "task_started", "turn_id": "t-person"}},
        cx_user("2026-11-26T13:00:00.000Z", "Now add a --json flag"),
        {"timestamp": "2026-11-26T13:00:09.000Z", "type": "response_item",
         "payload": {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": "Added --json."}]}},
    ])
    cc = copies(home)[f"codex:{tid(2)}"][0]
    claude_continues(cc)
    pi, = (p for p in pi_copies(home) if json.loads(open(p).readline())["cwd"] == home.folder
           and f"{2:012d}" in json.dumps(carried.of("pi", p).mark.source))
    last = json.loads(open(pi, encoding="utf-8").read().splitlines()[-1])["id"]
    _append(pi, [{"type": "message", "id": "p0000001", "parentId": last,
                  "timestamp": "2026-11-26T13:00:00.000Z",
                  "message": {"role": "user", "content": "Now add a --json flag",
                              "timestamp": 1795698000000}}])
    carried._cache.clear()
    want = {("codex", cx): "Add --top 1", ("claude-code", cc): None, ("pi", pi): None}
    got = {(x.native.agent, x.native.path): x.native.title
           for x in native.list_sessions(home.folder, ["claude-code", "codex", "pi"],
                                         home=home.home)}
    for (agent, path), title in want.items():
        s = read(agent, path)
        assert s.user_turns == 1
        scanned = s.title or s.first_user_text
        assert title is None or scanned == title
        assert got[(agent, path)] == scanned, agent
        assert not got[(agent, path)].startswith(carried.LEAD.strip())
    by_path = {r.path: r.title for r in recap.project_sessions(home.folder)}
    assert by_path[cx] == "Add --top 1"


def test_pi_switching_off_removes_an_untouched_copy(home, pi_only):
    codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    turn_on(home.state, False)
    assert run(home)["removed"] == 1 and pi_copies(home) == []


# --------------------------------------------------------------------------
# 9. Cline, by writing the two files its history reads
# --------------------------------------------------------------------------

CL = agents.get("cline")


@pytest.fixture
def cline_only(monkeypatch):
    monkeypatch.setattr(listed, "receivers", lambda: (CL,))


def test_cline_a_copy_is_its_two_files_titled_dated_and_marked(home, cline_only):
    codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    assert run(home)["written"] == 1
    sid = claude_short.listed_id(f"codex:{tid(1)}", home.folder)
    d = os.path.join(home.home, ".cline", "data", "sessions", sid)
    assert sorted(os.listdir(d)) == [f"{sid}.json", f"{sid}.messages.json"]
    row = json.load(open(os.path.join(d, f"{sid}.json"), encoding="utf-8"))
    assert row["cwd"] == row["workspace_root"] == home.folder
    assert row["started_at"] == "2026-11-20T09:00:05.000Z" and row["status"] == "completed"
    assert row["metadata"]["title"].endswith(" · Codex") and row["provider"] and row["model"]
    assert row["metadata"]["orbit"]["source"] == f"codex:{tid(1)}"
    body = json.load(open(row["messages_path"], encoding="utf-8"))
    assert body["messages"][0]["content"][0]["text"].startswith('<user_input mode="act">' + carried.LEAD)
    path = os.path.join(d, f"{sid}.json")
    assert carried.skipped("cline", path) and not agents.get("cline").reads


def test_cline_a_continued_copy_is_theirs_and_one_cline_added_to_is_never_deleted(home, cline_only):
    codex_session(home.home, home.folder, 1, "2026-11-20")
    codex_session(home.home, home.folder, 2, "2026-11-21")
    turn_on(home.state)
    run(home)
    d1, d2 = (os.path.join(home.home, ".cline", "data", "sessions",
                           claude_short.listed_id(f"codex:{tid(n)}", home.folder)) for n in (1, 2))
    # 1: the person typed in it.
    mp = os.path.join(d1, os.path.basename(d1) + ".messages.json")
    body = json.load(open(mp, encoding="utf-8"))
    body["messages"].append({"id": "p1", "role": "user", "ts": 1795698000000, "content": [
        {"type": "text", "text": '<user_input mode="act">Now add a --json flag</user_input>'}]})
    json.dump(body, open(mp, "w", encoding="utf-8"))
    # 2: opened, and Cline left a file of its own beside Orbit's.
    open(os.path.join(d2, "hooks.log"), "w").write("x")
    carried._cache.clear()
    assert carried.of("cline", os.path.join(d1, os.path.basename(d1) + ".json")).continued
    turn_on(home.state, False)
    done = run(home)
    assert done["theirs"] == 1 and done["removed"] == 0
    assert os.path.isdir(d1) and os.path.isfile(os.path.join(d2, "hooks.log"))


def test_cline_switching_off_removes_an_untouched_copy(home, cline_only):
    codex_session(home.home, home.folder, 1, "2026-11-20")
    turn_on(home.state)
    run(home)
    turn_on(home.state, False)
    assert run(home)["removed"] == 1
    assert os.listdir(os.path.join(home.home, ".cline", "data", "sessions")) == []


# --------------------------------------------------------------------------
# 10. One switch, every agent
# --------------------------------------------------------------------------


def test_one_switch_writes_into_every_agents_list_and_off_removes_them_all(home):
    claude_session(home.home, home.folder, 1, "2026-11-20")
    codex_session(home.home, home.folder, 2, "2026-11-21")
    turn_on(home.state)
    done = run(home)
    # Claude Code gets Codex's; Codex gets Claude Code's; Pi and Cline get both.
    assert done["written"] == 6
    assert set(copies(home)) == {f"codex:{tid(2)}"}
    assert len(threads(home.home)) == 1 + 1      # the original and its one import
    assert len(pi_copies(home)) == 2
    assert len(os.listdir(os.path.join(home.home, ".cline", "data", "sessions"))) == 2
    # Orbit's own surfaces see two sessions, each once.
    from orbital_plugin.core import scan
    counts = scan.kept_counts(home=home.home, state=home.state)
    assert (counts["claude-code"], counts["codex"], counts["pi"]) == (1, 1, 0)
    turn_on(home.state, False)
    assert run(home)["removed"] == 6
    assert copies(home) == {} and pi_copies(home) == [] and len(threads(home.home)) == 1
    assert os.listdir(os.path.join(home.home, ".cline", "data", "sessions")) == []
    assert listed.load(home.state) == {}
