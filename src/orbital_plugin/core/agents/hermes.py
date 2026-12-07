# SPDX-License-Identifier: GPL-3.0-or-later
"""Hermes Agent (Nous Research, ``hermes``): read and started; not plugged
into.

Sessions: ``~/.hermes/state.db`` (and each profile's), read by the plugin's
own reader (``hermes_reader.py``, from agentsview's parser, with the folder
it leaves out); the app has no reader for it. One session converts to the
app's rows by the app's own conversion. Read (``reads``): its sessions are
in the scan, search, the dashboard and the recap, with the files they
created and edited, the short session and a token figure (``tokens``: the
totals Hermes keeps per session). Sub-agents' and scheduled runs' sessions
are not listed (the reader's docstring says how they are told apart); a
messaging app's session is listed with no folder.

No app manifest: the command is this module's. Found when ``hermes`` is
(``find_program``; its installer puts a launcher in ``~/.local/bin``) or its
database has sessions. **Started** (``starts``): the launcher opens
``hermes`` bare in the folder, its interactive chat with nothing typed:
with no subcommand, ``hermes`` goes to chat (``hermes_cli/main.py``
``main``: "No subcommand ... → chat"; its README: "hermes  # Interactive
CLI — start a conversation"). Read from its source, not its ``--help``: on
the machine this was built on the launcher it installed
(``~/.hermes/hermes-agent/.hermes/bin/hermes``, written 2026-11-23 11:55)
runs a Python inside a scratch folder of an earlier test that no longer
exists, so ``hermes`` does not start there at all until it is reinstalled;
that is Hermes's to report in the terminal. No plug-in side, no session of
another agent continued in it (``receives`` is off).

**Its own sessions reopen** (``resume``): ``hermes --resume <session id>``,
nothing typed (its parser, ``hermes_cli/_parser.py``: "--resume, -r SESSION
Resume a previous session by ID or title"; its own session picker
relaunches itself with ``["--resume", <id>]``, ``hermes_cli/sessions_cmd.py``).
Read from its source, never run here (it does not start on this machine).
It changes into the session's recorded folder itself; a session with no
folder (a messaging app's) is not offered for reopening.
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import CommandLine

READER = "orbital_plugin.core.agents.hermes_reader"


class HermesTokens:
    """The token reader (``base.TokenReader``): one figure per session, the
    totals Hermes keeps on its row; the reader loads only when one is read."""

    def files(self, home: str) -> list[tuple[str, str | None]]:
        from orbital_plugin.core.agents import hermes_reader
        return [(p, None) for p in hermes_reader.SOURCE.session_files(home)]

    def read(self, path: str) -> dict:
        from orbital_plugin.core.agents import hermes_reader
        return {"tokens": hermes_reader.SOURCE.tokens(path)}

    def file_fields(self, parent: str | None) -> dict:
        return {}

    def rollup(self, files: dict[str, dict]) -> dict[str, int | None]:
        return {p: e.get("tokens") for p, e in files.items()}


TOKENS = HermesTokens()


class Hermes(CommandLine):
    slug = "hermes"
    name = "Hermes Agent"
    command = "hermes"
    reader_module = READER
    converts = True
    own_folders = (".hermes",)
    # ``hermes --resume <session id>``: one of its own sessions reopened.
    resume = ("--resume", "{session}")

    @property
    def tokens(self) -> HermesTokens:
        return TOKENS

    def reopen_id(self, native_id, path):
        """The session's id, for a session with a folder (a messaging app's
        has none to reopen in)."""
        sid = super().reopen_id(native_id, path)
        if sid is None or not isinstance(path, str) or not self.reader().folder(path):
            return None
        return sid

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

    def session_items(self, path: str, folder: str | None = None) -> list | None:
        from orbital_plugin.core.agents import own_reader
        return own_reader.items(self._steps(path), folder or self.reader().folder(path))


ADAPTER = Hermes()
