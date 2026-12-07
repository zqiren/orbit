# SPDX-License-Identifier: GPL-3.0-or-later
"""The hook dialect: one agent's hook input as one neutral event, and three
neutral answers as what that agent expects back.

A hook is started by the agent with JSON on stdin and answers on stdout
(exit 0). ``parse`` turns the input into a ``HookEvent``; the hook's logic
(not here) decides on an answer: ``AddContext`` (text for the model and a
one-line notice for the person), ``BlockStop`` (make the agent take one more
step with this text), or ``NOTHING``; ``render`` turns it into the agent's
own output. Anything the dialect does not recognise parses to None, and the
hook then exits quietly (architecture §3 rule 1).

Standard library only: this is the first thing a hook imports.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

# The neutral event kinds.
SESSION_START = "session_start"   # a session starts (or resumes, clears, compacts: start_source)
PROMPT = "prompt"                 # the user submitted a message (every message, not only the first)
ROUND_END = "round_end"           # the agent is about to stop at the end of a round
KINDS = (SESSION_START, PROMPT, ROUND_END)

# How the record step's extra step writes the memory (``AgentAdapter.record_via``).
RECORD_BY_TOOLS = "tools"         # the agent edits the memory files itself
RECORD_BY_REPLY = "reply"         # the agent writes the record in its reply; Orbit writes the files


@dataclass(frozen=True)
class HookEvent:
    agent: str                       # the adapter's slug
    kind: str                        # one of KINDS
    session_id: str | None = None
    folder: str | None = None        # the session's working folder (cwd)
    transcript_path: str | None = None
    prompt: str | None = None        # PROMPT: the user's words
    # ROUND_END: the end hook firing again after a block (``stop_hook_active``).
    # The hook must not block again then, or the agent loops (one bounded
    # exception: the record in the reply is asked for once more,
    # ``record.REPLY_ASKS_AGAIN``).
    second_firing: bool = False
    start_source: str | None = None  # SESSION_START: startup | resume | clear | compact
    turn_id: str | None = None       # where the agent gives one
    # ROUND_END: the agent's last reply in this turn, where the dialect gives
    # it (``HookDialect.gives_last_reply``); None otherwise.
    last_reply: str | None = None
    raw: dict = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class AddContext:
    """Add ``text`` to what the model sees, and show ``notice`` (one line)
    to the person. Either may be empty."""
    text: str
    notice: str | None = None


@dataclass(frozen=True)
class BlockStop:
    """At ROUND_END: do not stop; take one more step with ``text`` as the
    prompt."""
    text: str


@dataclass(frozen=True)
class Notice:
    """Show ``text`` (one line) to the person and change nothing else; any
    event (the record step's "+1" at the end of a round)."""
    text: str


@dataclass(frozen=True)
class DoNothing:
    pass


NOTHING = DoNothing()


@dataclass(frozen=True)
class HookOutput:
    """What the hook process writes on stdout, and its exit code."""
    stdout: str
    exit_code: int = 0


class HookDialect:
    """One agent's hook protocol. ``None``/empty means the agent cannot."""
    agent: str = ""
    # Neutral kind -> the agent's own hook event name (for install and parse).
    events: dict[str, str] = {}
    # The kinds at which AddContext reaches the model.
    adds_context: frozenset[str] = frozenset()
    can_block_stop: bool = False
    # After a block, the end hook fires a second time with ``second_firing``
    # set (Claude Code and Codex do; some agents never fire again).
    fires_twice: bool = False
    # The end hook's input carries the agent's last reply of the turn
    # (``HookEvent.last_reply``): at the second firing, the reply to a block.
    gives_last_reply: bool = False

    def parse(self, stdin_text: str) -> HookEvent | None:
        raise NotImplementedError

    def render(self, event: HookEvent, answer) -> HookOutput:
        raise NotImplementedError


def _str(v) -> str | None:
    return v if isinstance(v, str) and v else None


class ClaudeShapedDialect(HookDialect):
    """The protocol Claude Code defined and Codex follows: input
    ``{session_id, transcript_path, cwd, hook_event_name, ...}``; context as
    ``hookSpecificOutput.additionalContext`` with ``systemMessage`` for the
    person; a stop blocked by ``{"decision": "block", "reason"}``. Evidence:
    docs/evidence/plugin-probe/hooks/REPORT.md (both verified live)."""
    events = {SESSION_START: "SessionStart", PROMPT: "UserPromptSubmit", ROUND_END: "Stop"}
    adds_context = frozenset({SESSION_START, PROMPT})
    can_block_stop = True
    fires_twice = True
    # stdout for "do nothing".
    nothing_stdout = ""
    # Block the stop as "non-error feedback" (``hookSpecificOutput.
    # additionalContext`` at Stop) instead of ``decision: block``, where the
    # agent shows a routine block as a hook error.
    block_as_context = False

    def parse(self, stdin_text: str) -> HookEvent | None:
        try:
            data = json.loads(stdin_text) if stdin_text and stdin_text.strip() else None
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        name = data.get("hook_event_name")
        kind = next((k for k, v in self.events.items() if v == name), None)
        if kind is None:
            return None
        return HookEvent(
            agent=self.agent, kind=kind,
            session_id=_str(data.get("session_id")),
            folder=_str(data.get("cwd")),
            transcript_path=_str(data.get("transcript_path")),
            prompt=data.get("prompt") if kind == PROMPT and isinstance(data.get("prompt"), str) else None,
            second_firing=kind == ROUND_END and data.get("stop_hook_active") is True,
            start_source=_str(data.get("source")) if kind == SESSION_START else None,
            turn_id=_str(data.get("turn_id")),
            raw=data,
        )

    def render(self, event: HookEvent, answer) -> HookOutput:
        if isinstance(answer, DoNothing) or answer is None:
            return HookOutput(self.nothing_stdout)
        if isinstance(answer, AddContext):
            if event.kind not in self.adds_context:
                raise ValueError(f"{self.agent}: no context can be added at {event.kind}")
            out: dict = {}
            if answer.notice:
                out["systemMessage"] = answer.notice
            if answer.text:
                out["hookSpecificOutput"] = {"hookEventName": self.events[event.kind],
                                             "additionalContext": answer.text}
            return HookOutput(json.dumps(out) if out else self.nothing_stdout)
        if isinstance(answer, BlockStop):
            if event.kind != ROUND_END:
                raise ValueError(f"{self.agent}: only the end of a round can be blocked")
            if self.block_as_context:
                return HookOutput(json.dumps({"hookSpecificOutput": {
                    "hookEventName": self.events[ROUND_END], "additionalContext": answer.text}}))
            return HookOutput(json.dumps({"decision": "block", "reason": answer.text}))
        if isinstance(answer, Notice):
            return HookOutput(json.dumps({"systemMessage": answer.text})
                              if answer.text else self.nothing_stdout)
        raise TypeError(f"not a hook answer: {answer!r}")
