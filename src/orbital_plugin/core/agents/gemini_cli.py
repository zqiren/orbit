# SPDX-License-Identifier: GPL-3.0-or-later
"""Gemini CLI (Google's ``gemini``): found and started; not read or plugged
into.

Found by the app's manifest (``gemini-cli.yaml``: the command ``gemini``).
**Started** (``starts``): the launcher opens ``gemini`` bare in the folder,
its interactive screen with nothing typed (``gemini --help`` 0.25.2:
"Launch an interactive CLI, use -p/--prompt for non-interactive mode"; a
positional prompt would be a one-shot run, so none is given). No reader, no
hooks installed, no session of another agent continued in it
(``receives`` is off).
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import AgentAdapter, StartShape


class GeminiCli(AgentAdapter):
    slug = "gemini-cli"
    name = "Gemini CLI"
    manifest_file = "gemini-cli.yaml"
    # ``gemini``: the interactive screen, nothing typed.
    start = StartShape(interactive=())


ADAPTER = GeminiCli()
