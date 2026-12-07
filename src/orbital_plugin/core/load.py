# SPDX-License-Identifier: GPL-3.0-or-later
"""Load: what a new session in a project is told at its start (architecture
§4 "Load").

In order:

1. one line naming the project and its folder;
2. the project's state file (in full while it is within the app's own hard
   budget; above it, the app's folded view, as the app itself injects it),
   then its decisions and lessons as their one-line entries, all through
   the app's ``inject_view`` at the app's hard budgets (``FILE_BUDGETS``),
   hidden comments and the format header stripped;
3. the paths of everything else and the contract for writing memory: the
   app's ``render_sub_agent_prompt(..., pinned=True)``, unedited except its
   first sentence ("You are a sub-agent dispatched within an Orbital
   project"), which is replaced by line 1 for a session the user started.
   A dispatched session (``dispatch.DISPATCHED_ENV``) gets the app's
   unpinned form whole: it is a dispatched worker, and it must not write
   the memory files (the dispatcher records);
4. the user's own preferences, the app's "About the User" block from the
   user file (owner's decision: every session);
5. one short instruction for "continue", and for the tools when the agent's
   package registers the tool server (with the app's seat note for
   dispatch).

A project with none of the three memory files yet loads no memory: only 1,
3, 4 and 5. Part 3 names only what exists (see "Only what exists" below):
the app's text whole when every file it points at is there, the plugin's
own day-one text when none is (no memory yet, and where and when it will be
written), and the app's text without the pointers to missing files in
between. ``notice`` is the one line for the person, naming the project with
its numbers.

When the agent caps what a start hook may add (``adapter.context_limit_for``,
counted by ``adapter.context_size``), the decisions and lessons shrink
through the app's own folding first, then give way to their paths, and the
state file is cut last.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from orbital_plugin.core import paths

# The app's memory files, by its keys (memory_entries.MEMORY_FILENAME).
STATE, DECISIONS, LESSONS = "state", "decisions", "lessons"

CONTINUE_WORDS = ("continue", "继续")


@dataclass
class Loaded:
    text: str
    notice: str
    memory: bool                       # the project's orbital/ folder exists
    counts: dict = field(default_factory=dict)   # decisions, lessons
    chars: int = 0
    trimmed: bool = False


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def user_memory_path(app_data_dir: str | None = None) -> str | None:
    """The user file the app injects as "About the User"
    (``paths.user_memory_path``: the override, the app's ``user_memory_path``
    setting, else ``~/orbital/user_memory.md``); None when the app's
    ``user_memory_enabled`` is off."""
    try:
        with open(os.path.join(app_data_dir or paths.app_data_dir(), "settings.json"),
                  encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    if raw.get("user_memory_enabled") is False:
        return None
    path = raw.get("user_memory_path")
    return paths.user_memory_path(path if isinstance(path, str) and path else None)


def about_the_user(path: str | None) -> str | None:
    """The app's block (``PromptBuilder._user_memory``), or None."""
    if not path:
        return None
    from types import SimpleNamespace
    from agent_os.agent.prompt_builder import PromptBuilder
    return PromptBuilder()._user_memory(SimpleNamespace(user_memory_path=path))


def _contract(workspace: str, agent_slug: str, enabled: list[str], *, dispatched: bool) -> str:
    from agent_os.agent.sub_agent_prompt import render_sub_agent_prompt
    text = render_sub_agent_prompt(workspace, None, agent_slug, enabled, pinned=not dispatched)
    if dispatched:
        return text
    first, sep, rest = text.partition("\n")
    if first.startswith("You are a sub-agent dispatched"):
        return rest.lstrip("\n")
    return text


# --------------------------------------------------------------------------
# Only what exists (the plugin's own rule; the app's text is never edited)
# --------------------------------------------------------------------------
#
# The app renders its contract for a project it created, where every file it
# names exists (it even creates the agent's own MEMORY.md before rendering).
# A folder the plugin made a project has none of them on day one, and the
# record step writes only some of them later. So the plugin checks what is
# on disk: everything there -> the app's text as it is; nothing there -> the
# plugin's own short day-one text (``_day_one``); some -> the app's text
# with the lines pointing at missing things taken out (``_only_present``).

# The app contract's pointers to read, by key: (path, is a folder).
def _pointers(pp, own_memory: str) -> dict[str, tuple[str, bool]]:
    return {"state": (pp.project_state, False), "decisions": (pp.decisions, False),
            "lessons": (pp.lessons, False), "index": (pp.index, False),
            "instructions": (pp.instructions_dir, True), "skills": (pp.skills_dir, True),
            "own": (own_memory, False)}


def _exists(path: str, folder: bool) -> bool:
    return os.path.isdir(path) if folder else os.path.isfile(path)


def _only_present(text: str, pointers: dict[str, tuple[str, bool]], present: dict[str, bool]) -> str:
    """The app's contract without the lines that point at what is missing:
    a read bullet (``- <path> …``), the skills line when there is no
    skills folder, the "standing goals … read them" line when there is no
    instructions folder, and the agent's own-memory paragraph when its
    MEMORY.md does not exist. The write rules stay: they say where memory
    goes when it is recorded, not that it is there.

    Works on the text's lines and blank-line paragraphs, so on Windows,
    where the app renders the contract as one line, nothing is taken out."""
    missing = {k for k, ok in present.items() if not ok}
    bullets = tuple(f"- {pointers[k][0]}{os.sep if pointers[k][1] else ''} "
                    for k in missing if k != "own")
    instructions = pointers["instructions"][0] + os.sep
    own_line = "  " + pointers["own"][0]

    def keep(line: str) -> bool:
        if bullets and line.startswith(bullets):
            return False
        if "skills" in missing and line.startswith("Available skills:"):
            return False
        if "instructions" in missing and instructions in line and not line.startswith("- "):
            return False
        return True

    out: list[str] = []
    drop_next = False
    for para in text.split("\n\n"):
        if drop_next:                  # how to keep the missing MEMORY.md
            drop_next = False
            continue
        lines = para.split("\n")
        if "own" in missing and own_line in lines:
            drop_next = True           # "You have your own long-term memory at: <path>"
            continue
        kept = [ln for ln in lines if keep(ln)]
        if any(ln.strip() for ln in kept):
            out.append("\n".join(kept))
    return "\n\n".join(out)


def _day_one(pp, *, dispatched: bool, record: bool, own: str | None) -> str:
    """What a project with no memory files is told: that there is none yet,
    and where it will be written (and when, if the record step is on)."""
    where = f"{pp.orbital_dir}{os.sep}"
    lines = [f"This folder is an Orbit project with no memory yet: there are no files in {where} "
             "to read."]
    if dispatched:
        lines.append("Do not create them: the session that dispatched you records what this "
                     "work leaves behind.")
    elif record:
        lines.append(
            f"Orbit keeps the project's memory there, for every agent that works here. When a "
            f"turn of yours changes files, Orbit sends an \"[Orbital memory]\" message as it "
            f"ends, asking what to record and how; write it then (in {pp.project_state}, "
            f"{pp.decisions} or {pp.lessons}), not while you work.")
    else:
        lines.append("Recording is off for this project, so none will be written.")
    if own:
        lines.append(f"Your own notes for this project are in {own}.")
    return "\n".join(lines)


def _instructions(agent_slug: str, enabled: list[str], *, tools: bool, dispatched: bool,
                  continue_available: bool) -> str:
    lines = ["## Orbit in this session", ""]
    if not dispatched and continue_available:
        lines.append(
            '- When the user\'s first message is just "continue" (or "继续"), Orbit adds a '
            "recap of the latest session in this project, from any agent, to that message: say "
            "in a few lines where the work stands and carry on from there. A session can be "
            "named after the word as `<agent>:<session id>`.")
    if tools:
        lines.append(
            "- The `orbit` tool server has `search` (words said in any session of any agent "
            "on this machine)" + (" and `continue` (the recap of the latest session here, or of "
                                  "a named one)" if continue_available else "")
            + ("" if dispatched else ", and `dispatch` (hand a task to another agent "
                            "in this project and get its answer back)") + ".")
        if not dispatched:
            from orbital_plugin.core.app_texts import DispatchContext, seat_note
            note = seat_note(DispatchContext(project_id="", session_id="", handle=agent_slug,
                                             agents=tuple(enabled)))
            if note:
                # The app's line names the app's own tool server; here it is
                # the plugin's.
                from orbital_plugin.core.agents.package import PLUGIN_NAME
                from orbital_plugin.core.app_texts import SERVER_NAME
                note = note.replace(f"`{SERVER_NAME}` MCP server", f"`{PLUGIN_NAME}` MCP server")
                lines.append("- " + note)
    return "\n".join(lines) if len(lines) > 2 else ""


def _read(path: str) -> str | None:
    from agent_os.utils.text_io import read_text_lenient
    return read_text_lenient(path)


def _fit(text: str, limit: int, measure) -> str:
    """The longest start of ``text`` whose ``measure`` is at most ``limit``."""
    if measure(text) <= limit:
        return text
    if measure is len:
        return text[:max(0, limit)]
    lo, hi = 0, min(len(text), max(0, limit))
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if measure(text[:mid]) <= limit:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo]


def build(workspace: str, project_name: str, agent_slug: str, *, enabled: list[str],
          tools: bool, dispatched: bool = False, limit: int | None = None,
          measure=len, continue_available: bool = True,
          app_data_dir: str | None = None) -> Loaded:
    """The start text. ``limit``: what the agent lets one hook add, in
    ``measure``'s units (characters by default); None: no limit."""
    from agent_os.agent import memory_entries as me
    from agent_os.agent.project_paths import ProjectPaths

    from agent_os.agent.sub_agent_prompt import _memory_md_path

    pp = ProjectPaths(workspace)
    files = {STATE: pp.project_state, DECISIONS: pp.decisions, LESSONS: pp.lessons}
    # Memory is the three files the record step writes; an orbital/ folder
    # with none of them in it is still day one.
    has_memory = any(os.path.isfile(p) for p in files.values())
    raw = {k: (_read(p) if os.path.isfile(p) else None) for k, p in files.items()}
    counts = {k: me.entry_count(raw[k], k) if raw[k] else 0 for k in (DECISIONS, LESSONS)}

    head = f'# Orbit: this session is in the project "{project_name}" ({workspace})'
    pointers = _pointers(pp, _memory_md_path(workspace, agent_slug))
    present = {k: _exists(p, folder) for k, (p, folder) in pointers.items()}
    if all(present.values()):
        contract = _contract(workspace, agent_slug, enabled, dispatched=dispatched)
    elif not any(ok for k, ok in present.items() if k != "own"):
        from orbital_plugin.core import settings
        contract = _day_one(pp, dispatched=dispatched, record=settings.record_on(workspace),
                            own=pointers["own"][0] if present["own"] else None)
    else:
        contract = _only_present(_contract(workspace, agent_slug, enabled, dispatched=dispatched),
                                 pointers, present)
    user = about_the_user(user_memory_path(app_data_dir))
    tail = _instructions(agent_slug, enabled, tools=tools, dispatched=dispatched,
                         continue_available=continue_available)

    def memory_part(share: float | None, state_chars: int | None) -> str:
        if not has_memory:
            return ""
        parts: list[str] = []
        state = me.inject_view(raw[STATE], STATE, me.FILE_BUDGETS[STATE]["hard"]) if raw[STATE] else None
        if state and state.strip():
            state = me.strip_format_header(state).strip()
            if state_chars is not None and measure(state) > state_chars:
                state = (_fit(state, state_chars, measure).rstrip()
                         + f"\n[... cut; the whole file is {files[STATE]} ...]")
            parts.append(f"## {files[STATE]} (what is true now)\n\n{state}")
        for key in (DECISIONS, LESSONS):
            if not raw[key] or not raw[key].strip():
                continue
            if share == 0:
                parts.append(f"## {files[key]}: {counts[key]} entries, not shown here; read the "
                             "file when the task needs them")
                continue
            budget = me.FILE_BUDGETS[key]["hard"]
            if share is not None:
                budget = max(1, int(budget * share))
            view = me.inject_view(raw[key], key, budget)
            view = me.strip_format_header(view or "").strip()
            if view:
                parts.append(f"## {files[key]} (one line per entry)\n\n{view}")
        if not parts:
            return ""
        return ("This is the project's memory, which Orbit keeps in "
                f"{pp.orbital_dir}{os.sep} for every agent that works here:\n\n"
                + "\n\n".join(parts))

    def assemble(share: float | None, state_chars: int | None = None, *,
                 with_user: bool = True) -> str:
        blocks = [head, memory_part(share, state_chars), contract,
                  (user or "") if with_user else "", tail]
        return "\n\n".join(b.strip() for b in blocks if b and b.strip()) + "\n"

    text = assemble(None)
    trimmed = False
    if limit is not None and measure(text) > limit:
        trimmed = True
        # 1. The decisions and lessons fold by the app's own view, then give
        #    way to one line each naming the file.
        for share in (0.5, 0.25, 0.1, 0):
            text = assemble(share)
            if measure(text) <= limit:
                break
        # 2. The state file gets whatever room the rest leaves; the contract,
        #    the user's preferences and the instructions are never cut.
        if measure(text) > limit:
            for with_user in (True, False):
                room = limit - measure(assemble(0, 0, with_user=with_user)) - 120
                if room >= 0:
                    text = assemble(0, room, with_user=with_user)
                    break
        if measure(text) > limit:       # the fixed parts alone are over: last resort
            text = _fit(text, limit, measure)

    if has_memory:
        notice = (f"Orbit · {project_name} · {_count(counts[DECISIONS], 'decision')} · "
                  f"{_count(counts[LESSONS], 'lesson')}")
    else:
        notice = f"Orbit · {project_name} · no memory yet"
    return Loaded(text=text, notice=notice, memory=has_memory, counts=counts,
                  chars=len(text), trimmed=trimmed)
