# SPDX-License-Identifier: GPL-3.0-or-later
"""The record step written in the agent's reply (``AgentAdapter.record_via``
= ``RECORD_BY_REPLY``), for an agent whose end hook forces one more step
but whose tools are already closed in that step (architecture §24).

The step is the same as everywhere else: the end hook's first firing blocks
the stop after a round that changed files (``record.round_end``), in the
same session, so the agent records with the round's context. Only the way
the entries reach the files differs. The agent is asked (``text``) to give
them in its reply, in one small form; at the end hook's next firing Orbit
reads that reply (``HookEvent.last_reply``), applies it to the memory files
(``apply``), and the record is then finished as always
(``record.finish_pending``: the app's rules against the snapshot, the
author's ``by`` and ``session`` marks). The agent still decides and writes
every word; Orbit only puts the words in the files.

The form::

    <orbit-record>
    <add path="orbital/PROJECT_STATE.md">
    ## A heading
    - a line that is true now
    </add>
    <remove path="orbital/PROJECT_STATE.md">
    - a line that is no longer true, word for word
    </remove>
    <add path="orbital/LESSONS.md">
    - the lesson
    </add>
    </orbit-record>

``add`` puts its lines at the end of the section under the heading it
names (that heading's existing section, else a new one at the end of the
file); ``remove`` takes out the bullet (with its hidden line and detail
lines) whose first line has these words. ``remove`` applies to
PROJECT_STATE.md only (a decision or lesson is replaced with ``supersedes:``,
the app's own rule). The goals file takes ``add`` only while it is missing or
blank. Anything else in the reply is left alone; a reply without the form
records nothing.
"""

from __future__ import annotations

import os
import re

from orbital_plugin.core import app_texts

# The files the form may touch: the path the agent writes -> (key, may remove).
_STATE = "orbital/PROJECT_STATE.md"
_DECISIONS = "orbital/DECISIONS.md"
_LESSONS = "orbital/LESSONS.md"
_GOALS = app_texts._GOALS_REL
FILES = {_STATE: True, _DECISIONS: False, _LESSONS: False, _GOALS: False}

_BLOCK_RE = re.compile(r"<(add|remove)\s+path\s*=\s*[\"']([^\"']+)[\"']\s*>\n?(.*?)</\1\s*>",
                       re.DOTALL | re.IGNORECASE)
_WRAPPER_RE = re.compile(r"<orbit-record\s*>(.*?)</orbit-record\s*>", re.DOTALL | re.IGNORECASE)
_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_BULLET_RE = re.compile(r"^(?:-|\*|\d+[.)])\s+")

# The app's entry rules, without the goals file's "replace its paragraph"
# (the form only adds to a goals file that is missing).
_RULES = app_texts.MEMORY_SHAPE_RULES[:app_texts.MEMORY_SHAPE_RULES.index("To revise")].rstrip()

_TEXT = (
    "[Orbital memory] Your last turn is ending. Decide whether anything durable\n"
    "happened in it. Files this turn changed: {files}\n"
    "{goals}"
    "Your tools are closed in this step: do not call any tool. Write the record in\n"
    "your reply instead; Orbit writes it into the files.\n"
    "If something durable happened, bring orbital/PROJECT_STATE.md to what is true\n"
    "after your work: add the lines that are true now and remove the lines that\n"
    "are no longer true, one fact per line, no dated history. Add an entry to\n"
    "orbital/DECISIONS.md or orbital/LESSONS.md only if this turn settled a decision\n"
    "or taught a non-obvious lesson.\n"
    "{rules}\n"
    "Reply with only this form, one block per file and change, nothing else:\n"
    "<orbit-record>\n"
    "<add path=\"orbital/PROJECT_STATE.md\">\n"
    "## <the heading the lines belong under>\n"
    "- <a line that is true now>\n"
    "</add>\n"
    "<remove path=\"orbital/PROJECT_STATE.md\">\n"
    "- <a line that is no longer true, word for word>\n"
    "</remove>\n"
    "<add path=\"orbital/DECISIONS.md\">\n"
    "- <the decision>\n"
    "</add>\n"
    "</orbit-record>\n"
    "add puts lines under the heading you name (DECISIONS.md, LESSONS.md and the\n"
    "goals file take add only); remove works on PROJECT_STATE.md. Write only what\n"
    "you already know.\n"
    "If nothing durable happened, reply exactly: nothing to record"
)


# Asked once more when the reply had no record and did not say there was none.
AGAIN = (
    "[Orbital memory] Orbit found no record in your reply. Your tools are closed in\n"
    "this step, so a tool call cannot write it. Give the record in your reply, in the\n"
    "<orbit-record> form above, or reply exactly: nothing to record"
)


def says_nothing(reply: str | None) -> bool:
    """The reply is "nothing to record" (alone, give or take punctuation)."""
    if not isinstance(reply, str):
        return False
    words = " ".join(reply.strip().strip(".!。`*\"'").lower().split())
    return words == "nothing to record"


def text(changed_files: list[str], *, goals_missing: bool = False) -> str:
    """The record step's message, for an agent that answers it in its reply."""
    goals = app_texts._GOALS_DRAFT_TEXT if goals_missing else ""
    if goals:
        goals = goals.replace("First, draft " + _GOALS, "First, draft " + _GOALS
                              + " (in an add block)")
    return _TEXT.format(files=", ".join(changed_files) if changed_files else "none",
                        goals=goals, rules=_RULES)


# --------------------------------------------------------------------------
# Reading the reply
# --------------------------------------------------------------------------


def parse(reply: str | None) -> list[tuple[str, str, list[str]]]:
    """``[(verb, path as given, lines)]`` from the reply's form, in order.
    The blocks inside the last ``<orbit-record>`` wrapper, else the blocks
    anywhere in the reply; [] when there are none."""
    if not reply or not isinstance(reply, str):
        return []
    wrapped = _WRAPPER_RE.findall(reply)
    body = wrapped[-1] if wrapped else reply
    out = []
    for verb, path, content in _BLOCK_RE.findall(body):
        lines = [ln.rstrip() for ln in content.replace("\r\n", "\n").split("\n")]
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if lines:
            out.append((verb.lower(), path.strip(), lines))
    return out


def _target(workspace: str, path: str) -> str | None:
    """The form's name for ``path`` (``orbital/PROJECT_STATE.md`` …), or None
    when it is not one of the files the form may touch."""
    p = path.strip().replace("\\", "/")
    if os.path.isabs(p):
        try:
            p = os.path.relpath(os.path.normpath(p), workspace).replace(os.sep, "/")
        except ValueError:
            return None
    while p.startswith("./"):
        p = p[2:]
    if p in FILES:
        return p
    # A bare file name of the three memory files.
    for rel in (_STATE, _DECISIONS, _LESSONS):
        if p == os.path.basename(rel):
            return rel
    return None


# --------------------------------------------------------------------------
# Writing it
# --------------------------------------------------------------------------


def _key(line: str) -> str:
    from agent_os.agent import state_blocks
    return state_blocks.match_key(_BULLET_RE.sub("", line.strip(), count=1))


def _remove(text: str, gone: list[str]) -> tuple[str, int]:
    """``text`` without each bullet (and its indented lines) whose first line
    has the words of a line in ``gone``; also a plain line equal to one."""
    from agent_os.agent import state_blocks
    want = {_key(g) for g in gone if g.strip() and not _HEADING_RE.match(g)}
    if not want or not text:
        return text, 0
    lines, blocks = state_blocks.parse(text)
    drop: set[int] = set()
    for b in blocks:
        first = b.content_lines[0][len(b.prefix):] if b.content_lines else ""
        if state_blocks.match_key(first) in want:
            drop.update(range(b.start, b.end + 1))
    in_block = {i for b in blocks for i in range(b.start, b.end + 1)}
    for i, ln in enumerate(lines):
        if i not in in_block and ln.strip() and not _HEADING_RE.match(ln) and _key(ln) in want:
            drop.add(i)
    if not drop:
        return text, 0
    removed = sum(1 for b in blocks if b.start in drop) + sum(
        1 for i in drop if i not in in_block)
    return "\n".join(ln for i, ln in enumerate(lines) if i not in drop), removed


def _groups(lines: list[str]) -> list[tuple[str | None, list[str]]]:
    """The added lines as ``(heading line or None, lines under it)``."""
    out: list[tuple[str | None, list[str]]] = []
    head, body = None, []
    for ln in lines:
        if _HEADING_RE.match(ln):
            if head is not None or body:
                out.append((head, body))
            head, body = ln.strip(), []
        else:
            body.append(ln)
    if head is not None or body:
        out.append((head, body))
    return out


def _heading_key(line: str) -> tuple[int, str]:
    m = _HEADING_RE.match(line)
    return (len(m.group(1)), " ".join(m.group(2).lower().split())) if m else (0, "")


def _add(text: str, lines: list[str]) -> tuple[str, int]:
    """``text`` with ``lines`` added: each group at the end of the section
    of its heading when the file has it, else with its heading at the end."""
    cur = (text or "").split("\n") if text else []
    added = 0
    for head, body in _groups(lines):
        body = [b for b in body]
        while body and not body[-1].strip():
            body.pop()
        new_bullets = sum(1 for b in body if _BULLET_RE.match(b))
        if not body and head is None:
            continue
        at = None
        if head is not None:
            want = _heading_key(head)
            for i, ln in enumerate(cur):
                if _HEADING_RE.match(ln) and _heading_key(ln) == want:
                    # The end of that section: the next heading of the same or
                    # a higher level, or the end of the file.
                    j = i + 1
                    while j < len(cur):
                        if _HEADING_RE.match(cur[j]) and _heading_key(cur[j])[0] <= want[0]:
                            break
                        j += 1
                    while j > i + 1 and not cur[j - 1].strip():
                        j -= 1
                    at = j
                    break
        if at is not None:
            cur[at:at] = body
        else:
            while cur and not cur[-1].strip():
                cur.pop()
            # A new section gets a blank line before its heading; lines with
            # no heading follow the file's last line.
            block = ([head] if head is not None else []) + body
            cur += ([""] if cur and head is not None else []) + block
        added += new_bullets or (1 if body else 0)
    out = "\n".join(cur)
    return (out if out.endswith("\n") else out + "\n"), added


def apply(workspace: str, reply: str | None) -> dict:
    """Write the reply's record into the project's memory files. Returns
    ``{"blocks", "added", "removed", "files", "ignored"}``; files whose text
    did not change are not written."""
    from orbital_plugin.core import record
    blocks = parse(reply)
    result = {"blocks": len(blocks), "added": 0, "removed": 0, "files": [], "ignored": 0}
    texts: dict[str, str | None] = {}
    for verb, path, lines in blocks:
        rel = _target(workspace, path)
        if rel is None or (verb == "remove" and not FILES[rel]):
            result["ignored"] += 1
            continue
        full = os.path.join(workspace, *rel.split("/"))
        if rel not in texts:
            texts[rel] = record._read(full) if os.path.isfile(full) else None
        if rel == _GOALS and (verb != "add" or (texts[rel] or "").strip()
                              and rel not in result["files"]):
            # The goals file is written only while it is missing or blank.
            result["ignored"] += 1
            continue
        if verb == "remove":
            texts[rel], n = _remove(texts[rel] or "", lines)
            result["removed"] += n
        else:
            texts[rel], n = _add(texts[rel] or "", lines)
            result["added"] += n
        if rel not in result["files"]:
            result["files"].append(rel)
    for rel in list(result["files"]):
        full = os.path.join(workspace, *rel.split("/"))
        before = record._read(full) if os.path.isfile(full) else None
        if texts[rel] is None or texts[rel] == before:
            result["files"].remove(rel)
            continue
        os.makedirs(os.path.dirname(full), exist_ok=True)
        record._atomic_write(full, texts[rel])
    return result
