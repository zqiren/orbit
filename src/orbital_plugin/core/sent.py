# SPDX-License-Identifier: GPL-3.0-or-later
"""A task sent with no window: the one route (docs/architecture.md §39).

The owner's model: the launcher is for working apart from the agent. A task
is sent and no window is made; coming back, the launcher's list shows each
sent session's state with the dots it already has (running, waiting on the
person, finished and unread); opening the row is the only time a window
appears, where the person answers what it waits for or keeps talking.

Three moments, each one shared route with the agent's own facts behind
``AgentAdapter`` (``core/agents/base.py``), nothing here naming an agent:

* **Send** (``core/handover.py``): a task from the launcher's text area
  goes to the agent's own background way (``send_unseen``); when that way
  refuses it or is not there (``NotSent``), it is sent as before, its
  terminal opened behind the person. The answer says which (``via``).
* **Come back** (``dashboard/feed.py``): a sent session is a session like
  any other, read from its files, with its state from the agent's own
  status (``live_state``) and the unread rule (``core/seen.py``, the launch
  noted with the session's id). An agent whose waiting is in no file (an
  approval held in its server's memory) is asked (``sent_state``), at the
  moments the lists look again (``ask``, after ``LiveHistory.look``: a few
  seconds after a send, and as the launcher's panel opens) and never at
  any other time, only about the sessions Orbit sent that are not known
  done. Its answer holds until the session's own file says something newer
  (``live_states``).
* **Open** (``core/places.py``, ``core/handover.py``): a session the
  agent's background holds now opens on the command line, attached to it
  (``held_command``); any other by the ordinary rule.

Import cost: the standard library and ``core/seen.py``.
"""

from __future__ import annotations

from datetime import datetime, timezone

from orbital_plugin.core import seen

# The answers that show on a row; ``done`` only ends the questions.
LIVE = ("needs", "running")


def _ts(value) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()


def ask(*, state: str | None = None) -> dict[str, str]:
    """Ask each agent about the sessions it took with no window that are
    not known done (``AgentAdapter.sent_state``) and note the answers
    (``seen.note_answers``). Called after each look; nothing is asked when
    nothing was sent. The answers, by ref."""
    from orbital_plugin.core import agents
    pending = seen.unseen_pending(state=state)
    by_agent: dict[str, list[str]] = {}
    for slug, ref in pending:
        nid = ref.split(":", 1)[1] if ref.startswith(slug + ":") else None
        if nid and nid not in by_agent.setdefault(slug, []):
            by_agent[slug].append(nid)
    got: dict[str, str] = {}
    for slug, ids in by_agent.items():
        adapter = agents.get(slug)
        if adapter is None:
            continue
        try:
            answer = adapter.sent_state(ids)
        except Exception:           # an agent that cannot be asked says nothing
            answer = None
        for nid, st in (answer or {}).items():
            if st in (*LIVE, "done"):
                got[f"{slug}:{nid}"] = st
    seen.note_answers(got, state=state)
    return got


def _live(answer, at) -> str | None:
    """An answer that still holds: running or waiting, asked no earlier
    than the session's last activity (``at``, ISO; None: not read yet)."""
    if not answer or answer[0] not in LIVE:
        return None
    last = _ts(at)
    return answer[0] if last is None or last <= answer[1] else None


def live_states(rows: list[dict], *, state: str | None = None) -> dict[str, str]:
    """Of ``rows`` (``{"ref", "at"}``), ``{ref: "needs" | "running"}`` from
    the agents' last answers about tasks sent with no window."""
    answers = seen.answers(state=state)
    if not answers:
        return {}
    out = {}
    for r in rows:
        st = _live(answers.get(r.get("ref")), r.get("at"))
        if st:
            out[r["ref"]] = st
    return out


def held_command(adapter, session, *, state: str | None = None):
    """The agent's own command that opens ``session`` (a ``HistorySession``
    of ``adapter``'s) while its background holds it (``AgentAdapter.
    held_command``), else None."""
    nid = getattr(session, "native_id", None)
    if not isinstance(nid, str) or not nid:
        return None
    at = getattr(session, "ended_at", None) or getattr(session, "last_user_at", None)
    live = _live(seen.answers(state=state).get(f"{adapter.slug}:{nid}"), at) is not None
    try:
        return adapter.held_command(nid, getattr(session, "path", None), live=live)
    except Exception:               # a check that fails opens it the ordinary way
        return None
