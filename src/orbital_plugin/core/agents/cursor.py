# SPDX-License-Identifier: GPL-3.0-or-later
"""Cursor (its command line, ``agent``): read and started, not plugged into.

Sessions: ``~/.cursor/chats/<md5>/<id>/`` and ``~/.cursor/acp-sessions/<id>/``
(``meta.json``, ``store.db``), with the command line's transcript under
``~/.cursor/projects/``, read by the plugin's own reader
(``cursor_reader.py``); the app has no reader for Cursor. One session
converts to the app's rows by the app's own conversion. The editor's own
store is not read.
Read (``reads``): its sessions are in the scan, search, the dashboard and
the recap, with the files they wrote and the short session. No token
reader (no figure, never zero) and no plug-in side.

**Started** (``starts``): the launcher opens ``agent`` bare in the folder,
the Cursor Agent's interactive screen with nothing typed (``agent --help``
2026.07.09: ``agent [options] [command] [prompt...]``). No session of another
agent is continued in it. The editor is not installed here.

**Its own chats reopen** (``resume``): ``agent --resume <chat id>``, nothing
typed (``agent --help``: "--resume [chatId]  Select a session to resume").
The command line keeps its chats under ``chats/<md5 of the folder>/<id>``
and looks a chat up under the folder it runs in, so a chat reopens in its
own folder (``dashboard/start.py``), and only one kept where that lookup
finds it. A protocol-mode session (``acp-sessions/<id>``) is not one of
its chats: it does not reopen (its row opens the picker).
"""

from __future__ import annotations

import hashlib
import os

from orbital_plugin.core.agents.base import AgentAdapter, StartShape

READER = "orbital_plugin.core.agents.cursor_reader"


class Cursor(AgentAdapter):
    slug = "cursor"
    name = "Cursor"
    manifest_file = "cursor.yaml"
    reader_module = READER
    converts = True
    # ``agent``: the interactive screen, nothing typed.
    start = StartShape(interactive=())
    # ``agent --resume <chat id>``: one of its own chats reopened.
    resume = ("--resume", "{session}")

    def reopen_id(self, native_id, path):
        """The chat's id, for a chat the command line keeps where its resume
        looks: ``chats/<md5 of its folder>/<id>/meta.json``."""
        sid = super().reopen_id(native_id, path)
        if sid is None or not isinstance(path, str):
            return None
        from orbital_plugin.core.agents import cursor_reader
        sdir = os.path.dirname(path)
        group = os.path.dirname(sdir)
        if os.path.basename(sdir) != sid or os.path.basename(os.path.dirname(group)) != cursor_reader.CHATS:
            return None
        cwd = self.reader().folder(path)
        if not cwd or not os.path.isabs(cwd):
            return None
        want = hashlib.md5(os.path.normpath(cwd).encode("utf-8")).hexdigest()
        return sid if os.path.basename(group) == want else None

    def _steps(self, path: str):
        return self.reader().steps(path)[0]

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


ADAPTER = Cursor()
