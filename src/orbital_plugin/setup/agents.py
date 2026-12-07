# SPDX-License-Identifier: GPL-3.0-or-later
"""The agents setup can offer: the ones Orbit reads (``core/agents``
``readable``) that are on this machine.

On this machine means it has conversations in its store or its command is
found (``AgentAdapter.installed``: the PATH, the app manifest's
``auto_detect`` paths, a desktop app that carries the CLI). The plugin does
not run agents, so there is no sign-in check. The slugs are the app's
spelling, the one ``sub_agents_hidden`` holds.
"""

from __future__ import annotations

from orbital_plugin.core import agents, paths


def detect(home: str | None = None) -> list[dict]:
    """``[{slug, name, installed}]`` for every agent Orbit reads, in the
    registry's fixed order."""
    home = home or paths.home()
    return [{"slug": a.slug, "name": a.name, "installed": a.installed(home)}
            for a in agents.readable()]


def merged_hidden(before: list[str], shown: list[str], unticked: list[str]) -> list[str]:
    """The new ``sub_agents_hidden``: what was hidden for agents setup does
    not show keeps its state; of the agents it shows, the unticked ones
    (the app's wizard, ``handleAgentsContinue``). Sorted, as the app's PUT
    stores it."""
    shown_set = set(shown)
    kept = [h for h in before if h not in shown_set]
    return sorted(set(kept) | {s for s in unticked if s in shown_set})
