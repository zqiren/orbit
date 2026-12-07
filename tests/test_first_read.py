# SPDX-License-Identifier: GPL-3.0-or-later
"""A first read cut short: the window's process ends with the window, so a
window closed during the first history scan or token read stops it where it
is. What was read so far is in the caches (checkpoints), and the next read
parses only the rest, ending with exactly what an uncut read gives."""

from __future__ import annotations

import json
import os

import pytest

from orbital_plugin.core import live as live_mod
from orbital_plugin.core import tokens
from orbital_plugin.core.live import LiveHistory
from orbital_plugin.core.tokens import TokenIndex

CUT_AFTER = 3


class _WindowClosed(BaseException):
    """The read thread stopping mid-pass (not an error a reader recovers from)."""


class _Cut:
    """A reader that stops the pass after ``CUT_AFTER`` files, or counts."""

    def __init__(self, inner, counter: dict, cut: bool = True):
        self._inner, self._counter, self._cut = inner, counter, cut

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def read(self, path):
        if self._cut and self._counter["n"] >= CUT_AFTER:
            raise _WindowClosed()
        self._counter["n"] += 1
        return self._inner.read(path)


def _files(path: str, key: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)[key]


def test_a_token_read_cut_short_keeps_what_it_read(world, monkeypatch, tmp_path):
    home, state = world
    monkeypatch.setattr(tokens, "CHECKPOINT_SECONDS", 0.0)
    clean = TokenIndex(str(tmp_path / "clean"), home)
    want = clean.collect()
    assert clean.parsed > CUT_AFTER

    real = tokens._readers()
    counter = {"n": 0}
    monkeypatch.setattr(tokens, "_readers", lambda: [(s, _Cut(r, counter)) for s, r in real])
    with pytest.raises(_WindowClosed):
        TokenIndex(state, home).collect()
    cache = os.path.join(state, tokens.CACHE_DIRNAME, tokens.CACHE_FILENAME)
    assert len(_files(cache, "files")) == CUT_AFTER

    monkeypatch.setattr(tokens, "_readers", lambda: real)
    again = TokenIndex(state, home)
    assert again.collect() == want
    assert again.parsed == clean.parsed - CUT_AFTER
    assert _files(cache, "files") == _files(
        os.path.join(str(tmp_path / "clean"), tokens.CACHE_DIRNAME, tokens.CACHE_FILENAME),
        "files")


def _sources(lh: LiveHistory) -> list:
    return lh.scanner.sources()      # the window's checkpointed readers


def test_a_history_scan_cut_short_keeps_what_it_read(world, monkeypatch, tmp_path):
    home, state = world
    monkeypatch.setattr(live_mod, "CHECKPOINT_SECONDS", 0.0)
    clean = LiveHistory(state=str(tmp_path / "clean"), home=home)
    want = sorted(json.dumps(live_mod.session_to_dict(s), sort_keys=True, default=str)
                  for s in clean.scanner.collect())
    total = {"n": 0}
    counting = LiveHistory(state=str(tmp_path / "count"), home=home)
    for src in _sources(counting):
        src._source = _Cut(src._source, total, cut=False)
    counting.scanner.collect()
    assert total["n"] > CUT_AFTER

    cut = LiveHistory(state=state, home=home)
    counter = {"n": 0}
    for src in _sources(cut):
        src._source = _Cut(src._source, counter)
    with pytest.raises(_WindowClosed):
        cut.scanner.collect()
    cache = cut.scanner._cache_path()
    assert len(_files(cache, "entries")) == CUT_AFTER

    again = LiveHistory(state=state, home=home)
    parsed = {"n": 0}
    for src in _sources(again):
        src._source = _Cut(src._source, parsed, cut=False)
    got = sorted(json.dumps(live_mod.session_to_dict(s), sort_keys=True, default=str)
                 for s in again.scanner.collect())
    assert got == want
    assert parsed["n"] == total["n"] - CUT_AFTER
    assert _files(cache, "entries") == _files(clean.scanner._cache_path(), "entries")


def test_a_completed_read_writes_the_caches_the_plain_readers_write(world, tmp_path):
    """With checkpoints on (the real interval), an uncut first read ends with
    the very cache the app's scanner writes over the plain readers."""
    from agent_os.onboarding.history import HistoryScanner

    from orbital_plugin.core.scan import SOURCES
    home, state = world
    lh = LiveHistory(state=state, home=home)
    lh.start()
    assert lh.wait(30) and lh.wait_tokens(30)
    plain = HistoryScanner(str(tmp_path / "plain"), home=home, sources=list(SOURCES))
    plain.collect()
    assert _files(lh.scanner._cache_path(), "entries") == _files(plain._cache_path(), "entries")
