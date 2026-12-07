# SPDX-License-Identifier: GPL-3.0-or-later
"""GitHub Copilot CLI (``copilot``): found and started; not read or plugged
into.

Found by the app's manifest (``copilot-cli.yaml``: the command ``copilot``).
**Started** (``starts``): the launcher opens ``copilot`` bare in the folder,
its interactive session with nothing typed (``copilot --help`` 1.0.114:
"Start an interactive session to chat with Copilot, or use -p/--prompt for
non-interactive scripting"). No reader, no hooks installed, no session of
another agent continued in it (``receives`` is off).
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import AgentAdapter, StartShape


class CopilotCli(AgentAdapter):
    slug = "copilot-cli"
    name = "GitHub Copilot CLI"
    manifest_file = "copilot-cli.yaml"
    # ``copilot``: the interactive session, nothing typed.
    start = StartShape(interactive=())


ADAPTER = CopilotCli()
