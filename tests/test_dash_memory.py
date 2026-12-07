# SPDX-License-Identifier: GPL-3.0-or-later
"""Memory writes from the dashboard: one entry added, edited or removed by
id, the goals file, backups and undo, conflicts; and the proof, on the
app's own vendored code, of when the plugin's marks in the hidden line
(``by``, ``session``, ``edited``) survive the app's rewrite."""

from __future__ import annotations

import os

import pytest

from agent_os.agent import memory_entries as me
from agent_os.agent import state_blocks
from orbital_plugin.core import memory, paths
from test_dash_pages import CC_SID, dash_world  # noqa: F401  (fixture)

TODAY = "2026-11-17"
MARKS = "by:codex session:codex:019a0000-0000-7000-8000-0000000000f1 edited:2026-11-16"


def _ws(tmp_path) -> str:
    ws = tmp_path / "ws"
    (ws / "orbital").mkdir(parents=True)
    return str(ws)


def _put(ws, key, text):
    path = os.path.join(ws, memory.FILES[key])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def _app(ws, key, new_text):
    """The app's own write path over ``new_text`` with the file on disk as
    the previous version (what an agent's write goes through in the app)."""
    path = os.path.join(ws, memory.FILES[key])
    return me.process_on_write(ws, path, new_text, today="2026-11-20")[0]


def _fields(text, word):
    for b in state_blocks.parse(text)[1]:
        if word in b.text:
            return b.fields
    raise AssertionError(word)


def _marks(fields):
    return {k: fields.get(k) for k in ("by", "session", "edited")}


KEPT = {"by": "codex", "session": "codex:019a0000-0000-7000-8000-0000000000f1",
        "edited": "2026-11-16"}
LOST = {"by": None, "session": None, "edited": None}


# --------------------------------------------------------------------------
# The proof: the app's code over a file carrying the plugin's marks
# --------------------------------------------------------------------------

DEC = ("# DECISIONS\n\n## Topic\n- Keep the parser.\n"
       f"  <!--mem id:keep-the-parser created:2026-11-10 touched:2026-11-10 {MARKS}-->\n"
       "  Detail line.\n- Another decision.\n"
       "  <!--mem id:another-decision created:2026-11-10 touched:2026-11-10-->\n")
STATE = ("# PROJECT_STATE\n\n- Building the page.\n"
         f"  <!--mem id:a1b2c3 created:2026-11-10 touched:2026-11-10 {MARKS}-->\n"
         "- Second line.\n  <!--mem id:d4e5f6 created:2026-11-10 touched:2026-11-10-->\n")


DEC_PLAIN = DEC.replace(f" {MARKS}", "")
STATE_PLAIN = STATE.replace(f" {MARKS}", "")
_DEC_C = "  <!--mem id:keep-the-parser created:2026-11-10 touched:2026-11-10-->\n"
_ST_C = "  <!--mem id:a1b2c3 created:2026-11-10 touched:2026-11-10-->\n"


def _with(comment: str) -> str:
    return comment.replace("-->", f" {MARKS}-->")


# A: the marks are already on disk; a later write (an agent's, through the
# app's write path) rewrites the file.
ON_DISK = [
    ("decisions", "unchanged", lambda t: t, "Keep the parser", KEPT),
    ("decisions", "reworded, hidden line kept",
     lambda t: t.replace("Keep the parser.", "Keep the parser, always."), "always", KEPT),
    ("decisions", "hidden lines stripped, same bullet",
     lambda t: me.user_flags.strip_mem_comments(t), "Keep the parser", KEPT),
    ("decisions", "hidden lines stripped and reworded",
     lambda t: me.user_flags.strip_mem_comments(t).replace("Keep the parser.", "Keep the parser, always."),
     "always", LOST),
    ("decisions", "hidden line moved under the detail, same bullet",
     lambda t: t.replace(_with(_DEC_C) + "  Detail line.\n", "  Detail line.\n" + _with(_DEC_C)),
     "Keep the parser", KEPT),
    ("state", "unchanged", lambda t: t, "Building the page", KEPT),
    ("state", "hidden lines stripped, same words",
     lambda t: me.user_flags.strip_mem_comments(t), "Building the page", KEPT),
    ("state", "reworded, hidden line kept",
     lambda t: t.replace("Building the page.", "Building the pages."), "pages", LOST),
    ("state", "reworded, hidden lines stripped",
     lambda t: me.user_flags.strip_mem_comments(t).replace("Building the page.", "Building the pages."),
     "pages", LOST),
]

# B: the marks arrive in the write itself (the file on disk has none), as
# the plugin's own stamp would write them.
IN_THE_WRITE = [
    ("decisions", "added to the entry's own hidden line",
     lambda t: t.replace(_DEC_C, _with(_DEC_C)), "Keep the parser", KEPT),
    ("decisions", "a new entry, hidden line without an id",
     lambda t: t + f"- A new one.\n  <!--mem {MARKS}-->\n", "A new one", LOST),
    ("decisions", "a new entry, hidden line with an id the file never had",
     lambda t: t + f"- A new one.\n  <!--mem id:a-new-one {MARKS}-->\n", "A new one", KEPT),
    ("decisions", "in a second hidden line",
     lambda t: t.replace(_DEC_C, _DEC_C + f"  <!--mem {MARKS}-->\n"), "Keep the parser", LOST),
    ("decisions", "in a hidden line under the detail, not the bullet",
     lambda t: t.replace(_DEC_C + "  Detail line.\n", "  Detail line.\n" + _with(_DEC_C)),
     "Keep the parser", LOST),
    ("state", "added to the line's own hidden line",
     lambda t: t.replace(_ST_C, _with(_ST_C)), "Building the page", KEPT),
    ("state", "added to the hidden line of a reworded line",
     lambda t: t.replace(_ST_C, _with(_ST_C)).replace("Building the page.", "Building the pages."),
     "pages", LOST),
    ("state", "a new line, hidden line with an id the file never had",
     lambda t: t + f"- A new line.\n  <!--mem id:0f0f0f {MARKS}-->\n", "A new line", KEPT),
]


@pytest.mark.parametrize("key,case,rewrite,word,want", ON_DISK, ids=[f"{k}: {c}" for k, c, *_ in ON_DISK])
def test_marks_on_disk_through_a_later_rewrite(tmp_path, key, case, rewrite, word, want):
    ws = _ws(tmp_path)
    _put(ws, key, me.ensure_format_header(DEC if key == "decisions" else STATE, key))
    on_disk = open(os.path.join(ws, memory.FILES[key])).read()
    out = _app(ws, key, rewrite(on_disk))
    assert _marks(_fields(out, word)) == want


@pytest.mark.parametrize("key,case,rewrite,word,want", IN_THE_WRITE,
                         ids=[f"{k}: {c}" for k, c, *_ in IN_THE_WRITE])
def test_marks_written_into_a_file_that_had_none(tmp_path, key, case, rewrite, word, want):
    ws = _ws(tmp_path)
    _put(ws, key, me.ensure_format_header(DEC_PLAIN if key == "decisions" else STATE_PLAIN, key))
    on_disk = open(os.path.join(ws, memory.FILES[key])).read()
    out = _app(ws, key, rewrite(on_disk))
    assert _marks(_fields(out, word)) == want


def test_a_session_mark_keeps_its_colons(tmp_path):
    ws = _ws(tmp_path)
    _put(ws, "decisions", me.ensure_format_header(DEC, "decisions"))
    f = _fields(open(os.path.join(ws, memory.FILES["decisions"])).read(), "Keep the parser")
    assert f["session"] == "codex:019a0000-0000-7000-8000-0000000000f1" and f["id"] == "keep-the-parser"


def test_an_unchanged_file_with_marks_is_byte_identical_after_the_apps_rewrite(tmp_path):
    ws = _ws(tmp_path)
    for key, text in (("decisions", DEC), ("state", STATE)):
        _put(ws, key, me.ensure_format_header(text, key))
        on_disk = open(os.path.join(ws, memory.FILES[key])).read()
        assert _app(ws, key, on_disk) == on_disk
        assert me.normalise(on_disk, key).warnings == []


# --------------------------------------------------------------------------
# The dashboard's writes
# --------------------------------------------------------------------------


def _is_the_apps_own(ws, key):
    """The app's write path over the file as it is changes nothing."""
    path = os.path.join(ws, memory.FILES[key])
    text = open(path, encoding="utf-8").read()
    assert me.process_on_write(ws, path, text, today="2026-12-01")[0] == text
    assert me.normalise(text, key).warnings == []


def test_the_first_add_creates_the_file_as_the_app_would_and_undo_removes_it(tmp_path):
    ws = str(tmp_path / "fresh")
    os.makedirs(ws)
    r = memory.add_entry(ws, "lessons", "Run the tests first.", detail="Learned the hard way.",
                         today=TODAY)
    path = os.path.join(ws, "orbital", "LESSONS.md")
    text = open(path).read()
    assert text.startswith(me.FORMAT_HEADERS["lessons"] + "\n# LESSONS\n\n- Run the tests first.\n")
    e = r["entry"]
    assert e["id"] == "run-the-tests-first" and e["edited"] == TODAY and e["created"] == TODAY
    assert e["detail"] == "Learned the hard way." and e["by"] is None
    _is_the_apps_own(ws, "lessons")
    memory.undo(r["undo"])
    assert not os.path.exists(os.path.join(ws, "orbital"))


def test_add_into_a_section(tmp_path):
    ws = _ws(tmp_path)
    _put(ws, "decisions", me.ensure_format_header(DEC, "decisions") + "\n## Later\n- Last one.\n")
    memory.add_entry(ws, "decisions", "Into topic.", section="Topic", today=TODAY)
    memory.add_entry(ws, "decisions", "Into a new section.", section="Brand new", today=TODAY)
    ents = memory.read_file(ws, "decisions")["entries"]
    assert [(e["text"], e["section"]) for e in ents] == [
        ("Keep the parser.", "Topic"), ("Another decision.", "Topic"), ("Into topic.", "Topic"),
        ("Last one.", "Later"), ("Into a new section.", "Brand new")]
    _is_the_apps_own(ws, "decisions")


@pytest.mark.parametrize("key,start,eid", [("decisions", DEC, "keep-the-parser"),
                                           ("state", STATE, "a1b2c3")])
def test_an_edit_keeps_by_and_session_and_marks_edited(tmp_path, key, start, eid):
    ws = _ws(tmp_path)
    path = _put(ws, key, me.ensure_format_header(start, key))
    before = open(path, "rb").read()
    r = memory.edit_entry(ws, key, eid, "Reworded by hand.", today=TODAY)
    e = r["entry"]
    assert e["text"] == "Reworded by hand."
    assert (e["by"], e["session"], e["edited"]) == (KEPT["by"], KEPT["session"], TODAY)
    if key == "decisions":
        assert e["id"] == eid and e["created"] == "2026-11-10" and e["touched"] == TODAY
        assert e["detail"] == "Detail line."
    else:
        # The app's rule: a reworded state line is a new line.
        assert e["id"] != eid and e["created"] == TODAY
    others = [x for x in r["file"]["entries"] if x["text"] != "Reworded by hand."]
    assert all(x["edited"] is None for x in others)
    _is_the_apps_own(ws, key)
    memory.undo(r["undo"])
    assert open(path, "rb").read() == before


def test_edit_detail_changes_only_when_asked(tmp_path):
    ws = _ws(tmp_path)
    _put(ws, "decisions", me.ensure_format_header(DEC, "decisions"))
    r = memory.edit_entry(ws, "decisions", "keep-the-parser", "Keep the parser.",
                          detail="New detail\n\n  - nested", today=TODAY)
    # A line typed without indentation is indented two spaces; one typed
    # indented keeps its own.
    assert r["entry"]["detail"] == "New detail\n- nested"
    r = memory.edit_entry(ws, "decisions", "keep-the-parser", "Keep the parser.", detail="",
                          today=TODAY)
    assert r["entry"]["detail"] == ""
    _is_the_apps_own(ws, "decisions")


def test_removing_a_decision_archives_it_and_undo_restores_both_files(tmp_path):
    ws = _ws(tmp_path)
    live = _put(ws, "decisions", me.ensure_format_header(DEC, "decisions"))
    before = open(live, "rb").read()
    r = memory.remove_entry(ws, "decisions", "keep-the-parser", today=TODAY)
    assert r["archived"] == ["orbital/DECISIONS_ARCHIVE.md"]
    assert [e["id"] for e in r["file"]["entries"]] == ["another-decision"]
    arch = open(os.path.join(ws, "orbital", "DECISIONS_ARCHIVE.md")).read()
    assert f"## [archived {TODAY}]" in arch and "keep-the-parser" in me.archive_ids(arch)
    assert f"  <!--mem id:keep-the-parser created:2026-11-10 touched:2026-11-10 {MARKS}-->" in arch
    assert me.with_contents_table(arch) == arch           # the app's archive shape
    _is_the_apps_own(ws, "decisions")
    memory.undo(r["undo"])
    assert open(live, "rb").read() == before
    assert not os.path.exists(os.path.join(ws, "orbital", "DECISIONS_ARCHIVE.md"))


def test_removing_a_state_line_drops_it_without_an_archive(tmp_path):
    ws = _ws(tmp_path)
    _put(ws, "state", me.ensure_format_header(STATE, "state"))
    r = memory.remove_entry(ws, "state", "a1b2c3", today=TODAY)
    assert r["archived"] == [] and [e["id"] for e in r["file"]["entries"]] == ["d4e5f6"]
    assert not os.path.exists(os.path.join(ws, "orbital", "PROJECT_STATE_ARCHIVE.md"))
    _is_the_apps_own(ws, "state")


def test_an_entry_the_app_has_not_stamped_is_named_by_place_with_the_revision(tmp_path):
    ws = _ws(tmp_path)
    path = _put(ws, "lessons", "# LESSONS\n\n- First.\n- Second.\n")
    f = memory.read_file(ws, "lessons")
    assert [e["ref"] for e in f["entries"]] == ["@0", "@1"] and f["entries"][0]["id"] is None
    with pytest.raises(memory.Invalid):
        memory.edit_entry(ws, "lessons", "@1", "Second, edited.", today=TODAY)
    r = memory.edit_entry(ws, "lessons", "@1", "Second, edited.", revision_=f["revision"],
                          today=TODAY)
    assert r["entry"]["id"] and r["entry"]["edited"] == TODAY
    # The app's path stamped every entry on the way.
    assert all(e["id"] for e in r["file"]["entries"])
    _is_the_apps_own(ws, "lessons")
    assert open(path).read().startswith("<!--format LESSONS")


def test_a_stale_revision_is_a_conflict_and_nothing_changes(tmp_path):
    ws = _ws(tmp_path)
    path = _put(ws, "decisions", me.ensure_format_header(DEC, "decisions"))
    before = open(path, "rb").read()
    with pytest.raises(memory.Conflict) as e:
        memory.edit_entry(ws, "decisions", "keep-the-parser", "X.", revision_="0" * 16, today=TODAY)
    assert e.value.detail["revision"] == memory.revision(before)
    assert open(path, "rb").read() == before


def test_an_agent_writing_at_the_same_moment_wins_and_the_write_is_refused(tmp_path, monkeypatch):
    ws = _ws(tmp_path)
    path = _put(ws, "decisions", me.ensure_format_header(DEC, "decisions"))
    agent_bytes = open(path, "rb").read() + b"- Written by an agent meanwhile.\n"
    real = memory._app_write
    calls = []

    def racing(*a, **k):
        out = real(*a, **k)
        if not calls:
            calls.append(1)
            with open(path, "wb") as fh:      # the agent's write lands here
                fh.write(agent_bytes)
        return out

    monkeypatch.setattr(memory, "_app_write", racing)
    with pytest.raises(memory.Conflict):
        memory.remove_entry(ws, "decisions", "keep-the-parser", today=TODAY)
    assert open(path, "rb").read() == agent_bytes
    assert not os.path.exists(os.path.join(ws, "orbital", "DECISIONS_ARCHIVE.md"))


def test_undo_refuses_when_the_file_changed_since(tmp_path):
    ws = _ws(tmp_path)
    path = _put(ws, "decisions", me.ensure_format_header(DEC, "decisions"))
    r = memory.edit_entry(ws, "decisions", "another-decision", "Changed.", today=TODAY)
    with open(path, "a") as fh:
        fh.write("- An agent added this later.\n")
    later = open(path, "rb").read()
    with pytest.raises(memory.Conflict):
        memory.undo(r["undo"])
    assert open(path, "rb").read() == later
    with pytest.raises(memory.NotFound):
        memory.undo("../../etc")


def test_backups_live_in_the_plugin_state_not_the_project(tmp_path):
    ws = _ws(tmp_path)
    _put(ws, "decisions", me.ensure_format_header(DEC, "decisions"))
    r = memory.edit_entry(ws, "decisions", "another-decision", "Changed.", today=TODAY)
    found = [d for d, _s, files in os.walk(paths.state_dir()) if r["undo"] in d]
    assert found and all(not d.startswith(ws) for d in found)
    assert sorted(os.listdir(os.path.join(ws, "orbital"))) == ["DECISIONS.md"]


@pytest.mark.parametrize("text", ["", "   ", "has <!--mem id:x--> inside", None, 3])
def test_bad_text_is_refused(tmp_path, text):
    ws = _ws(tmp_path)
    with pytest.raises(memory.Invalid):
        memory.add_entry(ws, "decisions", text, today=TODAY)
    assert os.listdir(os.path.join(ws, "orbital")) == []


# --------------------------------------------------------------------------
# Through the HTTP API
# --------------------------------------------------------------------------


def test_memory_writes_through_the_api(dash_world):  # noqa: F811
    _srv, c, _home, pid, ws = dash_world
    base = f"/api/plugin/projects/{pid}/memory"
    status, r, _ = c.call("POST", f"{base}/state/entries", {"text": "Now testing the API."})
    assert status == 200 and r["ok"] and r["entry"]["edited"]
    eid = r["entry"]["id"]
    status, r, _ = c.call("PUT", f"{base}/decisions/entries/use-plain-files",
                          {"text": "Use plain files, always."})
    assert status == 200
    assert (r["entry"]["by"], r["entry"]["session"]) == ("claude-code", f"claude-code:{CC_SID}")
    rev = r["file"]["revision"]
    status, r, _ = c.call("DELETE", f"{base}/decisions/entries/use-plain-files?revision=nope")
    assert status == 409 and r["detail"]["conflict"]
    status, r, _ = c.call("DELETE", f"{base}/decisions/entries/use-plain-files?revision={rev}")
    assert status == 200 and r["removed"]["id"] == "use-plain-files"
    status, u, _ = c.call("POST", f"/api/plugin/undo/{r['undo']}")
    assert status == 200 and [e["id"] for e in u["memory"]["entries"]] == ["use-plain-files"]
    assert c.call("DELETE", f"{base}/state/entries/{eid}")[0] == 200
    assert c.call("DELETE", f"{base}/state/entries/{eid}")[0] == 404
    assert c.call("POST", f"{base}/goals/entries", {"text": "x"})[0] == 404
    assert c.call("POST", f"{base}/index/entries", {"text": "x"})[0] == 404
    assert c.call("POST", f"{base}/decisions/entries", {"text": "<!--mem id:x-->"})[0] == 400
    assert c.get(base)["files"][1]["entries"] == []


def test_goals_through_the_api(dash_world):  # noqa: F811
    _srv, c, _home, pid, ws = dash_world
    url = f"/api/plugin/projects/{pid}/memory/goals"
    assert c.call("PUT", url, {"text": "Ship it."})[0] == 422          # revision not named
    status, r, _ = c.call("PUT", url, {"text": "Ship the plugin.\n", "revision": None})
    assert status == 200 and r["file"]["text"] == "Ship the plugin.\n"
    path = os.path.join(ws, "orbital", "instructions", "project_goals.md")
    assert open(path).read() == "Ship the plugin.\n"
    assert c.call("PUT", url, {"text": "Again.", "revision": None})[0] == 409
    status, _u, _ = c.call("POST", f"/api/plugin/undo/{r['undo']}")
    assert status == 200 and not os.path.exists(path)
    assert not os.path.exists(os.path.join(ws, "orbital", "instructions"))


def test_the_viewer_save_keeps_the_previous_version(dash_world):  # noqa: F811
    _srv, c, _home, pid, ws = dash_world
    status, body, resp = c.call("PUT", f"/api/v2/projects/{pid}/files/content",
                                {"path": "notes.txt", "content": "changed\n"})
    assert status == 200 and body == {"path": "notes.txt", "size": 8}
    undo = resp.getheader("X-Orbital-Undo")
    assert undo and open(os.path.join(ws, "notes.txt")).read() == "changed\n"
    assert c.call("POST", f"/api/plugin/undo/{undo}")[0] == 200
    assert open(os.path.join(ws, "notes.txt")).read() == "plain\n"
