# SPDX-License-Identifier: GPL-3.0-or-later
"""The agents the plugin knows, one adapter each (``base.AgentAdapter``),
and what Orbit does with each, in three levels (docs/architecture.md §17):

* **read** (``readable``): its past sessions are scanned into search, the
  dashboard, the recap and continue;
* **start** (``startable``): Orbit can start a session in it (the
  launcher's picker, the dashboard's start box: its own interactive screen
  opened in the folder, or its desktop app on the folder; dispatch also
  needs a headless command). A session is continued in it only where Orbit
  lands it there or is plugged into it (``receives``, ``receiving``);
* **plug in** (``pluggable``): Orbit can install its hooks, tool server and
  skills into it.

Each adapter decides its own levels, from the pieces it has, in its own
module; ``found(home)`` is the known agents present on this machine.

Everything that differs between agents lives in these modules; the rest of
the plugin asks this registry for the level it means and never names an
agent or branches on one (``tests/test_agents.py`` holds it to that). To add
an agent, add one module with an adapter and list it in ``_MODULES``.

Cheap to import: the adapters are plain classes, and the app's readers, the
manifests (yaml) and the token code load only when a method needs them.
"""

from __future__ import annotations

import importlib
import re

from orbital_plugin.core.agents.base import (  # noqa: F401  (the seam's public names)
    APP_AT_FOLDER, APP_ONLY, CAPABILITIES, DEFAULT_PERMISSION, PERMISSIONS, AgentAdapter, InstallShape,
    Launch, NotSent, StartShape, TokenReader,
)
from orbital_plugin.core.agents.hooks import (  # noqa: F401
    KINDS, NOTHING, PROMPT, RECORD_BY_REPLY, RECORD_BY_TOOLS, ROUND_END, SESSION_START, AddContext,
    BlockStop, DoNothing, HookDialect, HookEvent, HookOutput, Notice,
)

# Every adapter module, in a fixed order: the app's reader order
# (sources/__init__.py), the agents read by the plugin's own readers only,
# the other agents with an app manifest, the command lines the app has no
# manifest for, then the agents that are only a desktop app here. A module
# gives one ``ADAPTER`` or several (``ADAPTERS``).
_MODULES = ("claude_code", "codex", "pi", "kimi_code", "minimax_code", "cursor", "antigravity",
            "dsh", "cline", "codebuddy", "gemini_cli", "copilot_cli", "found_only",
            "opencode", "kilo_code", "openclaw", "hermes", "doubao",
            "codebuddy_cn", "workbuddy", "qwenwork", "doubao_work", "grok_bot")


def _load(module: str) -> tuple[AgentAdapter, ...]:
    m = importlib.import_module(f"{__name__}.{module}")
    return tuple(getattr(m, "ADAPTERS", None) or (m.ADAPTER,))


ALL: tuple[AgentAdapter, ...] = tuple(a for m in _MODULES for a in _load(m))
_BY_SLUG = {a.slug: a for a in ALL}

assert len(_BY_SLUG) == len(ALL), "two adapters share a slug"


def get(slug: str) -> AgentAdapter | None:
    """The adapter for ``slug`` (the app's spelling), or None."""
    return _BY_SLUG.get(slug)


def known() -> tuple[AgentAdapter, ...]:
    """Every adapter, in the fixed order."""
    return ALL


def readable() -> tuple[AgentAdapter, ...]:
    """The agents whose past sessions are read."""
    return tuple(a for a in ALL if a.reads)


def startable() -> tuple[AgentAdapter, ...]:
    """The agents Orbit can start a session in."""
    return tuple(a for a in ALL if a.starts)


def receiving() -> tuple[AgentAdapter, ...]:
    """The agents a session can be continued in ("Continue in")."""
    return tuple(a for a in ALL if a.receives)


def receiving_slugs() -> tuple[str, ...]:
    return tuple(a.slug for a in receiving())


def pluggable() -> tuple[AgentAdapter, ...]:
    """The agents Orbit can be installed inside."""
    return tuple(a for a in ALL if a.plugs)


def known_slugs() -> tuple[str, ...]:
    return tuple(a.slug for a in ALL)


def readable_slugs() -> tuple[str, ...]:
    return tuple(a.slug for a in readable())


def startable_slugs() -> tuple[str, ...]:
    return tuple(a.slug for a in startable())


def pluggable_slugs() -> tuple[str, ...]:
    return tuple(a.slug for a in pluggable())


def found(home: str | None = None) -> tuple[AgentAdapter, ...]:
    """The known agents present on this machine (``AgentAdapter.installed``:
    a session store with files, or the command found). ``home``: the home
    whose stores are looked at (default: the plugin's, ``paths.home``)."""
    if home is None:
        from orbital_plugin.core import paths
        home = paths.home()
    return tuple(a for a in ALL if a.installed(home))


def name_of(slug: str) -> str:
    """The product name for ``slug``, or the slug itself for an unknown one."""
    a = _BY_SLUG.get(slug)
    return a.name if a is not None else slug


def for_hook(slug: str) -> HookDialect | None:
    """The hook dialect of ``slug`` when Orbit plugs into it, or None (an
    agent with no hooks, or an unknown one). What ``orbital hook`` imports
    first."""
    a = _BY_SLUG.get(slug)
    return a.dialect if a is not None and a.plugs else None


# --------------------------------------------------------------------------
# An agent by the name a person or the agent itself gives
# --------------------------------------------------------------------------

# Words a name may end with that do not tell agents apart ("Codex CLI").
_TAIL_WORDS = ("cli", "code", "app", "desktop")


def _norm(text: str) -> str:
    return "-".join(w for w in re.split(r"[\s_\-./]+", (text or "").strip().lower()) if w)


def _untailed(key: str) -> str:
    words = key.split("-")
    while len(words) > 1 and words[-1] in _TAIL_WORDS:
        words.pop()
    return "-".join(words)


def match(name: str) -> AgentAdapter | None:
    """The known agent ``name`` means, read leniently: any case, spaces,
    hyphens or underscores, the slug, the product name, the command, with or
    without a trailing "CLI" or "Code" ("Claude Code", "claude",
    "claude-code", "Codex CLI"); failing those, the first word alone when
    exactly one agent starts with it. None: no agent, or more than one."""
    key = _norm(name)
    if not key:
        return None
    if key in _BY_SLUG:
        return _BY_SLUG[key]

    def keys(a: AgentAdapter) -> set[str]:
        out = {a.slug, _norm(a.name)}
        return out | {_untailed(k) for k in out}

    for want in (key, _untailed(key)):
        hits = [a for a in ALL if want in keys(a)]
        if len(hits) == 1:
            return hits[0]
    # The command is in the manifest (yaml): read only when the names failed.
    hits = [a for a in ALL if a.command and _norm(a.command) == key]
    if len(hits) == 1:
        return hits[0]
    first = key.split("-")[0]
    hits = [a for a in ALL if first in {k.split("-")[0] for k in keys(a)}]
    return hits[0] if len(hits) == 1 else None
