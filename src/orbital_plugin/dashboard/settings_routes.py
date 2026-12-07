# SPDX-License-Identifier: GPL-3.0-or-later
"""A project's plugin settings, for the project page's switch:

* ``GET /api/plugin/projects/{project_id}/settings`` -> ``{"record": bool}``
* ``PUT /api/plugin/projects/{project_id}/settings`` body ``{"record": bool}``
  -> ``{"record": bool}`` as now stored.

``record`` is the record switch (``core/settings.py``), keyed by the
project's folder, which the end-of-round hook reads before it records
(``core/record.py``): on unless switched off. Unknown project 404, a body
without a true or false ``record`` 422; like every route, behind the
server's Host, token and cookie checks (``server/http.py``).
"""

from __future__ import annotations

import os

from orbital_plugin.core import settings
from orbital_plugin.server import HTTPError


def _folder(dash, project_id: str) -> str:
    return os.path.normpath(dash.project(project_id)["workspace"])


def read(dash, project_id: str) -> dict:
    return {"record": settings.record_on(_folder(dash, project_id), dash.state)}


def save(dash, project_id: str, body: dict) -> dict:
    folder = _folder(dash, project_id)
    value = body.get("record")
    if not isinstance(value, bool):
        raise HTTPError(422, "record must be true or false")
    try:
        settings.set_record(folder, value, dash.state)
    except OSError as e:
        raise HTTPError(500, f"the setting could not be saved: {type(e).__name__}")
    return {"record": settings.record_on(folder, dash.state)}


def register(server, dash) -> None:
    p = "/api/plugin/projects/{project_id}/settings"

    @server.route("GET", p)
    def project_settings(req):
        return read(dash, req.params["project_id"])

    @server.route("PUT", p)
    def save_project_settings(req):
        return save(dash, req.params["project_id"], req.json())
