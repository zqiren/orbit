# SPDX-License-Identifier: GPL-3.0-or-later
"""Agents Orbit only finds on this machine: the app has a manifest for each
(``agent_os/agents/manifests/``) and no session reader, so they are known
and found (``installed``: the manifest's command on the PATH, its
``auto_detect`` paths, a desktop app) and nothing more. No reader, no start
command, no plug-in side: every level is off because the pieces are not
there, not by a switch.

One adapter per manifest, all in this one module because each is only its
identity; an agent that gains a reader, a start or a plug-in side moves to
a module of its own, like ``pi.py``, ``cursor.py``, ``cline.py``,
``codebuddy.py``, ``gemini_cli.py`` and ``copilot_cli.py``. The three left
are not installed on the machine this was built on, so their interactive
commands were never read from their own ``--help``. The app's ``built_in``
manifest is its own assistant, not an agent on this machine, and is left
out.
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import AgentAdapter


def _found_only(slug: str, name: str, manifest_file: str) -> AgentAdapter:
    cls = type("FoundOnly", (AgentAdapter,), {"slug": slug, "name": name,
                                              "manifest_file": manifest_file})
    return cls()


# (slug, name, manifest), the slugs and names the app's manifests give.
ADAPTERS = tuple(_found_only(*row) for row in (
    ("goose", "Goose", "goose.yaml"),
    ("aider", "Aider", "aider.yaml"),
    ("continue-cli", "Continue CLI", "continue-cli.yaml"),
))
