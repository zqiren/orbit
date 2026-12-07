# SPDX-License-Identifier: GPL-3.0-or-later
"""Errors that used to vanish now reach the host's trail (``trail.py``,
``host.log``), with nothing a person sees changed: a reading process of the
first read (``core/firstread.py``) shares the host's error stream, and the
launcher's feed (``dashboard/feed.py``) writes an index it cannot read, and
an agent's ``live_state`` that fails, as a warning with its traceback, at
most once a minute per kind."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading

from orbital_plugin.core import firstread, search
from orbital_plugin.dashboard import feed as feed_mod

FEED_LOG = "orbital_plugin.dashboard.feed"


def test_a_reading_process_that_crashes_leaves_its_traceback_in_the_host_s_error_stream(
        capfd, monkeypatch, tmp_path):
    # the interpreter the reading process is started with, standing in for one that crashes
    crash = tmp_path / "python"
    crash.write_text("#!/bin/sh\necho 'Traceback (most recent call last):' >&2\n"
                     "echo 'RuntimeError: the reader broke' >&2\nexit 1\n")
    crash.chmod(0o755)
    monkeypatch.setattr(firstread.sys, "executable", str(crash))
    pool = firstread.Pool.__new__(firstread.Pool)
    pool._cv, pool.procs = threading.Condition(), []
    proc = pool._spawn()
    proc.stdin.close()
    proc.wait(20)
    proc.stdout.close()
    err = capfd.readouterr().err
    assert "Traceback" in err and "RuntimeError: the reader broke" in err


def test_a_reading_process_keeps_the_trail_s_rule(tmp_path):
    """What the reading process itself writes there follows the host's own
    trail: the app's readers' warnings (which can quote a session's line)
    are left out, an error's words are cut short, and the process's own end
    is one record with its traceback."""
    code = ("from orbital_plugin.core import firstread\n"
            "firstread.worker_trail()\n"
            "import logging\n"
            "logging.getLogger('agent_os.agent.session').warning('Skipped corrupted JSONL line: %s', 'SECRET')\n"
            "logging.getLogger('agent_os.agent.session').error('bad ' + 'y' * 2000)\n"
            "logging.getLogger('orbital_plugin.core.scan').warning('a warning of ours')\n"
            "raise KeyError('the reader broke')\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    err = done.stderr
    assert done.returncode != 0
    assert "SECRET" not in err
    assert "bad yyy" in err and "y" * 700 not in err
    assert "a warning of ours" in err
    assert "a reading process ended on an error" in err and "KeyError" in err
    assert 'File "<string>", line 7' in err                     # its traceback


def _broken_index(tmp_path) -> str:
    state = str(tmp_path / "state")
    os.makedirs(state)
    with open(search.index_path(state), "wb") as fh:
        fh.write(b"this is not a database" * 100)
    return state


def test_an_index_that_cannot_be_read_is_written_down_once_a_minute(tmp_path, monkeypatch, caplog):
    state = _broken_index(tmp_path)
    clock = [1000.0]
    monkeypatch.setattr(feed_mod, "_clock", lambda: clock[0])
    monkeypatch.setattr(feed_mod, "_warned", {})
    f = feed_mod.Feed(None, None, state=state)
    monkeypatch.setattr(f, "_hidden_sql", lambda: ("", []))
    caplog.set_level(logging.WARNING, logger=FEED_LOG)
    out = f.sessions([], 50, 0)
    assert out["sessions"] == [] and out["total"] == 0           # the answer is as it was
    recs = [r for r in caplog.records if r.name == FEED_LOG]
    assert len(recs) == 1 and recs[0].levelno == logging.WARNING and recs[0].exc_info
    for _ in range(5):                                           # a broken index fills nothing
        f.sessions([], 50, 0)
        f.indexed_file("claude-code:x")
    assert len([r for r in caplog.records if r.name == FEED_LOG]) == 1
    clock[0] += 61
    f.sessions([], 50, 0)
    assert len([r for r in caplog.records if r.name == FEED_LOG]) == 2


def test_an_agent_s_live_state_that_fails_is_written_down_once_a_minute(tmp_path, monkeypatch, caplog):
    clock = [1000.0]
    monkeypatch.setattr(feed_mod, "_clock", lambda: clock[0])
    monkeypatch.setattr(feed_mod, "_warned", {})

    class Broken:
        def live_state(self, pairs, home=None):
            raise ValueError("the status file is damaged")

    class Fine:
        def live_state(self, pairs, home=None):
            return {"b": "running"}

    adapters = {"one": Broken(), "two": Fine()}
    monkeypatch.setattr(feed_mod.agents, "get", lambda slug: adapters.get(slug))
    monkeypatch.setattr(feed_mod.seen, "unread", lambda *a, **k: set())
    f = feed_mod.Feed(None, None, state=str(tmp_path))
    monkeypatch.setattr(f, "_dispatched_refs", lambda: set())
    rows = [{"ref": "one:a", "agent": "one", "native_id": "a", "path": "/x/a", "stopped": None,
             "at": None},
            {"ref": "two:b", "agent": "two", "native_id": "b", "path": "/x/b", "stopped": None,
             "at": None}]
    caplog.set_level(logging.WARNING, logger=FEED_LOG)
    from orbital_plugin.core import events
    assert f.states(rows, events.now()) == {"two:b": "running"}  # what the page sees is unchanged
    recs = [r for r in caplog.records if r.name == FEED_LOG]
    assert len(recs) == 1 and recs[0].exc_info and "one" in recs[0].getMessage()
    f.states(rows, events.now())
    assert len([r for r in caplog.records if r.name == FEED_LOG]) == 1
    clock[0] += 61
    f.states(rows, events.now())
    assert len([r for r in caplog.records if r.name == FEED_LOG]) == 2
