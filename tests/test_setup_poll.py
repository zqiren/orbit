# SPDX-License-Identifier: GPL-3.0-or-later
"""The setup page polls its folder list every 1.5 s while the history scan
runs. Each poll used to open every session file the quick list probes twice
(the git head start's pass and the list's own) and again on the next poll;
now a file the list already probed is not opened again until it changes,
and the answer is the same, byte for byte."""

from __future__ import annotations

import builtins
import json
import os
import threading

import pytest


@pytest.fixture
def opens(world, monkeypatch):
    """Session files opened in this thread, counted."""
    home, _state = world
    stores = tuple(os.path.join(home, d) + os.sep for d in (".claude", ".codex"))
    seen: list[str] = []
    real = builtins.open
    me = threading.get_ident()

    def counting(file, *a, **k):
        if threading.get_ident() == me and isinstance(file, str) and file.startswith(stores):
            seen.append(file)
        return real(file, *a, **k)

    monkeypatch.setattr(builtins, "open", counting)
    return home, seen


def _answer(rows) -> str:
    return json.dumps([c.to_dict() for c in rows], sort_keys=True)


def _apps_own_list(home, monkeypatch) -> str:
    """The quick list as the app computes it, with its own probes."""
    from agent_os.onboarding import import_scanner
    from agent_os.onboarding.import_scanner import SOURCE_OBSIDIAN

    from orbital_plugin.core.agents import claude_code, codex
    with monkeypatch.context() as m:
        for mod in (claude_code, codex):
            name, app_probe = mod.APP_QUICK_PROBE
            m.setattr(import_scanner, name, app_probe)
        return _answer([c for c in import_scanner.scan_importable_projects(home=home)
                        if c.source != SOURCE_OBSIDIAN])


def test_a_poll_opens_only_what_changed_and_answers_the_same(opens, monkeypatch):
    from orbital_plugin.setup import routes
    home, seen = opens
    quick = routes._QuickList()

    first = _answer(quick.get(home, []))
    opened_first = len(seen)
    assert opened_first > 0
    assert len(set(seen)) == opened_first        # each probed file opened once
    seen.clear()

    second = _answer(quick.get(home, []))
    assert seen == []
    assert first == second

    # A session that changed is probed again, and only it.
    rollout = sorted(p for p in set(_files(home, ".codex")) if p.endswith(".jsonl"))[0]
    with open(rollout, "a", encoding="utf-8") as fh:
        fh.write("\n")
    seen.clear()
    third = _answer(quick.get(home, []))
    assert seen == [rollout]
    assert third == _apps_own_list(home, monkeypatch)


def _files(home: str, store: str) -> list[str]:
    out = []
    for dirpath, _dirs, files in os.walk(os.path.join(home, store)):
        out += [os.path.join(dirpath, f) for f in files]
    return out


def test_the_answer_is_the_apps_list_unchanged(world, monkeypatch):
    from orbital_plugin.setup import routes
    home, _state = world
    expected = _apps_own_list(home, monkeypatch)
    quick = routes._QuickList()
    assert _answer(quick.get(home, [])) == expected
    assert _answer(quick.get(home, [])) == expected
