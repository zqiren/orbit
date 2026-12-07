# SPDX-License-Identifier: GPL-3.0-or-later
"""What an agent's last session ended on that the person must fix, in
Orbit's own finer kinds (the launcher's picker, the owner's option A, 27
Nov 2026; ``build/backend-api.md``, the agents route's ``fault``).

The app's classifier (``agent_os.onboarding.history_types.
classify_error_text``, read only) keeps three coarse causes: a usage limit
(which also takes "no balance"), an unavailable model, and a network or
sign-in failure as one. Its ``StopInfo.detail`` keeps the error's own text
(at most 200 characters), and the readers keep it on each session Orbit
read; that text is read here again, finer, for the agent's newest session
only. Nothing is added to the search index.

The kinds, each something the text really says; where it does not say,
none (never a guess):

* ``signed_out``: not signed in, the key rejected or expired.
* ``no_balance``: no money left on the account.
* ``plan``: the plan or subscription has ended or does not include it.
* ``usage_limit``: a usage limit with no known back time (one with a back
  time is the room's: out until a time, ``core/room.py``).
* ``model``: the model cannot be used.

A failure that is only the network, or that cannot be told apart from it
(a bare 403), is none. The patterns are the agents' own wordings seen in
their readers, their tests and ``docs/evidence/`` (``tests/
test_agent_status.py`` holds each); an agent whose wording needs its own
pattern adds it here, the one place outside an adapter that may know it.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from agent_os.onboarding.history_types import (
    CAUSE_MODEL_UNAVAILABLE, CAUSE_NETWORK_AUTH, CAUSE_USAGE_LIMIT,
)

SIGNED_OUT, NO_BALANCE, PLAN, USAGE_LIMIT, MODEL = "signed_out", "no_balance", "plan", "usage_limit", "model"
KINDS = (SIGNED_OUT, NO_BALANCE, PLAN, USAGE_LIMIT, MODEL)

# The causes the app calls a failure (``dashboard/feed.py`` ``FAILED``: what
# makes a session's row red). Only these are read finer: an interrupted
# turn is the person's Esc as often as an error.
_FAILED = frozenset({CAUSE_USAGE_LIMIT, CAUSE_MODEL_UNAVAILABLE, CAUSE_NETWORK_AUTH})

_NO_BALANCE = re.compile(
    r"credit balance is too low|insufficient (?:balance|credits?|funds)"
    r"|balance is (?:too low|insufficient|not enough)|requires more credits|余额不足|欠费",
    re.IGNORECASE)
# The model named with why it cannot be used ("this model" after a plan's
# refusal is the model, not the plan).
_MODEL = re.compile(
    r"\bmodel\b[^.\n]{0,80}?\b(?:not (?:supported|available|found)|unavailable|does not exist)"
    r"|(?:access|available) to (?:this|the) model|unsupported model|模型不可用|模型不存在",
    re.IGNORECASE)
_PLAN = re.compile(
    r"subscription (?:does not|doesn't|did not) (?:have access|include)"
    r"|(?:plan|subscription) does not include"
    r"|(?:plan|subscription|license|trial) (?:has )?(?:expired|ended|lapsed)"
    r"|not (?:included|available) (?:in|on|with) your (?:current )?(?:plan|subscription)"
    r"|no (?:valid|active) (?:license|subscription|plan)"
    r"|套餐(?:已)?(?:到期|过期|不可用|不支持)|订阅(?:已)?(?:到期|过期)",
    re.IGNORECASE)
_SIGNED_OUT = re.compile(
    r"not (?:signed|logged) in|please (?:run )?/login\b|please (?:log ?in|sign in)\b"
    r"|authenticat(?:ion|e)[ _](?:required|failed|error)|failed to authenticate"
    r"|invalid (?:api[ _-]?key|x-api-key|authentication|credential)"
    r"|api key (?:was )?(?:rejected|invalid|not valid|expired)|unauthori[sz]ed|\b401\b"
    r"|token (?:has )?expired|未登录|请(?:先)?登录|登录已过期",
    re.IGNORECASE)


def kind(stop) -> str | None:
    """The finer kind of a session's stop (a ``StopInfo``), or None: not a
    failure, only the network, or a text that does not say."""
    if stop is None or stop.cause not in _FAILED:
        return None
    text = stop.detail or ""
    if _NO_BALANCE.search(text):
        return NO_BALANCE
    if stop.cause == CAUSE_MODEL_UNAVAILABLE or _MODEL.search(text):
        return MODEL
    if _PLAN.search(text):
        return PLAN
    if _SIGNED_OUT.search(text):
        return SIGNED_OUT
    if stop.cause == CAUSE_USAGE_LIMIT and not stop.resets_at:
        return USAGE_LIMIT
    return None


def _ts(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def last_fault(adapter, sessions, now: datetime, *, days: int, home: str | None = None) -> dict | None:
    """``{"kind", "at"}`` when the agent's newest session (``sessions``,
    its ``HistorySession``s newest first) ended on a kind above in the last
    ``days`` days and the agent is not running it now (its adapter's
    ``live_state``, in ``home``: Orbit's scan home when None); else None.
    ``at``: when it ended. A later reply in it
    has no stop, and a newer session that did not end so is the newest: both
    clear it."""
    if not sessions:
        return None
    s = sessions[0]
    k = kind(s.stop)
    at = s.ended_at or s.last_user_at
    when = _ts(at)
    if k is None or when is None or when < now - timedelta(days=days):
        return None
    if home is None:
        from orbital_plugin.core import paths
        home = paths.home()
    try:
        live = adapter.live_state([(s.native_id, s.path)], home=home)
    except Exception:       # a live state that cannot be read is none
        live = None
    if live and live.get(s.native_id):
        return None
    return {"kind": k, "at": at}
