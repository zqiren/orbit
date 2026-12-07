# SPDX-License-Identifier: GPL-3.0-or-later
"""Antigravity (Google's ``agy`` command line and its app): read and
started, not plugged into.

Sessions: ``~/.gemini/antigravity-cli/`` (and the app's ``antigravity/``,
the editor's ``antigravity-ide/``): each conversation's plain transcript
``brain/<id>/.system_generated/logs/transcript.jsonl`` with the folder from
``conversation_summaries.db``, read by the plugin's own reader
(``antigravity_reader.py``); the app has neither a reader nor a manifest
for it. One session converts to the app's rows by the app's own conversion.
Read (``reads``): its sessions are in the scan, search, the dashboard and
the recap. No token reader (no figure, never zero), no plug-in side, and its
protocol mode (``agy acp``) is never used.

**Started** (``starts``): the launcher opens ``agy`` bare in the folder, its
interactive screen with nothing typed (``agy --help`` 1.5.18; ``-i
<prompt>`` would type a first message, which Orbit never does). No session of
another agent is continued in it. The app (Antigravity.app, scheme
``antigravity``) has no known route that opens a folder (evidence/desktop-
harnesses §2.1), so it is not a place to start in. ``agy`` keeps its own
state under ``~/.gemini/antigravity-cli`` whatever ``HOME`` says: even
``agy --help`` starts its language server and writes its log there (seen
2026-11-26).

**Its own conversations reopen** (``resume``): ``agy --conversation=<id>``,
nothing typed: the command agy itself prints when a session ends ("Resume
with -c (or command below): agy --conversation=%s"; its changelog: 1.5.16
added ``-r`` / ``--resume`` as aliases). Read from the binary and its
changelog, not run. The id is the reader's (the ``brain/<id>`` folder's
name), and only a conversation of the command line's own data folder
(``antigravity-cli``) whose store is there (``conversations/<id>.db`` or
``.pb``): agy says "Conversation %s not found, ignoring --conversation
flag" and goes on with a new one otherwise, so the app's and the editor's
conversations do not reopen from here.
"""

from __future__ import annotations

import os

from orbital_plugin.core.agents.base import AgentAdapter, StartShape

READER = "orbital_plugin.core.agents.antigravity_reader"
COMMAND = "agy"
# Where its installer puts the command line, and the app (macOS).
COMMAND_PATHS = ("~/.local/bin/agy",)
APP_PATHS = ("/Applications/Antigravity.app",)


class Antigravity(AgentAdapter):
    slug = "antigravity"
    name = "Antigravity"
    reader_module = READER
    converts = True
    # No app manifest: the command is the adapter's own.
    command = COMMAND
    # ``agy``: the interactive screen, nothing typed.
    start = StartShape(interactive=())
    # ``agy --conversation=<id>``: one of its own conversations reopened.
    resume = ("--conversation={session}",)

    def reopen_id(self, native_id, path):
        """The conversation's id, for one of the command line's own data
        folder whose store is there."""
        cid = super().reopen_id(native_id, path)
        if cid is None or not isinstance(path, str):
            return None
        from orbital_plugin.core.agents import antigravity_reader
        root, conv = antigravity_reader.AntigravityReader._parts(path)
        if conv != cid or os.path.basename(root) != antigravity_reader.DATA_FOLDERS[0]:
            return None
        store = os.path.join(root, "conversations", cid)
        return cid if os.path.isfile(store + ".db") or os.path.isfile(store + ".pb") else None

    def find_command(self) -> str | None:
        import shutil
        found = shutil.which(COMMAND)
        if found:
            return found
        for p in COMMAND_PATHS:
            p = os.path.expanduser(p)
            if os.path.isfile(p):
                return p
        return next((p for p in APP_PATHS if os.path.isdir(p)), None)

    def _steps(self, path: str):
        return self.reader().steps(path)

    def write_times(self, session_path: str) -> list[tuple[str, str]]:
        from orbital_plugin.core.agents import own_reader
        try:
            return own_reader.write_times(self._steps(session_path),
                                          self.reader().folder(session_path))
        except OSError:
            return []

    def actions_after_last_words(self, transcript_path: str) -> list[dict] | None:
        from orbital_plugin.core.agents import own_reader
        try:
            return own_reader.actions_after_last_words(
                [s for s in self._steps(transcript_path) if s.kind != own_reader.END])
        except OSError:
            return None

    def session_items(self, path: str, folder: str | None = None) -> list | None:
        from orbital_plugin.core.agents import own_reader
        return own_reader.items(self._steps(path), folder or self.reader().folder(path))


ADAPTER = Antigravity()
