# SPDX-License-Identifier: GPL-3.0-or-later
"""The launcher's data feed: what the floating launcher reads from the host
(``host.build_server``), and the few things it asks the host to do. The
launcher finds a session or starts an agent in a folder; the one text it
sends is a task typed in its Sessions tab's text area, as a new session's
first message (``POST /api/plugin/launcher/new``, ``docs/architecture.md``
§35). It never hosts a conversation.

Read only, small, never waiting on a scan or a refresh:

* ``GET /api/plugin/launcher/sessions``: every session of every agent Orbit
  reads, in a project or not, newest first, one state each, and whether its
  own agent reopens it with nothing typed (``reopens``). Its line
  (``reply``) is its result: the agent's final message of its last reply
  (the index's ``final_at``, ``AgentAdapter.final_message``), cleaned of
  markdown and filled to 160 characters (``result_of``, ``line_of``;
  docs/evidence/result-line/REPORT.md §4 steps 1, 2, 3 and 5); ``more``:
  the result is longer than that.
* ``GET /api/plugin/launcher/result?session=<ref>``: what the selected
  row opens to, the result as paragraphs and list items (``opened``).
* ``GET /api/plugin/launcher/artifacts``: the files agents made for a person
  to read (``core/artifacts.py``), newest written first.
* ``GET /api/plugin/launcher/projects``: the setup's projects, most recently
  active first, with the three agents used there last.
* ``GET /api/plugin/launcher/agents``: the agents, whether each can be
  started here, whether another agent's session can be continued in it with
  nothing typed (``receives``), whether a typed task can be its first
  message (``takes_message``), and its room left (``core/room.py``); for
  those that can,
  the places it opens in here and the one a new session lands in
  (``core/places.py``).
* ``GET /api/plugin/launcher/place?session=<ref>``: where a session ran.
* ``GET /api/plugin/launcher/app-icon?agent=<slug>``: the icon of the
  agent's own desktop app as installed here (a PNG; ``core/places.py``
  ``app_icon``), for the picker's desktop-app line; 404 for an agent that
  cannot be started here, has no desktop app here, or an app with no icon.

A fresh read of the agents (the panel opening) and a start or a send also
ask the host to look at the sessions again soon (``LiveHistory.look_soon``,
in the background), so a session started since the host's last read is in
the lists within seconds; no list request waits on that look.

Each list takes ``q`` (typed words; every word must appear), ``limit``
(1-200, default 50) and ``offset``. The lists are read from the search
index (``core/search.py``), which holds every session; until its first
refresh is done they hold what is indexed so far (``complete`` says so).
A word is found in a session's title, project, folder or agent, or in
what was said in it (the index's words, matched as the dashboard's search
matches them: ``search.group_phrase``); in an artifact's path or project,
or in what was said in the round that wrote it or the one before
(``search.WORDS_WINDOW``). Typed words add ``said`` to each row: the
sentence the words were found in, when the title (an artifact: its path and
project) does not hold them all.

An artifact in no project is shown by the dashboard through ``GET
/api/plugin/artifact?path=`` (its file page) and ``GET
/api/plugin/artifact/content?path=`` (the viewer's content, read only;
a PDF, Word or Excel file's bytes from ``GET /api/plugin/artifact/preview
?path=``): only a path the index lists as an artifact (``Feed.listed``),
nothing else on disk. An HTML artifact's page, its folder and the browser:
``dashboard/html.py`` (registered here).

What it does: ``POST /api/plugin/launcher/seen`` (the person looked at
these sessions, or marked one read; with ``{"all": true}``, every session
reading would change: the panel's "all read", ``Feed.readable``), ``POST
/api/plugin/launcher/start`` and ``POST
/api/plugin/launcher/reveal`` for a folder that is in no project (a
project's own folder has ``POST /api/plugin/projects/{id}/start`` and
``POST /api/v2/projects/{id}/files/reveal``). A folder is accepted only
when a session Orbit read ran in it; the folder used is that session's
own record, never the request's text.

States, one per session, from what the files say: ``needs`` (the agent
waits on the person), ``running``, ``error`` (it stopped on a usage limit,
an unavailable model, or a network or sign-in failure, in the last 30
days), ``unread`` (``core/seen.py``). A live state comes from the agent's
adapter (``live_state``); an agent that cannot say has none. A task sent
with no window whose waiting is in no file also has the agent's last answer
about it (``core/sent.py``, asked after each look). Each session
row also says whether it ``counts`` on the launcher's mark (``Feed.counted``:
what is new and wants the person).

Nothing here names an agent.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time
from datetime import timedelta

from agent_os.onboarding.import_scanner import path_key

from orbital_plugin.core import agents, events, hostos, paths, places, room, search, seen, sent
from orbital_plugin.core.agents import endings
from orbital_plugin.server import HTTPError, LocalServer
from orbital_plugin.server.http import Response

LIMIT_DEFAULT = 50
LIMIT_MAX = 200
WORDS_MAX = 8
REPLY_CHARS = 160
# The stop causes that are a failure. The readers' ``interrupted`` and
# ``no_reply`` also cover a person's Esc and a turn still working, so they
# are never an error here.
FAILED = frozenset({"usage_limit", "model_unavailable", "network_auth"})
# The app's "didn't finish" window (history.py ``LEFT_OFF_WINDOW``).
ERROR_DAYS = 30
SEEN_MAX = 500
# "All read" reads the sessions list in pages of this many (``Feed.readable``).
READ_PAGE = LIMIT_MAX
# The sentence a search found a row by: at most this long, the match in view.
SAID_CHARS = 160
# A session one of whose turns holds a typed word (one ``group_phrase``).
_SAID_IN = ("s.id IN (SELECT t.session FROM turns_fts f JOIN turns t ON t.id = f.rowid"
            " WHERE turns_fts MATCH ?)")


logger = logging.getLogger(__name__)
# An error the feed answers around (an index it cannot read, an agent's live
# state that fails) is written down (the host's trail, trail.py) at most once
# per this many seconds per kind, so a broken index cannot fill the log.
WARN_SECONDS = 60.0
_warned: dict[str, float] = {}
_warned_lock = threading.Lock()
_clock = time.monotonic


def _warn(kind: str, what: str, *args) -> None:
    """Inside an ``except``: the error being handled, with its traceback,
    unless one of ``kind`` was written in the last ``WARN_SECONDS``."""
    now = _clock()
    with _warned_lock:
        last = _warned.get(kind)
        if last is not None and now - last < WARN_SECONDS:
            return
        _warned[kind] = now
    logger.warning(what, *args, exc_info=True)


def _phrases(words: list[str]) -> list[str | None]:
    """Each typed word as the index matches it (the last also as a prefix)."""
    return [search.group_phrase(w, last=i == len(words) - 1) for i, w in enumerate(words)]


def _like(word: str) -> str:
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _ts(value):
    return search._ts(value) if value else 0.0


class Feed:
    def __init__(self, live, dash, *, state: str | None = None):
        self.live = live
        self.dash = dash
        self.state = state or paths.state_dir()
        self._lock = threading.Lock()
        self._looking = threading.Lock()        # one fresh look at the machine at a time
        # (time, items, read, terminal, places.generation(), when its fresh look began or None)
        self._agents: tuple[float, list, bool, str | None, int, float | None] | None = None
        self._dispatched: tuple[tuple, set] | None = None

    # -- reading the index -------------------------------------------------

    def _con(self):
        path = search.index_path(self.state)
        if not os.path.isfile(path):
            return None
        return search._connect(path, write=False)

    @staticmethod
    def _complete(con) -> bool:
        row = con.execute("SELECT value FROM meta WHERE key='complete'").fetchone()
        return bool(row and row[0] == "1")

    def _hidden_sql(self) -> tuple[str, list]:
        hidden = sorted(self.dash.hidden())
        if not hidden:
            return "", []
        return " AND s.agent NOT IN (%s)" % ",".join("?" * len(hidden)), hidden

    def _names(self) -> dict[str, str]:
        """Project id -> name, from the setup (the index's copy may be older)."""
        return {p.get("project_id"): p.get("name") or os.path.basename(
            (p.get("workspace") or "").rstrip(os.sep)) for p in self.dash.projects()}

    @staticmethod
    def _place(project: str | None, workspace: str | None, names: dict, fallback=None):
        if project and (names.get(project) or fallback):
            return names.get(project) or fallback
        return os.path.basename((workspace or "").rstrip(os.sep)) or None

    # -- sessions -----------------------------------------------------------

    def sessions(self, words: list[str], limit: int, offset: int) -> dict:
        now = events.now()
        out = {"now": now.isoformat(), "complete": False, "total": 0, "offset": offset,
               "limit": limit, "sessions": []}
        con = self._con()
        if con is None:
            return out
        try:
            cols = search._columns(con, "sessions")
            c = {k: (f"s.{k}" if k in cols else "NULL") for k in
                 ("stopped", "by_agent", "elsewhere", "user_at", "started", "final_at",
                  "before_at")}
            where, args = "1=1", []
            hid, hargs = self._hidden_sql()
            where += hid
            args += hargs
            phrases = _phrases(words)
            for w, phrase in zip(words, phrases):
                slugs = [a.slug for a in agents.known() if w in a.name.lower() or w in a.slug]
                part = ("(lower(COALESCE(s.title,'')) LIKE ? ESCAPE '\\' OR lower(COALESCE(p.name,''))"
                        " LIKE ? ESCAPE '\\' OR lower(COALESCE(s.workspace,'')) LIKE ? ESCAPE '\\'")
                args += [_like(w)] * 3
                if slugs:
                    part += " OR s.agent IN (%s)" % ",".join("?" * len(slugs))
                    args += slugs
                if phrase:                  # or said in it
                    part += " OR " + _SAID_IN
                    args.append(phrase)
                where += " AND " + part + ")"
            base = f" FROM sessions s LEFT JOIN projects p ON p.id = s.project WHERE {where}"
            out["total"] = con.execute("SELECT COUNT(*)" + base, args).fetchone()[0]
            rows = con.execute(
                "SELECT s.id, s.ref, s.agent, s.native_id, s.path, s.title, s.project, s.workspace,"
                f" s.at, {c['stopped']}, {c['by_agent']}, {c['elsewhere']}, {c['user_at']},"
                f" {c['started']}, {c['final_at']}, {c['before_at']}, p.name" + base
                + " ORDER BY s.at DESC LIMIT ? OFFSET ?",
                [*args, limit, offset]).fetchall()
            keys = ("id", "ref", "agent", "native_id", "path", "title", "project", "workspace",
                    "at", "stopped", "by_agent", "elsewhere", "user_at", "started", "final_at",
                    "before_at", "pname")
            rows = [dict(zip(keys, r)) for r in rows]
            for r in rows:
                got = con.execute("SELECT text FROM turns WHERE session=? AND role='assistant'"
                                  " ORDER BY n DESC LIMIT 1", (r["id"],)).fetchone()
                # the agent's final message of its last reply, cleaned
                r["result"] = result_of(got[0], r["final_at"], r["before_at"],
                                        head=LINE_SOURCE) if got else []
                r["reply"] = line_of(r["result"])
            said = _said_in_sessions(con, rows, words, phrases) if words else {}
            out["complete"] = self._complete(con)
        except sqlite3.DatabaseError:
            _warn("index", "the search index could not be read (sessions); the list answers empty")
            return out
        finally:
            con.close()
        states = self.states(rows, now)
        counted = self.counted(rows, states)
        names = self._names()
        known = agents.known_slugs()
        for r in rows:
            project = r["project"] if not r["elsewhere"] and r["project"] else None
            own = agents.get(r["agent"]) if r["agent"] in known else None
            out["sessions"].append({
                "ref": r["ref"], "agent": r["agent"], "title": r["title"] or None,
                "project": project, "place": self._place(project, r["workspace"], names, r["pname"]),
                "folder": r["workspace"] or None, "at": r["at"], "reply": r["reply"],
                # The result is longer than its line: the selected row opens
                # to more of it (``GET …/result``).
                "more": len(flat(r["result"])) > REPLY_CHARS,
                "state": states.get(r["ref"]), "stopped": r["stopped"],
                "by_agent": bool(r["by_agent"]), "counts": r["ref"] in counted,
                # Its own agent reopens it with nothing typed (start.py's rule).
                "reopens": bool(own and own.reopen_id(r["native_id"], r["path"]))})
            if words:               # only with words typed: the answer without is as it was
                out["sessions"][-1]["said"] = said.get(r["id"])
        return out

    def result(self, ref) -> dict:
        """``{"session", "reply", "blocks"}``: what an opened row shows of a
        session's result, the same text its line was made from (``reply``,
        so the page can tell it is the row's), as ``opened`` blocks. 400 for
        a ref that is not one, 404 for one the index does not have (or of a
        hidden agent), 503 before the index exists."""
        if not isinstance(ref, str) or not ref or len(ref) > 300:
            raise HTTPError(400, "session is a session ref")
        con = self._con()
        if con is None:
            raise HTTPError(503, "Orbit is still reading the sessions")
        try:
            cols = search._columns(con, "sessions")
            at = {k: (f"s.{k}" if k in cols else "NULL") for k in ("final_at", "before_at")}
            hid, hargs = self._hidden_sql()
            row = con.execute(f"SELECT s.id, {at['final_at']}, {at['before_at']} FROM sessions s"
                              f" WHERE s.ref = ?{hid}", [ref, *hargs]).fetchone()
            if row is None:
                raise HTTPError(404, "no such session")
            got = con.execute("SELECT text FROM turns WHERE session=? AND role='assistant'"
                              " ORDER BY n DESC LIMIT 1", (row[0],)).fetchone()
        except sqlite3.DatabaseError:
            _warn("index", "the search index could not be read (a result); answered 503")
            raise HTTPError(503, "Orbit is still reading the sessions")
        finally:
            con.close()
        if not got:
            return {"session": ref, "reply": None, "blocks": []}
        # the line exactly as the list made it, and all of the result
        line = line_of(result_of(got[0], row[1], row[2], head=LINE_SOURCE))
        return {"session": ref, "reply": line, "blocks": opened(result_of(got[0], row[1], row[2]))}

    def states(self, rows: list[dict], now) -> dict[str, str]:
        """ref -> ``needs`` | ``running`` | ``error`` | ``unread``. A live
        state (the agent's own status) comes before an error the index last
        read: an agent running again has left that stop behind."""
        live: dict[str, str] = {}
        by_agent: dict[str, list] = {}
        for r in rows:
            by_agent.setdefault(r["agent"], []).append(r)
        for slug, group in by_agent.items():
            adapter = agents.get(slug)
            if adapter is None:
                continue
            try:
                got = adapter.live_state([(r["native_id"], r["path"]) for r in group],
                                         home=paths.home())
            except Exception:
                _warn("live " + slug, "%s: its live state could not be read; its rows have none", slug)
                got = None
            for r in group:
                if got and got.get(r["native_id"]):
                    live[r["ref"]] = got[r["native_id"]]
        # A task sent with no window whose waiting is in no file: the agent's
        # last answer, while the session's file says nothing newer
        # (core/sent.py). Waiting wins over running.
        try:
            asked = sent.live_states(rows, state=self.state)
        except OSError:
            asked = {}
        for ref, st in asked.items():
            if live.get(ref) != "needs":
                live[ref] = st
        cut = (now - timedelta(days=ERROR_DAYS)).timestamp()
        try:
            unread = seen.unread([r for r in rows if r["ref"] not in live],
                                 dispatched=self._dispatched_refs(), state=self.state)
        except OSError:
            unread = set()
        out = {}
        for r in rows:
            if r["ref"] in live:
                out[r["ref"]] = live[r["ref"]]
            elif r["stopped"] in FAILED and _ts(r["at"]) >= cut:
                out[r["ref"]] = "error"
            elif r["ref"] in unread:
                out[r["ref"]] = "unread"
        return out

    def counted(self, rows: list[dict], states: dict[str, str]) -> set[str]:
        """The refs that count on the launcher's mark: what is new and wants
        the person. ``needs`` always; ``unread`` (already new and unseen by
        its own rule); ``error`` only when the stop came after Orbit's first
        start here and the session was not seen since (``seen.
        new_since_seen``), so a month of old failures counts nothing and a
        seen one stops counting. Running never counts. The one rule: the
        mark's count (``launcher.attention_count``) reads it from the rows."""
        errors = [r for r in rows if states.get(r["ref"]) == "error"]
        try:
            fresh = seen.new_since_seen(errors, state=self.state) if errors else set()
        except OSError:
            fresh = set()
        return {ref for ref, st in states.items()
                if st in ("needs", "unread") or (st == "error" and ref in fresh)}

    def readable(self) -> list[str]:
        """The refs that reading would change, in the sessions list as the
        panel and the mark's count read it (``sessions``, a hidden agent's
        left out): ``unread``, and ``error`` while it ``counts``; never
        needs you or running. Every page from the newest, until a page
        reaches a session no newer than Orbit's first start here (nothing
        older can be unread or count) or the list ends. The panel's "all
        read" (``POST /api/plugin/launcher/seen {"all": true}``)."""
        try:
            since = _ts(seen.load(state=self.state)["since"])
        except OSError:
            return []
        out, offset = [], 0
        while True:
            got = self.sessions([], READ_PAGE, offset)
            rows = got["sessions"]
            out += [r["ref"] for r in rows if r["counts"] and r["state"] in ("unread", "error")]
            offset += len(rows)
            if len(rows) < READ_PAGE or offset >= got["total"] or _ts(rows[-1]["at"]) <= since:
                return out

    def _dispatched_refs(self) -> set:
        """``recap.dispatched_refs``, read again only when the log changed."""
        from orbital_plugin.core import recap
        try:
            st = os.stat(events.events_path(self.state))
            key = (st.st_mtime_ns, st.st_size)
        except OSError:
            return set()
        with self._lock:
            if self._dispatched and self._dispatched[0] == key:
                return self._dispatched[1]
        got = recap.dispatched_refs(self.state)
        with self._lock:
            self._dispatched = (key, got)
        return got

    # -- artifacts -----------------------------------------------------------

    def artifacts(self, words: list[str], limit: int, offset: int) -> dict:
        out = {"now": events.now().isoformat(), "complete": False, "total": 0, "offset": offset,
               "limit": limit, "artifacts": []}
        con = self._con()
        if con is None:
            return out
        try:
            wrote = "a.wrote_at" if "wrote_at" in search._columns(con, "artifacts") else "NULL"
            elsewhere = "s.elsewhere" if "elsewhere" in search._columns(con, "sessions") else "0"
            at = f"COALESCE({wrote}, s.at)"
            where, args = "1=1", []
            hid, hargs = self._hidden_sql()
            where += hid
            args += hargs
            own, oargs = "", []         # every word in its path or its project's name
            for w in words:
                own += (" AND (lower(a.path) LIKE ? ESCAPE '\\'"
                        " OR lower(COALESCE(p.name,'')) LIKE ? ESCAPE '\\')")
                oargs += [_like(w)] * 2
            # or the rest said when it was written: artifact row -> (time, turn)
            said = _said_for_artifacts(con, words, at, hid, hargs) if words else {}
            if said:
                where += f" AND ((1=1{own}) OR a.rowid IN (SELECT value FROM json_each(?)))"
                args += [*oargs, json.dumps(sorted(said))]
            else:
                where += own
                args += oargs
            base = (" FROM artifacts a JOIN sessions s ON s.id = a.session"
                    f" LEFT JOIN projects p ON p.id = s.project WHERE {where}")
            out["total"] = con.execute(f"SELECT COUNT(DISTINCT a.path){base}", args).fetchone()[0]
            rows = con.execute(
                f"SELECT a.path, MAX({at}) AS t, GROUP_CONCAT(DISTINCT s.agent),"
                f" COUNT(DISTINCT s.id){base} GROUP BY a.path ORDER BY t DESC, a.path"
                " LIMIT ? OFFSET ?", [*args, limit, offset]).fetchall()
            names = self._names()
            for apath, t, agents_csv, n in rows:
                out["artifacts"].append(self._artifact_row(con, apath, t, agents_csv, n, names,
                                                           at=at, elsewhere=elsewhere, hid=hid,
                                                           hargs=hargs))
            if words:               # only with words typed: the answer without is as it was
                lines = _said_lines(con, out["artifacts"], said, words, own, oargs, hid, hargs)
                for a in out["artifacts"]:
                    a["said"] = lines.get(a["path"])
            out["complete"] = self._complete(con)
        except sqlite3.DatabaseError:
            _warn("index", "the search index could not be read (artifacts); the list answers empty")
            return out
        finally:
            con.close()
        return out

    def _artifact_row(self, con, apath, t, agents_csv, n, names, *, at, elsewhere, hid, hargs):
        last = con.execute(
            f"SELECT s.ref, s.project, s.workspace, COALESCE({elsewhere}, 0), p.name"
            " FROM artifacts a JOIN sessions s ON s.id = a.session"
            " LEFT JOIN projects p ON p.id = s.project"
            f" WHERE a.path = ?{hid} ORDER BY {at} DESC LIMIT 1",
            [apath, *hargs]).fetchone()
        from orbital_plugin.core import artifacts as artifact_rule
        ref, project, workspace, other, pname = last
        project = project if project and not other else None
        return {"path": apath, "name": os.path.basename(apath),
                # markdown, html, pdf, slides, sheet or document
                "kind": artifact_rule.kind(apath),
                "project": project, "place": self._place(project, workspace, names, pname),
                "folder": workspace or None, "at": t,
                "agents": sorted((agents_csv or "").split(",")) if agents_csv else [],
                "sessions": n, "session": ref, "exists": os.path.isfile(apath)}

    # -- one artifact by its path (the dashboard's file page in no project) ----

    def listed(self, path) -> dict:
        """The artifact row (as the artifacts list gives it) of ``path``,
        only when the search index lists that exact path as an artifact a
        session Orbit read wrote, of an agent shown. Nothing else on disk is
        ever named by its absolute path here: 400 for a path that is not
        absolute and plain, 404 for one the index does not list (or a link,
        which could point anywhere), 503 before the index exists."""
        from orbital_plugin.core import artifacts as artifact_rule
        if not isinstance(path, str) or not path or len(path) > 4096 or "\x00" in path \
                or not os.path.isabs(path) or os.path.normpath(path) != path:
            raise HTTPError(400, "path must be an absolute path")
        if not artifact_rule.is_artifact(path) or os.path.islink(path):
            raise HTTPError(404, "not an artifact Orbit read")
        con = self._con()
        if con is None:
            raise HTTPError(503, "Orbit is still reading the sessions")
        try:
            wrote = "a.wrote_at" if "wrote_at" in search._columns(con, "artifacts") else "NULL"
            elsewhere = "s.elsewhere" if "elsewhere" in search._columns(con, "sessions") else "0"
            at = f"COALESCE({wrote}, s.at)"
            hid, hargs = self._hidden_sql()
            got = con.execute(
                f"SELECT a.path, MAX({at}), GROUP_CONCAT(DISTINCT s.agent), COUNT(DISTINCT s.id)"
                " FROM artifacts a JOIN sessions s ON s.id = a.session"
                f" WHERE a.path = ?{hid} GROUP BY a.path", [path, *hargs]).fetchone()
            if got is None:
                raise HTTPError(404, "not an artifact Orbit read")
            return self._artifact_row(con, *got, self._names(), at=at, elsewhere=elsewhere,
                                      hid=hid, hargs=hargs)
        except sqlite3.DatabaseError:
            _warn("index", "the search index could not be read (an artifact); answered 503")
            raise HTTPError(503, "Orbit is still reading the sessions")
        finally:
            con.close()

    def artifact(self, path) -> dict:
        """The file page's answer (the project route's shape, ``project.
        artifact``) for an artifact in no project: no lineage (its sessions
        have no project page to open), relative to nothing."""
        row = self.listed(path)
        return {"status": "ready", "path": path, "rel": None, "dir": None, "name": row["name"],
                "is_artifact": True, "exists": row["exists"], "lineage": [], "agents": {},
                "edits": 0, "sessions": row["sessions"], "first_at": None, "at": row["at"],
                "created_by": None, "project": row["project"], "place": row["place"],
                "folder": row["folder"], "session": row["session"]}

    def artifact_content(self, path) -> dict:
        """The file viewer's ``FileContent`` (``dashboard/files.py``
        ``content_of``: ``files/content``'s shapes, its size caps and its
        words) for a listed artifact, read only: Markdown as text, HTML as
        html, a PDF, Word or Excel file as a document read from
        ``artifact_preview``, any other (slides, Numbers, Pages) as the
        viewer's file card with its bytes to download."""
        from urllib.parse import quote

        from orbital_plugin.dashboard import files
        self.listed(path)
        if not os.path.isfile(path):
            raise HTTPError(404, "File not found")
        st = os.stat(path)
        revision = f"{st.st_mtime_ns:x}-{st.st_size:x}"
        return files.content_of(
            path, path, size=st.st_size, revision=revision, document_preview=True,
            preview_url=f"/api/plugin/artifact/preview?path={quote(path, safe='/')}&v={revision}",
            download_url=None, binary_download_url=None)

    def artifact_preview(self, path, req):
        """A listed document's bytes for the viewer's previewers
        (``files/preview``'s answer)."""
        from orbital_plugin.dashboard import files
        self.listed(path)
        if not os.path.isfile(path):
            raise HTTPError(404, "File not found")
        return files.preview_response(path, req)

    # -- projects ------------------------------------------------------------

    def projects(self, words: list[str], limit: int, offset: int) -> dict:
        out = {"now": events.now().isoformat(), "complete": False, "total": 0, "offset": offset,
               "limit": limit, "projects": []}
        last: dict[str, dict[str, str]] = {}      # project -> agent -> newest activity
        con = self._con()
        if con is not None:
            try:
                cols = search._columns(con, "sessions")
                only = " AND COALESCE(s.elsewhere, 0) = 0" if "elsewhere" in cols else ""
                hid, hargs = self._hidden_sql()
                for project, agent, at in con.execute(
                        "SELECT s.project, s.agent, MAX(s.at) FROM sessions s"
                        f" WHERE s.at IS NOT NULL{only}{hid} GROUP BY s.project, s.agent", hargs):
                    last.setdefault(project, {})[agent] = at
                out["complete"] = self._complete(con)
            except sqlite3.DatabaseError:
                _warn("index", "the search index could not be read (projects); the list answers without it")
            finally:
                con.close()
        rows = []
        for p in self.dash.projects():
            ws = p.get("workspace") or ""
            pid = p.get("project_id") or ws
            name = p.get("name") or os.path.basename(ws.rstrip(os.sep)) or ws
            hay = f"{name}\n{ws}".lower()
            if not all(w in hay for w in words):
                continue
            used = sorted((last.get(pid) or {}).items(), key=lambda x: x[1], reverse=True)
            rows.append({"id": pid, "name": name, "folder": ws,
                         "parent": os.path.dirname(ws.rstrip(os.sep)) or None,
                         "agents": [a for a, _at in used[:3]],
                         "at": used[0][1] if used else None})
        rows.sort(key=lambda r: r["name"])
        rows.sort(key=lambda r: _ts(r["at"]), reverse=True)   # never active: last, by name
        out["total"] = len(rows)
        out["projects"] = rows[offset:offset + limit]
        return out

    # -- agents --------------------------------------------------------------

    def agents_list(self, *, fresh: bool = False) -> dict:
        """The launcher's agents. Plain: what is known, at once (the last
        answer, unless what was found on this machine was dropped since,
        ``places.generation``, or it was made before the first read was done
        and that is done now); none yet, made now. ``fresh``: what is on
        this machine looked at again first (``places.look_again``: the
        programs, the apps, the terminals; ``present``), then made; fresh
        reads at the same moment look once (one begun after another was
        asked answers it). The panel reads both as it opens: the plain one
        to draw at once, the fresh one to update in place."""
        now = events.now()
        if fresh:
            # The panel is opening: the sessions are looked at again too, in
            # the background (``LiveHistory.look_soon``), so a session started
            # since the host's last read is in the lists it reads next.
            look = getattr(self.live, "look_soon", None)
            if look is not None:
                look((0.0,))
            asked = time.monotonic()
            with self._looking:
                with self._lock:
                    cached = self._agents
                if cached and cached[5] is not None and cached[5] >= asked:
                    return {"now": now.isoformat(), "agents": cached[1], "terminal": cached[3]}
                looked = time.monotonic()
                hidden = self.dash.hidden()
                places.look_again([a for a in agents.known() if a.slug not in hidden])
                self.live.forget_present()
                return self._make_agents(now, looked)
        ready = self.live.ready()
        with self._lock:
            cached = self._agents
        # An answer made before the first read is done is not reused once it
        # is: its places were only what was last learned.
        if cached and cached[4] == places.generation() and (cached[2] or not ready):
            return {"now": now.isoformat(), "agents": cached[1], "terminal": cached[3]}
        return self._make_agents(now, None)

    def _make_agents(self, now, looked: float | None) -> dict:
        """The agents list made now (``looked``: the time the fresh look
        that came before it began, None for a plain read)."""
        gen = places.generation()
        ready = self.live.ready()
        hidden = self.dash.hidden()
        slugs = [a.slug for a in agents.known() if (a.reads or a.starts) and a.slug not in hidden]
        present = self.live.present(slugs)
        by_agent: dict[str, list] = {}
        if ready:
            for s in sorted(self.live.scanner.sessions(),
                            key=lambda s: s.ended_at or s.last_user_at or "", reverse=True):
                by_agent.setdefault(s.agent, []).append(s)
        app = room.app_snapshots()
        everyone = [s for ss in by_agent.values() for s in ss]
        # The agents the person uses first: by the newest of their sessions
        # read and of Orbit's launches of them (an agent Orbit does not read
        # rises once it is started from here), then the rest in the
        # registry's order (sorted() is stable).
        last: dict[str, float] = {}
        for slug, ss in by_agent.items():
            last[slug] = _ts(ss[0].ended_at or ss[0].last_user_at)
        for x in places.launched(self.state):
            if isinstance(x.get("agent"), str) and isinstance(x.get("at"), (int, float)):
                last[x["agent"]] = max(last.get(x["agent"], 0.0), float(x["at"]))
        present = sorted(present, key=lambda slug: -last.get(slug, 0.0))
        items = []
        for slug in present:
            a = agents.get(slug)
            here = places.found(a)
            item = {"slug": slug, "name": a.name, "reads": a.reads, "starts": bool(here),
                    # Another agent's session can be continued in it with
                    # nothing typed (start.py's rule for the launcher).
                    "receives": bool(here) and a.receives_unsaid,
                    # A task typed in the launcher can be its first message:
                    # its module takes one and its command line is here (a
                    # desktop app is only opened, nothing typed into it).
                    "takes_message": a.takes_message and hostos.CLI in here,
                    "room": room.of_agent(a, by_agent.get(slug, []), now, app)}
            # Its newest session ended on something the person must fix
            # (core/agents/endings.py: the finer kind, and when).
            fault = endings.last_fault(a, by_agent.get(slug, []), now, days=ERROR_DAYS,
                                       home=paths.home())
            if fault:
                item["fault"] = fault
            if not here:
                # Why it cannot be started here: its command, or its desktop
                # app, is not found (an agent Orbit never starts says none).
                gone = _missing(a)
                if gone:
                    item["missing"] = gone
            if here:
                # Where it opens (core/places.py): the places here, the
                # command line first, and the one a new session lands in.
                item["places"] = here
                if hostos.APP in here:
                    places.warm_icon(a)     # the picker's line shows it
                    # Its desktop app: its name, how it opens from here (at
                    # the folder, or only the app itself), and whether its
                    # link opens a session too (a continue there).
                    item["app"] = {"name": places.app_name(a) or a.name, "opens": a.app_opens,
                                   "sessions": a.app_sessions}
                # Before the first read: where it was last learned.
                item["place"] = places.choose(a, sessions=everyone if ready else None,
                                              state=self.state)
            items.append(item)
        # The terminal a command line opens in, by its name (the picker's
        # other-place control names it).
        tid = places.terminal(self.state)
        terminal = next((t["name"] for t in places.terminals() if t["id"] == tid), None)
        with self._lock:
            self._agents = (time.monotonic(), items, ready, terminal, gen, looked)
        return {"now": now.isoformat(), "agents": items, "terminal": terminal}

    def indexed_file(self, ref: str) -> tuple[str | None, str | None]:
        """``(agent, session file)`` of the session ``ref`` as the index
        has it; ``(None, None)`` when it is not there."""
        try:
            con = self._con()
        except sqlite3.Error:
            _warn("index", "the search index could not be opened (a session's file); none is used")
            con = None
        if con is None:
            return None, None
        try:
            row = con.execute("SELECT agent, path FROM sessions WHERE ref=?", (ref,)).fetchone()
        except sqlite3.Error:
            _warn("index", "the search index could not be read (a session's file); none is used")
            row = None
        finally:
            con.close()
        return (row[0], row[1]) if row else (None, None)

    # -- a folder in no project ----------------------------------------------

    def folder_of(self, body: dict):
        """``(folder, its sessions)`` for the request's ``folder``: the
        folder as a session Orbit read recorded it, and every shown agent's
        session that ran there. 404 when no session ran there."""
        folder = body.get("folder")
        if not isinstance(folder, str) or not folder.strip() or len(folder) > 4096 \
                or "\x00" in folder or not os.path.isabs(folder):
            raise HTTPError(400, "folder must be an absolute path", kind="bad_request")
        self.live.start()
        if not self.live.ready():
            raise HTTPError(503, "Orbit is still reading the sessions", kind="reading")
        want = path_key(os.path.normpath(folder))
        shown = set(self.dash.shown())
        members = [s for s in self.live.scanner.sessions()
                   if s.agent in shown and s.cwd and path_key(os.path.normpath(s.cwd)) == want]
        if not members:
            raise HTTPError(404, "no session Orbit read ran in this folder", kind="folder_unknown")
        return os.path.normpath(members[0].cwd), members


def _missing(adapter) -> dict | None:
    """What is not found for an agent Orbit starts that ``places.found``
    finds nowhere here: ``{"command": name}`` (it opens in a terminal and
    its command is not found), ``{"app": True}`` (it opens only in its
    desktop app, and the app is not found); None for an agent Orbit never
    starts."""
    if not adapter.starts:
        return None
    if adapter.starts_in_terminal and adapter.command:
        return {"command": adapter.command}
    if adapter.app_opens:
        return {"app": True}
    return None


def _short(text: str | None) -> str | None:
    flat = " ".join((text or "").split())
    if not flat:
        return None
    return flat if len(flat) <= REPLY_CHARS else flat[:REPLY_CHARS - 1].rstrip() + "…"


# -- the result: the agent's final message, cleaned (docs/evidence/result-line/REPORT.md §4) --

# A cleaned final message shorter than this gives way to the turn's last
# text block before it (§4 step 2: "Recorded." after the real answer).
TRIVIAL_CHARS = 20
# How much of a final message the sessions list cleans for a row's line (all
# of it only when this much gives no more than a line).
LINE_SOURCE = 2000
_FENCE = re.compile(r"\s*(```|~~~)")
_HEADING = re.compile(r"#{1,6}\s")
_RULE = re.compile(r"([-*_=]\s*){3,}$")
_BOLD_ONLY = re.compile(r"(\*\*|__)([^*_]+)\1:?$")
_STOPS = (".", "。", "!", "！", "?", "？")
_QUOTE = re.compile(r">\s?")
# A list item's mark: a number as written (``1.`` ``1)`` before a space,
# ``1、``), a bullet before a space, a circled number.
_ITEM = re.compile(r"(\d+[.)](?=\s)|\d+、|[-*+•](?=\s)|[①-⑳])\s*")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_BARE_LINK = re.compile(r"<https?://[^>]*>")
_EMPHASIS = re.compile(r"\*\*|__|`")
# Where Chinese (or full-width punctuation) meets: no space when joined.
_WIDE = re.compile("[⺀-鿿豈-﫿＀-￯　-〿]")


def _inline(s: str) -> str:
    return _EMPHASIS.sub("", _BARE_LINK.sub("", _LINK.sub(r"\1", s)))


def _gap(a: str, b: str) -> str:
    """What goes between two pieces joined as one line: a space, none where
    Chinese meets."""
    return "" if _WIDE.match(a[-1]) or _WIDE.match(b[0]) else " "


def clean(md: str) -> list[dict]:
    """§4 step 1, line by line: the message as paragraphs (``{"t"}``) and
    list items (``{"t", "m"}``, ``m`` the number as written or ``•``). Code
    fences, table lines, headings, rules and a line that is only a bold span
    (not ending a sentence) are dropped; a quote's and a list item's mark
    taken off; a link becomes its words; ``**`` ``__`` and backticks go. A
    blank line ends a paragraph; its lines are joined (``_gap``)."""
    out: list[dict] = []
    fence = False
    para: list[str] = []            # the paragraph's lines, with what joins them (``_gap``)

    def flush():
        text = "".join(para).strip()
        if text:
            out.append({"t": text})
        para.clear()

    for raw in (md or "").split("\n"):
        if _FENCE.match(raw):
            fence = not fence
            flush()
            continue
        if fence:
            continue
        s = raw.strip()
        if not s or s.startswith("|") or _HEADING.match(s) or _RULE.match(s):
            flush()
            continue
        bold = _BOLD_ONLY.match(s)
        if bold and not bold.group(2).strip().endswith(_STOPS):
            flush()
            continue
        s = _QUOTE.sub("", s, count=1) if s.startswith(">") else s
        item = _ITEM.match(s)
        if item:
            flush()
            words = _inline(s[item.end():]).strip()
            if words:
                mark = item.group(1)
                out.append({"t": words, "m": "•" if mark in "-*+•" else mark})
            continue
        s = _inline(s).strip()
        if s:
            if para:
                para.append(_gap(para[-1], s))
            para.append(s)
    flush()
    return out


def flat(blocks: list[dict]) -> str:
    """The blocks as one line (§4 step 5): joined, whitespace collapsed."""
    parts: list[str] = []
    for b in blocks:
        if b.get("t"):
            if parts:
                parts.append(_gap(parts[-1], b["t"]))
            parts.append(b["t"])
    return " ".join("".join(parts).split())


def result_of(text: str | None, final_at: int | None, before_at: int | None, *,
              head: int | None = None) -> list[dict]:
    """The session's result as blocks (``clean``): the final message of its
    last reply (``text[final_at:]``, the index's ``final_at``; the whole
    reply when its agent's files cannot say), or, when that cleans to less
    than ``TRIVIAL_CHARS``, the text block before it (``text[before_at:
    final_at]``, §4 step 2). [] when there is nothing to say. ``head``: only
    the start of each text is cleaned while that gives more than a line
    (the list's rows need their line and whether there is more, never all
    of a long message)."""
    if not text:
        return []

    def cleaned(s: str) -> list[dict]:
        if head is not None and len(s) > head:
            got = clean(s[:head])
            if len(flat(got)) > REPLY_CHARS:
                return got
        return clean(s)
    if final_at is None or final_at < 0 or final_at > len(text):
        return cleaned(text)
    blocks = cleaned(text[final_at:])
    if len(flat(blocks)) < TRIVIAL_CHARS and before_at is not None and 0 <= before_at <= final_at:
        earlier = cleaned(text[before_at:final_at])
        if earlier:
            return earlier
    # nothing left of it (all code or a table, or the turn ended on a tool
    # call with no words before): the whole reply, cleaned the same way
    return blocks or cleaned(text)


def line_of(blocks: list[dict]) -> str | None:
    """The row's second line: the blocks filled into one line, cut at
    ``REPLY_CHARS`` with "…"."""
    return _short(flat(blocks))


# What an opened row is sent of a long result: its blocks from the start and
# from the end, about this many characters each, a gap between (the row
# shows its opening and its ending, never the middle).
OPENED_CHARS = 3000


def opened(blocks: list[dict]) -> list[dict]:
    """The blocks an opened row is given: all of them, or for a result
    longer than twice ``OPENED_CHARS`` its first and last blocks up to
    ``OPENED_CHARS`` each with ``{"gap": true}`` between. One block longer
    than that keeps its start, and its last sentences as a block of their
    own."""
    if sum(len(b["t"]) for b in blocks) <= 2 * OPENED_CHARS:
        return blocks
    if len(blocks) == 1:
        t = blocks[0]["t"]
        tail = t[-OPENED_CHARS:]
        m = re.search(r"(?<=[.!?])\s+|(?<=[。！？])", tail)
        return [{**blocks[0], "t": t[:OPENED_CHARS]}, {"gap": True},
                {"t": (tail[m.end():] if m and tail[m.end():].strip() else tail).strip()}]
    head, n = [], 0
    for b in blocks:
        if head and n + len(b["t"]) > OPENED_CHARS:
            break
        head.append(b if len(b["t"]) <= OPENED_CHARS else {**b, "t": b["t"][:OPENED_CHARS]})
        n += len(b["t"])
    tail, n = [], 0
    for b in reversed(blocks[len(head):]):
        if tail and n + len(b["t"]) > OPENED_CHARS:
            break
        tail.insert(0, b)
        n += len(b["t"])
    if len(head) + len(tail) < len(blocks):
        return head + [{"gap": True}] + tail
    return head + tail


# -- the sentence a search found a row by ---------------------------------------

# Where a sentence ends: . ! ? before a space (not the dot of a file name),
# the Chinese stops, a line break.
_SENTENCE_END = re.compile(r"[.!?](?=\s)|[。！？；]|\n")


def _matching_turns(con, phrase: str, sessions: list[int] | None = None):
    """``(turn id, session, n, role, round)`` of the turns holding one word."""
    rnd = "t.round" if "round" in search._columns(con, "turns") else "NULL"
    sql = (f"SELECT t.id, t.session, t.n, t.role, {rnd} FROM turns_fts f"
           " JOIN turns t ON t.id = f.rowid WHERE turns_fts MATCH ?")
    if sessions is None:
        return con.execute(sql, (phrase,)).fetchall()
    return con.execute(sql + " AND t.session IN (SELECT value FROM json_each(?))",
                       (phrase, json.dumps(sessions))).fetchall()


def _held(con, phrases, sessions=None) -> dict[int, list]:
    """turn id -> ``[session, n, role, round, {indexes of the words it holds}]``."""
    held: dict[int, list] = {}
    for i, phrase in enumerate(phrases):
        if phrase:
            for tid, sid, n, role, rnd in _matching_turns(con, phrase, sessions):
                held.setdefault(tid, [sid, n, role, rnd, set()])[4].add(i)
    return held


def _texts(con, tids) -> dict[int, str]:
    return dict(con.execute("SELECT id, text FROM turns WHERE id IN (SELECT value FROM json_each(?))",
                            (json.dumps(sorted(set(tids))),)).fetchall())


def _said_in_sessions(con, rows: list[dict], words: list[str], phrases) -> dict[int, str]:
    """session id -> the sentence said in it that the words were found in,
    for the shown sessions whose title does not hold every word. The turn
    holding most of the words the title lacks, then the earlier typed of
    them, then most words, then the newest."""
    titles = {r["id"]: (r["title"] or "").lower() for r in rows
              if not all(w in (r["title"] or "").lower() for w in words)}
    if not titles or not any(phrases):
        return {}
    best: dict[int, tuple] = {}
    for tid, (sid, n, _role, _rnd, held) in _held(con, phrases, sorted(titles)).items():
        lacks = [i for i in held if words[i] not in titles[sid]]
        key = (len(lacks), sum(1 << (WORDS_MAX - i) for i in lacks), len(held), n or 0)
        if sid not in best or key > best[sid][0]:
            best[sid] = (key, tid)
    texts = _texts(con, [tid for _k, tid in best.values()])
    return {sid: _said_line(texts[tid], words) for sid, (_k, tid) in best.items() if tid in texts}


def _said_for_artifacts(con, words: list[str], at: str, hid: str, hargs: list) -> dict[int, tuple]:
    """artifact row -> ``(when written, turn id)``: the rows whose path and
    project do not hold every word, where one turn of the round that wrote
    the file, or of the round before (``search.WORDS_WINDOW``), holds the
    rest. The writing round first, the person's message before the agent's
    replies. A file whose writing round is not known is found by its path
    and project only."""
    if "rounds" not in search._columns(con, "artifacts") or \
            "round" not in search._columns(con, "turns"):
        return {}
    phrases = _phrases(words)
    by_round: dict[tuple, list] = {}        # (session, round) -> [(not the person's, n, turn, words)]
    for tid, (sid, n, role, rnd, held) in _held(con, phrases).items():
        if rnd is not None:
            by_round.setdefault((sid, rnd), []).append((role != "user", n or 0, tid, held))
    if not by_round:
        return {}
    for turns in by_round.values():
        turns.sort(key=lambda x: (x[0], x[1]))
    out: dict[int, tuple] = {}
    for rowid, sid, apath, rounds, pname, t in con.execute(
            f"SELECT a.rowid, a.session, a.path, a.rounds, COALESCE(p.name,''), {at}"
            " FROM artifacts a JOIN sessions s ON s.id = a.session"
            " LEFT JOIN projects p ON p.id = s.project"
            " WHERE a.rounds IS NOT NULL AND a.session IN (SELECT value FROM json_each(?))" + hid,
            [json.dumps(sorted({k[0] for k in by_round})), *hargs]):
        own = (apath or "").lower() + "\n" + pname.lower()
        lacks = {i for i, w in enumerate(words) if w not in own}
        if not lacks or any(phrases[i] is None for i in lacks):
            continue
        wrote = sorted({int(x) for x in rounds.split(",") if x.strip().lstrip("-").isdigit()},
                       reverse=True)
        found = next((tid for gap in range(search.WORDS_WINDOW + 1) for r in wrote
                      for _u, _n, tid, held in by_round.get((sid, r - gap), ())
                      if lacks <= held), None)
        if found is not None:
            out[rowid] = (t or "", found)
    return out


def _said_lines(con, shown: list[dict], said: dict, words, own: str, oargs: list,
                hid: str, hargs: list) -> dict[str, str]:
    """path -> the sentence, for the shown artifacts found only by what was
    said: the newest such row's."""
    if not said or not shown:
        return {}
    paths = [a["path"] for a in shown]
    by_own = {r[0] for r in con.execute(
        "SELECT DISTINCT a.path FROM artifacts a JOIN sessions s ON s.id = a.session"
        " LEFT JOIN projects p ON p.id = s.project"
        f" WHERE a.path IN (SELECT value FROM json_each(?)){hid}{own}",
        [json.dumps(paths), *hargs, *oargs])}
    rows = dict(con.execute("SELECT rowid, path FROM artifacts WHERE rowid IN"
                            " (SELECT value FROM json_each(?))", (json.dumps(sorted(said)),)))
    newest: dict[str, tuple] = {}
    for rowid, (t, tid) in said.items():
        p = rows.get(rowid)
        if p in paths and p not in by_own and (p not in newest or t > newest[p][0]):
            newest[p] = (t, tid)
    texts = _texts(con, [tid for _t, tid in newest.values()])
    return {p: _said_line(texts[tid], words) for p, (_t, tid) in newest.items() if tid in texts}


def _said_line(text: str, words: list[str]) -> str:
    """The sentence of ``text`` the first typed word occurs in, whitespace
    folded, cut as the prototype's ``hlSaid`` cuts it (a match more than 30
    characters in starts the line 12 before it, after "…"), at most
    ``SAID_CHARS``. A word the index matched only through its folding (an
    accent, a file name split at its dots) is looked for by its tokens."""
    low = text.lower()
    hits = sorted((low.find(w), w) for w in words if low.find(w) >= 0)
    if not hits:
        hits = sorted((low.find(t), t) for w in words for t in search._TOKEN_RE.findall(w)
                      if low.find(t) >= 0)
    at, hit = hits[0] if hits else (0, "")
    start = 0
    for m in _SENTENCE_END.finditer(text, 0, at):
        start = m.end()
    m = _SENTENCE_END.search(text, at + len(hit))
    line = " ".join(text[start:m.end() if m else len(text)].split())
    lo = line.lower()
    i = min((lo.find(x) for x in [*words, hit] if x and lo.find(x) >= 0), default=-1)
    if i > 30:
        line = "…" + line[i - 12:]
    return line if len(line) <= SAID_CHARS else line[:SAID_CHARS - 1].rstrip() + "…"


def _paging(req) -> tuple[list[str], int, int]:
    try:
        limit = int(req.arg("limit") or LIMIT_DEFAULT)
        offset = int(req.arg("offset") or 0)
    except ValueError:
        raise HTTPError(400, "limit and offset are numbers")
    if not 1 <= limit <= LIMIT_MAX or offset < 0:
        raise HTTPError(400, f"limit is 1 to {LIMIT_MAX}, offset 0 or more")
    words = [w for w in (req.arg("q") or "").lower().split() if w][:WORDS_MAX]
    return words, limit, offset


def register(server: LocalServer, live) -> Feed:
    from orbital_plugin.dashboard import start
    from orbital_plugin.dashboard.context import Dashboard
    from orbital_plugin.dashboard.front import _sid

    dash = Dashboard(live, state=paths.state_dir())
    feed = Feed(live, dash, state=dash.state)
    base = "/api/plugin/launcher"
    # After each look (a few seconds after a start or a send, and as the
    # panel opens): the agents are asked about the tasks sent to them with
    # no window that are not known done (core/sent.py). Never at any other
    # time.
    after = getattr(live, "after_look", None)
    if after is not None:
        after(lambda: sent.ask(state=feed.state))

    @server.route("GET", base + "/sessions")
    def sessions(req):
        return feed.sessions(*_paging(req))

    @server.route("GET", base + "/result")
    def result(req):
        """What an opened session row shows: its result as blocks."""
        return feed.result(req.arg("session"))

    @server.route("GET", base + "/artifacts")
    def artifacts(req):
        return feed.artifacts(*_paging(req))

    @server.route("GET", base + "/projects")
    def projects(req):
        return feed.projects(*_paging(req))

    @server.route("GET", base + "/agents")
    def agents_list(req):
        # fresh=1: look again at what is on this machine first (the panel
        # opening); otherwise what is known, at once.
        return feed.agents_list(fresh=req.arg("fresh") == "1")

    @server.route("GET", base + "/place")
    def place_of(req):
        """Where a session ran (``core/places.py``): ``hostos.CLI``,
        ``hostos.APP`` or None, for the picker to put its cursor there."""
        ref = req.arg("session") or ""
        hidden = dash.hidden()
        if live.ready():
            s = next((s for s in live.scanner.sessions()
                      if s.agent not in hidden and _sid(s) == ref), None)
            slug, path = (s.agent, s.path) if s is not None else (None, None)
        else:
            # Before the first read: the session's file as the index has
            # it (the rows the panel shows are the index's).
            slug, path = feed.indexed_file(ref)
            if slug in hidden:
                slug = None
        a = agents.get(slug) if slug else None
        return {"session": ref, "place": places.of_session(a, path) if a else None}

    @server.route("GET", base + "/app-icon")
    def app_icon(req):
        """The agent's desktop app's own icon (``places.app_icon``): only
        for an agent Orbit can start here whose app is installed here."""
        a = agents.get(req.arg("agent") or "")
        ok = a is not None and a.slug not in dash.hidden() and hostos.APP in places.found(a)
        png = places.app_icon(a) if ok else None
        if png is None:
            raise HTTPError(404, "no icon for that agent's desktop app")
        return Response(200, png, content_type="image/png",
                        headers={"Cache-Control": "private, max-age=3600"})

    @server.route("GET", "/api/plugin/artifact")
    def artifact_page(req):
        return feed.artifact(req.arg("path"))

    @server.route("GET", "/api/plugin/artifact/content")
    def artifact_content(req):
        return feed.artifact_content(req.arg("path"))

    @server.route("GET", "/api/plugin/artifact/preview")
    def artifact_preview(req):
        return feed.artifact_preview(req.arg("path"), req)

    @server.route("POST", base + "/seen")
    def mark_seen(req):
        """``{"refs": [...]}``: the person looked at these sessions (the
        panel's "mark read" sends one). ``{"all": true}``: the panel's "all
        read", every session reading would change, decided here
        (``Feed.readable``: the panel holds only a page of the list)."""
        body = req.json()
        if isinstance(body, dict) and "all" in body:
            if body.get("all") is not True or len(body) != 1:
                raise HTTPError(400, 'all read is {"all": true}, alone')
            refs = feed.readable()
            seen.mark_seen(refs, state=feed.state)
            return {"ok": True, "seen": len(refs)}
        refs = body.get("refs") if isinstance(body, dict) else None
        if not isinstance(refs, list) or len(refs) > SEEN_MAX or not all(
                isinstance(r, str) and 0 < len(r) <= 300 for r in refs):
            raise HTTPError(400, f"refs is a list of at most {SEEN_MAX} session refs")
        seen.mark_seen(refs, state=feed.state)
        return {"ok": True, "seen": len(refs)}

    @server.route("POST", base + "/start")
    def start_here(req):
        body = req.json()
        folder, members = feed.folder_of(body)
        # The launcher only opens the agent: no words, no permission level
        # (the agent's own default mode). A new session opens empty, a
        # continue opens on the session with nothing sent (start.py).
        body = {k: v for k, v in body.items() if k in ("agent", "session", "place", "dry_run")}
        return start.start_in(dash, folder, body,
                              lambda ref: next((s for s in members if _sid(s) == ref), None),
                              where="folder")

    @server.route("POST", base + "/new")
    def start_plain(req):
        """A new session from the Sessions tab's text area, with no project
        or in a setup project (``project``, its id): nothing typed, the
        agent opened as the person would, in front; with the typed words
        (``message``), a send: the words its first message on the command
        line, opened behind (``start.start_plain``). Never a permission
        flag. Takes no folder: nothing from the page names a path."""
        body = req.json()
        if not isinstance(body, dict) or set(body) - {"agent", "place", "dry_run", "message", "project"}:
            raise HTTPError(400, "a new session takes only an agent, a place, a message, a project"
                            " and dry_run", kind="bad_request")
        return start.start_plain(dash, body)

    @server.route("POST", base + "/reveal")
    def reveal(req):
        import subprocess

        from orbital_plugin.core import hostos
        if "true" in (req.headers.get_all("x-via-relay") or []):
            raise HTTPError(403, "Reveal is only available on the computer running Orbit")
        body = req.json()
        folder, _members = feed.folder_of(body)
        if not os.path.isdir(folder):
            raise HTTPError(404, "the folder does not exist")
        host = hostos.current()
        try:
            if body.get("dry_run") is True:
                return {"revealed": False, "folder": folder, "argv": host.reveal_argv(folder, True)}
            host.reveal(folder, True)
        except hostos.NotBuiltForPlatform:
            raise HTTPError(501, "Reveal not supported on this platform")
        except (OSError, subprocess.SubprocessError):
            raise HTTPError(500, "Could not open the file manager")
        return {"revealed": True, "folder": folder}

    # An HTML file in the viewer: its page at its own address, what it needs, the browser (dashboard/html.py).
    from orbital_plugin.dashboard import html
    html.register(server, dash, feed)
    return feed
