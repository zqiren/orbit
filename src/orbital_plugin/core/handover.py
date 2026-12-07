# SPDX-License-Identifier: GPL-3.0-or-later
"""Launch an agent already holding the relevant context: the one seam.

Every launch that carries something goes through :func:`launch`: the
launcher's continue, the dashboard's "Continue in" (a session page, a file
page's lineage), the dashboard's Start, and, later, a bundle another person
sent (``docs/architecture.md`` §32: not built). What is carried is a
:class:`Bundle`: a session, zero or more files, and where it came from. The
caller (``dashboard/start.py``) checks the request and finds the session;
this module decides how the receiving agent comes to hold it and opens it,
with nothing typed or sent as the person unless the person typed it (the
Start box's words):

* **No session** (``how: "start"``): a new session; the Start box's words,
  or the launcher's text area's (``docs/architecture.md`` §35), when given,
  are its first message, on the command line (a desktop app is only
  opened: words for it are refused, never dropped).
* **The session's own agent** (``how: "own"``): its own resume of that
  session (its module's ``resume`` and ``reopen_id``), in the session's own
  folder. It reopens as it is, from a file page too: the session wrote that
  file itself, and nothing is ever put in an agent's input box (the
  owner's rule, 2026-11-28).
* **Another agent** (``how: "short"``): the session's short session
  (``core/short_session.py``) is landed there and the agent opens on the
  landed copy. The landing is told where the copy is about to open (the
  desktop app or the terminal), so an agent whose landing runs a program
  of its own makes the copy with the program that opens it. The files the
  bundle carries are named in Orbit's own opening of that copy
  (:func:`about`), so the receiving agent knows them without a message
  from the person. A landing that fails is refused (``land_failed``, with
  the agent's own words), never opened.
* **An agent Orbit is only plugged into** (``how: "recap"``): only with the
  Start box's words, the first message ``continue <ref>``; with none it is
  refused (:func:`offered` never offers it).

Where it opens is ``core/places.py``'s rule; the terminal and the desktop
app are the operating system's (``core/hostos``). A real launch's answer
names the application it opened or reused (``front``: ``HostOS.app_id``
for a desktop app, ``HostOS.terminal_app_id`` for the terminal, a bundle
id on macOS; None when not known): the host is a background program and
macOS gives it no focus to hand on, so the program that holds the person's
click (the launcher, the dashboard window) brings that application to the
front. A launch ``behind`` (a task sent from the launcher, which works on
its own) goes first to the agent's own background way, no window made
(``core/sent.py``, docs/architecture.md §39); refused or not there, it opens
the terminal without bringing it forward where the terminal allows
(``HostOS.open_terminal``); either way it names no ``front``. A session of
the agent's own that its background holds now opens on the command line,
attached to it (``AgentAdapter.held_command``). A refusal is
:class:`Refused` (an HTTP status and its words), which
the routes answer.

Import cost: the standard library, then the modules a launch needs.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field, replace

# Where a bundle came from (``Bundle.origin``).
CONTINUE = "continue"           # a session continued: the launcher's row, "Continue in"
FILE_PAGE = "file"              # "Continue in" on a file page (its lineage): the file goes too
START = "start"                 # the dashboard's Start: a new task, the person's words
RECEIVED = "received"           # sent by another person (not built)

CONTINUE_WORD = "continue"
# How a task sent from the launcher went (the answer's ``via``): the agent's
# own background way, no window made (core/sent.py), or its terminal opened
# behind the person.
VIA_BACKGROUND = "background"
VIA_TERMINAL = "terminal"
# What a dry run puts where the landed session's id will be.
NEW_SESSION = "<new session>"
NOT_BUILT = "starting an agent is not built for this platform"
# Files named in the opening of a landed copy, at most.
ABOUT_FILES = 10


# What a refusal is, for a page to choose its own words by (the routes answer
# it as ``kind`` beside the status and the words, which stay as they were;
# docs/build/backend-api.md, "Starting an agent"). The launch's own, then the
# start routes' checks (dashboard/start.py, dashboard/feed.py).
KINDS = (
    "not_installed",        # its command line is not found here (and no app opened it)
    "cannot_open",          # its module has no way to open it from here
    "cannot_reopen",        # its module cannot open a session of its own from here
    "cannot_take",          # it cannot take another agent's session from here
    "cannot_continue",      # a continue there would reach nothing of the session
    "needs_words",          # it picks a session up only from a typed first message
    "opens_bare",           # it takes no first message (the Start box's or the launcher's words)
    "session_file_gone",    # the session's own file is gone
    "land_failed",          # landing the session in it failed
    "not_built",            # starting an agent is not built for this system
    "terminal_failed",      # the terminal did not open
    "project_gone",         # the project is no longer in setup
    "folder_gone",          # the project's folder, or the folder, does not exist
    "folder_unknown",       # no session Orbit read ran in that folder
    "session_gone",         # no such session in this project or folder
    "reading",              # the first read of the sessions is still running
    "unknown_agent",        # no agent Orbit knows by that name
    "hidden",               # the agent is hidden in setup
    "cannot_start",         # Orbit never starts that agent
    "bad_request",          # a request no page of Orbit's sends (its shape, a message, a level, files)
)
# The kinds that say the agent cannot be started here: what was kept about
# it (``places.forget_found``) is dropped, so the next read no longer offers it.
NOT_HERE = frozenset({"not_installed", "cannot_open"})


class Refused(Exception):
    """A launch that is not done: ``status`` (HTTP's), the words, and its
    ``kind`` (one of ``KINDS``)."""

    def __init__(self, status: int, words: str, *, kind: str):
        super().__init__(words)
        self.status = status
        self.words = words
        self.kind = kind


@dataclass(frozen=True)
class Artifact:
    """A file the bundle carries. ``path``: where it is on this disk (a
    file page's file). None: it arrived inside the bundle and has no place
    here yet (a received bundle: where it is put is not decided, see
    ``launch``'s ``artifacts_to``)."""
    name: str
    path: str | None = None


@dataclass(frozen=True)
class Bundle:
    """What a launch carries.

    ``session``: a session a reader read on this machine (its record:
    ``agent``, ``native_id``, ``path``, ``cwd``, ...), or None. ``short``:
    the carried session itself when there is no local record (a received
    bundle's short-session file; reading one from a file is not built); its
    ``folder`` is where it ran on the sender's machine, information only.
    ``artifacts``: the files that go with it. ``origin``: where the launch
    came from (``CONTINUE``, ``FILE_PAGE``, ``START``, ``RECEIVED``)."""
    session: object | None = None
    short: object | None = None
    artifacts: tuple[Artifact, ...] = field(default_factory=tuple)
    origin: str = CONTINUE

    @property
    def ref(self) -> str | None:
        s = self.session
        return f"{s.agent}:{s.native_id}" if s is not None else None


def of_files(paths, *, session=None, origin: str = FILE_PAGE) -> Bundle:
    """A bundle of files on this disk (and the session they came with)."""
    arts = tuple(Artifact(name=os.path.basename(p), path=os.path.normpath(p)) for p in paths)
    return Bundle(session=session, artifacts=arts, origin=origin)


# --------------------------------------------------------------------------
# What is offered
# --------------------------------------------------------------------------


def offered(session, hidden=()) -> list[str]:
    """The agents "Continue in" offers for ``session``, in the registry's
    order: its own agent when that agent reopens this session with nothing
    typed (``reopen_id``), and every other agent Orbit lands a session in
    (``receives_unsaid``), none hidden. An agent Orbit is only plugged into
    picks a session up from a typed first message, so it is not offered
    (the launcher's rule, ``dashboard/feed.py`` ``receives``)."""
    from orbital_plugin.core import agents
    out = []
    for a in agents.known():
        if a.slug in hidden or not a.starts:
            continue
        if a.slug == session.agent:
            if a.reopen_id(session.native_id, getattr(session, "path", None)):
                out.append(a.slug)
        elif a.receives_unsaid:
            out.append(a.slug)
    return out


# --------------------------------------------------------------------------
# What the receiving agent is told
# --------------------------------------------------------------------------


def _shown(path: str, folder: str | None) -> str:
    from orbital_plugin.core import short_session
    rel = short_session.relative(path, folder)
    return f'"{rel}" ({path})' if rel != path else f'"{path}"'


def about(bundle: Bundle, folder: str | None) -> str | None:
    """Orbit's line, at the end of a landed copy's opening, naming the
    files the bundle carries (None: it carries none). Each file by its path
    in ``folder`` and in full."""
    files = [a.path for a in bundle.artifacts if a.path][:ABOUT_FILES]
    if not files:
        return None
    named = ", ".join(_shown(p, folder) for p in files)
    which = "the file" if len(files) == 1 else "the files"
    if bundle.origin == RECEIVED:
        return f"It was sent with {which} {named}."
    return f"The person continued it from {which} {named}, which this conversation worked on."


# --------------------------------------------------------------------------
# The launch
# --------------------------------------------------------------------------


def program(adapter, argv: list[str]) -> list[str]:
    """``argv`` with its program resolved to a path, as the person's login
    shell finds it, else on this process's path, else where the adapter
    looks (``places.program``)."""
    from orbital_plugin.core import places
    found = places.program(adapter) if argv[0] == adapter.command else None
    found = found or shutil.which(argv[0]) or adapter.find_command()
    # A program is not a folder: ``find_command`` may answer an app bundle
    # (an agent with only its app here), which no terminal runs.
    if not found or os.path.isdir(found):
        raise Refused(409, f"{adapter.name} is not installed on this computer", kind="not_installed")
    return [found, *argv[1:]]


def command(adapter, session=None, *, message: str | None = None,
            permission: str | None = None) -> list[str]:
    """The argument list of a new session (``session`` None) or of the
    recap's ``continue <ref>`` first message, at ``permission`` (None: no
    flag, the agent's own default)."""
    if session is not None:
        message = f"{CONTINUE_WORD} {session.agent}:{session.native_id}"
    launch_ = adapter.open_command(message or None, permission=permission)
    if launch_ is None:
        raise Refused(409, f"{adapter.name} cannot be started from here", kind="cannot_open")
    return program(adapter, list(launch_.argv))


def _reopen(adapter, native_id: str, message: str | None, permission) -> list[str]:
    launch_ = adapter.open_command(message or None, permission=permission, session=native_id)
    if launch_ is None:
        raise Refused(409, f"{adapter.name} cannot open a session from here", kind="cannot_reopen")
    return program(adapter, list(launch_.argv))


def _short_info(short) -> dict:
    return {"bytes": short.size(), "original_bytes": short.original_bytes,
            "turns": len(short.turns), "collapsed": short.collapsed}


def launch(bundle: Bundle, adapter, **kw) -> dict:
    """``_launch``. A refusal that says the agent cannot be started here
    (``NOT_HERE``: its command line not found, no way to open it) drops what
    was kept of where it is (``places.forget_found``), so the next read of
    the agents no longer offers it."""
    from orbital_plugin.core import places
    try:
        return _launch(bundle, adapter, **kw)
    except Refused as exc:
        if exc.kind in NOT_HERE:
            places.forget_found(adapter.slug)
        raise


def _launch(bundle: Bundle, adapter, *, folder: str | None, state: str, sessions=None,
            place: str | None = None, picked: bool = False, words: str = "",
            permission: str | None = None, dry: bool = False,
            artifacts_to: str | None = None, behind: bool = False) -> dict:
    """Open ``adapter``'s agent holding ``bundle``, in ``folder`` (None: no
    project; the command line runs in the home folder and a desktop app
    gets no folder), at ``place`` (None: ``places.choose``'s rule;
    ``picked``: the person chose it). ``words`` and ``permission`` are only
    the Start box's, typed and picked by the person; every other caller
    gives neither, so nothing is sent and no permission flag is passed
    (the launcher's text area gives words and no level). ``behind``: the
    terminal opened without bringing it forward, and no ``front``.
    ``sessions``: every session read, for learning where the person works
    (None: not read yet). ``artifacts_to``: where files that arrived inside
    a bundle would be put (not decided, not built: such a file is refused).
    The answer is the routes' (``how``, ``argv`` or ``link``, ``sent``,
    ``launched``, and on a real launch ``front``, ...). Raises
    :class:`Refused`."""
    from orbital_plugin.core import agents, hostos, paths, places, sent, session_env, short_session

    if any(a.path is None for a in bundle.artifacts):
        raise Refused(501, "files that arrive inside a bundle are not placed on this computer yet",
                      kind="not_built")
    plain = folder is None
    folder = os.path.normpath(folder) if folder else os.path.normpath(paths.home())
    session = bundle.session
    slug = adapter.slug
    host = hostos.current()
    out = {"ok": True, "agent": slug, "session": bundle.ref, "folder": folder,
           "permission": permission, "launched": False,
           "artifacts": [a.path for a in bundle.artifacts]}
    source = agents.get(session.agent) if session is not None else None
    # The id the agent's own resume wants for a session of its own (its
    # module's ``reopen_id``: an id, a path, or None when it cannot).
    reopen = adapter.reopen_id(session.native_id, getattr(session, "path", None)) \
        if session is not None and session.agent == slug else None
    carried = session is not None or bundle.short is not None
    if not carried:
        out["how"] = "start"
    elif reopen and adapter.open_command(words or None, permission=permission, session=reopen):
        out["how"] = "own"
    elif adapter.lands_short_sessions and (source is not None or bundle.short is not None):
        out["how"] = "short"
    elif session is not None:
        out["how"] = "recap"
    else:
        # A received session with no local record and an agent that cannot
        # land one: its text could be handed over (not built).
        raise Refused(409, f"{adapter.name} cannot take a session from here", kind="cannot_take")
    # A continue only where the session can reach the agent: landed there,
    # or picked up by Orbit's plugin inside it (``receives``). An agent that
    # only starts would open a new session with nothing of this one's.
    if out["how"] == "recap" and not adapter.receives:
        raise Refused(409, f"{adapter.name} cannot continue a session from here",
                      kind="cannot_continue")
    # The plugin picks a session up from the first message: with nothing
    # typed it would be a new, empty session. Never opened under the name
    # of a continue.
    if out["how"] == "recap" and not words:
        raise Refused(409, f"{adapter.name} cannot continue this session with nothing typed",
                      kind="needs_words")
    # A session of its own opens in its own folder: the agent's resume
    # looks it up there (and runs it there).
    if out["how"] == "own":
        cwd = getattr(session, "cwd", None)
        if isinstance(cwd, str) and os.path.isabs(cwd) and os.path.isdir(cwd):
            folder = os.path.normpath(cwd)
            out["folder"] = folder
            plain = False
    # An agent opened bare takes no first message: refused, never dropped.
    if out["how"] == "start" and words and not adapter.takes_message:
        raise Refused(409, f"{adapter.name} opens with nothing typed: start it with no message",
                      kind="opens_bare")
    recap_said = out["how"] == "recap"
    out["sent"] = f"{CONTINUE_WORD} {bundle.ref}" if recap_said else (words or None)
    # Where it lands (core/places.py). The recap's first message is the
    # command line's to send; a desktop app is only opened.
    # A session of its own that the agent's background holds now (a task
    # sent with no window, still running, waiting or kept): opened on the
    # command line, attached to it (core/sent.py).
    held = sent.held_command(adapter, session, state=state) \
        if out["how"] == "own" and not words and not permission else None
    where = hostos.CLI if recap_said else places.choose(
        adapter, sessions=sessions, session=session if out["how"] == "own" else None,
        asked=place, words=bool(words), state=state, held=held is not None) or hostos.CLI
    in_app = where == hostos.APP
    # A desktop app is only opened: words for a new session there would be
    # dropped, so they are refused (the place was asked for, or the agent
    # has no command line here).
    if in_app and out["how"] == "start" and words:
        raise Refused(409, f"{adapter.name} opens its desktop app with nothing typed: "
                           "start it with no message", kind="opens_bare")
    native = reopen if out["how"] == "own" else None
    # A task sent from the launcher (``behind``): the agent's own way with no
    # window first (core/sent.py); refused or not there, its terminal behind
    # the person as before. The answer says which (``via``).
    if out["how"] == "start" and words and behind:
        if adapter.sends_unseen:
            prog = command(adapter)[0]             # installed? its path, as the terminal runs it
            try:
                got = adapter.send_unseen(folder, words, program=prog,
                                          env=session_env.for_program(), dry=dry)
            except agents.NotSent as exc:
                out["unsent"] = str(exc)
            else:
                nid = got.get("native_id")
                out.update(via=VIA_BACKGROUND, place=hostos.CLI,
                           new_session=f"{slug}:{nid}" if nid else None,
                           **{k: got[k] for k in ("argv", "server") if got.get(k)})
                if plain:
                    out["folder"] = None
                if dry:
                    return out
                out["launched"] = True
                _remember(slug, None if plain else folder, bundle, out, words, state,
                          picked=picked, unseen=out["new_session"])
                return out
        out["via"] = VIA_TERMINAL

    if out["how"] == "short":
        if not in_app:
            command(adapter, permission=permission)       # installed? before landing
        short = bundle.short if bundle.short is not None \
            else short_session.for_session(source, session)
        if short is None:
            raise Refused(404, "the session's file is gone", kind="session_file_gone")
        note = about(bundle, folder)
        if note:
            short = replace(short, about=note)
        out["short"] = _short_info(short)
        if note:
            out["short"]["about"] = note
        if not dry:
            if not in_app and not host.opens_terminal:     # never land a session nothing opens
                raise Refused(501, NOT_BUILT, kind="not_built")
            try:
                # Made by the program that will open it (the desktop app's
                # own, or the terminal's): the agent's module knows which.
                native = adapter.land_short_session(short, folder, place=where)
            except Exception as exc:
                raise Refused(502, f"{adapter.name} could not take the session: {exc}",
                              kind="land_failed")
            if not native:
                raise Refused(409, f"{adapter.name} cannot take a session from here",
                              kind="cannot_take")
            out["short"]["native_id"] = native

    if plain:
        out["folder"] = None
    if in_app:
        link = adapter.app_link(None if plain else folder, session=native) \
            if (native or out["how"] in ("start", "recap")) else None
        # An agent that is only its app, with no way to the folder (or a new
        # session with no folder in an app whose link needs one): the app
        # itself, nothing handed to it (its line says so). Never for a
        # continue: that would open nothing of the session.
        only = link is None and out["how"] == "start" \
            and (plain or adapter.app_opens == agents.APP_ONLY)
        if dry:
            out.update(place=hostos.APP, link=link, opens=adapter.app_opens)
            return out
        if link or only:
            try:
                if link:
                    host.open_link(link, app=places.app_path(adapter))
                else:
                    host.open_app(places.app_path(adapter))
            except (hostos.AppDidNotOpen, hostos.NotBuiltForPlatform):
                link = None
                # It may be gone: looked for again on the next read.
                places.forget_found(slug)
            else:
                out.update(place=hostos.APP, link=link, opens=adapter.app_opens, launched=True,
                           front=host.app_id(places.app_path(adapter)))
                _remember(slug, None if plain else folder, bundle, out, words, state,
                          picked=picked)
                return out
        # The app cannot open it, or did not: the command line.

    if out["how"] == "start":
        argv = command(adapter, message=words, permission=permission)
    elif out["how"] == "recap":
        argv = command(adapter, session, permission=permission)
    elif held is not None:
        argv = program(adapter, list(held.argv))
    else:
        argv = _reopen(adapter, native or NEW_SESSION, words, permission)
    out["place"] = hostos.CLI
    out["argv"] = argv
    unset = session_env.unset_names()
    if dry:
        try:
            out["script"] = host.terminal_script(folder, argv, unset)
        except hostos.NotBuiltForPlatform:
            raise Refused(501, NOT_BUILT, kind="not_built")
        out["terminal"] = places.terminal(state)
        return out
    try:
        out["terminal"] = host.open_terminal(folder, argv, state=state,
                                             terminal=places.terminal(state), unset=unset,
                                             **({"behind": True} if behind else {}))
    except hostos.NotBuiltForPlatform:
        raise Refused(501, NOT_BUILT, kind="not_built")
    except hostos.TerminalDidNotOpen:
        raise Refused(500, "Terminal did not open", kind="terminal_failed")
    out["launched"] = True
    if not behind:
        out["front"] = host.terminal_app_id(out["terminal"])
    _remember(slug, None if plain else folder, bundle, out, words, state, picked=picked)
    return out


def _remember(slug: str, folder: str | None, bundle: Bundle, out: dict, words: str, state,
              picked: bool = False, unseen: str | None = None) -> None:
    """For the unread rule (core/seen.py): the continued session counts as
    seen, and a launch that sent words is noted (an empty new session is
    the person's to type in). For where the person works (core/places.py):
    every launch, its place and whether the person picked it. ``unseen``: a
    task sent with no window, the new session's ref (None when not known),
    noted as such (core/sent.py asks about it). Never fails a launch."""
    from orbital_plugin.core import hostos, paths, places, seen
    ref = bundle.ref
    landed = (out.get("short") or {}).get("native_id")
    noted = ref if out["how"] == "own" else f"{slug}:{landed}" if landed else unseen
    places.note_launch(state, agent=slug, folder=folder, place=out.get("place") or hostos.CLI,
                       picked=picked, ref=noted)
    # No project: the command line ran in the home folder (seen.json's
    # launches always name a folder).
    ran_in = folder or os.path.normpath(paths.home())
    try:
        if ref is not None:
            seen.mark_seen([ref], state=state)
        if out["how"] == "own":
            seen.note_launch(slug, ran_in, ref, state=state)
        elif out["how"] == "short" and landed:
            seen.note_launch(slug, ran_in, f"{slug}:{landed}", state=state)
        elif out.get("via") == VIA_BACKGROUND:
            seen.note_launch(slug, ran_in, unseen, state=state, unseen=True)
        elif ref is not None or words:
            seen.note_launch(slug, ran_in, None, state=state)
    except (OSError, ValueError, TypeError):
        pass
