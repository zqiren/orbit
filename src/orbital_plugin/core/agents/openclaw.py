# SPDX-License-Identifier: GPL-3.0-or-later
"""OpenClaw (``openclaw``): found and started; not read or plugged into.

No app manifest: the command is this module's. Found when ``openclaw`` is
(``find_program``). **Started** (``starts``): the launcher opens ``openclaw
tui`` in the folder: bare ``openclaw`` only prints its help, and its
interactive screen is the ``tui`` command ("Open a terminal UI connected to
the Gateway", ``openclaw tui --help``, 2026.1.29). What that screen is, as
its help says: a client of OpenClaw's own Gateway, on its session ``main``
unless another is named, where OpenClaw's agent works in its own workspace.
So it is not a new session in that folder: the terminal opens there, and
nothing is typed. A Gateway that is not running is OpenClaw's to report.
No reader, no plug-in side, no session of another agent continued in it
(``receives`` is off).
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import CommandLine, StartShape


class OpenClaw(CommandLine):
    slug = "openclaw"
    name = "OpenClaw"
    command = "openclaw"
    # ``openclaw tui``: the terminal UI, nothing typed (no ``--message``).
    start = StartShape(interactive=("tui",))


ADAPTER = OpenClaw()
