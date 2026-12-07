# SPDX-License-Identifier: GPL-3.0-or-later
"""The front page's data: every project in the shared setup with its
sessions, tokens, learnings and the files its sessions made, and what
changed since the last visit. All of it read from disk; nothing is
estimated and no model is called.

* Projects are the setup's non-scratch projects; a project's sessions are the
  ones the app's analysis places in its folder, counting the sessions the
  Orbital app started, which the app's noise rule drops
  (``LiveHistory.dashboard_analysis``). The rest of that rule applies.
* Agents the user hid in setup are left out of everything.
* Tokens are what each agent recorded (``core/tokens.py``). An agent with no
  token reader has no token figure: it is left out of every ``tokens``
  (and ``growth``) map, never given zero.
* Learnings are the entries of the project's ``orbital/DECISIONS.md`` and
  ``orbital/LESSONS.md``, counted by the app's ``memory_entries``.
* "Didn't finish" is the app's rule (``select_left_off``), per project, as
  ``orbital scan`` applies it.
* Since the last visit: the difference against the most recent visit in the
  event log dated before today (local time); none without such a visit.
* Sessions an agent started (``core/origin.py``) come after the person's
  own, each under the session that started it when that is known.
* ``latest``: the person's last three sessions across projects, each with
  the newest of its files on disk (``newest_file``), for the first screen.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta

from agent_os.agent.memory_entries import entry_count
from agent_os.onboarding.history import LeftOffEntry, select_left_off
from agent_os.onboarding.import_scanner import path_key

from orbital_plugin.core import agents, artifacts as artifact_rule, events, origin

TITLE_MAX = 200
# The front page's "latest" line: the last sessions the person had, across
# projects, each with the newest of its files.
LATEST_N = 3
# The rule the figures are counted by, stored with each visit: 2 counts the
# sessions Orbital started (1, before, did not). A visit counted by another
# rule is never the baseline, so the change does not read as growth.
COUNTS = 2
# The list's order after growth: sessions in the last eight weeks (the
# prototype's "recent").
RECENT_DAYS = 56


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _title(s) -> str:
    text = s.title or s.first_user_text or ""
    text = " ".join(text.split())
    return text[:TITLE_MAX]


def _sid(s) -> str:
    return f"{s.agent}:{s.native_id}"


_counted: dict[str, tuple] = {}     # memory file -> (mtime_ns, size, entries)


def _entries(path: str, key: str) -> int:
    """The entries of one memory file, counted again only when it changed
    (the page is built every few hundred ms while the first read runs)."""
    try:
        st = os.stat(path)
    except OSError:
        return 0
    got = _counted.get(path)
    if got and got[0] == st.st_mtime_ns and got[1] == st.st_size:
        return got[2]
    try:
        with open(path, encoding="utf-8") as fh:
            n = entry_count(fh.read(), key)
    except (OSError, UnicodeDecodeError):
        return 0
    _counted[path] = (st.st_mtime_ns, st.st_size, n)
    return n


def learnings(workspace: str) -> tuple[int, int]:
    """(decisions, lessons): entries in the project's memory files."""
    return (_entries(os.path.join(workspace, "orbital", "DECISIONS.md"), "decisions"),
            _entries(os.path.join(workspace, "orbital", "LESSONS.md"), "lessons"))


def _unfinished(sessions, now: datetime) -> set[str]:
    # scan._entry: the app's left-off entry of a native session.
    entries = [LeftOffEntry(session_id=_sid(s), agent=s.agent, user_text=s.last_user_text,
                            at=s.ended_at or s.last_user_at, stop=s.stop, branch=s.branch)
               for s in sessions]
    return {e.session_id for e in select_left_off(entries, now=now)["unfinished"]}


def _inside(path: str, folder: str) -> bool:
    folder = folder.rstrip(os.sep)
    return path == folder or path.startswith(folder + os.sep)


def build(*, registry: list[dict], hidden: set[str], analysis, env, tokens: dict,
          home: str, now: datetime, baseline: dict | None, partial: bool = False,
          with_artifacts: bool = True, present=None, made=None) -> dict:
    """The page's data, JSON-ready. ``registry`` is the setup's projects,
    ``analysis`` the app's analysis without the hidden agents, ``tokens`` the
    session file -> tokens map, ``baseline`` the visit to compare with.

    ``partial``: the page while the first read runs (``routes.FrontPage``),
    from what is read so far: the same figures by the same rules, without
    the list of sessions (and "didn't finish", which needs them all); the
    files only ``with_artifacts`` (the Tree draws them).

    ``present``: of a list of slugs, the agents on this machine
    (``LiveHistory.present``); the page shows the agents Orbit reads that are
    present and not hidden. None: every agent Orbit reads counts as present.

    ``made``: the files each session's commands made, as the search index
    found them (``search.made``), counted with the files its tools wrote."""
    shown = [a for a in agents.readable_slugs() if a not in hidden]
    if present is not None:
        shown = present(shown)
    # The shown agents that have a token figure (core/agents ``tokens``).
    counted = [a for a in shown if agents.get(a).tokens is not None]
    by_folder = {path_key(root): fp for root, fp in analysis.projects.items()}
    base_agents = set((baseline or {}).get("agents") or [])
    base_projects = (baseline or {}).get("projects") or {}

    projects, sessions_out, artifacts = [], [], {}
    written_by: dict[str, list[str]] = {}
    recent_from = now - timedelta(days=RECENT_DAYS)
    for p in registry:
        if p.get("is_scratch"):
            continue
        workspace = p.get("workspace") or ""
        pid = p.get("project_id") or workspace
        fp = by_folder.get(path_key(workspace)) if workspace else None
        members = [s for s in (fp.sessions if fp else []) if s.agent in shown]
        unfinished = _unfinished(members, now) if not partial else set()
        started = origin.started_by(members, workspace) if not partial else {}
        tok = {a: 0 for a in counted}
        count = {a: 0 for a in shown}
        first = last = None
        for s in members:
            n = tokens.get(s.path)
            if n and s.agent in tok:
                tok[s.agent] += n
            count[s.agent] += 1
            if s.started_at and (first is None or s.started_at < first):
                first = s.started_at
            at = s.ended_at or s.last_user_at
            if at and (last is None or at > last):
                last = at
            files = 0
            mine = []
            by_command = (made or {}).get(_sid(s), {})
            for path in artifact_rule.of_session(s, env, by_command):     # core/artifacts.py
                n_edits = int(s.edits.get(path, 0)) + int(s.creates.get(path, 0))
                a = artifacts.setdefault(path, {"path": path, "project": pid, "agents": {},
                                                "sessions": set(), "at": None, "first_at": None})
                a["agents"][s.agent] = a["agents"].get(s.agent, 0) + max(1, n_edits)
                a["sessions"].add(_sid(s))
                # a file a command made: its own time (core/search.py ``made``)
                when = (by_command[path][0] or at) if path in by_command else at
                if when and (a["at"] is None or when > a["at"]):
                    a["at"] = when
                # the earliest session that wrote it: the Tree marks files made since the last visit
                first_at = s.started_at or at
                if first_at and (a["first_at"] is None or first_at < a["first_at"]):
                    a["first_at"] = first_at
                files += 1
                mine.append(path)
            if partial:
                continue
            key = (s.agent, s.native_id)
            sessions_out.append({
                "id": _sid(s), "agent": s.agent, "project": pid, "title": _title(s),
                "tokens": n, "at": at, "unfinished": _sid(s) in unfinished, "files": files,
                # started by an agent, not the person (core/origin.py), and by which session
                "by_agent": key in started, "parent": started.get(key),
            })
            written_by[_sid(s)] = mine
        dec, les = learnings(workspace) if workspace else (0, 0)

        growth = new_sessions = new_learnings = None
        then = base_projects.get(path_key(workspace)) if workspace else None
        if isinstance(then, dict):
            t_tok, t_ses = then.get("tokens") or {}, then.get("sessions") or {}
            growth = {a: max(0, tok[a] - int(t_tok.get(a, 0))) if a in base_agents else 0
                      for a in counted}
            new_sessions = sum(max(0, count[a] - int(t_ses.get(a, 0)))
                               for a in shown if a in base_agents)
            new_learnings = max(0, dec + les - int(then.get("learnings") or 0))
        projects.append({
            "id": pid, "key": path_key(workspace) if workspace else pid,
            "name": p.get("name") or os.path.basename(workspace.rstrip(os.sep)) or workspace,
            "workspace": workspace, "tokens": tok, "sessions": count,
            "decisions": dec, "lessons": les, "first_at": first, "last_at": last,
            "growth": growth, "new_sessions": new_sessions, "new_learnings": new_learnings,
            "recent": sum(1 for s in members
                          if (_parse(s.ended_at or s.last_user_at) or recent_from) >= recent_from
                          and (s.ended_at or s.last_user_at)),
        })

    since = None
    if baseline is not None:
        grew = [p for p in projects if p["growth"] is not None
                and (sum(p["growth"].values()) > 0 or (p["new_sessions"] or 0) > 0)]
        since = {
            "date": baseline.get("date"),
            "tokens": {a: sum((p["growth"] or {}).get(a, 0) for p in projects) for a in counted},
            "sessions": sum(p["new_sessions"] or 0 for p in projects),
            "learnings": sum(p["new_learnings"] or 0 for p in projects),
            "projects": len(grew),
        }

    workspaces = {p["id"]: p["workspace"] for p in projects}
    arts = []
    for a in (artifacts.values() if with_artifacts else ()):
        path, ws = a["path"], workspaces.get(a["project"], "")
        rel = os.path.relpath(path, ws) if ws and _inside(path, ws) else None
        arts.append({"path": path, "rel": rel, "project": a["project"], "agents": a["agents"],
                     "sessions": len(a["sessions"]), "at": a["at"], "first_at": a["first_at"]})
    arts.sort(key=lambda x: (x["at"] or "", x["path"]), reverse=True)
    sessions_out = origin.order(sessions_out)
    latest = [{**r, "file": newest_file(written_by.get(r["id"], []), workspaces.get(r["project"], ""))}
              for r in sessions_out if not r["by_agent"]][:LATEST_N]

    firsts = [p["first_at"] for p in projects if p["first_at"]]
    return {
        "status": "ready",
        "now": now.isoformat(),
        "home": home,
        "agents": shown,
        # Each shown agent's name and what it can do (core/agents), for the
        # page's labels and for features that degrade per agent.
        "agents_info": [agents.get(a).info() for a in shown],
        "first_at": min(firsts) if firsts else None,
        "totals": {
            "tokens": {a: sum(p["tokens"][a] for p in projects) for a in counted},
            "sessions": {a: sum(p["sessions"][a] for p in projects) for a in shown},
            "decisions": sum(p["decisions"] for p in projects),
            "lessons": sum(p["lessons"] for p in projects),
            "projects": len(projects),
        },
        "since": since,
        "projects": projects,
        "sessions": sessions_out,
        "latest": latest,
        "artifacts": arts,
    }


def newest_file(paths: list[str], workspace: str) -> dict | None:
    """``{"path", "rel"}`` of the file of ``paths`` changed last on disk (the
    newest of a session's files), or None when none of them is there."""
    best, best_t = None, -1.0
    for p in paths:
        try:
            st = os.stat(p)
        except OSError:
            continue
        if os.path.isfile(p) and st.st_mtime > best_t:
            best, best_t = p, st.st_mtime
    if best is None:
        return None
    rel = os.path.relpath(best, workspace).replace(os.sep, "/") \
        if workspace and _inside(best, workspace) else None
    return {"path": best, "rel": rel}


def snapshot(data: dict) -> dict:
    """The visit line's per-project totals, from what the page showed."""
    return {p["key"]: {"tokens": p["tokens"], "sessions": p["sessions"],
                       "learnings": p["decisions"] + p["lessons"]}
            for p in data["projects"] if p.get("key")}


def record_visit(data: dict, at: datetime, state: str | None = None) -> None:
    events.append({"event": "visit", "at": at.isoformat(), "date": events.local_date(at),
                   "counts": COUNTS, "agents": data["agents"], "projects": snapshot(data)},
                  state)
