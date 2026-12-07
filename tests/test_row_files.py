# SPDX-License-Identifier: GPL-3.0-or-later
"""One stub file per row of a store that keeps every session in one file
(``core/agents/row_files.py``): written only when the row changes, removed
when it is gone, in Orbit's own state folder."""

from __future__ import annotations

import os

from orbital_plugin.core.agents import row_files


def _store(tmp_path) -> str:
    db = tmp_path / "agent-store" / "sessions.db"
    db.parent.mkdir()
    db.write_bytes(b"not read here")
    return str(db)


def test_a_stub_per_row_in_the_state_folder_never_beside_the_store(tmp_path):
    store, state = _store(tmp_path), str(tmp_path / "state")
    stubs = row_files.stub_files("an-agent", store, [("ses_1", "10"), ("ses_2", "20")], state=state)
    assert [os.path.basename(p) for p in stubs] == ["ses_1.json", "ses_2.json"]
    assert all(p.startswith(os.path.join(state, row_files.FOLDER, "an-agent") + os.sep) for p in stubs)
    assert sorted(os.listdir(os.path.dirname(store))) == ["sessions.db"]
    assert row_files.stub_row(stubs[0]) == (os.path.realpath(store), "ses_1")
    assert row_files.stub_mark(stubs[1]) == "20"


def test_an_unchanged_row_keeps_its_stat_a_changed_one_does_not(tmp_path):
    store, state = _store(tmp_path), str(tmp_path / "state")
    one, two = row_files.stub_files("a", store, [("x", "1"), ("y", "1")], state=state)
    before = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in (one, two)}
    row_files.stub_files("a", store, [("x", "1"), ("y", "2")], state=state)
    assert (os.stat(one).st_mtime_ns, os.stat(one).st_size) == before[one]
    assert (os.stat(two).st_mtime_ns, os.stat(two).st_size) != before[two]
    assert row_files.stub_mark(two) == "2"


def test_a_rewrite_reads_as_a_change_even_when_the_clock_did_not_move(tmp_path, monkeypatch):
    store, state = _store(tmp_path), str(tmp_path / "state")
    (stub,) = row_files.stub_files("a", store, [("x", "1")], state=state)
    st = os.stat(stub)
    real_replace = os.replace

    def same_clock(src, dst):
        real_replace(src, dst)
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    monkeypatch.setattr(os, "replace", same_clock)
    row_files.stub_files("a", store, [("x", "2")], state=state)      # same length
    assert (os.stat(stub).st_mtime_ns, os.stat(stub).st_size) != (st.st_mtime_ns, st.st_size)


def test_a_row_that_is_gone_loses_its_stub_and_existing_lists_what_is_there(tmp_path):
    store, state = _store(tmp_path), str(tmp_path / "state")
    row_files.stub_files("a", store, [("x", "1"), ("y", "1")], state=state)
    assert [os.path.basename(p) for p in row_files.stub_files("a", store, [("y", "1")], state=state)] \
        == ["y.json"]
    assert [os.path.basename(p) for p in row_files.existing("a", store, state=state)] == ["y.json"]
    assert row_files.existing("a", str(tmp_path / "other.db"), state=state) == []


def test_two_stores_of_one_agent_keep_apart(tmp_path):
    store, state = _store(tmp_path), str(tmp_path / "state")
    other = tmp_path / "agent-store" / "other.db"
    other.write_bytes(b"")
    (a,) = row_files.stub_files("a", store, [("x", "1")], state=state)
    (b,) = row_files.stub_files("a", str(other), [("x", "1")], state=state)
    assert a != b and os.path.isfile(a) and os.path.isfile(b)
    assert row_files.stub_row(b) == (os.path.realpath(str(other)), "x")


def test_an_id_that_is_not_a_plain_name_gets_a_hashed_one(tmp_path):
    store, state = _store(tmp_path), str(tmp_path / "state")
    (stub,) = row_files.stub_files("a", store, [("../../etc/x", "1")], state=state)
    assert os.path.dirname(stub) == row_files.folder("a", store, state)
    assert row_files.stub_row(stub) == (os.path.realpath(store), "../../etc/x")


def test_any_other_file_is_not_a_stub(tmp_path):
    f = tmp_path / "x.json"
    f.write_text('{"store": "/s", "row": "r"}')
    assert row_files.stub_row(str(f)) is None
    assert row_files.stub_row(str(tmp_path / "missing.json")) is None
    assert row_files.stub_mark(str(f)) is None


def test_the_state_folder_defaults_to_the_plugins(tmp_path, monkeypatch):
    monkeypatch.setenv("ORBITAL_PLUGIN_HOME", str(tmp_path / "plugin-home"))
    store = _store(tmp_path)
    (stub,) = row_files.stub_files("a", store, [("x", "1")])
    assert stub.startswith(str(tmp_path / "plugin-home" / row_files.FOLDER))
