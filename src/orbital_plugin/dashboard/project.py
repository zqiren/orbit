# SPDX-License-Identifier: GPL-3.0-or-later
"""The project page's data: Memory, Artifacts, Sessions (and the artifact
page's lineage).

* **Sessions** are the ones the dashboard's analysis places in the project
  (``LiveHistory.dashboard_analysis``: the app's analysis with the sessions
  the Orbital app started counted), of the agents shown.
* **Artifacts** are the files those sessions made or edited, by the front
  page's rule (``core/artifacts.py``: the Markdown, HTML and document files
  of the reader's ``edits`` and ``creates``, and those the sessions'
  commands made as the search index found them; the agents' own notes left
  out), each with its lineage: one row per session that wrote it.
* **Sessions an agent started** (``core/origin.py``) come after the
  person's own, each under the session that started it when that is known.
* **Didn't finish** is the app's rule (``select_left_off``: abnormal stops of
  the last 30 days, at most three, never the "last time" session); each
  session also carries the reader's own verdict on its last turn (``stop``).
* **Memory** is ``core/memory.py``.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

from agent_os.onboarding.history import resets_at_if_future

from orbital_plugin.core import agents, artifacts as artifact_rule, handover, memory, origin
from orbital_plugin.dashboard.front import _inside, _sid, _title, _unfinished


def _at(s) -> str | None:
    return s.ended_at or s.last_user_at


def _stop(s, now: datetime) -> dict | None:
    if s.stop is None:
        return None
    return {"cause": s.stop.cause, "resets_at": resets_at_if_future(s.stop, now)}


def _rel(path: str, workspace: str) -> str | None:
    return os.path.relpath(path, workspace).replace(os.sep, "/") if _inside(path, workspace) else None


def build(members: list, *, workspace: str, env, tokens: dict, now: datetime,
          made=None) -> dict:
    """``{"sessions", "artifacts", "by_agent"}`` for one project's sessions.
    ``made``: the files each session's commands made, as the search index
    found them (``search.made``); in a lineage such a file's row has its own
    time, one edit, and ``created`` when it was born while the session ran."""
    unfinished = _unfinished(members, now)
    started = origin.started_by(members, workspace)
    arts: dict[str, dict] = {}
    sessions = []
    for s in members:
        ref = _sid(s)
        by_command = (made or {}).get(ref, {})
        written = artifact_rule.of_session(s, env, by_command)     # core/artifacts.py
        for path in written:
            a = arts.setdefault(path, {"path": path, "rel": _rel(path, workspace),
                                       "name": os.path.basename(path), "lineage": []})
            if path in by_command:
                at, created = by_command[path]
                a["lineage"].append({"session": ref, "agent": s.agent, "title": _title(s),
                                     "at": at or _at(s), "edits": 1, "created": created})
                continue
            edits = int(s.edits.get(path, 0)) + int(s.creates.get(path, 0))
            a["lineage"].append({"session": ref, "agent": s.agent, "title": _title(s),
                                 "at": _at(s), "edits": max(1, edits),
                                 "created": int(s.creates.get(path, 0)) > 0})
        n = tokens.get(s.path)
        sessions.append({
            "id": ref, "agent": s.agent, "title": _title(s),
            "started_at": s.started_at, "ended_at": _at(s),
            # The reader's count of turns with the user's own words.
            "turns": s.user_turns,
            "tokens": n,
            "artifacts": len(written),
            "branch": s.branch,
            "unfinished": ref in unfinished,
            "stop": _stop(s, now),
            # started by an agent, not the person (core/origin.py), and by which session
            "by_agent": (s.agent, s.native_id) in started,
            "parent": started.get((s.agent, s.native_id)),
        })
    sessions = origin.order(sessions, at="ended_at")

    out_arts = []
    for a in arts.values():
        a["lineage"].sort(key=lambda r: r["at"] or "", reverse=True)
        by: dict[str, int] = {}
        for r in a["lineage"]:
            by[r["agent"]] = by.get(r["agent"], 0) + r["edits"]
        dated = [r["at"] for r in a["lineage"] if r["at"]]
        made = [r for r in a["lineage"] if r["created"]]
        out_arts.append({
            **a,
            "dir": os.path.dirname(a["rel"]) if a["rel"] else None,
            "exists": os.path.isfile(a["path"]),
            "agents": by, "edits": sum(by.values()), "sessions": len(a["lineage"]),
            "first_at": min(dated) if dated else None, "at": max(dated) if dated else None,
            # The earliest session that created it, when one did.
            "created_by": min(made, key=lambda r: r["at"] or "~")["session"] if made else None,
        })
    out_arts.sort(key=lambda x: (x["at"] or "", x["path"]), reverse=True)

    by_agent: dict[str, dict] = {}
    for s in sessions:
        b = by_agent.setdefault(s["agent"], tally(s["agent"]))
        b["sessions"] += 1
        if b["tokens"] is not None:
            b["tokens"] += s["tokens"] or 0
    for a in out_arts:
        for slug, n in a["agents"].items():
            b = by_agent.setdefault(slug, tally(slug))
            b["artifacts"] += 1
            b["edits"] += n
    return {"sessions": sessions, "artifacts": out_arts, "by_agent": by_agent}


def tally(slug: str) -> dict:
    """One agent's empty counts on the project page; ``tokens`` None for an
    agent with no token reader (no figure, never zero)."""
    a = agents.get(slug)
    return {"sessions": 0, "tokens": 0 if a is not None and a.tokens is not None else None,
            "artifacts": 0, "edits": 0, "entries": 0}


def count_entries(mem: dict, by_agent: dict, shown: list[str]) -> None:
    """Add each agent's memory entries (the ``by`` mark) to ``by_agent``."""
    for f in mem["files"]:
        for e in f["entries"]:
            slug = e.get("by")
            if slug in shown:
                b = by_agent.setdefault(slug, tally(slug))
                b["entries"] += 1


def header(project: dict, workspace: str, shown: list[str]) -> dict:
    from agent_os.onboarding.import_scanner import path_key
    return {
        "id": project.get("project_id"), "key": path_key(workspace),
        "name": project.get("name") or os.path.basename(workspace.rstrip(os.sep)) or workspace,
        "workspace": workspace, "exists": os.path.isdir(workspace),
        "agents": shown, "agents_info": [agents.get(a).info() for a in shown],
    }


def page(dash, project_id: str) -> dict:
    """The whole project page."""
    from orbital_plugin.core import events
    project = dash.project(project_id)
    workspace = os.path.normpath(project["workspace"])
    shown = dash.shown()
    mem = memory.read_memory(workspace)
    out = {"status": "scanning", "project": header(project, workspace, shown), "memory": mem}
    if not dash.ready():
        return out
    now = events.now()
    data = build(dash.members(workspace), workspace=workspace, env=dash.env(),
                 tokens=dash.tokens(), now=now, made=dash.made())
    count_entries(mem, data["by_agent"], shown)
    out.update({"status": "ready", "now": now.astimezone(timezone.utc).isoformat(), **data})
    return out


def artifact(dash, project_id: str, path: str) -> dict:
    """One file's lineage, for the artifact page (``path`` relative to the
    project folder, as the file viewer names it, or absolute)."""
    from orbital_plugin.core import events
    from orbital_plugin.server import HTTPError
    project = dash.project(project_id)
    workspace = os.path.normpath(project["workspace"])
    if not isinstance(path, str) or not path:
        raise HTTPError(422, "path is required")
    target = os.path.normpath(path if os.path.isabs(path) else os.path.join(workspace, path))
    rel = _rel(target, workspace)
    base = {"status": "scanning", "path": target, "rel": rel, "name": os.path.basename(target),
            "is_artifact": False, "lineage": [], "agents": {}, "edits": 0, "sessions": 0,
            "exists": os.path.isfile(target), "created_by": None, "first_at": None, "at": None,
            "dir": os.path.dirname(rel) if rel else None}
    if not dash.ready():
        return base
    data = build(dash.members(workspace), workspace=workspace, env=dash.env(),
                 tokens=dash.tokens(), now=events.now(), made=dash.made())
    for a in data["artifacts"]:
        if os.path.normpath(a["path"]) == target:
            # Each row's "Continue in" (core/handover.py ``offered``): the
            # agents that open that session with one click, nothing typed.
            by_ref = {_sid(s): s for s in dash.members(workspace)}
            hidden = dash.hidden()
            lineage = [{**r, "continue_in": handover.offered(by_ref[r["session"]], hidden)
                        if r["session"] in by_ref else []} for r in a["lineage"]]
            return {"status": "ready", "is_artifact": True, **a, "lineage": lineage}
    return {**base, "status": "ready"}
