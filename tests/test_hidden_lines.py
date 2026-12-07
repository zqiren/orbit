# SPDX-License-Identifier: GPL-3.0-or-later
"""A hidden ``<!--mem …-->`` line an agent left below a detail line, put back
under its bullet (``hidden_lines.reattach_hidden_lines``) by the record step
and by the dashboard's writes, on DECISIONS and LESSONS; every other shape,
and PROJECT_STATE, exactly as before. Invented files only."""

from __future__ import annotations

import os
import shutil

import pytest

from agent_os.agent import memory_entries as me
from agent_os.agent import state_blocks
from orbital_plugin.core import hidden_lines, memory, record

BASE_DAY = "2026-11-01"
DAY1, DAY2, DAY3, DAY4 = "2026-11-19", "2026-11-20", "2026-11-21", "2026-11-22"

B1 = "- Use SQLite for the index because it ships with Python."
B2 = "- Keep the folder format exactly the app's."
B1_REWORDED = "- Use SQLite (with FTS5) for the index because it ships with Python."
D1 = "  Chosen after FTS5 was checked."
D2 = "  Checked against the app's reader."
OLD_D2 = "  The app opens it with no import."
THIRD = "- Third entry stays untouched."
PLAIN = f"# {{name}}\n\n## Storage\n{B1}\n{B2}\n{OLD_D2}\n{THIRD}\n"
BY, SESSION = "codex", "codex:abc"
# The app's own id for each bullet ("matches"), and an id minted for older
# wording ("differs", about one real entry in five).
IDS = {"matches": ("use-sqlite-for-the-index-because", "keep-the-folder-format-exactly-t"),
       "differs": ("sqlite-search-index", "folder-format-kept")}
KEYS = ("decisions", "lessons")


# --------------------------------------------------------------------------
# The function itself
# --------------------------------------------------------------------------

C = "  <!--mem id:x created:2026-11-01 touched:2026-11-01-->"


def test_a_stray_hidden_line_moves_under_its_bullet_and_nothing_else_moves():
    text = f"# D\n\n- One.\n  detail a\n  detail b\n{C}\n- Two.\n  <!--mem id:y-->\n  more\n"
    out = hidden_lines.reattach_hidden_lines(text)
    assert out == f"# D\n\n- One.\n{C}\n  detail a\n  detail b\n- Two.\n  <!--mem id:y-->\n  more\n"
    assert hidden_lines.reattach_hidden_lines(out) is out          # twice changes nothing


@pytest.mark.parametrize("text", [
    "",
    None,
    "# D\n\n- One.\n  detail\n",                                       # no hidden line
    f"# D\n\n- One.\n{C}\n  detail\n",                                 # already in place
    f"# D\n\n- One.\n  detail\n{C}\n  <!--mem id:z-->\n",              # two hidden lines
    f"# D\n\n- One.\n{C}\n  detail\n  <!--mem id:z-->\n",              # two, one in place
    "# D\n\n- One.\n  detail <!--mem id:x-->\n",                       # shares its line
    "# D\n\n- One. <!--mem id:x-->\n  detail\n",                       # on the bullet line
    "# D\n\n- One.\n  detail\n  <!--mem id:x\n  created:2026-11-01-->\n",   # spans two lines
    f"# D\n\n- One.\n  detail\n\n{C.strip()}\n",                       # outside the block
])
def test_other_shapes_are_left_byte_for_byte(text):
    assert hidden_lines.reattach_hidden_lines(text) == text


def test_crlf_and_odd_indent_are_kept_on_the_moved_line():
    text = "- One.\r\n    detail\r\n\t<!--mem id:x-->\r\n"
    assert hidden_lines.reattach_hidden_lines(text) == "- One.\r\n\t<!--mem id:x-->\r\n    detail\r\n"


# --------------------------------------------------------------------------
# Invented projects
# --------------------------------------------------------------------------


def _path(ws, key):
    return os.path.join(ws, "orbital", record.FILENAMES[key])


def _read(ws, key):
    with open(_path(ws, key), encoding="utf-8") as fh:
        return fh.read()


def _write(ws, key, text):
    with open(_path(ws, key), "w", encoding="utf-8") as fh:
        fh.write(text)


def _project(tmp_path, key, ids, name="ws"):
    """A project whose ``key`` file the app wrote, with entries 1 and 2
    carrying ``by`` and ``session`` as an earlier record step left them."""
    ws = str(tmp_path / name)
    os.makedirs(os.path.join(ws, "orbital", "instructions"))
    with open(os.path.join(ws, "orbital", "instructions", "project_goals.md"), "w") as fh:
        fh.write("Goals: an invented project.\n")
    text, _w = me.process_on_write(ws, _path(ws, key), PLAIN.format(name=me.DISPLAY_NAME[key]),
                                   today=BASE_DAY)
    for app_id, our_id in zip(IDS["matches"], IDS[ids]):
        text = text.replace(f"id:{app_id} ", f"id:{our_id} ")
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        if ln in (B1, B2):
            lines[i + 1] = lines[i + 1].replace("-->", f" by:{BY} session:{SESSION}-->")
    text = "\n".join(lines)
    _write(ws, key, text)
    assert me.process_on_write(ws, _path(ws, key), text, today=BASE_DAY)[0] == text  # the app's own
    return ws


# The agent's edits, on the raw text it reads.
def edit_a(t):              # detail between the bullet and its hidden line
    return t.replace(B1 + "\n", f"{B1}\n{D1}\n", 1)


def edit_a2(t):             # the same on an entry that already had detail
    return t.replace(B2 + "\n", f"{B2}\n{D2}\n", 1)


def edit_ad(t):             # the bullet reworded and a detail line above the hidden line
    return t.replace(B1 + "\n", f"{B1_REWORDED}\n{D1}\n", 1)


def edit_b(t):              # detail after the hidden line
    lines = t.split("\n")
    lines.insert(lines.index(B1) + 2, D1)
    return "\n".join(lines)


def edit_c(t):              # a new bullet with detail, no hidden line
    return t.rstrip("\n") + "\n- Load trims to 9,500 characters.\n  Its hook cap is 10,000.\n"


def edit_d(t):              # the bullet reworded in place
    return t.replace(B1, B1_REWORDED, 1)


def edit_e(t):              # the hidden line deleted
    lines = t.split("\n")
    del lines[lines.index(B1) + 1]
    return "\n".join(lines)


def edit_f(t):              # the hidden line copied onto a new bullet
    lines = t.split("\n")
    hidden = lines[lines.index(B1) + 1]
    return t.rstrip("\n") + f"\n- Load trims to 9,500 characters.\n{hidden}\n"


# (edit, the entry's bullet after it, its detail after it, which entry: 0 or 1)
STRAY = {
    "a": (edit_a, B1, [D1], 0),
    "a2": (edit_a2, B2, [D2, OLD_D2], 1),
    "a+d": (edit_ad, B1_REWORDED, [D1], 0),
}
CONTROLS = {"b": edit_b, "c": edit_c, "d": edit_d, "e": edit_e, "f": edit_f}


def _blocks(text):
    return state_blocks.parse(text)[1]


def _assert_one_entry_kept(text, case, ids):
    """One copy of the entry, its id, created date, by and session kept, the
    hidden line directly under the bullet and the detail under that."""
    _edit, bullet, detail, n = STRAY[case]
    want_id = IDS[ids][n]
    stem = ("- Use SQLite", "- Keep the folder")[n]
    copies = [b for b in _blocks(text) if b.content_lines[0].startswith(stem)]
    assert len(copies) == 1, text
    b = copies[0]
    assert b.content_lines[0] == bullet
    assert b.lines[1] == b.comment_line                  # directly under the bullet
    assert b.content_lines[1:] == detail
    assert b.id == want_id
    assert b.created == BASE_DAY
    assert b.fields.get("by") == BY and b.fields.get("session") == SESSION
    assert text.count(D1) + text.count(D2) == len([d for d in detail if d != OLD_D2])


def _record_round(ws, key, change, *, agent="claude-code", sid="s1", today=DAY1):
    record.note_pending(ws, agent, sid)
    _write(ws, key, change(_read(ws, key)))
    return record.finish_pending(ws, today=today)


def _add_fact(n):
    return lambda t: t.rstrip("\n") + f"\n- Later fact number {n}.\n"


def _no_growth_after(ws, key, case, ids, *, now_n):
    """Two more record rounds, each adding one fact: the file grows by that
    fact only, the entry stays as it was, and the result is the app's own."""
    entry = None
    for n, day in ((2, DAY2), (3, DAY3)):
        _record_round(ws, key, _add_fact(n), agent="codex", sid=f"s{n}", today=day)
        text = _read(ws, key)
        _assert_one_entry_kept(text, case, ids)
        assert len(_blocks(text)) == now_n + n - 1
        kept = next(b.raw for b in _blocks(text) if b.id == IDS[ids][STRAY[case][3]])
        assert entry is None or kept == entry
        entry = kept
        assert me.process_on_write(ws, _path(ws, key), text, today=DAY4)[0] == text


# --------------------------------------------------------------------------
# (a), (a2), (a+d): the record step
# --------------------------------------------------------------------------


@pytest.mark.parametrize("ids", IDS)
@pytest.mark.parametrize("case", STRAY)
@pytest.mark.parametrize("key", KEYS)
def test_record_step_keeps_one_entry_when_the_agent_wrote_above_the_hidden_line(
        tmp_path, key, case, ids):
    ws = _project(tmp_path, key, ids)
    res = _record_round(ws, key, STRAY[case][0])
    assert res["added"] == 0                         # nothing new: the entry is the old one
    text = _read(ws, key)
    _assert_one_entry_kept(text, case, ids)
    assert len(_blocks(text)) == 3
    assert me.process_on_write(ws, _path(ws, key), text, today=DAY2)[0] == text
    _no_growth_after(ws, key, case, ids, now_n=3)


@pytest.mark.parametrize("ids", IDS)
@pytest.mark.parametrize("case", STRAY)
@pytest.mark.parametrize("key", KEYS)
def test_a_later_record_step_repairs_the_shape_left_on_disk(tmp_path, key, case, ids):
    """No record step processed the edit (no pending note): the odd shape is
    on disk and is the next round's snapshot."""
    ws = _project(tmp_path, key, ids)
    _write(ws, key, STRAY[case][0](_read(ws, key)))
    _record_round(ws, key, _add_fact(1), agent="codex", sid="s1")
    text = _read(ws, key)
    _assert_one_entry_kept(text, case, ids)
    assert len(_blocks(text)) == 4
    _no_growth_after(ws, key, case, ids, now_n=4)


@pytest.mark.parametrize("key", KEYS)
def test_where_the_app_keeps_two_entries_the_record_step_now_keeps_one(tmp_path, key):
    """The new rule, stated against the app's own path: on (a+d) the app's
    ``process_on_write`` (snapshot on disk) keeps the old block and adds the
    reworded bullet as a new entry; ``bring_under_rules`` keeps one."""
    ws = _project(tmp_path, key, "differs")
    prev = _read(ws, key)
    new = edit_ad(prev)
    app_text, _w = me.process_on_write(ws, _path(ws, key), new, today=DAY1)
    assert len(_blocks(app_text)) == 4
    _write(ws, key, new)
    ours = record.bring_under_rules(ws, key, new, prev, today=DAY1)
    assert len(_blocks(ours)) == 3
    _assert_one_entry_kept(ours, "a+d", "differs")


# --------------------------------------------------------------------------
# (a), (a2), (a+d): the dashboard's add, edit and remove
# --------------------------------------------------------------------------


def _dash(ws, key, op, n):
    third = next(b.id for b in _blocks(_read(ws, key)) if b.content_lines[0] == THIRD)
    if op == "add":
        return memory.add_entry(ws, key, f"Dashboard entry {n}.", today=DAY3)
    if op == "edit":
        return memory.edit_entry(ws, key, third, f"Third entry reworded {n}.", today=DAY3)
    return memory.remove_entry(ws, key, third, today=DAY3)


@pytest.mark.parametrize("op", ("add", "edit", "remove"))
@pytest.mark.parametrize("ids", IDS)
@pytest.mark.parametrize("case", STRAY)
@pytest.mark.parametrize("key", KEYS)
def test_a_dashboard_write_on_the_odd_shape_carries_the_repair(tmp_path, key, case, ids, op):
    ws = _project(tmp_path, key, ids)
    _write(ws, key, STRAY[case][0](_read(ws, key)))         # no record step ran
    out = _dash(ws, key, op, 1)
    assert out["ok"]
    text = _read(ws, key)
    _assert_one_entry_kept(text, case, ids)
    assert len(_blocks(text)) == {"add": 4, "edit": 3, "remove": 2}[op]
    assert me.process_on_write(ws, _path(ws, key), text, today=DAY4)[0] == text
    # A second and a third write: one more entry each, the entry unchanged.
    entry = next(b.raw for b in _blocks(text) if b.id == IDS[ids][STRAY[case][3]])
    for n in (2, 3):
        before = len(_blocks(_read(ws, key)))
        assert memory.add_entry(ws, key, f"Dashboard entry {n}.", today=DAY3)["ok"]
        text = _read(ws, key)
        assert len(_blocks(text)) == before + 1
        _assert_one_entry_kept(text, case, ids)
        assert next(b.raw for b in _blocks(text) if b.id == IDS[ids][STRAY[case][3]]) == entry


# --------------------------------------------------------------------------
# (b) to (f): exactly as before
# --------------------------------------------------------------------------


def _flow(tmp_path, key, edit, name):
    """Every text the record step and the dashboard leave, from one start."""
    ws = _project(tmp_path, key, "differs", name=name)
    out = []
    _record_round(ws, key, edit)
    out.append(_read(ws, key))
    _record_round(ws, key, _add_fact(1), agent="codex", sid="s2", today=DAY2)
    out.append(_read(ws, key))
    for op in ("add", "edit", "remove"):
        ws2 = str(tmp_path / f"{name}-{op}")
        shutil.copytree(ws, ws2)
        _dash(ws2, key, op, 1)
        out.append(_read(ws2, key))
        arch = os.path.join(ws2, "orbital", me.ARCHIVE_FILENAME[me.ARCHIVE_OF[key]])
        out.append(open(arch, encoding="utf-8").read() if os.path.exists(arch) else None)
    # The dashboard straight on the agent's raw edit, with no record step.
    ws3 = _project(tmp_path, key, "differs", name=f"{name}-raw")
    _write(ws3, key, edit(_read(ws3, key)))
    _dash(ws3, key, "add", 1)
    out.append(_read(ws3, key))
    return out


@pytest.mark.parametrize("case", CONTROLS)
@pytest.mark.parametrize("key", KEYS)
def test_the_other_shapes_come_out_exactly_as_before(tmp_path, monkeypatch, key, case):
    edit = CONTROLS[case]
    now = _flow(tmp_path, key, edit, "now")
    monkeypatch.setattr(hidden_lines, "reattach_hidden_lines", lambda t: t)   # the old code
    before = _flow(tmp_path, key, edit, "before")
    assert now == before


@pytest.mark.parametrize("case", ["a", "a2", "a+d", "b", "e"])
def test_project_state_never_goes_through_the_repair(tmp_path, monkeypatch, case):
    calls = []
    real = hidden_lines.reattach_hidden_lines
    monkeypatch.setattr(hidden_lines, "reattach_hidden_lines",
                        lambda t: calls.append(t) or real(t))
    ws = _project(tmp_path, "state", "matches")
    edit = {**{k: v[0] for k, v in STRAY.items()}, **CONTROLS}[case]
    _record_round(ws, "state", edit)
    _record_round(ws, "state", _add_fact(1), agent="codex", sid="s2", today=DAY2)
    for op in ("add", "edit", "remove"):
        ws2 = _project(tmp_path, "state", "matches", name=f"raw-{op}")
        _write(ws2, "state", edit(_read(ws2, "state")))
        assert _dash(ws2, "state", op, 1)["ok"]
    assert calls == []
