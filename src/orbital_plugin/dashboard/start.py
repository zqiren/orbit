# SPDX-License-Identifier: GPL-3.0-or-later
"""Start an agent from a page: the routes' side of ``core/handover.py``.

The request names an agent, optionally a session to continue, the files it
comes with (``artifacts``: a file page's file, which the session must have
written), a place, and, from the dashboard's Start box, a message and a
permission level (``agents.PERMISSIONS``), which the person typed and
picked on purpose. The launcher's text area (``start_plain``,
``docs/architecture.md`` §35) gives a message the person typed and never a
level: a send, opened behind the person. Every other caller (the
launcher's rows, "Continue in") gives neither: it only opens the agent (the
owner's "launch the agent only", 2026-11-26), so nothing is sent and no
permission flag is passed.

This module checks the request against what exists (an agent Orbit can
start, not hidden in setup; a session the dashboard places in this project
or the launcher's folder; files that session wrote) and hands one
``handover.Bundle`` to ``handover.launch``, which decides how the agent
comes to hold it (its own resume, a landed short session, the recap) and
opens it where ``core/places.py`` says; its answer is the route's (a real
launch's ``front`` included: the application to bring to the front,
``docs/architecture.md`` §31). A refusal there is answered with its status
and words, and its kind (``handover.KINDS``; the same list names this
module's own refusals), which a page chooses its own words by. The message
is one argument of the command, never read as a flag (the adapters put it
after ``--``).
"""

from __future__ import annotations

import os
import shutil  # noqa: F401  (the tests' stand-in for the program lookup patches it)

from orbital_plugin.core import agents, handover, hostos, places
from orbital_plugin.dashboard.front import _sid
from orbital_plugin.server import HTTPError

CONTINUE_WORD = handover.CONTINUE_WORD
# The message, at most, in characters (it is one argument of a command line).
MESSAGE_MAX = 20_000
NEW_SESSION = handover.NEW_SESSION
# Files one launch carries, at most.
ARTIFACTS_MAX = handover.ABOUT_FILES


def command(adapter, session=None, *, message: str | None = None,
            permission: str | None = None) -> list[str]:
    """``handover.command``, answered as the routes answer."""
    try:
        return handover.command(adapter, session, message=message, permission=permission)
    except handover.Refused as exc:
        raise HTTPError(exc.status, exc.words, kind=exc.kind)


def start(dash, project_id: str, body: dict) -> dict:
    try:
        project = dash.project(project_id)
    except HTTPError as exc:
        raise HTTPError(exc.status, exc.detail, kind="project_gone")
    folder = os.path.normpath(project["workspace"])

    def find(ref: str):
        if not dash.ready():
            # Before the first read: the session is not known yet (its words
            # as they were; the page says Orbit is still reading).
            raise HTTPError(404, "no such session in this project", kind="reading")
        return next((s for s in dash.members(folder) if _sid(s) == ref), None)

    return start_in(dash, folder, body, find, where="project")


def start_plain(dash, body: dict) -> dict:
    """A new session from the launcher's Sessions tab, with no project or
    in ``project`` (a setup project's id). With nothing typed, the agent
    opened as the person opens it: on the command line the bare command in
    the person's terminal, in the project's folder or, with no project, the
    home folder (where a terminal opens); in a desktop app its new-session
    link (no project: its plain one, ``app_link(None)``), or the app itself
    when it has none; it comes to the front (``front``). With a ``message``
    (the text area's words, ``docs/architecture.md`` §35): a send, the
    words as the agent's first message on the command line, opened behind
    the person (no ``front``). Never a permission flag; no session, no
    folder from the request. Noted like any launch (``places.note_launch``,
    and ``seen`` for a send)."""
    from orbital_plugin.core import paths
    project = body.get("project")
    body = {k: v for k, v in body.items() if k in ("agent", "place", "dry_run", "message")}
    message = body.get("message")
    behind = isinstance(message, str) and bool(message.strip())
    if project is None:
        return start_in(dash, os.path.normpath(paths.home()), body, lambda ref: None,
                        where="folder", plain=True, behind=behind)
    if not isinstance(project, str) or not project:
        raise HTTPError(400, "project is a project's id", kind="bad_request")
    try:
        got = dash.project(project)
    except HTTPError as exc:
        raise HTTPError(exc.status, exc.detail, kind="project_gone")
    return start_in(dash, os.path.normpath(got["workspace"]), body, lambda ref: None,
                    where="project", behind=behind)


def start_in(dash, folder: str, body: dict, find, *, where: str, plain: bool = False,
             behind: bool = False) -> dict:
    """Start or continue in ``folder``, already checked by the caller (a
    project's, or a folder a read session ran in: ``dashboard/feed.py``).
    ``find(ref)``: the session of that place with that ref, or None.
    ``plain``: a new session with no project (``start_plain``). ``behind``:
    a send from the launcher, opened without coming to the front."""
    slug = body.get("agent")
    ref = body.get("session")
    if not isinstance(slug, str) or slug not in agents.known_slugs():
        raise HTTPError(400, "unknown agent", kind="unknown_agent")
    if slug in dash.hidden():
        raise HTTPError(400, "unknown agent", kind="hidden")
    adapter = agents.get(slug)
    if not adapter.starts:
        raise HTTPError(400, "this agent cannot be started", kind="cannot_start")
    message = body.get("message")
    if message is None:
        message = ""
    if not isinstance(message, str):
        raise HTTPError(400, "the message must be text", kind="bad_request")
    message = message.strip()
    if len(message) > MESSAGE_MAX:
        raise HTTPError(400, "the message is too long", kind="bad_request")
    # No level: no flag, the agent's own default mode.
    permission = body.get("permission")
    if permission is not None and adapter.permission_levels:
        if not isinstance(permission, str) or permission not in adapter.permission_levels:
            raise HTTPError(400, "unknown permission level", kind="bad_request")
    else:
        permission = None
    session = None
    if ref is not None:
        session = find(ref) if isinstance(ref, str) else None
        if session is None:
            raise HTTPError(404, f"no such session in this {where}", kind="session_gone")
    asked = body.get("place")
    if asked is not None and asked not in (hostos.CLI, hostos.APP):
        raise HTTPError(400, "unknown place", kind="bad_request")
    if not os.path.isdir(folder):
        raise HTTPError(404, "the folder does not exist" if where == "folder"
                        else f"the {where} folder does not exist", kind="folder_gone")
    files = _files(dash, session, body.get("artifacts"))
    if files:
        origin = handover.FILE_PAGE
    elif message or permission is not None:
        origin = handover.START
    else:
        origin = handover.CONTINUE
    bundle = handover.of_files(files, session=session, origin=origin)
    try:
        out = handover.launch(
            bundle, adapter, folder=None if plain else folder, state=dash.state,
            sessions=_sessions(dash), place=asked,
            # The person chose the place only when the picker offered two.
            picked=asked is not None and len(places.found(adapter)) > 1,
            words=message, permission=permission, dry=body.get("dry_run") is True,
            behind=behind)
    except handover.Refused as exc:
        raise HTTPError(exc.status, exc.words, kind=exc.kind)
    if out.get("launched"):
        _look_soon(dash)
    return out


def _look_soon(dash) -> None:
    """The session just started is in the lists within seconds
    (``LiveHistory.look_soon``), not at the host's next scheduled read."""
    from orbital_plugin.core import live as live_mod
    look = getattr(dash.live, "look_soon", None)
    if look is not None:
        try:
            look(live_mod.LOOKS_AFTER_LAUNCH)
        except Exception:
            pass


def _files(dash, session, given) -> list[str]:
    """The files a continue comes with (a file page's file): absolute
    paths, each one the session wrote (``core/artifacts.py`` ``written``).
    Only with a session; at most ``ARTIFACTS_MAX``."""
    if given is None:
        return []
    if not isinstance(given, list) or len(given) > ARTIFACTS_MAX \
            or not all(isinstance(p, str) and p for p in given):
        raise HTTPError(400, f"artifacts is a list of at most {ARTIFACTS_MAX} paths", kind="bad_request")
    if not given:
        return []
    if session is None:
        raise HTTPError(400, "files go with a session to continue", kind="bad_request")
    from orbital_plugin.core import artifacts as artifact_rule
    try:
        wrote = {os.path.normpath(p) for p in artifact_rule.written(session, dash.env())}
    except Exception:
        wrote = set()
    out = []
    for p in given:
        p = os.path.normpath(p)
        if not os.path.isabs(p) or p not in wrote:
            raise HTTPError(400, "a file that session did not write", kind="bad_request")
        if p not in out:
            out.append(p)
    return out


def _sessions(dash) -> list | None:
    """Every session the scan read, for learning where the person works;
    None until the first read is done (``places.choose`` then answers where
    it was last learned)."""
    try:
        return dash.live.scanner.sessions() if dash.live.ready() else None
    except Exception:
        return None
