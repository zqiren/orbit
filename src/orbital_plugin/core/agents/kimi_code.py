# SPDX-License-Identifier: GPL-3.0-or-later
"""Kimi Code: read and started, not plugged into.

Sessions: ``~/.kimi-code/sessions/wd_<slug>_<hash>/session_<uuid>/``
(``state.json``, ``agents/main/wire.jsonl``), read by the plugin's own
reader (``kimi_code_reader.py``): the app's reader predates the format Kimi
Code 2.7 writes, so the plugin reads both. One session converts to the app's
rows by the app's own conversion.
Read (``reads``): its sessions are in the scan, search, the dashboard and
the recap, with the files they created and edited and the short session. No
token reader (no figure, never zero) and no plug-in side: Orbit is not
installed inside it.

**Started** (``starts``): the launcher opens ``kimi`` bare in the folder, its
interactive screen with nothing typed (``kimi --help`` 2.7.2: the interactive
screen takes no first message; ``-p`` is the one-shot run). No session of
another agent is continued in it. Its desktop app (Kimi Code.app, scheme
``kimi-code``) has no documented link that opens a folder, so it is not a
place to start in.

**Its own sessions reopen** (``resume``): ``kimi --session <id>``, nothing
typed (2.7.2: "-S, --session [id]  Resume a session. With ID: resume that
session."). The id is the reader's: ``state.json``'s ``id``, the session
folder's own name (``session_<uuid>``). Kimi looks the id up among the
sessions of the folder it runs in and refuses one "created under a
different directory", so it is opened in the session's own folder
(``dashboard/start.py``).
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import AgentAdapter, StartShape

READER = "orbital_plugin.core.agents.kimi_code_reader"


class KimiCode(AgentAdapter):
    slug = "kimi-code"
    name = "Kimi Code"
    manifest_file = "kimi-code.yaml"
    reader_module = READER
    converts = True
    # ``kimi``: the interactive screen, nothing typed.
    start = StartShape(interactive=())
    # ``kimi --session <session id>``: one of its own sessions reopened.
    resume = ("--session", "{session}")

    def write_times(self, session_path: str) -> list[tuple[str, str]]:
        try:
            return self.reader().write_times(session_path)
        except OSError:
            return []

    def actions_after_last_words(self, transcript_path: str) -> list[dict] | None:
        from orbital_plugin.core.agents import own_reader
        try:
            return own_reader.actions_after_last_words(self.reader().steps(transcript_path))
        except OSError:
            return None

    def session_items(self, path: str, folder: str | None = None) -> list | None:
        from orbital_plugin.core.agents import own_reader
        reader = self.reader()
        return own_reader.items(reader.steps(path), folder or reader.folder(path))


ADAPTER = KimiCode()
