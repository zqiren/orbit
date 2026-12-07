# SPDX-License-Identifier: GPL-3.0-or-later
"""A session Orbit carried into another agent (core/carried.py): the mark
each landing agent's copy carries, a copy nobody continued skipped
everywhere, a continued one counted once with its own words only, and the
copies landed before the mark recognised by their shape. Invented sessions
only; no agent is started."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from orbital_plugin.core import agents, carried, search, short_session as ss
from orbital_plugin.core.agents import claude_short, codex_short

from test_front import _append, _write, codex_path, cx_meta, cx_user

CC = agents.get("claude-code")
CX = agents.get("codex")
SRC_TID = "019a0000-0000-7000-8000-0000000c0001"     # a Codex original
SRC_SID = "cccccccc-0000-4000-8000-000000000001"     # a Claude Code original
COPY_SID = "cccccccc-0000-4000-8000-0000000000c1"    # its copy in Claude Code
COPY_TID = "019a0000-0000-7000-8000-0000000c00c1"    # its copy in Codex
# What the old opening-message route (until 2026-11-28) ended its message
# with: threads it landed are still on people's machines.
OLD_CLOSING = ("That is the earlier conversation. Reply with one short line saying you have it; "
               "the next message says what to do.")
LANDED = datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An invented home the scan reads, one project folder in the shared
    setup, and no agent's own home anywhere real."""
    for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "ORBITAL_CODEX_HOME", "ORBITAL_HISTORY_HOME"):
        monkeypatch.delenv(name, raising=False)
    root = os.path.realpath(str(tmp_path))
    h = os.path.join(root, "home")
    folder = os.path.join(h, "work", "tally")
    os.makedirs(folder)
    monkeypatch.setenv("ORBITAL_PLUGIN_SCAN_HOME", h)
    from orbital_plugin.setup.store import FileRoute
    FileRoute(os.environ["ORBITAL_PLUGIN_APP_DATA"]).import_folders([folder])
    carried._cache.clear()
    return SimpleNamespace(home=h, folder=folder, state=os.environ["ORBITAL_PLUGIN_HOME"],
                           projects=os.path.join(h, ".claude", "projects"))


# --------------------------------------------------------------------------
# Invented sessions
# --------------------------------------------------------------------------


def codex_original(h, folder):
    return _write(codex_path(h, SRC_TID), [
        cx_meta(SRC_TID, folder, "2026-11-20T09:00:00Z"),
        cx_user("2026-11-20T09:00:00Z", "Make the importer skip blank rows"),
        {"timestamp": "2026-11-20T09:00:05Z", "type": "response_item",
         "payload": {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": "Blank rows are skipped now."}]}},
    ])


def claude_original(h, folder):
    from agent_os.agent.transports.sdk_transport import SDKTransport
    path = os.path.join(h, ".claude", "projects", SDKTransport.claude_project_slug(folder),
                        SRC_SID + ".jsonl")
    base = {"sessionId": SRC_SID, "cwd": folder, "entrypoint": "cli", "gitBranch": "main",
            "version": "2.1.330", "userType": "external", "isSidechain": False}
    return _write(path, [
        {**base, "type": "user", "uuid": "o1", "parentUuid": None,
         "timestamp": "2026-11-20T09:00:00.000Z",
         "message": {"role": "user", "content": "Add a --top option to tally.py"}},
        {**base, "type": "assistant", "uuid": "o2", "parentUuid": "o1",
         "timestamp": "2026-11-20T09:00:04.000Z",
         "message": {"role": "assistant", "model": "claude-test",
                     "content": [{"type": "text", "text": "Added --top to tally.py."}]}},
        {"type": "custom-title", "customTitle": "Add --top", "sessionId": SRC_SID},
    ])


def land_in_claude(h, folder, projects):
    src = codex_original(h, folder)
    short = ss.for_session(CX, SimpleNamespace(agent="codex", native_id=SRC_TID, path=src,
                                               cwd=folder, title="Skip blank rows",
                                               ended_at="2026-11-20T09:00:05Z"))
    _sid, path = claude_short.write_session(short, folder, projects, now=LANDED,
                                            session_id=COPY_SID)
    return path


def claude_continues(path, folder, text="Now add a --json flag", at="2026-11-25T10:05:00.000Z"):
    """What Claude Code appends when the person types in the copy."""
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    last = [r for r in rows if r.get("type") in ("user", "assistant")][-1]["uuid"]
    base = {"sessionId": COPY_SID, "cwd": folder, "entrypoint": "cli", "gitBranch": "main",
            "version": "2.1.332", "userType": "external", "isSidechain": False}
    _append(path, [
        {**base, "type": "user", "uuid": "p1", "parentUuid": last, "timestamp": at,
         "message": {"role": "user", "content": text}},
        {**base, "type": "assistant", "uuid": "p2", "parentUuid": "p1",
         "timestamp": at.replace(":00.000Z", ":09.000Z"),
         "message": {"role": "assistant", "model": "claude-test", "id": "msg_p2",
                     "content": [{"type": "text", "text": "Added --json; wombatreply."}]}},
    ])


def land_in_codex(h, folder, *, noted=True):
    """A thread as Codex records one the old opening-message route made: originator
    ``orbit``, Codex's own context message, the short session as the
    opening, the one-line reply, the turn's end."""
    src = claude_original(h, folder)
    short = ss.for_session(CC, SimpleNamespace(agent="claude-code", native_id=SRC_SID, path=src,
                                               cwd=folder, title="Add --top",
                                               ended_at="2026-11-20T09:00:04Z"))
    at = "2026-11-25T10:00:0{}.000Z"
    path = _write(codex_path(h, COPY_TID, "2026/11/25"), [
        cx_meta(COPY_TID, folder, at.format(0), originator="orbit", source="vscode"),
        cx_user(at.format(0), "<environment_context>\n  <cwd>x</cwd>\n</environment_context>"),
        {"timestamp": at.format(0), "type": "event_msg", "payload": {"type": "task_started"}},
        cx_user(at.format(1), short.text(OLD_CLOSING)),
        {"timestamp": at.format(3), "type": "response_item",
         "payload": {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": "I have the earlier conversation."}]}},
        {"timestamp": at.format(4), "type": "event_msg", "payload": {"type": "task_complete"}},
    ])
    if noted:
        codex_short.note_landed(short, COPY_TID, folder)
    return path


def codex_continues(path, text="Now add a --json flag"):
    _append(path, [
        {"timestamp": "2026-11-25T10:05:00.000Z", "type": "event_msg",
         "payload": {"type": "task_started"}},
        cx_user("2026-11-25T10:05:00.000Z", text),
        {"timestamp": "2026-11-25T10:05:09.000Z", "type": "response_item",
         "payload": {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": "Added --json; wombatreply."}]}},
        {"timestamp": "2026-11-25T10:05:10.000Z", "type": "event_msg",
         "payload": {"type": "task_complete"}},
    ])


def strip_mark(path):
    """The file as the writer before the mark wrote it."""
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    _write(path, [r for r in rows if r.get("type") != claude_short.MARK_TYPE])


# --------------------------------------------------------------------------
# What every surface asks
# --------------------------------------------------------------------------


def read(agent, path):
    """The record the scan, the live history and the first read get."""
    from orbital_plugin.core.scan import SOURCES
    return next(src for src in SOURCES if src.agent == agent).read(path)


def noise(s, h):
    from agent_os.onboarding.history import HistoryEnv, is_noise
    return is_noise(s, HistoryEnv.for_home(h))


def kept(h, state):
    from orbital_plugin.core import scan
    return scan.kept_counts(home=h, state=state)


def listed(folder, h):
    from orbital_plugin.core.agents import native
    return {(x.native.agent, x.native.native_id): x.native.title
            for x in native.list_sessions(folder, ["claude-code", "codex"], home=h)}


def indexed(state):
    """``{ref: (parent, turns, [texts])}`` of the search index after a
    refresh that works out the setup's sessions itself."""
    import sqlite3
    assert search.refresh(state=state)["complete"]
    con = sqlite3.connect(search.index_path(state))
    out = {}
    for sid, ref, parent, turns, title in con.execute(
            "SELECT id, ref, parent, turns, title FROM sessions"):
        texts = [t for (t,) in con.execute("SELECT text FROM turns WHERE session=? ORDER BY n",
                                           (sid,))]
        out[ref] = (parent, turns, texts, title)
    con.close()
    return out


# --------------------------------------------------------------------------
# 1. The mark
# --------------------------------------------------------------------------


def test_every_short_session_opens_with_the_lead_the_rule_knows():
    short = ss.build([ss.Item(ss.USER, text="hi")], agent="codex", agent_name="Codex",
                     native_id="x", title='Fix the "blank" rows', last_at="2026-11-20T09:00:00Z")
    assert carried.is_lead(short.lead())
    assert carried.lead_title(short.text(OLD_CLOSING)) == 'Fix the "blank" rows'
    untitled = ss.build([ss.Item(ss.USER, text="hi")], agent="codex", agent_name="Codex",
                        native_id="x", title="")
    assert carried.is_lead(untitled.lead()) and carried.lead_title(untitled.lead()) is None
    assert not carried.is_lead("Please continue the conversation carried over from Codex")


def test_claude_codes_copy_carries_one_mark_and_keeps_what_its_list_needs(home):
    path = land_in_claude(home.home, home.folder, home.projects)
    rows = [json.loads(line) for line in open(path, encoding="utf-8")]
    talk = [r for r in rows if r["type"] in ("user", "assistant")]
    marks = [r for r in rows if r["type"] == claude_short.MARK_TYPE]
    # One row of Orbit's own type, naming the source and when it landed,
    # after the messages and before the title.
    assert marks == [{"type": "orbit-carried", "source": f"codex:{SRC_TID}",
                      "landedAt": "2026-11-25T10:00:00.003Z", "sessionId": COPY_SID}]
    assert rows.index(marks[0]) == len(talk) and rows[-1]["type"] == "custom-title"
    # What Claude Code's list reads, as before: the opening message first,
    # every message row a `cli` row of the session, chained, timed; no
    # `sdk-*` entry point anywhere (that would hide it from the list); the
    # title row.
    assert rows[0]["type"] == "user" and rows[0]["parentUuid"] is None
    assert rows[0]["message"]["content"].startswith(carried.LEAD)
    assert all(r["entrypoint"] == "cli" and r["sessionId"] == COPY_SID and r["cwd"] == home.folder
               and r["timestamp"] and r["uuid"] for r in talk)
    assert all(b["parentUuid"] == a["uuid"] for a, b in zip(talk, talk[1:]))
    assert not any(str(r.get("entrypoint", "")).startswith("sdk-") for r in rows)
    assert "entrypoint" not in marks[0] and "uuid" not in marks[0]
    assert rows[-1] == {"type": "custom-title", "customTitle": "Skip blank rows",
                        "sessionId": COPY_SID}
    # The app's own Claude Code reader still reads it as a session titled
    # as the original, not one Orbital started (what Claude Code's own list
    # was measured to need: docs/evidence/native-list/REPORT.md, Q3).
    from agent_os.onboarding.sources.claude_code import SOURCE
    s = SOURCE.read(path)
    assert s.title == "Skip blank rows" and not s.orbital_started and s.user_turns == 2
    mark = CC.carried(path)
    assert (mark.how, mark.source, mark.after) == ("mark", f"codex:{SRC_TID}",
                                                   "2026-11-25T10:00:00.003Z")


def test_codex_copies_say_orbit_as_originator_and_orbit_keeps_the_source(home):
    assert codex_short.CLIENT_NAME == "orbit"       # initialize's clientInfo.name
    path = land_in_codex(home.home, home.folder)
    mark = CX.carried(path)
    assert (mark.how, mark.source, mark.title) == ("originator", f"claude-code:{SRC_SID}",
                                                   "Add --top")
    assert mark.after == "2026-11-25T10:00:04.000Z"      # the opening turn's end
    with open(os.path.join(home.state, "events.jsonl"), encoding="utf-8") as fh:
        ev = [json.loads(line) for line in fh][-1]
    assert ev["event"] == "land" and ev["from"] == {"session": f"claude-code:{SRC_SID}"} \
        and ev["to"] == {"session": f"codex:{COPY_TID}"}


def test_sessions_that_are_not_copies_are_not_marked(home):
    assert CC.carried(claude_original(home.home, home.folder)) is None
    assert CX.carried(codex_original(home.home, home.folder)) is None
    # A person's own session that opens with the same words (pasted) is not
    # a copy: Claude Code wrote it, not Orbit's writer.
    from agent_os.agent.transports.sdk_transport import SDKTransport
    own = _write(os.path.join(home.projects, SDKTransport.claude_project_slug(home.folder),
                              "dddddddd-0000-4000-8000-000000000001.jsonl"), [
        {"type": "user", "sessionId": "d", "cwd": home.folder, "entrypoint": "cli",
         "gitBranch": "main", "version": "2.1.330", "userType": "external", "isSidechain": False,
         "uuid": "d1", "parentUuid": None, "timestamp": "2026-11-25T10:00:00.000Z",
         "message": {"role": "user", "content": carried.LEAD + "Codex by Orbit, what is this?"}}])
    assert CC.carried(own) is None
    # Codex: the lead alone is not enough, the originator must be Orbit's.
    pasted = _write(codex_path(home.home, "019a0000-0000-7000-8000-00000000dddd"), [
        cx_meta("019a0000-0000-7000-8000-00000000dddd", home.folder, "2026-11-25T10:00:00Z"),
        cx_user("2026-11-25T10:00:00Z", carried.LEAD + "Codex by Orbit, what is this?")])
    assert CX.carried(pasted) is None
    # A session that is not a copy keeps its listing's title, even one
    # that opens with the same words.
    assert carried.listed_title("codex", pasted, "This conversation is carried over from "
                                "Codex…") == "This conversation is carried over from Codex…"


# --------------------------------------------------------------------------
# 2. A copy nobody continued is not a session
# --------------------------------------------------------------------------


@pytest.mark.parametrize("receiver", ["claude-code", "codex"])
def test_a_copy_nobody_continued_is_skipped_everywhere(home, receiver):
    if receiver == "claude-code":
        path = land_in_claude(home.home, home.folder, home.projects)
        original, copy = ("codex", SRC_TID), ("claude-code", COPY_SID)
    else:
        path = land_in_codex(home.home, home.folder)
        original, copy = ("claude-code", SRC_SID), ("codex", COPY_TID)
    assert carried.skipped(receiver, path)
    s = read(receiver, path)
    assert s.user_turns == 0 and noise(s, home.home)          # scan, live, first read
    assert kept(home.home, home.state)[receiver] == 0          # first-run's counts
    assert kept(home.home, home.state)[original[0]] == 1
    assert set(listed(home.folder, home.home)) == {original}   # recap, /orbit:continue
    from orbital_plugin.core import recap
    assert recap.pick(home.folder).ref == "%s:%s" % original   # the default pick
    got = indexed(home.state)                                  # search, dashboard, feed
    assert set(got) == {"%s:%s" % original}
    assert "%s:%s" % copy not in {r["ref"] for r in search.recent(state=home.state)}
    from orbital_plugin.core import scan
    result = scan.scan(home=home.home, state=home.state)
    assert result["sessions"][receiver] == {"found": 1, "kept": 0}
    assert receiver not in result["latest"]


# --------------------------------------------------------------------------
# 3. A copy the person continued is a session, once
# --------------------------------------------------------------------------


@pytest.mark.parametrize("receiver", ["claude-code", "codex"])
def test_a_continued_copy_is_the_receivers_session_with_its_own_words(home, receiver):
    if receiver == "claude-code":
        path = land_in_claude(home.home, home.folder, home.projects)
        claude_continues(path, home.folder)
        original, copy, title = ("codex", SRC_TID), ("claude-code", COPY_SID), "Skip blank rows"
        carried_words = "importer"   # in its carried words, not in its title
    else:
        path = land_in_codex(home.home, home.folder)
        codex_continues(path)
        original, copy, title = ("claude-code", SRC_SID), ("codex", COPY_TID), "Add --top"
        carried_words = "tally"
    ref, src = "%s:%s" % copy, "%s:%s" % original
    assert not carried.skipped(receiver, path) and carried.parent(receiver, path) == src
    s = read(receiver, path)
    assert (s.user_turns, s.title, s.first_user_text) == (1, title, title)
    assert s.last_user_text == "Now add a --json flag" and not noise(s, home.home)
    assert kept(home.home, home.state)[receiver] == 1
    assert copy in listed(home.folder, home.home)
    got = indexed(home.state)
    parent, turns, texts, shown = got[ref]
    assert parent == src and shown == title
    assert texts == ["Now add a --json flag", "Added --json; wombatreply."] and turns == 2
    # Its carried words are found once, in the original only.
    hits = search.search(carried_words, state=home.state)["sessions"]
    assert [h["ref"] for h in hits] == [src]
    assert [h["ref"] for h in search.search("wombatreply", state=home.state)["sessions"]] == [ref]
    assert next(h for h in search.search("wombatreply", state=home.state)["sessions"]
                )["parent"] == src


def codex_indexes(h, folder, tid, rollout, first):
    """The row Codex's own index (``state_5.sqlite``) keeps for a thread:
    titled by its first message, as it titles a thread nobody renamed."""
    import sqlite3

    from agent_os.onboarding import session_import
    con = sqlite3.connect(os.path.join(h, ".codex", "state_5.sqlite"))
    con.execute("CREATE TABLE IF NOT EXISTS threads (id TEXT, rollout_path TEXT, cwd TEXT,"
                " title TEXT, first_user_message TEXT, updated_at INTEGER, source TEXT,"
                " thread_source TEXT, originator TEXT, archived INTEGER)")
    con.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?,0)",
                (tid, rollout, folder, first, first, 1795698310, "vscode", "", "orbit"))
    con.commit()
    con.close()
    session_import.clear_cache()


@pytest.mark.parametrize("receiver", ["claude-code", "codex", "codex-indexed",
                                      "claude-code-untitled"])
def test_a_continued_copy_is_listed_by_the_title_the_scan_gives(home, receiver):
    """REPORT-3: the folder listing (the recap, `/orbit:continue`, its
    default pick) titled a continued Codex copy by Orbit's opening line,
    "This conversation is carried over from Claude…", while the scan named
    it. Every listing now shows the scan's title."""
    from orbital_plugin.core import recap
    if receiver.startswith("claude-code"):
        path = land_in_claude(home.home, home.folder, home.projects)
        if receiver == "claude-code-untitled":      # a copy with no title row
            rows = [json.loads(line) for line in open(path, encoding="utf-8")]
            _write(path, [r for r in rows if r.get("type") != "custom-title"])
        claude_continues(path, home.folder)
        agent, copy, title = "claude-code", COPY_SID, (
            "Now add a --json flag" if receiver.endswith("untitled") else "Skip blank rows")
    else:
        path = land_in_codex(home.home, home.folder)
        codex_continues(path)
        if receiver == "codex-indexed":
            first = json.loads(open(path, encoding="utf-8").read().splitlines()[3])
            codex_indexes(home.home, home.folder, COPY_TID, path,
                          first["payload"]["content"][0]["text"])
        agent, copy, title = "codex", COPY_TID, "Add --top"
    s = read(agent, path)
    assert (s.title or s.first_user_text) == title                  # the scan's
    shown = listed(home.folder, home.home)[(agent, copy)]
    assert shown == title and not shown.startswith(carried.LEAD.strip())
    assert recap.pick(home.folder).title == title     # "Continuing · <agent> · <title>"
    assert [r.title for r in recap.project_sessions(home.folder)
            if r.native_id == copy] == [title]


def test_a_continued_copy_that_only_said_continue_still_counts(home):
    """The dashboard sends "continue" when the box is empty: a one-word
    message, which the app's noise rule would call a probe in a session of
    its own. The copy is a session all the same."""
    path = land_in_claude(home.home, home.folder, home.projects)
    claude_continues(path, home.folder, text="continue")
    s = read("claude-code", path)
    assert s.user_turns == 1 and not noise(s, home.home)


def test_an_index_from_before_the_rule_reads_a_continued_copy_again(home):
    path = land_in_claude(home.home, home.folder, home.projects)
    claude_continues(path, home.folder)
    indexed(home.state)
    assert search.refresh(state=home.state)["indexed"] == 0
    import sqlite3
    con = sqlite3.connect(search.index_path(home.state))
    con.execute("DELETE FROM meta WHERE key='carried'")
    con.commit()
    con.close()
    r = search.refresh(state=home.state)
    assert r["indexed"] == 1 and r["complete"]          # the copy, once; then never again
    assert search.refresh(state=home.state)["indexed"] == 0


# --------------------------------------------------------------------------
# 4. Copies landed before the mark
# --------------------------------------------------------------------------


def test_a_claude_code_copy_from_before_the_mark_is_known_by_its_shape(home):
    path = land_in_claude(home.home, home.folder, home.projects)
    strip_mark(path)
    mark = CC.carried(path)
    assert (mark.how, mark.source, mark.after) == ("shape", None, "2026-11-25T10:00:00.002Z")
    assert carried.skipped("claude-code", path)
    assert read("claude-code", path).user_turns == 0
    claude_continues(path, home.folder)
    assert CC.carried(path).after == "2026-11-25T10:00:00.002Z"
    s = read("claude-code", path)
    assert s.user_turns == 1 and not noise(s, home.home)
    parent, turns, texts, _title = indexed(home.state)[f"claude-code:{COPY_SID}"]
    assert parent is None and texts[0] == "Now add a --json flag"


def test_a_codex_copy_from_before_the_land_line_is_known_without_its_source(home):
    path = land_in_codex(home.home, home.folder, noted=False)
    mark = CX.carried(path)
    assert (mark.how, mark.source) == ("originator", None)
    assert carried.skipped("codex", path)
    codex_continues(path)
    assert not carried.skipped("codex", path) and carried.parent("codex", path) is None


def test_the_scan_cache_from_before_the_rule_is_read_again(home):
    """A copy the scanner cached whole before the rule is dropped once."""
    from agent_os.onboarding.history import HistoryScanner
    from orbital_plugin.core import scan
    path = land_in_claude(home.home, home.folder, home.projects)
    plain = [src._inner if isinstance(src, carried.Reader) else src for src in scan.SOURCES]
    HistoryScanner(home.state, home=home.home, sources=plain).collect()
    marker = os.path.join(home.state, "history", scan.READERS_FILE)
    os.makedirs(os.path.dirname(marker), exist_ok=True)
    with open(marker, "w") as fh:
        fh.write("2")
    assert kept(home.home, home.state)["claude-code"] == 0
    assert path


# --------------------------------------------------------------------------
# Threads Codex's own import made (REPORT-2.md Part 1 §4, the five points)
# --------------------------------------------------------------------------

IMP_TID = "019b0000-0000-7000-8000-0000000c0d01"


def imported_thread(h, folder, source_path, turns, *, originator="codex-tui",
                    at="2026-11-25T09:30:00.000Z"):
    """A rollout as Codex's import writes one (each user row a turn
    ``external-import-turn-N``, the agent's words, the closing line), and
    Codex's record of the file it came from. ``turns``: ``[(user, reply)]``."""
    from orbital_plugin.core.agents import codex_list
    rows = [cx_meta(IMP_TID, folder, at, originator=originator, source="vscode")]
    for n, (user, reply) in enumerate(turns, 1):
        rows += [{"timestamp": at, "type": "event_msg",
                  "payload": {"type": "task_started", "turn_id": f"external-import-turn-{n}"}},
                 cx_user(at, user)]
        if reply:
            rows.append({"timestamp": at, "type": "response_item",
                         "payload": {"type": "message", "role": "assistant",
                                     "content": [{"type": "output_text", "text": reply}]}})
        if n == len(turns):
            rows.append({"timestamp": at, "type": "event_msg", "payload": {
                "type": "agent_message", "message": codex_short.IMPORTED_CLOSING}})
        rows.append({"timestamp": at, "type": "event_msg",
                     "payload": {"type": "task_complete", "turn_id": f"external-import-turn-{n}"}})
    path = _write(codex_path(h, IMP_TID, "2026/11/25"), rows)
    with open(os.path.join(h, ".codex", codex_list.IMPORTS_FILE), "w", encoding="utf-8") as fh:
        json.dump({"records": [{"source_path": source_path, "content_sha256": "x",
                                "imported_thread_id": IMP_TID}]}, fh)
    return path


def test_the_persons_own_import_of_a_claude_code_session_is_a_copy_counted_once(home):
    # Point 5: a real Claude Code session the person imported with /import.
    src = claude_original(home.home, home.folder)
    path = imported_thread(home.home, home.folder, src, [
        ("Add a --top option to tally.py",
         "Writing it.\n\n[external_agent_tool_call: Write]\nfile: " + home.folder
         + "/tally.py\n[/external_agent_tool_call]"),
        ("Thanks", "[external_agent_tool_result]\nFile created\n[/external_agent_tool_result]"),
    ])
    copy = carried.of("codex", path)
    assert copy.mark.how == "import" and not copy.continued
    assert copy.mark.source == f"claude-code:{SRC_SID}"
    assert carried.skipped("codex", path)
    counts = kept(home.home, home.state)
    assert (counts["claude-code"], counts["codex"]) == (1, 0)
    # Continued in Codex: the person's Codex session, its original its parent.
    codex_continues(path)
    carried._cache.clear()
    assert carried.of("codex", path).turns == 1
    assert kept(home.home, home.state)["codex"] == 1
    got = indexed(home.state)
    assert got[f"codex:{IMP_TID}"][0] == f"claude-code:{SRC_SID}"


def test_an_import_of_orbits_claude_code_copy_is_a_copy_of_the_original(home):
    # Point 1: by its turns and Orbit's opening line, not its originator.
    copy_path = land_in_claude(home.home, home.folder, home.projects)
    lead = json.loads(open(copy_path, encoding="utf-8").readline())["message"]["content"]
    path = imported_thread(home.home, home.folder, copy_path, [
        (lead, None), ("Make the importer skip blank rows", "Blank rows are skipped now.")])
    c = carried.of("codex", path)
    assert c is not None and not c.continued and c.mark.title == "Skip blank rows"
    assert c.mark.source == f"codex:{SRC_TID}"          # the Claude Code copy's own original


def test_orbits_part_ends_with_the_last_imported_turn(home):
    # Point 2: an import that grew the thread added turns later; they are Orbit's.
    src = claude_original(home.home, home.folder)
    path = imported_thread(home.home, home.folder, src, [("Add a --top option", "Added.")])
    later = "2026-11-25T09:45:00.000Z"
    _append(path, [
        {"timestamp": later, "type": "event_msg",
         "payload": {"type": "task_started", "turn_id": "external-import-turn-2"}},
        cx_user(later, "Also sort the output"),
        {"timestamp": later, "type": "event_msg",
         "payload": {"type": "task_complete", "turn_id": "external-import-turn-2"}},
    ])
    c = carried.of("codex", path)
    assert c.mark.after == later and not c.continued
    _append(path, [cx_user("2026-11-25T13:00:00.000Z", "Now add a --json flag")])
    carried._cache.clear()
    assert carried.of("codex", path).turns == 1


def test_an_imported_threads_tool_calls_read_as_stubs_and_its_closing_line_is_dropped(home):
    # Point 4.
    src = claude_original(home.home, home.folder)
    path = imported_thread(home.home, home.folder, src, [
        ("Add a --top option",
         "Writing it.\n\n[external_agent_tool_call: Write]\nfile: " + home.folder
         + "/tally.py\n[/external_agent_tool_call]\n\n[external_agent_tool_result]\nok\n"
         "[/external_agent_tool_result]\n\nDone."),
    ])
    items = CX.session_items(path)
    assert [(i.kind, i.text or i.name, i.target) for i in items] == [
        (ss.USER, "Add a --top option", ""), (ss.AGENT, "Writing it.", ""),
        (ss.TOOL, "Write", "tally.py"), (ss.AGENT, "Done.", "")]
    assert items[2].writes
    assert not any(codex_short.IMPORTED_CLOSING in (i.text or "") for i in items)


def test_a_rollout_that_is_not_an_import_is_unchanged_by_the_import_rule(home):
    path = codex_original(home.home, home.folder)
    assert carried.of("codex", path) is None
