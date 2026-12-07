# SPDX-License-Identifier: GPL-3.0-or-later
"""OpenCode (``opencode``): read and started; not plugged into.

No app manifest: the command is this module's. Found when ``opencode`` is
(``find_program``) or its store has sessions.

**Read** (``reads``): ``~/.local/share/opencode`` (``$XDG_DATA_HOME`` for
the real home): ``opencode.db`` and the release channels'
``opencode-<channel>.db``, in the 2.x tables (``session_v2``,
``session_message``) and the 1.x ones, and the oldest one-file-per-message
``storage/``, all read by the family reader (``opencode_reader.py``, derived
from agentsview's parsers). Its sessions are in the scan, search, the
dashboard and the recap, with the files they wrote and edited, a token
figure, the session page's conversation and the short session. Kilo Code
keeps the same store (``kilo_code.py``): this module's ``FamilyAdapter`` is
both agents' reading side, given each one's ``Store``.

**Started** (``starts``): the launcher opens ``opencode`` in the folder, its
terminal screen (``opencode --help`` 2.3.2: ``opencode <subcommand> [flags]
[<directory>]``, the screen by default; it talks to OpenCode's own
background service, which it starts itself when none runs), bare with
nothing typed or with a typed task as its first message (``--prompt``,
``takes_message``). No plug-in side, and no session of another agent
continued in it (``receives`` is off).

**Its own sessions reopen** (``resume``): ``opencode -s <session id>``,
nothing typed: run on 2026-11-30 against OpenCode 2.3.2, it reopened the
session with its history (docs/evidence/send-probe/REPORT.md §2,
docs/evidence/agents-cli-live-2/opencode-kilo-cline.md §4). Only a session
of the store's own database: one of a release channel's file belongs to
another build, and one only in the oldest ``storage/`` was never tried.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from orbital_plugin.core.agents.base import CommandLine, Launch, StartShape


@dataclass(frozen=True)
class Store:
    """Where one agent of OpenCode's family keeps its sessions: ``folder``
    under the data home (``~/.local/share``), its database ``db``, and
    whether the release channels' databases beside it count."""
    agent: str
    name: str
    folder: str
    db: str
    channels: bool = False


READER = "orbital_plugin.core.agents.opencode_reader"


class FamilyTokens:
    """One figure per session: what each of its replies records (input,
    output with reasoning, cache read and written), its sub-agents' added."""

    def __init__(self, adapter):
        self._adapter = adapter

    def files(self, home: str) -> list[tuple[str, str | None]]:
        return [(p, None) for p in self._adapter.reader().session_files(home)]

    def read(self, path: str) -> dict:
        return {"tokens": self._adapter.reader().tokens(path)}

    def file_fields(self, parent: str | None) -> dict:
        return {}

    def rollup(self, files: dict[str, dict]) -> dict[str, int | None]:
        return {p: e.get("tokens") for p, e in files.items()}


class FamilyAdapter(CommandLine):
    """The reading side of an agent that keeps OpenCode's store, and which
    of its sessions its own ``resume`` reopens. A subclass gives ``store``
    and its ``resume``."""
    store: Store
    reader_module = READER
    converts = True

    def reader(self):
        from orbital_plugin.core.agents import opencode_reader
        return opencode_reader.source(self.store)

    @property
    def tokens(self):
        return FamilyTokens(self)

    def interactive_command(self, prompt: str | None = None):
        """``<command> --prompt <task>``, as proven; a task that starts with
        ``-`` goes as ``--prompt=<task>``, since its parser (yargs, named in
        its binary) reads a value after ``--prompt`` that starts with ``-``
        as a flag of its own (yargs-parser's rule; this form was not run)."""
        if prompt and prompt.startswith("-") and self.start.interactive[-1:] == ("{prompt}",):
            flag = self.start.interactive[-2]
            return Launch((self.command, *self.start.interactive[:-2], f"{flag}={prompt}"))
        return super().interactive_command(prompt)

    def reopen_id(self, native_id, path):
        """The session's id, for a session of the store's own database."""
        sid = super().reopen_id(native_id, path)
        if sid is None or not isinstance(path, str):
            return None
        from orbital_plugin.core.agents import row_files
        got = row_files.stub_row(path)
        if got is None or got[1] != sid or os.path.basename(got[0]) != self.store.db:
            return None
        return sid

    def write_times(self, session_path: str) -> list[tuple[str, str]]:
        try:
            return self.reader().write_times(session_path)
        except OSError:
            return []

    def actions_after_last_words(self, transcript_path: str) -> list[dict] | None:
        from orbital_plugin.core.agents import own_reader
        return own_reader.actions_after_last_words(
            [s for s in self.reader().steps(transcript_path) if s.kind != own_reader.END])

    def session_items(self, path: str, folder: str | None = None) -> list | None:
        from orbital_plugin.core.agents import own_reader
        reader = self.reader()
        return own_reader.items(reader.steps(path), folder or reader.folder(path))


class OpenCode(FamilyAdapter):
    slug = "opencode"
    name = "OpenCode"
    command = "opencode"
    store = Store(agent="opencode", name="OpenCode", folder="opencode", db="opencode.db",
                  channels=True)
    # ``opencode --prompt "<task>"``: its terminal screen with the task sent as
    # the first message; bare with nothing typed. A bare argument would be
    # read as a folder. Proven 2026-11-30 on OpenCode 2.3.2
    # (docs/evidence/send-probe/REPORT.md §1, §3).
    start = StartShape(interactive=("--prompt", "{prompt}"))
    # ``opencode -s <session id>``: one of its own sessions reopened, nothing
    # typed (run 2026-11-30, docs/evidence/send-probe/REPORT.md §2).
    resume = ("-s", "{session}")


ADAPTER = OpenCode()
