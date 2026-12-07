# SPDX-License-Identifier: GPL-3.0-or-later
"""The short session: what a session carried into another agent is made of.

The owner's rule: "only messages are included, thinking is dropped,
tool-results is given a stub". So a short session holds the user's and the
agent's own words, in order; each tool call is one line in brackets with
its name and target (the file, the command's head, the pattern), never its
output; thinking is never read. A long session keeps its newest turns
whole and folds the older ones into one short stand-in, so the whole stays
under ``CAP_BYTES``.

Agent-neutral. What differs between agents is how a session file becomes
the list of ``Item``s, and that is the adapter's (``session_items``, on the
reading side of the seam); an agent without it is read through the app's
conversion (``adapter.conversation``), whose replies already carry a
``(tools: Name ×n)`` line. How the short session lands in the receiving
agent is the receiver's (``land_short_session``).

**The cap**, measured (docs/build/short-session-report.md): the messages of
a session are about 5% of its file, a median of about 10,000 characters,
one in ten over 100,000. ``CAP_BYTES`` is the app's own ceiling for a recap
(``recap.build_recap``'s 60,000 bytes): about 15,000 tokens of English or
20,000 of Chinese, so the first turn in the receiver costs at most about as
much again as the agent's own bare start (12,000 to 22,000 tokens measured,
docs/evidence/native-session/REPORT.md §B), and most sessions fit whole.

**The collapse**, when the whole does not fit: turns are kept newest first
while they fit in ``CAP_BYTES`` less ``STANDIN_BYTES``; the older ones
become the stand-in: how many turns and when, what the user asked in each
(its first line), and the files the agent changed in them. The newest turn
is always kept; when it alone is too big its reply keeps its end. A single
message over ``MESSAGE_BYTES`` keeps its head and tail.

Import cost: the standard library only.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

# The whole short session's text (``ShortSession.text()``), in UTF-8 bytes.
CAP_BYTES = 60_000
# The stand-in for collapsed turns, at most.
STANDIN_BYTES = 6_000
# One message (the user's or one block of the agent's words), at most.
MESSAGE_BYTES = 8_000
# One stub's target, at most, in characters.
TARGET_CHARS = 100
# One run of tool calls with no words between them keeps its first and last
# stubs; the middle is counted.
RUN_HEAD, RUN_TAIL = 8, 16
# The user's line for one collapsed turn, at most, in characters.
STANDIN_LINE_CHARS = 140
# Files named in the stand-in, at most.
STANDIN_FILES = 20

USER, AGENT, TOOL = "user", "agent", "tool"


@dataclass(frozen=True)
class Item:
    """One thing in a session, in order: the user's words (``USER``), the
    agent's words (``AGENT``), or one tool call (``TOOL``: its ``name`` and
    ``target``; ``writes`` when it changes a file named in ``target``)."""
    kind: str
    text: str = ""
    name: str = ""
    target: str = ""
    writes: bool = False
    at: str | None = None


@dataclass
class Turn:
    """The user's message (None: the session opened with the agent's own
    output) and what the agent did after it, in order."""
    user: str | None = None
    at: str | None = None
    reply: list[Item] = field(default_factory=list)


@dataclass
class ShortSession:
    agent: str                  # the source agent's slug
    agent_name: str             # its product name
    native_id: str
    title: str
    folder: str | None
    last_at: str | None         # ISO, the source's last activity
    turns: list[Turn]           # the turns kept, shortened
    standin: str | None = None  # the collapsed older turns, as text
    collapsed: int = 0          # how many turns the stand-in holds
    original_bytes: int = 0     # the source file's size
    # Orbit's line on what comes with it (``core/handover.py`` ``about``:
    # the files the person continued it from), at the end of the lead.
    about: str | None = None

    # ---- what the receiver reads ----------------------------------------

    def lead(self) -> str:
        """The note that opens the short session."""
        when = (self.last_at or "")[:10]
        about = [f"the session \"{self.title}\"" if self.title else "",
                 f"last active {when}" if when else ""]
        about = ", ".join(a for a in about if a)
        return (f"This conversation is carried over from {self.agent_name} by Orbit"
                + (f" ({about})" if about else "") + ". Only the messages are kept: thinking is "
                "left out, and each tool call is one line in [brackets] with its output left out."
                + (f" {self.about}" if self.about else ""))

    def listed_title(self) -> str:
        """The copy's title in a list with no other place to name its agent
        (``core/listed.py``): the original's title, then the agent's name."""
        return f"{self.title} · {self.agent_name}" if self.title else self.agent_name

    def messages(self) -> list[tuple[str, str]]:
        """``(USER | AGENT, text)`` in order, the lead (and the stand-in)
        first as a message of the user's: what a receiver writes as its own
        conversation. A turn with no words from the agent and no tool call
        gives the user's message only."""
        head = self.lead()
        if self.standin:
            head += "\n\n" + self.standin
        out = [(USER, head)]
        for turn in self.turns:
            if turn.user:
                out.append((USER, turn.user))
            reply = render_reply(turn.reply)
            if reply:
                out.append((AGENT, reply))
        return out

    def text(self, closing: str | None = None) -> str:
        """The whole as one text (a receiver that takes it as one opening
        message): the lead, the stand-in, each turn under a heading of who
        spoke, then ``closing``."""
        parts = []
        for role, body in self.messages():
            if not parts:
                parts.append(body)
                continue
            who = "User" if role == USER else self.agent_name
            parts.append(f"### {who}\n\n{body}")
        if closing:
            parts.append(closing)
        return "\n\n".join(parts)

    def size(self) -> int:
        """The text's size in UTF-8 bytes."""
        return len(self.text().encode("utf-8"))


# --------------------------------------------------------------------------
# Stubs
# --------------------------------------------------------------------------

# Where a tool call says what it works on, in the order looked at.
_TARGET_KEYS = ("file_path", "notebook_path", "path", "filePath", "filename", "file",
                "command", "cmd", "pattern", "query", "url", "description", "prompt",
                "skill", "name")


def tool_target(args, folder: str | None = None) -> str:
    """What a tool call works on, from its arguments (a dict, or JSON text):
    a path (relative to ``folder`` when below it), a command's head, a
    pattern, a query, a URL. ``""`` when none is found."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return one_line(args)
    if not isinstance(args, dict):
        return ""
    for key in _TARGET_KEYS:
        value = args.get(key)
        if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
            value = command_text(value)
        if isinstance(value, str) and value.strip():
            if key in ("file_path", "notebook_path", "path", "filePath", "filename", "file"):
                return one_line(relative(value.strip(), folder))
            return one_line(value)
    return ""


def command_text(argv: list[str]) -> str:
    """A command given as a list, as one line: a shell wrapper
    (``bash -lc "<script>"``) gives its script."""
    if len(argv) >= 3 and os.path.basename(argv[0]) in ("bash", "sh", "zsh") \
            and argv[1] in ("-lc", "-c"):
        return argv[2]
    return " ".join(argv)


def relative(path: str, folder: str | None) -> str:
    """``path`` relative to ``folder`` when it lies below it."""
    if folder and os.path.isabs(path):
        try:
            rel = os.path.relpath(path, folder)
        except ValueError:
            return path
        if not rel.startswith(".."):
            return rel
    return path


def one_line(text: str, limit: int = TARGET_CHARS) -> str:
    """The first non-empty line, at most ``limit`` characters."""
    line = next((ln.strip() for ln in str(text).splitlines() if ln.strip()), "")
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"


def stub(item: Item) -> str:
    return f"[{item.name} {item.target}]" if item.target else f"[{item.name}]"


def render_reply(reply: list[Item]) -> str:
    """The agent's words and its tool calls as one text, in order: a run of
    tool calls is one stub per line (repeats counted, a long run's middle
    counted), words between them as they are."""
    blocks: list[str] = []
    run: list[Item] = []

    def flush():
        if not run:
            return
        lines: list[str] = []
        for it in run:
            s = stub(it)
            if lines and (lines[-1] == s or lines[-1].startswith(s + " ×")):
                n = int(lines[-1].rsplit("×", 1)[1]) + 1 if " ×" in lines[-1] else 2
                lines[-1] = f"{s} ×{n}"
            else:
                lines.append(s)
        if len(lines) > RUN_HEAD + RUN_TAIL:
            hidden = len(lines) - RUN_HEAD - RUN_TAIL
            lines = [*lines[:RUN_HEAD], f"[… {hidden} more tool calls …]", *lines[-RUN_TAIL:]]
        blocks.append("\n".join(lines))
        run.clear()

    for it in reply:
        if it.kind == TOOL:
            run.append(it)
        elif it.text.strip():
            flush()
            blocks.append(it.text.strip())
    flush()
    return "\n\n".join(blocks)


# --------------------------------------------------------------------------
# Building it
# --------------------------------------------------------------------------


def _bytes(text: str) -> int:
    return len(text.encode("utf-8"))


def cut(text: str, limit: int = MESSAGE_BYTES) -> str:
    """``text`` within ``limit`` UTF-8 bytes: its head (two thirds) and tail,
    with how much was left out between them."""
    text = text.strip()
    if _bytes(text) <= limit:
        return text
    raw = text.encode("utf-8")
    head = raw[:limit * 2 // 3].decode("utf-8", "ignore")
    tail = raw[-(limit // 3 - 80):].decode("utf-8", "ignore")
    gone = len(text) - len(head) - len(tail)
    return f"{head.rstrip()}\n[… {gone} characters left out …]\n{tail.lstrip()}"


def turns_of(items) -> list[Turn]:
    """The items as turns: a new turn at each message of the user's."""
    turns: list[Turn] = []
    for it in items:
        if it.kind == USER:
            if not it.text.strip():
                continue
            turns.append(Turn(user=cut(it.text), at=it.at))
            continue
        if not turns:
            turns.append(Turn(at=it.at))
        if it.kind == AGENT:
            if it.text.strip():
                turns[-1].reply.append(Item(AGENT, text=cut(it.text), at=it.at))
        elif it.kind == TOOL:
            turns[-1].reply.append(it)
    return [t for t in turns if t.user or t.reply]


def _turn_bytes(turn: Turn) -> int:
    n = _bytes(turn.user or "") + _bytes(render_reply(turn.reply))
    return n + 40          # the headings and blank lines around them


def _fit_newest(turn: Turn, budget: int) -> Turn:
    """The newest turn within ``budget``: its user's message, then its
    reply's end, what is left out of the reply's start said in one line."""
    if _turn_bytes(turn) <= budget:
        return turn
    room = budget - _bytes(turn.user or "") - 120
    kept: list[Item] = []
    for it in reversed(turn.reply):
        size = _bytes(stub(it) if it.kind == TOOL else it.text) + 2
        if size > room:
            break
        kept.insert(0, it)
        room -= size
    gone = len(turn.reply) - len(kept)
    note = Item(AGENT, text=f"[… the first {gone} parts of this reply are left out …]")
    return Turn(user=turn.user, at=turn.at, reply=[note, *kept])


def standin(turns: list[Turn]) -> str:
    """The collapsed turns as one short text: how many and when, the user's
    first line in each, the files changed in them."""
    first = next((t.at for t in turns if t.at), None)
    last = next((t.at for t in reversed(turns) if t.at), None)
    span = f" ({first[:10]} to {last[:10]})" if first and last else ""
    head = (f"The {len(turns)} earlier turns of this conversation{span} are shortened to what the "
            "user asked in each:")
    lines = [f"- {one_line(t.user, STANDIN_LINE_CHARS)}" for t in turns if t.user]
    files: list[str] = []
    for t in turns:
        for it in t.reply:
            if it.kind == TOOL and it.writes and it.target and it.target not in files:
                files.append(it.target)
    tail = ""
    if files:
        more = len(files) - STANDIN_FILES
        tail = "Files changed in them: " + ", ".join(files[:STANDIN_FILES]) \
            + (f" and {more} more" if more > 0 else "") + "."
    budget = STANDIN_BYTES - _bytes(head) - _bytes(tail) - 40
    if sum(_bytes(ln) + 1 for ln in lines) > budget:
        # The first asks (where the work began) and the newest that fit.
        keep_head = lines[:3]
        room = budget - sum(_bytes(ln) + 1 for ln in keep_head) - 30
        newest: list[str] = []
        for ln in reversed(lines[3:]):
            if _bytes(ln) + 1 > room:
                break
            newest.insert(0, ln)
            room -= _bytes(ln) + 1
        gone = len(lines) - len(keep_head) - len(newest)
        lines = [*keep_head, f"- … ({gone} more)", *newest]
    return "\n".join([head, *lines] + ([tail] if tail else []))


def build(items, *, agent: str, agent_name: str, native_id: str, title: str,
          folder: str | None = None, last_at: str | None = None, original_bytes: int = 0,
          cap: int = CAP_BYTES) -> ShortSession:
    """The short session of a session's ``items`` (``Item``s in order)."""
    turns = turns_of(items)
    short = ShortSession(agent=agent, agent_name=agent_name, native_id=native_id,
                         title=title or "", folder=folder, last_at=last_at, turns=turns,
                         original_bytes=original_bytes)
    if short.size() <= cap or not turns:
        return short
    budget = cap - STANDIN_BYTES - _bytes(short.lead()) - 200
    kept: list[Turn] = []
    for turn in reversed(turns):
        size = _turn_bytes(turn)
        if kept and size > budget:
            break
        if not kept:
            turn = _fit_newest(turn, budget)
            size = _turn_bytes(turn)
        kept.insert(0, turn)
        budget -= size
    older = turns[:len(turns) - len(kept)]
    short.turns = kept
    if older:
        short.standin = standin(older)
        short.collapsed = len(older)
    return short


# --------------------------------------------------------------------------
# From a session file, through the seam
# --------------------------------------------------------------------------

_TOOLS_LINE = re.compile(r"\n*\(tools: [^\n]*\)\s*$")


def items_from_rows(rows: list[dict]) -> list[Item]:
    """Items from the app's conversation rows (``convert_transcript``): the
    user's rows, and each reply as the agent's words, its ``(tools: …)``
    line kept as one stub-like line."""
    out: list[Item] = []
    for row in rows or []:
        meta = row.get("_meta") if isinstance(row.get("_meta"), dict) else {}
        if row.get("role") == "user" and isinstance(row.get("content"), str):
            out.append(Item(USER, text=row["content"], at=row.get("timestamp")))
        elif meta.get("event") == "sub_agent_terminal" and isinstance(meta.get("reply"), str):
            reply = meta["reply"]
            m = _TOOLS_LINE.search(reply)
            words = reply[:m.start()] if m else reply
            if words.strip():
                out.append(Item(AGENT, text=words, at=row.get("timestamp")))
            if m:
                out.append(Item(TOOL, name=m.group(0).strip()[1:-1], at=row.get("timestamp")))
    return out


def for_session(adapter, session, cap: int = CAP_BYTES) -> ShortSession | None:
    """The short session of one session record (``HistorySession``: agent,
    native_id, path, cwd, title, ended_at, resume_path) of ``adapter``'s
    agent. None when its file cannot be read."""
    path = getattr(session, "resume_path", None) or session.path
    folder = getattr(session, "cwd", None)
    try:
        items = adapter.session_items(path, folder)
        if items is None:
            converted = adapter.conversation(path, native_id=session.native_id)
            if converted is None:
                return None
            items = items_from_rows(converted.rows)
        size = os.path.getsize(path)
    except (OSError, ValueError):
        return None
    title = session.title or ""
    if not title:
        # No title recorded (a headless run): the app's name for a session
        # from its first message.
        first = next((i.text for i in items if i.kind == USER), "")
        from agent_os.agent.session import _derive_name
        title = (_derive_name(first) or "") if first else ""
    return build(items, agent=adapter.slug, agent_name=adapter.name, native_id=session.native_id,
                 title=title, folder=folder,
                 last_at=getattr(session, "ended_at", None) or getattr(session, "last_activity", None),
                 original_bytes=size, cap=cap)
