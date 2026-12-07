# SPDX-License-Identifier: GPL-3.0-or-later
"""WorkBuddy (Tencent's desktop agent, ``WorkBuddy.app``): read, and started
only by opening its app (``app_only``); not plugged into.

Sessions: ``~/.workbuddy/projects/<folder slug>/<id>.jsonl`` with their
sub-agents' files and WorkBuddy's index ``workbuddy.db``, read by the
plugin's own reader (``workbuddy_reader.py``, from agentsview's parser);
the app has no reader for it. One session converts to the app's rows by the
app's own conversion. Read (``reads``): its sessions are in the scan,
search, the dashboard and the recap, with the files they created and
edited, the short session and a token figure (``tokens``: what each reply
recorded). Deleted sessions and background automation runs are not listed
(the reader's docstring says how they are told apart). No plug-in side.

``com.tencent.workbuddy.mac`` 5.12.0, an Electron app with no command line
on the path. Found when the app is (``find_app``) or its store has
sessions. No way to open it at a folder, read in its bundle (2026-11-26,
not run): its ``workbuddy://task`` link is refused without a prompt
(``missing-required`` in its intent parser), and with one it fills the
message and never sends it (its ``cwd`` was honoured on the owner's Mac
only for a folder linked to a WorkBuddy group, evidence/workbuddy-live); a
folder handed to it (``open -a``) is queued as "open folder via main
window" and dropped, the window only shown. So the launcher's line opens
the app itself (``open -a``), nothing handed to it, and says so. Reading
changes none of that.

**Its own sessions do not reopen from here** (``app_sessions`` off). Its
bundle (5.12.0, read 2026-11-30, nothing opened) has a
``workbuddy://chat/<session id>`` link: the app itself opens a conversation
with it from its tray and its task notifications (``handleOpenUrl``). That
it opens one when sent from outside was not tried, so nothing offers it.
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import DesktopOnly

READER = "orbital_plugin.core.agents.workbuddy_reader"


class WorkBuddyTokens:
    """The token reader (``base.TokenReader``); the reader loads only when a
    figure is read."""

    def files(self, home: str) -> list[tuple[str, str | None]]:
        from orbital_plugin.core.agents import workbuddy_reader
        return workbuddy_reader.token_files(home)

    def read(self, path: str) -> dict:
        from orbital_plugin.core.agents import workbuddy_reader
        return workbuddy_reader.read_tokens(path)

    def file_fields(self, parent: str | None) -> dict:
        return {"parent": parent}

    def rollup(self, files: dict[str, dict]) -> dict[str, int | None]:
        from orbital_plugin.core.agents import workbuddy_reader
        return workbuddy_reader.rollup_tokens(files)


TOKENS = WorkBuddyTokens()


class WorkBuddy(DesktopOnly):
    slug = "workbuddy"
    name = "WorkBuddy"
    bundle = "WorkBuddy.app"
    bundle_id = "com.tencent.workbuddy.mac"
    executable = "Contents/MacOS/Electron"
    app_only = True
    reader_module = READER
    converts = True
    own_folders = (".workbuddy",)
    session_store = ".workbuddy/projects"

    @property
    def tokens(self) -> WorkBuddyTokens:
        return TOKENS

    def _steps(self, path: str):
        return self.reader().steps(path)

    def write_times(self, session_path: str) -> list[tuple[str, str]]:
        try:
            return self.reader().write_times(session_path)
        except OSError:
            return []

    def actions_after_last_words(self, transcript_path: str) -> list[dict] | None:
        from orbital_plugin.core.agents import own_reader
        try:
            return own_reader.actions_after_last_words(
                [s for s in self._steps(transcript_path) if s.kind != own_reader.END])
        except OSError:
            return None

    def final_message(self, transcript_path: str, reply: str) -> tuple[int, int | None] | None:
        """Its file keeps messages and tool calls in order, so as Claude
        Code: the words after the turn's last tool call. A person's message
        begins a turn."""
        from orbital_plugin.core.agents import own_reader
        from orbital_plugin.core.agents.base import CALLED, SAID, final_in
        try:
            steps = self._steps(transcript_path)
        except OSError:
            return None
        turns: list[list] = [[]]
        for s in steps:
            if s.kind == own_reader.USER:
                turns.append([])
            elif s.kind == own_reader.SAY:
                turns[-1].append((SAID, s.text))
            elif s.kind == own_reader.TOOL:
                turns[-1].append((CALLED, None))
        return final_in(reply, reversed([t for t in turns if t]))

    def session_items(self, path: str, folder: str | None = None) -> list | None:
        from orbital_plugin.core.agents import own_reader
        return own_reader.items(self._steps(path), folder or self.reader().folder(path))

    def transcript_chunks(self, session_path: str):
        from orbital_plugin.core.agents.base import file_chunks
        return file_chunks([session_path, *self.reader().subagent_files(session_path)])


ADAPTER = WorkBuddy()
