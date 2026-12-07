# SPDX-License-Identifier: GPL-3.0-or-later
"""CodeBuddy Code (Tencent's ``codebuddy`` command line): found and started;
not read or plugged into.

Found by the app's manifest (``codebuddy.yaml``: the command ``codebuddy``).
**Started** (``starts``): the launcher opens ``codebuddy`` bare in the
folder, its interactive screen with nothing typed (``codebuddy --help``
2.99.0: "starts an interactive session by default, use -p/--print for
non-interactive output"). No reader (its JSONL store, evidence/agent-
capabilities), no hooks installed (it accepts Claude Code plugin packages,
never tried), and no session of another agent continued in it
(``receives`` is off). The CodeBuddy CN desktop editor is an agent of its
own (``codebuddy_cn.py``).
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import AgentAdapter, StartShape


class CodeBuddy(AgentAdapter):
    slug = "codebuddy"
    name = "CodeBuddy"
    manifest_file = "codebuddy.yaml"
    # ``codebuddy``: the interactive screen, nothing typed.
    start = StartShape(interactive=())


ADAPTER = CodeBuddy()
