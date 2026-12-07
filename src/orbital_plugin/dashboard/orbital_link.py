# SPDX-License-Identifier: GPL-3.0-or-later
"""The dashboard's one link to the Orbital app (docs/architecture.md §42;
``core/orbital_app.py`` decides where it goes).

``GET /api/plugin/orbital``: ``{"link": true, "installed": bool}``. The
project page shows the link only once this answers, so it shows only on a
page Orbit's own host serves: the app's server has no such route, and the
app copies none of the code that draws it (``web/src/shared/OrbitalLink.tsx``
sits outside the shared ``web/src/project-page/``).

``POST /api/plugin/orbital/open`` ``{"project": id, "dry_run": bool}``:
the link followed (``orbital_app.open_link``). A project that is not one of
Orbit's is a 404. Neither route answers through a relay: what opens is on
the computer running Orbit, as a reveal is.
"""

from __future__ import annotations

from orbital_plugin.server import HTTPError, LocalServer


def _here_only(req) -> None:
    if "true" in (req.headers.get_all("x-via-relay") or []):
        raise HTTPError(403, "Opening Orbital is only available on the computer running Orbit")


def register(server: LocalServer, dash) -> None:
    from orbital_plugin.core import hostos, orbital_app

    @server.route("GET", "/api/plugin/orbital")
    def orbital(req):
        _here_only(req)
        return {"link": True, "installed": orbital_app.app() is not None}

    @server.route("POST", "/api/plugin/orbital/open")
    def orbital_open(req):
        _here_only(req)
        body = req.json()
        if not isinstance(body, dict) or set(body) - {"project", "dry_run"}:
            raise HTTPError(400, "opening Orbital takes only a project and dry_run", kind="bad_request")
        project = body.get("project")
        if project is not None:
            if not isinstance(project, str):
                raise HTTPError(422, "project must be a project's id")
            dash.project(project)          # 404 when it is not one of Orbit's
        try:
            return orbital_app.open_link(project, dry_run=body.get("dry_run") is True)
        except hostos.NotBuiltForPlatform:
            raise HTTPError(501, "Opening Orbital is not supported on this platform")
        except hostos.AppDidNotOpen as e:
            raise HTTPError(500, str(e) or "Orbital did not open")
