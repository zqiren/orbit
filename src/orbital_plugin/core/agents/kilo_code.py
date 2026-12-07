# SPDX-License-Identifier: GPL-3.0-or-later
"""Kilo Code (``kilo``, also installed as ``kilocode``): read and started;
not plugged into.

No app manifest: the command is this module's. Found when ``kilo`` or
``kilocode`` is (``find_program``) or its store has sessions.

**Read** (``reads``): ``~/.local/share/kilo/kilo.db`` (``$XDG_DATA_HOME`` for
the real home), OpenCode's store in its 1.x tables (``session``,
``message``, ``part``; Kilo Code 7.8), read by OpenCode's family reader
(``opencode.py``'s ``FamilyAdapter``, ``opencode_reader.py``). This module
only says where the store is. The files a step changed are in its "patch"
parts as well as its write and edit tools.

**Started** (``starts``): the launcher opens ``kilo`` in the folder, its
terminal screen (``kilo --help`` 7.8.32: ``kilo [project]  start kilo tui
[default]``), bare with nothing typed or with a typed task as its first
message (``--prompt``, ``takes_message``). No plug-in side, and no session
of another agent continued in it (``receives`` is off).

**Its own sessions reopen** (``resume``): ``kilo -s <session id>``, nothing
typed: run on 2026-11-30 against Kilo Code 7.8.x, it reopened the session
with its history (docs/evidence/send-probe/REPORT.md §2,
docs/evidence/agents-cli-live-2/opencode-kilo-cline.md §4).
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import StartShape
from orbital_plugin.core.agents.opencode import FamilyAdapter, Store


class KiloCode(FamilyAdapter):
    slug = "kilo-code"
    name = "Kilo Code"
    command = "kilo"
    aliases = ("kilocode",)
    store = Store(agent="kilo-code", name="Kilo Code", folder="kilo", db="kilo.db")
    # ``kilo --prompt "<task>"``: its terminal screen with the task sent as the
    # first message; bare with nothing typed. Proven 2026-11-30 on Kilo Code
    # 7.8.32 (docs/evidence/send-probe/REPORT.md §1, §3).
    start = StartShape(interactive=("--prompt", "{prompt}"))
    # ``kilo -s <session id>``: one of its own sessions reopened, nothing
    # typed (run 2026-11-30, docs/evidence/send-probe/REPORT.md §2).
    resume = ("-s", "{session}")


ADAPTER = KiloCode()
