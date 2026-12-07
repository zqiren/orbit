# SPDX-License-Identifier: GPL-3.0-or-later
"""Where a start or a continue lands: the place the person works with that
agent, learned and not asked (docs/architecture.md §25).

Two places per agent (``hostos.CLI``, ``hostos.APP``): its command line in a
terminal, and its desktop app, where it has one on this computer.

* **Which places exist** (``found``): the command line when the agent has
  one to open in a terminal and its program is found the way the person's
  login shell finds it (``program``), the desktop app when it is installed
  (``AgentAdapter.desktop_app``) and opens from here (``app_opens``: at the
  folder, or only the app itself for an agent that is only its app). Kept
  ``FOUND_SECONDS``; one kept as found whose file is gone is looked for
  again, and ``forget_found`` drops what was kept (the launcher's panel
  opening, a start refused because the agent is not there).
* **Where a session ran** (``of_session``): what the agent's own file says
  (``AgentAdapter.session_place``), kept by the file's size and time.
* **Where the person works with the agent** (``learned``): the place most
  of their ``LEARN_OWN`` newest own sessions of it ran in (on a tie, the
  newest one's), within ``LEARN_DAYS`` before the agent's newest session
  (a count of sessions would not do: the Orbital app's own sessions can
  fill it, as they did on the owner's machine). Not their
  own: a session whose file says no place (a headless run, the Orbital
  app's, Orbit's own landing), and one Orbit started where the person did
  not pick the place (``launched``): one accidental or forced start never
  flips where a person works. What it last answered per agent is kept in
  ``<state>/learned.json`` (``remembered``) and stands while the history
  is not read yet, the seconds after the host starts.
* **What Orbit started** (``note_launch``, ``<state>/placed.json``): every
  launch, its place and whether the person picked it (the picker's line,
  for an agent with both places here). The launches ``seen.json`` noted
  before this record existed (``core/seen.py``) cannot say whether the place
  was picked, so their sessions do not count.
* **The rule** (``choose``): the place asked for, when it exists; else, a
  continue of the agent's own session where that session ran; a start
  with words to send on the command line (a desktop app is only opened,
  nothing is typed into it); else where the person works with the agent
  (before the history is read: where it was last learned); else the
  command line, else the app.
* **The desktop app's icon** (``app_icon``): the installed app's own icon
  (``HostOS.app_icon``, read from its bundle), for the picker's desktop-app
  line; only the app the agent's module names (``app_path``), never a path
  asked for. Kept per app and its ``Info.plist``'s time; ``warm_icon``
  reads it in the background as the agents are listed, so the picker
  rarely waits on it. None: the picker keeps its glyph.
* **Which terminal** (``terminal``): the one the person picked in the
  launcher's menu (``settings.json`` ``terminal``); else the one most of
  the person's ``TERMINAL_KEEP`` newest command-line sessions ran in (on a
  tie, the one it answered before when that is among the tied, else the
  newest), which the session-start hook notes (``note_terminal``,
  ``<state>/terminal.json``: the answer and the terminals noted, with their
  times; the old one-value form reads as that terminal noted once); else
  the system's rule (``HostOS.default_terminal``: on macOS the one
  third-party terminal when there is exactly one, else Terminal). A
  terminal no longer installed is passed over. Not the person's own: a
  session Orbit opened, which the script of every terminal Orbit opens
  marks (``hostos.OPENED_ENV``), so the hook knows from the session's own
  environment and notes nothing. Why: the rule took the last session's
  terminal, and one real session a test started in Terminal (2026-11-29)
  flipped the owner's Ghostty to Terminal; every session Orbit opened after
  started there and noted Terminal again, so it never came back. Nor a
  session that runs in no terminal (``HostOS.in_terminal``): a hook notes a
  terminal only when its own process or the agent above it has a
  controlling terminal, not on the environment alone. Why: an agent's
  long-lived background server keeps the variables of the terminal it was
  started from, and every session it runs inherits them; on 2026-11-30
  Codex's shared server, started from Terminal four days before and with no
  terminal of its own, ran a task Orbit sent and its hook noted Terminal for
  an owner who works in Ghostty. Not the hook's own terminal: Claude Code
  and Codex both start their hooks in a session of their own, so even in a
  terminal window a hook has none (seen); the agent has the window's.

Names no agent. The hook calls only ``note_terminal``, which reads the
environment and one small file, and asks the kernel about at most four
processes when the environment names a terminal.
"""

from __future__ import annotations

import json
import os
import threading
import time

from orbital_plugin.core import hostos

TERMINAL_FILE = "terminal.json"
# How many of the person's newest command-line sessions decide the terminal
# (most of them): one session elsewhere never flips it.
TERMINAL_KEEP = 5
# How long what is installed (a program, an app, the terminals) is kept.
FOUND_SECONDS = 120.0
# How far back from the agent's newest session its sessions are looked at to
# learn its place, and how many of the person's own among them decide it
# (most of them). Measured on the owner's machine (589 sessions of each of
# Claude Code and Codex): every head read cold 88 and 112 ms, once per file;
# kept, a pass is about 1.6 ms of ``stat`` calls.
LEARN_DAYS = 60
LEARN_OWN = 10
# Orbit's launches (``placed.json``): kept this long, at most this many. A
# new session of the launched agent in the launched folder that starts
# within this of a launch is that launch's (``core/seen.py``'s window).
LAUNCH_FILE = "placed.json"
LAUNCH_DAYS = 30
LAUNCH_MAX = 300
LAUNCH_EARLY = 5.0
LAUNCH_LATE = 120.0
# What ``learned`` last answered per agent, kept for the seconds after a
# start when the history is not read yet (``remembered``).
LEARNED_FILE = "learned.json"
# The desktop app's icon: drawn at 3x the picker's 22 points.
ICON_PX = 66

_lock = threading.Lock()
_found: dict = {}                   # key -> (monotonic time, value)
_heads: dict[str, tuple] = {}       # session file -> (mtime_ns, size, place)
_learned: dict[str, dict] = {}      # state -> {agent: place}, as learned.json holds it
_icons: dict[tuple, bytes | None] = {}   # (app path, Info.plist mtime_ns) -> PNG, or None: it has none
_icon_lock = threading.Lock()            # one reading at a time (a child process each)


_generation = 0                    # one more each time what was found is dropped


def _kept(key, compute, still=None):
    """``compute()``'s value, kept ``FOUND_SECONDS``; a kept value that
    ``still(value)`` says is no longer true (a file gone from the disk) is
    looked for again."""
    now = time.monotonic()
    with _lock:
        got = _found.get(key)
    if got is not None and now - got[0] < FOUND_SECONDS and (still is None or still(got[1])):
        return got[1]
    value = compute()
    with _lock:
        _found[key] = (now, value)
    return value


def forget() -> None:
    """Drop what was kept (a test, or a person who just installed one)."""
    global _generation
    with _lock:
        _found.clear()
        _heads.clear()
        _launch_cache.clear()
        _learned.clear()
        _icons.clear()
        _generation += 1


def forget_found(slug: str | None = None) -> None:
    """Drop what was found on this computer (the programs, the desktop apps
    and the terminals; ``slug``: only that agent's program and app), so the
    next look sees what is there now: the launcher's panel opening (its
    fresh read of the agents, ``dashboard/feed.py``), a start refused
    because the agent cannot be started here (``handover.launch``)."""
    global _generation
    with _lock:
        if slug is None:
            _found.clear()
        else:
            for key in [k for k in _found if len(k) == 2 and k[1] == slug]:
                del _found[key]
        _generation += 1


def look_again(adapters) -> None:
    """Drop what was found (``forget_found``) and look again now: the
    terminals, and each agent's program and desktop app side by side (an
    app is a Spotlight question on macOS, about 30 ms each; eight one after
    another took about 250 ms). The launcher's panel opening (its fresh read
    of the agents)."""
    from concurrent.futures import ThreadPoolExecutor
    forget_found()
    adapters = [a for a in adapters if a.starts]
    if adapters:
        program(adapters[0])        # alone first: the login shell's path, read once, is kept for the rest
    jobs = [terminals] + [(lambda a=a: program(a)) for a in adapters[1:]] \
        + [(lambda a=a: app_path(a)) for a in adapters]
    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="orbit-look") as pool:
        for _ in pool.map(lambda job: job(), jobs):
            pass


def generation() -> int:
    """A number that changes each time what was found is dropped: an answer
    made from it before is not reused after (``Feed.agents_list``)."""
    return _generation


# --------------------------------------------------------------------------
# What is on this computer
# --------------------------------------------------------------------------


def program(adapter) -> str | None:
    """The agent's program as the person's login shell finds it (what they
    run when they type its name, and what their command-line sessions ran),
    else on this process's search path, else where the agent's module looks
    (``find_command``: the usual install places, a desktop app's copy)."""
    import shutil
    name = adapter.command
    if not name:
        return None

    def look():
        try:
            hit = hostos.current().login_which(name)
        except hostos.NotBuiltForPlatform:
            hit = None
        hit = hit or shutil.which(name) or adapter.find_command()
        # A program is not a folder: ``find_command`` may answer an app
        # bundle (how an agent with only its app here is found), which no
        # terminal runs.
        return hit if hit and not os.path.isdir(hit) else None
    # A program kept as found and removed since is looked for again (a
    # terminal would run nothing). What is not found stays so for the kept
    # time; the panel's fresh read looks again (``forget_found``).
    return _kept(("program", adapter.slug), look, lambda hit: hit is None or os.path.isfile(hit))


def app_path(adapter) -> str | None:
    """The agent's desktop app on this computer, when it opens from here
    (``AgentAdapter.app_opens``), or None."""
    def look():
        try:
            return adapter.desktop_app() if adapter.app_opens else None
        except Exception:
            return None
    return _kept(("app", adapter.slug), look, lambda path: path is None or os.path.isdir(path))


def app_name(adapter) -> str | None:
    """The name of the agent's desktop app here (its bundle's, without
    ``.app``), or None."""
    path = app_path(adapter)
    if not path:
        return None
    base = os.path.basename(os.path.normpath(path))
    return base[:-4] if base.endswith(".app") else base


def app_icon(adapter) -> bytes | None:
    """The icon of the agent's desktop app on this computer, as a PNG
    (``ICON_PX`` square), or None (no app, or no icon to read)."""
    path = app_path(adapter)
    if not path:
        return None
    try:
        key = (path, os.stat(os.path.join(path, "Contents", "Info.plist")).st_mtime_ns)
    except OSError:
        key = (path, 0)
    with _icon_lock:
        if key in _icons:
            return _icons[key]
        try:
            png = hostos.current().app_icon(path, ICON_PX)
        except hostos.NotBuiltForPlatform:
            png = None
        _icons[key] = png
        return png


def warm_icon(adapter) -> None:
    """Read the desktop app's icon in the background (``app_icon``)."""
    if app_path(adapter):
        threading.Thread(target=app_icon, args=(adapter,), daemon=True, name="orbit-app-icon").start()


def found(adapter) -> list[str]:
    """The places this agent can be opened in here, the command line first."""
    out = []
    if adapter.starts and adapter.starts_in_terminal and program(adapter):
        out.append(hostos.CLI)
    if adapter.starts and app_path(adapter):
        out.append(hostos.APP)
    return out


# --------------------------------------------------------------------------
# Where sessions ran
# --------------------------------------------------------------------------


def of_session(adapter, path: str | None) -> str | None:
    """Where the session in ``path`` was started (its own file), or None."""
    if not path:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (st.st_mtime_ns, st.st_size)
    with _lock:
        got = _heads.get(path)
    if got and got[:2] == key:
        return got[2]
    try:
        value = adapter.session_place(path)
    except Exception:
        value = None
    with _lock:
        _heads[path] = (*key, value)
    return value


def _when(s) -> str:
    return s.ended_at or s.last_user_at or s.started_at or ""


def _ts(value) -> float | None:
    from datetime import datetime, timezone
    if not isinstance(value, str) or not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()


def _launch_path(state: str) -> str:
    return os.path.join(state, LAUNCH_FILE)


def note_launch(state: str, *, agent: str, folder: str | None, place: str, picked: bool,
                ref: str | None = None, at: float | None = None) -> None:
    """Orbit opened ``agent`` in ``folder`` at ``place``: in the session
    ``ref`` (a continue, a landed copy), or a new one (None: the first
    session of that agent to start there next). ``folder`` None: a new
    session with no project (the agent opened plainly; on the command line
    it runs in the home folder). ``picked``: the person chose the place.
    Never raises."""
    item = {"agent": agent, "folder": os.path.normpath(folder) if folder else None, "ref": ref,
            "place": place,
            "picked": bool(picked), "at": time.time() if at is None else at}
    try:
        with _lock:
            got = _read_launches(state)
            keep = [x for x in got if x["at"] >= item["at"] - LAUNCH_DAYS * 86400]
            keep = (keep + [item])[-LAUNCH_MAX:]
            os.makedirs(state, exist_ok=True)
            path = _launch_path(state)
            tmp = f"{path}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(keep, fh)
            os.replace(tmp, path)
    except (OSError, ValueError):
        pass


def _read_launches(state: str) -> list[dict]:
    try:
        with open(_launch_path(state), encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return []
    return [x for x in got if isinstance(x, dict) and isinstance(x.get("at"), (int, float))] \
        if isinstance(got, list) else []


_launch_cache: dict = {}            # state -> (stamps of both files, launches)


def launched(state: str | None = None) -> list[dict]:
    """Every launch Orbit noted, newest last: ``placed.json``'s, and
    ``seen.json``'s from before it (``picked`` None: not known). Read again
    only when a file changed (two ``stat`` calls otherwise)."""
    from orbital_plugin.core import paths, seen
    state = state or paths.state_dir()
    stamps = []
    for path in (_launch_path(state), os.path.join(state, seen.SEEN_FILE)):
        try:
            st = os.stat(path)
            stamps.append((st.st_mtime_ns, st.st_size))
        except OSError:
            stamps.append(None)
    with _lock:
        got = _launch_cache.get(state)
    if got and got[0] == stamps:
        return got[1]
    out = [{**x, "picked": None, "at": _ts(x.get("at"))} for x in seen.launches(state=state)]
    out = [x for x in out if x["at"] is not None] + _read_launches(state)
    out.sort(key=lambda x: x["at"])
    with _lock:
        _launch_cache[state] = (stamps, out)
    return out


def _orbit_launch(s, launches: list[dict]) -> dict | None:
    """The launch that started session ``s``, if Orbit started it."""
    ref = f"{s.agent}:{getattr(s, 'native_id', '')}"
    folder = os.path.normpath(s.cwd) if getattr(s, "cwd", None) else None
    started = _ts(getattr(s, "started_at", None))
    home = None
    for item in reversed(launches):
        if item.get("ref") == ref:
            return item
        launched_in = item.get("folder")
        if launched_in is None and item.get("ref") is None:
            # A start with no project: its session runs in the home folder.
            from orbital_plugin.core import paths
            home = home or os.path.normpath(paths.home())
            launched_in = home
        if item.get("ref") is None and item.get("agent") == s.agent and folder \
                and launched_in == folder and started is not None \
                and item["at"] - LAUNCH_EARLY <= started <= item["at"] + LAUNCH_LATE:
            return item
    return None


def learned(adapter, sessions, *, state: str | None = None) -> str | None:
    """Where the person works with the agent (the module's rule): of its
    ``sessions`` (the scan's ``HistorySession``s, of any agent) within
    ``LEARN_DAYS`` of its newest, the person's own ``LEARN_OWN`` newest, the
    place most of them ran in; on a tie, the newest one's."""
    mine = sorted((s for s in sessions if s.agent == adapter.slug), key=_when, reverse=True)
    if not mine:
        return None
    launches = launched(state)
    newest = _ts(_when(mine[0]))
    own: list[str] = []
    for s in mine:
        at = _ts(_when(s))
        if newest is not None and at is not None and at < newest - LEARN_DAYS * 86400:
            break
        place = of_session(adapter, s.path)
        if not place:
            continue
        orbit = _orbit_launch(s, launches) if launches else None
        if orbit is not None and orbit.get("picked") is not True:
            continue                    # Orbit chose that place, not the person
        own.append(place)
        if len(own) >= LEARN_OWN:
            break
    if not own:
        return None
    most = max(own.count(p) for p in set(own))
    place = next(p for p in own if own.count(p) == most)     # newest first: a tie goes to it
    _note_learned(state, adapter.slug, place)
    return place


def _learned_path(state: str) -> str:
    return os.path.join(state, LEARNED_FILE)


def _read_learned(state: str) -> dict:
    """``learned.json`` (agent -> place), read once per state folder."""
    with _lock:
        got = _learned.get(state)
    if got is None:
        try:
            with open(_learned_path(state), encoding="utf-8") as fh:
                got = json.load(fh)
        except (OSError, ValueError):
            got = {}
        got = {k: v for k, v in got.items() if v in (hostos.CLI, hostos.APP)} \
            if isinstance(got, dict) else {}
        with _lock:
            _learned[state] = got
    return got


def remembered(adapter, state: str | None = None) -> str | None:
    """The place ``learned`` last answered for this agent (``learned.json``),
    for while the history is not read yet. None: never learned."""
    from orbital_plugin.core import paths
    return _read_learned(state or paths.state_dir()).get(adapter.slug)


def _note_learned(state: str | None, slug: str, place: str) -> None:
    """Keep what ``learned`` answered, written only when it changed. Never
    raises."""
    from orbital_plugin.core import paths
    state = state or paths.state_dir()
    try:
        if _read_learned(state).get(slug) == place:
            return
        with _lock:
            got = {**_learned.get(state, {}), slug: place}
            os.makedirs(state, exist_ok=True)
            path = _learned_path(state)
            tmp = f"{path}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(got, fh)
            os.replace(tmp, path)
            _learned[state] = got
    except (OSError, ValueError):
        pass


def choose(adapter, *, sessions=(), session=None, asked: str | None = None,
           words: bool = False, state: str | None = None, held: bool = False) -> str | None:
    """The place a start lands in (the module's rule): ``session`` is the
    session continued when it is this agent's own; ``words``: the start
    sends words; ``held``: that session is held by the agent's background
    now (a task sent with no window, ``core/sent.py``), which only its
    command line attaches to; ``sessions`` None: the history is not read
    yet, so where the person works is what was last learned
    (``remembered``). None: nowhere (no place found)."""
    here = found(adapter)
    if not here:
        return None
    if asked in here:
        return asked
    if (words or held) and hostos.CLI in here:
        return hostos.CLI
    if session is not None:
        ran = of_session(adapter, getattr(session, "path", None))
        if ran in here:
            return ran
    last = remembered(adapter, state) if sessions is None else learned(adapter, sessions, state=state)
    return last if last in here else here[0]


# --------------------------------------------------------------------------
# The terminal
# --------------------------------------------------------------------------


def _terminal_path(state: str) -> str:
    return os.path.join(state, TERMINAL_FILE)


def _read_terminal(state: str) -> tuple[str | None, list[dict]]:
    """``terminal.json``: what it answers and the terminals noted, oldest
    first. The old one-value form (``{"terminal": id}``) is that terminal
    noted once; anything else unreadable is nothing."""
    try:
        with open(_terminal_path(state), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None, []
    if not isinstance(data, dict):
        return None, []
    t = data.get("terminal")
    t = t if isinstance(t, str) and t else None
    noted = data.get("noted")
    if not isinstance(noted, list):
        return t, ([{"terminal": t, "at": None}] if t else [])
    noted = [n for n in noted if isinstance(n, dict) and isinstance(n.get("terminal"), str)
             and n["terminal"]][-TERMINAL_KEEP:]
    return t or _answer([n["terminal"] for n in noted], None), noted


def _answer(ids: list[str], before: str | None) -> str | None:
    """Of the terminals noted (oldest first), the one most of them are; on a
    tie, the one answered ``before`` when it is among the tied (one session
    elsewhere never flips it), else the newest of them."""
    if not ids:
        return None
    most = max(ids.count(t) for t in set(ids))
    tied = {t for t in ids if ids.count(t) == most}
    return before if before in tied else next(t for t in reversed(ids) if t in tied)


def recorded_terminal(state: str) -> str | None:
    """The terminal most of the person's last ``TERMINAL_KEEP`` command-line
    sessions the hook saw ran in (``note_terminal``)."""
    return _read_terminal(state)[0]


def note_terminal(state: str, env=None, *, now: float | None = None) -> str | None:
    """At a session start (the hook): the terminal the session runs in, from
    its environment, noted with the last ``TERMINAL_KEEP`` and what they
    now answer. Nothing for a session Orbit opened (``hostos.OPENED_ENV``,
    set by the script its terminal runs): Orbit's own choice never teaches
    it. Nothing for a session in no terminal (``HostOS.in_terminal``: this
    process and the agent above it have none), whatever its environment
    names. Never raises; nothing when the session runs in no terminal Orbit
    knows, or the check cannot answer."""
    try:
        env = os.environ if env is None else env
        if env.get(hostos.OPENED_ENV):
            return None
        host = hostos.current()
        tid = host.terminal_of_env(env)
        if not tid:
            return tid
        # The environment alone is not enough: a long-lived server keeps the
        # variables of the terminal it was started from, and every session
        # it runs inherits them. Asked only when they name a terminal.
        if not host.in_terminal():
            return None
        before, noted = _read_terminal(state)
        noted = (noted + [{"terminal": tid, "at": time.time() if now is None else now}])[-TERMINAL_KEEP:]
        os.makedirs(state, exist_ok=True)
        path = _terminal_path(state)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"terminal": _answer([n["terminal"] for n in noted], before),
                       "noted": noted}, fh)
        os.replace(tmp, path)
        return tid
    except Exception:
        return None


def terminals() -> list[dict]:
    """The terminals Orbit can open a command in here (``[{"id", "name"}]``)."""
    def look():
        try:
            return hostos.current().terminals()
        except hostos.NotBuiltForPlatform:
            return []
    return _kept(("terminals",), look)


def terminal(state: str) -> str | None:
    """The terminal a command-line start opens in (the module's rule)."""
    from orbital_plugin.core import settings
    installed = [t["id"] for t in terminals()]
    picked = settings.terminal(state)
    if picked in installed:
        return picked
    seen = recorded_terminal(state)
    if seen in installed:
        return seen
    try:
        return hostos.current().default_terminal(installed)
    except hostos.NotBuiltForPlatform:
        return None
