# SPDX-License-Identifier: GPL-3.0-or-later
"""Files a session's sub-agents wrote are the session's files.

Claude Code writes each sub-agent a session starts (the Agent / Task tool)
to a transcript of its own, ``<session>/subagents/agent-*.jsonl`` beside the
session's ``<session>.jsonl``, in the same format, every record marked
``isSidechain``. The app's reader (``vendor/.../sources/claude_code.py``,
lifted unedited) lists only the session files and skips sidechain records,
so whatever a sub-agent wrote was nobody's file: on one real project 249
of the 255 files Claude Code sessions wrote there came from sub-agents.

``WithSubagents`` is that reader with one step added: after the session's
own file, each of its sub-agents' transcripts is read by the app's own tool
rule (``_note_tool``: Write creates, Edit / MultiEdit / NotebookEdit edit)
and what they created and edited is added to the session's. Nothing else
of the session changes (its words, title, times, stop are the session's
own), so every page that reads a session's files (the front page, the
project's Artifacts, the session page, a file's lineage, the search index)
counts them with no change of its own.

**When it is read again.** The scanner re-reads a session when its own
file changes. A sub-agent's answer comes back into the session's file when
it ends (a tool result, or the notice of a background agent), so a
sub-agent's files show from then on. Entries the scanner cached before
this reader existed are dropped once (``scan.prepare_cache`` asks
``cache_stale``).
"""

from __future__ import annotations

import os

SUBAGENTS_DIR = "subagents"
# A session's sub-agent files are many small bags merged into one: kept
# within the same order of size as the reader's own cap per bag (400).
MAX_PATHS = 2000


def subagent_files(session_path: str) -> list[str]:
    """The sub-agent transcripts beside a Claude Code session file."""
    if not session_path.endswith(".jsonl"):
        return []
    folder = os.path.join(session_path[:-len(".jsonl")], SUBAGENTS_DIR)
    try:
        return sorted(e.path for e in os.scandir(folder)
                      if e.name.endswith(".jsonl") and e.is_file())
    except OSError:
        return []


def _merge(into: dict, add: dict) -> None:
    for path, n in add.items():
        if path in into:
            into[path] += n
        elif len(into) < MAX_PATHS:
            into[path] = n


def add_subagents(s, session_path: str) -> None:
    """Add what the session's sub-agents created and edited to ``s``."""
    from agent_os.onboarding.history_types import HistorySession
    from agent_os.onboarding.sources._common import iter_json_lines
    from agent_os.onboarding.sources.claude_code import _note_tool
    for path in subagent_files(session_path):
        got = HistorySession(agent=s.agent, native_id=s.native_id, path=path)
        try:
            for rec in iter_json_lines(path):
                if rec.get("type") != "assistant":
                    continue
                msg = rec.get("message")
                content = msg.get("content") if isinstance(msg, dict) else None
                if not isinstance(content, list):
                    continue
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        _note_tool(got, block.get("name"), block.get("input"))
        except Exception:       # a damaged sub-agent file: what was read of it counts
            pass
        _merge(s.creates, got.creates)
        _merge(s.edits, got.edits)


class WithSubagents:
    """The app's Claude Code reader, with each session's sub-agents' files
    added to the session (see the module's docstring)."""

    def __init__(self, inner):
        self._inner = inner
        self.agent = inner.agent

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def session_files(self, home: str) -> list[str]:
        return self._inner.session_files(home)

    def cache_stale(self, path: str) -> bool:
        """Whether a cache entry read by the app's reader alone would differ
        from this one's: the session has sub-agents."""
        return bool(subagent_files(path))

    def read(self, path: str):
        s = self._inner.read(path)
        if s is not None:
            add_subagents(s, path)
        return s
