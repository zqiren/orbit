# SPDX-License-Identifier: GPL-3.0-or-later
"""``GET /api/plugin/front``: the front page's data (``front.build``).

Until the history scan and the first token read are both done the answer
is ``{"status": "scanning", "partial": {...}, "read": {...}}``: the page as
far as it is read (``front.build(partial=True)`` over what the first read
knows, ``LiveHistory.partial``), whose figures only ever grow toward the
complete page's: a session counts once its own folder places it, a token
figure once it is certain. ``?artifacts=1`` adds the files (the Tree). It is
built at most once per change in what is read. ``read`` is the share of
bytes read, per pass (``h`` history, ``t`` tokens). Without a first read,
``{"status": "scanning"}`` as before.

Then the whole page. The first complete answer after the pages are opened
(a window or browser redeems its token, ``LocalServer.on_open``) is the
visit: it is measured against the last visit before today and then appended
to the event log. An answer re-reads what changed when the last read is
older than ``REFRESH_SECONDS`` (``LiveHistory.freshen``).
"""

from __future__ import annotations

import threading

from orbital_plugin.core import events, paths, search
from orbital_plugin.core.live import LiveHistory, partial_analysis
from orbital_plugin.dashboard import front
from orbital_plugin.server import HTTPError, LocalServer
from orbital_plugin.setup.store import StoreError, choose_route

# A later load re-reads the files that changed when the last read is older.
REFRESH_SECONDS = 20.0


class FrontPage:
    def __init__(self, live: LiveHistory, *, state: str | None = None):
        self.live = live
        self.state = state
        self._lock = threading.Lock()
        self._visit: dict | None = None     # the baseline chosen at this open's visit
        self._visited = False
        self._partial: tuple | None = None   # (what it was built from, the answer)

    def new_visit(self) -> None:
        """A window or browser opened the pages (its token was redeemed):
        its first complete answer is a visit. The host outlives windows, so
        a visit is per open, as it was when the server lived in the window."""
        with self._lock:
            self._visited = False
            self._visit = None

    def data(self, route, *, artifacts: bool = False) -> dict:
        self.live.start()
        try:
            hidden = set(route.hidden_agents())
        except StoreError:
            hidden = set()
        registry = route.projects()
        if not self.live.ready() or self.live.tokens() is None:
            return self.partial(registry, hidden, artifacts)
        with self._lock:
            self.live.freshen(REFRESH_SECONDS)
            analysis = self.live.dashboard_analysis(hidden)
            tokens = self.live.tokens() or {}
            now = events.now()
            if not self._visited:
                self._visit = events.last_visit_before(events.local_date(now), self.state,
                                                       counts=front.COUNTS)
            data = front.build(registry=registry, hidden=hidden, analysis=analysis,
                               env=self.live.scanner.env(), tokens=tokens, home=self.live.home,
                               now=now, baseline=self._visit, present=self.live.present,
                               made=search.made(self.state))
            if not self._visited:
                self._visited = True
                try:
                    front.record_visit(data, now, self.state)
                except OSError:
                    pass
            return data

    def partial(self, registry: list[dict], hidden: set[str], artifacts: bool) -> dict:
        """The page as far as the first read has read (module docstring).
        Never the visit: that is taken from the complete page only."""
        snap = self.live.partial()
        if snap is None:
            return {"status": "scanning"}
        version, sessions, tokens, read = snap
        key = (version, tuple(sorted(hidden)), artifacts,
               tuple((p.get("project_id"), p.get("workspace"), p.get("name"), p.get("is_scratch"))
                     for p in registry))
        with self._lock:
            if self._partial and self._partial[0] == key:
                return self._partial[1]
            env = self.live.scanner.env()
            analysis = partial_analysis([s for s in sessions if s.agent not in hidden], env)
            now = events.now()
            baseline = events.last_visit_before(events.local_date(now), self.state,
                                                counts=front.COUNTS)
            data = front.build(registry=registry, hidden=hidden, analysis=analysis, env=env,
                               tokens=tokens, home=self.live.home, now=now, baseline=baseline,
                               partial=True, with_artifacts=artifacts,
                               present=self.live.present, made=search.made(self.state))
            data["status"] = "partial"
            out = {"status": "scanning", "partial": data, "read": read}
            self._partial = (key, out)
            return out


def register(server: LocalServer, live: LiveHistory) -> None:
    page = FrontPage(live, state=paths.state_dir())
    server.on_open.append(page.new_visit)

    @server.route("GET", "/api/plugin/front")
    def front_data(req):
        try:
            return page.data(choose_route(), artifacts=req.arg("artifacts") == "1")
        except StoreError as e:
            raise HTTPError(503, str(e))

    register_pages(server, live)


def _memory_call(fn, *args, **kwargs):
    from orbital_plugin.core import memory
    try:
        return fn(*args, **kwargs)
    except memory.MemoryError as e:
        raise HTTPError(e.status, e.detail)


def _need_revision(body: dict) -> None:
    if "revision" not in body:
        raise HTTPError(422, "name the revision the page read (null when the file did not exist)")


def register_pages(server: LocalServer, live: LiveHistory):
    """The pages below the front page (docs/build/backend-api.md)."""
    from orbital_plugin.core import memory
    from orbital_plugin.dashboard import files, project, session, start, you
    from orbital_plugin.dashboard import settings_routes
    from orbital_plugin.dashboard.context import Dashboard

    dash = Dashboard(live, state=paths.state_dir())
    conversations = session.Conversations()
    files.register(server, dash)
    settings_routes.register(server, dash)
    from orbital_plugin.dashboard import orbital_link
    orbital_link.register(server, dash)
    p = "/api/plugin/projects/{project_id}"

    def ws(req) -> str:
        import os
        return os.path.normpath(dash.project(req.params["project_id"])["workspace"])

    @server.route("GET", p)
    def project_page(req):
        return project.page(dash, req.params["project_id"])

    @server.route("GET", p + "/memory")
    def project_memory(req):
        return memory.read_memory(ws(req))

    @server.route("POST", p + "/memory/{file}/entries")
    def add_entry(req):
        body = req.json()
        return _memory_call(memory.add_entry, ws(req), req.params["file"], body.get("text"),
                            detail=body.get("detail"), section=body.get("section"),
                            revision_=body.get("revision"), state=dash.state)

    @server.route("PUT", p + "/memory/{file}/entries/{entry}")
    def edit_entry(req):
        body = req.json()
        return _memory_call(memory.edit_entry, ws(req), req.params["file"], req.params["entry"],
                            body.get("text"), detail=body.get("detail"),
                            revision_=body.get("revision"), state=dash.state)

    @server.route("DELETE", p + "/memory/{file}/entries/{entry}")
    def remove_entry(req):
        return _memory_call(memory.remove_entry, ws(req), req.params["file"], req.params["entry"],
                            revision_=req.arg("revision"), state=dash.state)

    @server.route("PUT", p + "/memory/goals", max_body=2 * memory.GOALS_MAX_BYTES + 65536)
    def save_goals(req):
        body = req.json()
        _need_revision(body)
        return _memory_call(memory.save_goals, ws(req), body.get("text"),
                            revision_=body.get("revision"), state=dash.state)

    @server.route("GET", p + "/sessions/{session}")
    def session_page(req):
        out = session.page(dash, conversations, req.params["project_id"], req.params["session"],
                           before=req.arg("before"), limit=req.arg("limit"))
        if out.get("status") != "scanning" and req.arg("before") is None:
            # opened (its newest page): no longer unread (core/seen.py)
            from orbital_plugin.core import seen
            try:
                seen.mark_seen([req.params["session"]], state=dash.state)
            except OSError:
                pass
        return out

    @server.route("GET", p + "/artifact")
    def artifact_page(req):
        return project.artifact(dash, req.params["project_id"], req.arg("path"))

    @server.route("POST", p + "/start")
    def start_agent(req):
        return start.start(dash, req.params["project_id"], req.json())

    @server.route("GET", "/api/plugin/you")
    def you_page(_req):
        return you.page(dash)

    @server.route("PUT", "/api/plugin/you/preferences")
    def save_preferences(req):
        body = req.json()
        _need_revision(body)
        return you.save(dash, body)

    @server.route("GET", "/api/plugin/you/instructions/{agent}")
    def instruction_file(req):
        return you.instruction_file(dash, req.params["agent"])

    @server.route("GET", "/api/plugin/agents")
    def agents_list(_req):
        # The agents list (core/agent_list.py), its session counts from the
        # open window's history once the first scan is done.
        from orbital_plugin.core import agent_list
        from orbital_plugin.core.scan import kept_by_agent
        live.start()
        if not live.ready():
            return {"status": "scanning", "agents": agent_list.listing(count=False)}
        kept = kept_by_agent(live.scanner.sessions(), live.scanner.env())
        return {"status": "ready", "agents": agent_list.listing(kept=kept)}

    @server.route("POST", "/api/plugin/undo/{write_id}")
    def undo(req):
        out = _memory_call(memory.undo, req.params["write_id"], state=dash.state)
        if out.get("root") and out.get("file") in memory.FILES:
            out["memory"] = memory.read_file(out["root"], out["file"])
        if out.get("kind") == "preferences":
            out["preferences"] = you.preferences(dash)
        return out

    return dash
