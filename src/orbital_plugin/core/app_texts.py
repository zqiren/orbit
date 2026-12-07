# SPDX-License-Identifier: GPL-3.0-or-later
"""Texts and small functions from the Orbital app, copied as they are.

They live in app modules the plugin cannot import: ``agent/loop.py`` and
``daemon_v2/agent_manager.py`` import the whole agent loop, and
``daemon_v2/dispatch_tools.py`` imports the daemon's MCP server. Everything
below is the app's code at the commit in ``vendor/MANIFEST.json``, copied
character for character, comments aside. ``tools/sync_from_app.py --check``
compares every definition here with the app's (by syntax tree; nothing from
the app is imported) and fails on any difference, or on a definition here
that is not in its ``APP_TEXTS`` list, so drift is caught at the next
re-sync.

Never edit these to change behaviour, and never retype them elsewhere:
import them from here. Plugin-only code goes in other modules.

How the plugin uses them (the app's notes, for the builders):

* Record: ``build_worker_memory_record_text(changed, goals_missing=...)`` is
  the ``[Orbital memory]`` text the end-of-round hook blocks the stop with;
  ``changed`` comes from ``worker_turn_changed_files(rows, workspace)``, and
  the agent adapter's ``last_round_files`` supplies the paths
  (``core/agents/base.py`` ``round_changes``).
* Dispatch: ``SERVER_NAME``, ``TOOL_NAME``, ``tool_description(ctx)`` and the
  three parameter texts are the tool's schema; ``seat_note(ctx)`` the line a
  session is told when other agents can be handed work.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from agent_os.agent.project_paths import ProjectPaths
from agent_os.utils.text_io import read_text_lenient


# --------------------------------------------------------------------------
# The round-end record step: the record text and its shape rules, the goals
# draft, and which written paths count (agent/loop.py at the commit).
# --------------------------------------------------------------------------

_MEMORY_FILE_NAMES = ("PROJECT_STATE.md", "DECISIONS.md", "LESSONS.md", "INDEX.md")

MEMORY_SHAPE_RULES = (
    "How to write an entry: one `- ` bullet line that stands on its own, grouped\n"
    "under `## ` topic headings. A decision is what was chosen and why, in one\n"
    "sentence; a lesson is the rule itself; a state line is what is true now.\n"
    "Detail goes on indented lines under the bullet, only when needed. Never write\n"
    "or edit the <!--format--> header or the hidden <!--mem--> id comments; the\n"
    "system stamps those. When a new decision or lesson replaces an old one, keep\n"
    "the old entry as it is and add one indented line under the new one:\n"
    "supersedes: <the old bullet line, word for word>\n"
    "The old one then moves to the archive. To revise\n"
    "orbital/instructions/project_goals.md, replace its paragraph and add one line\n"
    "under it: supersedes: <its old first line>\n"
)

_GOALS_REL = "orbital/instructions/project_goals.md"

_GOALS_DRAFT_TEXT = (
    "This project has no goals yet. First, draft " + _GOALS_REL + " from the\n"
    "folder and this conversation: what the project is for, what done looks like\n"
    "if visible, how the user works (language, preferences seen). One paragraph\n"
    "plus `- ` bullets, under a heading that says it is a first draft. Write the\n"
    "goals and PROJECT_STATE.md, headings included, in the language the user\n"
    "writes in. The goals describe the user's\n"
    "project, never Orbital's or your own operating rules (background jobs,\n"
    "dispatch, seat rules). Do this even if nothing else in this run is worth\n"
    "recording. Then record state against it.\n"
)


def project_goals_missing(workspace: str) -> bool:
    """Spec 167: the project has no goals to work against — the goals file is
    missing or blank (the prompt's own test). False without a workspace."""
    if not workspace:
        return False
    text = read_text_lenient(ProjectPaths(workspace).project_goals)
    return text is None or not text.strip()

_WORKER_MEMORY_RECORD_TEXT = (
    "[Orbital memory] Your last turn is ending. Decide whether anything durable\n"
    "happened in it. Files this turn changed: {files}\n"
    "{goals}"
    "If so, update orbital/PROJECT_STATE.md so the next session starts from what is\n"
    "true after your work: overwrite stale lines in place, one fact per line, no\n"
    "dated history. Add an entry to orbital/DECISIONS.md or orbital/LESSONS.md only\n"
    "if this turn settled a decision or taught a non-obvious lesson.\n"
    + MEMORY_SHAPE_RULES.replace("{", "{{").replace("}", "}}") +
    "Edit only those files and write only what you already know,\n"
    "then stop without further reply.\n"
    "If nothing durable happened, reply exactly: nothing to record"
)


def classify_written_path(workspace: str, path) -> str | None:
    """``"memory"`` for one of the four Layer-1 files, ``"workspace"`` for a
    file outside ``orbital/``, None for anything else (other orbital/ files,
    empty or non-string paths). Relative paths resolve against the workspace
    the way the edit/write tools resolve them."""
    if not workspace or not isinstance(path, str) or not path.strip():
        return None
    raw = path.strip()
    full = raw if os.path.isabs(raw) else os.path.join(workspace, raw)
    full = os.path.normpath(full)
    orbital = os.path.normpath(os.path.join(workspace, "orbital"))
    if os.path.dirname(full) == orbital and os.path.basename(full) in _MEMORY_FILE_NAMES:
        return "memory"
    if full == orbital or full.startswith(orbital + os.sep):
        return None
    return "workspace"


def build_worker_memory_record_text(changed_files: list[str], *,
                                    goals_missing: bool = False) -> str:
    """The pinned direct-chat worker's variant of the record row (spec 112
    A6): sent as the worker's next turn on its resumed session.
    ``goals_missing`` (spec 167): the project has no goals yet, so the turn
    drafts them first."""
    return _WORKER_MEMORY_RECORD_TEXT.format(
        files=", ".join(changed_files) if changed_files else "none",
        goals=_GOALS_DRAFT_TEXT if goals_missing else "")


# --------------------------------------------------------------------------
# Which files a round changed, from its tool calls in the app's row shape
# ({"name", "arguments"}) (daemon_v2/agent_manager.py at the commit).
# --------------------------------------------------------------------------

_WORKER_FILE_TOOL_HINTS = ("edit", "write", "patch", "filechange", "create_file", "save_file")


def _worker_tool_paths(name: str, arguments) -> list[str]:
    """Paths an edit-like worker tool call targeted, across transport shapes."""
    lowered = (name or "").lower()
    if not any(h in lowered for h in _WORKER_FILE_TOOL_HINTS):
        return []
    if not isinstance(arguments, dict):
        return []
    paths: list[str] = []
    for key in ("file_path", "filePath", "path", "notebook_path"):
        value = arguments.get(key)
        if isinstance(value, str) and value.strip():
            paths.append(value.strip())
    changes = arguments.get("changes")
    if isinstance(changes, list):
        for c in changes:
            if isinstance(c, dict) and isinstance(c.get("path"), str) and c["path"].strip():
                paths.append(c["path"].strip())
    return paths


def worker_turn_changed_files(tool_rows: list[dict], workspace: str) -> tuple[list[str], bool]:
    """``(changed workspace files, wrote a memory file)`` for one worker turn,
    from the transcript's tool rows (``name`` + ``arguments``; ``tool_name``
    accepted too). Paths are shown relative to the workspace; duplicates
    collapse; anything under orbital/ is never listed."""
    changed: list[str] = []
    wrote_memory = False
    for row in tool_rows or []:
        if not isinstance(row, dict):
            continue
        name = row.get("name") or row.get("tool_name") or ""
        for path in _worker_tool_paths(name, row.get("arguments")):
            kind = classify_written_path(workspace, path)
            if kind == "memory":
                wrote_memory = True
                continue
            if kind != "workspace":
                continue
            shown = path
            if os.path.isabs(shown) and workspace:
                try:
                    shown = os.path.relpath(shown, workspace).replace(os.sep, "/")  # POSIX form on every platform (the row text is prompt bytes)
                except ValueError:
                    pass
            if shown not in changed:
                changed.append(shown)
    return changed, wrote_memory


# --------------------------------------------------------------------------
# The dispatch tool: its server and tool names, description, parameter texts
# and the first-turn seat note (daemon_v2/dispatch_tools.py at the commit).
# --------------------------------------------------------------------------

SERVER_NAME = "orbital"

TOOL_NAME = "dispatch"

_DESCRIPTION = (
    "Hand a task to another agent in this project. Use it whenever the user "
    "asks for another agent, by name or by role. Never run another agent's "
    "CLI from your shell instead: its reply would never reach the user. The "
    "agent works in the background and its result arrives as your next "
    "message: after calling this, end your turn and wait."
)

_AGENT_PARAM = "The agent's id, exactly as listed in this tool's description."

_TASK_PARAM = ("The task text itself goes in this `task` argument (there is no "
               "`message` argument). Write the whole task so the agent can act "
               "on it without seeing this conversation.")

_FRESH_PARAM = ("true starts the agent over without its earlier conversation. "
                "Leave false to continue it.")


@dataclass(frozen=True)
class DispatchContext:
    project_id: str
    session_id: str
    handle: str          # the seat-holder's handle (slug)
    # The project's enabled slugs at spawn time, named in the tool
    # description so the model needs no lookup.
    agents: tuple[str, ...] = ()


def tool_description(ctx: DispatchContext | None) -> str:
    others = [a for a in (ctx.agents if ctx else ()) if a != (ctx.handle if ctx else None)]
    if not others:
        return _DESCRIPTION
    return f"{_DESCRIPTION} Agents: {', '.join(others)}."


def seat_note(ctx: DispatchContext) -> str | None:
    """The first-turn line for every seat-holder with dispatch available,
    whatever its transport. Codex's code mode lists MCP tools only inside
    ``ALL_TOOLS`` and Claude Code may defer them behind ToolSearch, so a
    tool's own description is not enough for the model to reach for it.
    None when there is no one to hand work to."""
    others = [a for a in ctx.agents if a != ctx.handle]
    if not others:
        return None
    return (f"Other agents in this project: {', '.join(others)}. When the user "
            f"asks for one of them, hand it the task with the `{TOOL_NAME}` tool "
            f"of the `{SERVER_NAME}` MCP server. Never run that agent's CLI from "
            f"your shell: its reply would never reach the user.")
