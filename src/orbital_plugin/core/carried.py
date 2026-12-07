# SPDX-License-Identifier: GPL-3.0-or-later
"""A session Orbit carried into another agent is not a second session.

Continuing another agent's session lands a short session
(``core/short_session.py``) in the receiving agent: Claude Code gets a new
session file, Codex a new thread. Read back by the app's readers, that copy
was a session of its own beside the original: in the scan, the dashboard,
search (its words found twice), the `/orbit:continue` list, the launcher's
feed and first-run's counts.

**The mark.** Each adapter that has copies (``has_copies``: it lands short
sessions, or other agents' sessions are written into its list,
``core/listed.py``) says whether a file is a copy it was given and where
the person's own part begins (``carried(path)``, a :class:`Mark`): Claude
Code, Pi and Cline from a record of Orbit's own in the file; Codex from the
turns its own import writes (``how = "import"``: Orbit's copies and the
person's own imports of other agents' chats alike) or the originator
Orbit's app-server client writes. Copies landed before the mark existed are
recognised by what the old writer always wrote (``how = "shape"``). Nothing
here names an agent.

**The rule** (:func:`of`): a copy whose person has said nothing after the
mark is not a session; one they continued is the receiving agent's session,
whose turns are the ones after the mark, whose title stays what that agent
shows, and whose original is its ``parent`` in the search index.

The vendored readers and noise rule stay byte-identical to the app, so the
rule is put at the readers' seam, as ``core/noise.py`` puts its own beside
the app's: :class:`Reader` wraps the app's reader of a landing agent
(``core/scan.SOURCES``, which the scan, the live history, the first read
and both search refreshes use) and trims a copy's record (:func:`trim`). An
uncontinued copy then has no turns of the person's, which the app's own
``is_noise`` already drops everywhere it is asked; a continued one counts
only its own turns. Listings that do not go through a reader (the folder
listing ``core/agents/native.py``) ask :func:`skipped`, and take a
continued copy's title from :func:`listed_title` (the agent's own index
titles a copy by its first message, which is Orbit's opening line); the
index's words go through :func:`after_mark`.

Import cost: the standard library. Results are cached per file by size and
modification time.
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

# How every short session opens (``ShortSession.lead``): the receiving
# agent's first message. A test holds the two equal.
LEAD = "This conversation is carried over from "
LEAD_BY = " by Orbit"
_LEAD_TITLE = re.compile(r' by Orbit \(the session "(.*?)"(?:, last active [^)]*)?\)\. '
                         r'Only the messages are kept')


@dataclass(frozen=True)
class Mark:
    """What a landing agent's adapter reads of a copy Orbit gave it.

    ``after``: ISO time; the person's own words are those after it (the end
    of what Orbit wrote). ``source``: the original's ref
    (``<agent>:<native id>``) when it was recorded. ``title``: the title the
    receiving agent shows, when its reader has none. ``how``: ``"mark"`` (a
    record of Orbit's own says so), ``"import"`` (the agent's own import of
    another agent's chat made it), ``"originator"`` (the agent recorded
    Orbit as the client that started it) or ``"shape"`` (an older copy,
    recognised by what the old writer always wrote)."""
    after: str | None
    source: str | None = None
    landed_at: str | None = None
    title: str | None = None
    how: str = "mark"


@dataclass(frozen=True)
class Copy:
    """A copy as the rule sees it: its mark and the person's messages after
    it (how many, the first one's text)."""
    mark: Mark
    turns: int
    first_text: str | None = None

    @property
    def continued(self) -> bool:
        return self.turns > 0


def is_lead(text: str | None) -> bool:
    """Whether a first message is the opening of a short session."""
    if not isinstance(text, str):
        return False
    t = text.lstrip()
    return t.startswith(LEAD) and LEAD_BY in t[:len(LEAD) + 80]


def lead_title(text: str | None) -> str | None:
    """The original's title as the opening names it (what the receiving
    agent was given as the session's name), else None."""
    m = _LEAD_TITLE.search((text or "")[:2000])
    return (m.group(1) or None) if m else None


def _when(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def is_after(at, mark: Mark) -> bool:
    """Whether a row stamped ``at`` comes after the mark (a row with no time
    does: only what Orbit wrote is stamped at or before it)."""
    edge = _when(mark.after)
    t = _when(at)
    return edge is None or t is None or t > edge


# --------------------------------------------------------------------------
# The rule
# --------------------------------------------------------------------------

_lock = threading.Lock()
_cache: dict[tuple[str, str], tuple] = {}     # (agent, path) -> (mtime_ns, size, Copy | None)


def of(agent: str, path: str | None) -> Copy | None:
    """The copy ``path`` is, of a short session Orbit landed in ``agent``;
    None when it is not one (or cannot be read)."""
    from orbital_plugin.core import agents
    adapter = agents.get(agent)
    if adapter is None or not path or not adapter.has_copies:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (agent, path)
    with _lock:
        got = _cache.get(key)
    if got is not None and got[:2] == (st.st_mtime_ns, st.st_size):
        return got[2]
    copy = None
    try:
        mark = adapter.carried(path)
        if mark is not None:
            from orbital_plugin.core import short_session as ss
            items = adapter.session_items(path)
            if items is None:           # read through the app's conversion
                conv = adapter.conversation(path)
                items = ss.items_from_rows(conv.rows) if conv is not None else []
            person = [i for i in items if i.kind == ss.USER and is_after(i.at, mark)]
            copy = Copy(mark, len(person), person[0].text if person else None)
    except Exception:               # a damaged file is read as the app reads it
        copy = None
    with _lock:
        _cache[key] = (st.st_mtime_ns, st.st_size, copy)
    return copy


def skipped(agent: str, path: str | None) -> bool:
    """A copy nobody continued: listed, counted, searched and picked
    nowhere."""
    c = of(agent, path)
    return c is not None and not c.continued


def parent(agent: str, path: str | None) -> str | None:
    """The original's ref of a copy, when it was recorded."""
    c = of(agent, path)
    return c.mark.source if c is not None else None


def _is_opening(title: str) -> bool:
    """Whether a title is Orbit's opening line (whole, or cut to a name the
    way the app derives one from a first message: always past "from"),
    not a name."""
    return title.lstrip().startswith(LEAD.rstrip())


def _title(c: Copy, title: str | None) -> str | None:
    """A copy's title: the one its agent keeps for it, unless that is only
    Orbit's opening line; else the original's title the opening names."""
    if title and not _is_opening(title):
        return title
    return c.mark.title


def trim(s):
    """A reader's ``HistorySession`` of a copy, as the rule counts it: the
    person's turns after the mark only (none: the app's noise rule drops
    it), the title the receiving agent shows, and that title as its opening
    words (the copy's first message is Orbit's, not the person's). Other
    sessions are returned as they are."""
    c = of(s.agent, s.path)
    if c is None:
        return s
    s.user_turns = c.turns
    s.title = _title(c, s.title)
    s.first_user_text = s.title or c.first_text
    return s


def listed_title(agent: str, path: str | None, title: str | None) -> str | None:
    """The title a listing that reads no record (the folder listing) shows
    for a session it titled ``title``: a copy's is the one :func:`trim`
    gives the scan (Orbit's opening line is never a copy's title; with no
    other, the person's first words, named as the app names a session);
    any other session's ``title`` unchanged."""
    c = of(agent, path)
    if c is None:
        return title
    got = _title(c, title)
    if got:
        return got
    from agent_os.agent.session import _derive_name
    return _derive_name(c.first_text) or title


def after_mark(agent: str, path: str | None, rows: list, key: str = "timestamp") -> list:
    """Of a copy's rows (the app's conversion of it), those after the mark;
    any other session's rows unchanged."""
    c = of(agent, path)
    if c is None:
        return rows
    return [r for r in rows if is_after(r.get(key) if isinstance(r, dict) else None, c.mark)]


class Reader:
    """The app's reader of an agent Orbit lands sessions in, with the rule
    applied to each record it reads (:func:`trim`)."""

    def __init__(self, inner):
        self._inner = inner
        self.agent = inner.agent

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def session_files(self, home: str) -> list[str]:
        return self._inner.session_files(home)

    def cache_stale(self, path: str) -> bool:
        """A cached record read before the rule (or by the inner reader's
        own older rule) is dropped once (``scan.prepare_cache``)."""
        inner = getattr(self._inner, "cache_stale", None)
        return bool(inner is not None and inner(path)) or of(self.agent, path) is not None

    def read(self, path: str):
        s = self._inner.read(path)
        if s is None:
            return None
        try:
            return trim(s)
        except Exception:
            return s


def reader(adapter):
    """``adapter``'s reader, with the rule when the adapter lands sessions."""
    src = adapter.reader()
    if src is None or not adapter.has_copies:
        return src
    return Reader(src)
