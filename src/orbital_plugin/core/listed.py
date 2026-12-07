# SPDX-License-Identifier: GPL-3.0-or-later
"""Other agents' recent sessions in an agent's own session list, written
ahead of time behind the person's switch.

The owner's rule: sessions from other agents may be written into an
agent's own list (Claude Code's resume picker, Codex's, Pi's, Cline's
history), so a person carries on another agent's session from the list
they already use; "a switch so that user can choose", off until they turn
it on (``settings.listed_on``: one switch for every agent, one tick in the
launcher's menu). An agent can when its adapter says so (``lists_others``);
how a copy gets into its list is the adapter's route, by the way a
measurement found reliable for that agent
(docs/evidence/native-list/REPORT-2.md), asked once per pass for all its
changes (``relist``). Nothing here names an agent.

**What is written** (``wanted``), per receiving agent and per folder: the
most recent sessions of the other agents Orbit reads that ran in that
folder, at most ``PER_FOLDER``, only from the last ``DAYS`` days, never one
that is itself a copy Orbit landed (``core/carried.py``), never one the
dashboard's noise rule drops, never from an agent hidden in setup, and
nothing for a folder that no longer exists. Each is the existing short
session (``core/short_session.py``), carrying the ``orbit-carried`` mark,
titled as the original, its agent named where the list shows it, dated at
the original's last activity so it sorts where it belongs.

**Keeping copies right** (``run``). ``listed.json`` in the state folder
holds, per copy, what Orbit wrote (``wrote``: the adapter's fingerprint,
for Claude Code the file's size and its last row's id) and what the
original was then (size, modified time, title):

* an original that changed has its copy rewritten in place only while the
  copy is still exactly what Orbit wrote (checked again just before the
  move); a route that can only append leaves the copy as it is when the
  change is not an append (``kept``), and records the original so it is
  not tried again until the original changes again;
* a copy the person touched is never rewritten; once they continued it
  (a message of theirs after the mark) it is theirs, and is never rewritten
  or removed;
* a copy whose original falls out of the bound is removed while untouched;
* turning the switch off removes every copy the person has not continued;
* a copy that is gone (the person or the agent's own clean-up removed it)
  is not written again while its original stays in the bound.

**When it runs**: only in the host (``host.build_server``: once the first
read is done, after each re-read of the history, and when the switch
changes), on a thread of its own; never in a hook or the tool server.

Orbit's own surfaces already skip a copy nobody continued, and count a
continued one once, through ``core/carried.py``.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone

from orbital_plugin.core import paths

logger = logging.getLogger(__name__)

STATE_FILE = "listed.json"
VERSION = 1
# The bound, per folder: the list loads 50 rows at first, so a few.
PER_FOLDER = 8
DAYS = 30


def receivers() -> tuple:
    """The agents whose own list can have other agents' sessions."""
    from orbital_plugin.core import agents
    return tuple(a for a in agents.known() if a.lists_others)


def _epoch(value) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()


def last_activity(s) -> float | None:
    """A session's last activity (epoch seconds): what its copy is dated by."""
    return _epoch(s.ended_at) or _epoch(s.last_user_at)


def wanted(sessions, env, receiver: str, *, now: float, hidden=()) -> dict:
    """``{(source ref, folder): (session, folder, last activity)}``: what
    ``receiver``'s list should have, by the rule in the module's docstring.
    ``sessions``: every session the history read (copies already trimmed by
    ``core/carried.py``)."""
    from agent_os.onboarding.history import is_noise

    from orbital_plugin.core import agents, carried
    from orbital_plugin.core.live import counted_on_dashboard
    cutoff = now - DAYS * 86400
    hidden = set(hidden or ())
    by_folder: dict[str, list] = {}
    isdir: dict[str, bool] = {}
    for s in counted_on_dashboard(list(sessions)):
        if s.agent == receiver or s.agent in hidden or not s.cwd or not s.path:
            continue
        a = agents.get(s.agent)
        at = last_activity(s)
        if a is None or not a.reads or at is None or at < cutoff or is_noise(s, env):
            continue
        folder = os.path.realpath(s.cwd)
        if folder not in isdir:
            isdir[folder] = os.path.isdir(folder)
        if isdir[folder]:
            by_folder.setdefault(folder, []).append((at, s))
    out: dict = {}
    for folder, found in by_folder.items():
        found.sort(key=lambda x: x[0], reverse=True)
        n = 0
        for at, s in found:
            if n >= PER_FOLDER:
                break
            if carried.of(s.agent, s.path) is not None:
                continue            # a copy Orbit landed is never copied again
            out[(f"{s.agent}:{s.native_id}", folder)] = (s, folder, at)
            n += 1
    return out


# --------------------------------------------------------------------------
# What Orbit wrote
# --------------------------------------------------------------------------


def state_path(state: str | None = None) -> str:
    return os.path.join(state or paths.state_dir(), STATE_FILE)


def load(state: str | None = None) -> dict:
    """``{key: entry}``; empty when missing or damaged. An entry: ``agent``
    (the receiver), ``source`` (the original's ref), ``folder``, ``id``,
    ``path``, ``wrote`` (the fingerprint Orbit wrote, None when it did not
    write it: found there), ``original`` (size, modified time, title),
    ``gone`` (removed by someone else), ``theirs`` (continued)."""
    try:
        with open(state_path(state), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    copies = data.get("copies") if isinstance(data, dict) else None
    return {k: v for k, v in (copies or {}).items()
            if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("path"), str)}


def save(copies: dict, state: str | None = None) -> None:
    path = state_path(state)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"version": VERSION, "copies": copies}, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _key(receiver: str, source: str, folder: str) -> str:
    return f"{receiver}|{source}|{folder}"


def _original(s) -> list:
    try:
        st = os.stat(s.path)
        return [st.st_size, st.st_mtime_ns, s.title or ""]
    except OSError:
        return [None, None, s.title or ""]


# --------------------------------------------------------------------------
# One pass
# --------------------------------------------------------------------------


_pass_lock = threading.Lock()


def run(sessions=None, env=None, *, state: str | None = None, home: str | None = None,
        now: float | None = None) -> dict:
    """One pass: write, rewrite and remove copies so each receiving agent's
    list is what the switch and the bound say. ``sessions`` and ``env``: the
    history's (the host's live history); read here when the switch is on and
    they are not given. Counts of what it did."""
    from orbital_plugin.core import agents, carried, events, settings, short_session
    from orbital_plugin.core.agents.base import ListJob
    state = state or paths.state_dir()
    home = home if home is not None else paths.scan_home()
    done = {"written": 0, "rewritten": 0, "kept": 0, "removed": 0, "unchanged": 0,
            "theirs": 0, "touched": 0}
    with _pass_lock:
        conf = settings.read(state)
        on = {a.slug: a for a in receivers()} if settings.listed_on(data=conf) else {}
        copies = load(state)
        if not on and not copies:
            return done
        before = json.dumps(copies, sort_keys=True)
        want: dict = {}
        if on:
            if sessions is None:
                from agent_os.onboarding.history import HistoryScanner

                from orbital_plugin.core.scan import SOURCES, prepare_cache
                prepare_cache(state)
                scanner = HistoryScanner(state, home=home, sources=list(SOURCES))
                sessions, env = scanner.collect(), scanner.env()
            t = now if now is not None else events.now().timestamp()
            hidden = _hidden()
            for slug, a in on.items():
                for (ref, folder), got in wanted(sessions, env, slug, now=t,
                                                 hidden=hidden).items():
                    want[_key(slug, ref, folder)] = (a, ref, *got)

        # What should be there: the writes, per receiving agent.
        writes: dict[str, list] = {}
        for key, (a, ref, s, folder, at) in want.items():
            e = copies.get(key)
            orig = _original(s)
            if e is not None and (e.get("gone") or e.get("theirs")):
                continue
            if e is not None:
                fp = a.listed_fingerprint(e["path"])
                if fp is None:
                    e["gone"] = True
                    continue
                if e.get("original") == orig:
                    done["unchanged"] += 1
                    continue
                if e.get("wrote") is None or fp != e["wrote"]:
                    c = carried.of(a.slug, e["path"])
                    if c is None or c.continued:
                        e["theirs"] = True
                        done["theirs"] += 1
                    else:
                        done["touched"] += 1
                    continue
            source = agents.get(s.agent)
            short = short_session.for_session(source, s) if source is not None else None
            if short is None:
                continue
            job = ListJob(short, folder, at, e["wrote"] if e is not None else None,
                          e["path"] if e is not None else None)
            writes.setdefault(a.slug, []).append((key, e, ref, folder, orig, job))

        # What should no longer be there: the removals, per agent.
        removals: dict[str, list] = {}
        for key, e in list(copies.items()):
            if key in want:
                continue
            a = agents.get(e.get("agent") or "")
            if a is None or not a.lists_others or e.get("gone") or e.get("theirs"):
                del copies[key]
                continue
            fp = a.listed_fingerprint(e["path"])
            if fp is None:
                del copies[key]
                continue
            untouched = e.get("wrote") is not None and fp == e["wrote"]
            if not untouched:
                c = carried.of(a.slug, e["path"])
                if c is None or c.continued:
                    del copies[key]         # theirs: never touched again
                    done["theirs"] += 1
                    continue
                if a.slug in on:
                    done["touched"] += 1    # opened, not continued: removed when switched off
                    continue
            removals.setdefault(a.slug, []).append((key, e["path"]))

        # Each agent's changes at once, by its own route.
        for slug in [s for s in agents.known_slugs() if s in writes or s in removals]:
            a = agents.get(slug)
            w, r = writes.get(slug, []), removals.get(slug, [])
            try:
                results, removed = a.relist([x[-1] for x in w], [p for _k, p in r], home=home,
                                            state=state)
            except Exception:
                logger.exception("%s's list was not changed", a.name)
                continue
            for (key, e, ref, folder, orig, _job), got in zip(w, results):
                if isinstance(got, FileExistsError):
                    if e is None and got.filename:
                        # There already (a state file lost): not known to be
                        # untouched, so never rewritten; removed when
                        # switched off unless continued.
                        copies[key] = {"agent": slug, "source": ref, "folder": folder,
                                       "path": got.filename, "wrote": None, "original": orig}
                    continue            # touched a moment ago: left as it is
                if isinstance(got, BaseException):
                    logger.warning("a copy was not written: %s", got)
                    continue
                if got is None:
                    continue
                sid, path, *rest = got
                if rest and rest[0] is False:
                    if e is not None:   # the route cannot update it: left as it is
                        e["original"] = orig
                        done["kept"] += 1
                    continue
                copies[key] = {"agent": slug, "source": ref, "folder": folder, "id": sid,
                               "path": path, "wrote": a.listed_fingerprint(path),
                               "original": orig}
                done["rewritten" if e is not None else "written"] += 1
            for (key, _path), err in zip(r, removed):
                if err is None:
                    del copies[key]
                    done["removed"] += 1
                else:
                    logger.warning("a copy was not removed: %s", err)

        if json.dumps(copies, sort_keys=True) != before:
            save(copies, state)
    return done


def _hidden() -> tuple:
    """The agents hidden in setup: their sessions are written nowhere."""
    try:
        from orbital_plugin.setup.store import StoreError, choose_route
        try:
            return tuple(choose_route().hidden_agents())
        except StoreError:
            return ()
    except Exception:
        return ()


# --------------------------------------------------------------------------
# In the host
# --------------------------------------------------------------------------


class Lister:
    """Runs ``run`` on a thread of its own when kicked (the host's first
    read done, each re-read of the history, the switch changed), one pass at
    a time; a kick during a pass runs one more after it."""

    def __init__(self, live):
        self.live = live
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._again = False
        self.last: dict | None = None

    def kick(self) -> None:
        with self._lock:
            if self._thread is not None:
                self._again = True
                return
            self._thread = threading.Thread(target=self._loop, name="listed", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        while True:
            while not self.live.wait(60.0):
                pass                    # the first read is still going
            try:
                scanner = self.live.scanner
                self.last = run(scanner.sessions(), scanner.env())
            except Exception:
                logger.exception("other agents' sessions were not listed")
            with self._lock:
                if not self._again:
                    self._thread = None
                    return
                self._again = False
