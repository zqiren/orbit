# SPDX-License-Identifier: GPL-3.0-or-later
"""The operating-system interface: every method the plugin needs from the
system it runs on, one class per system (``macos.py``, ``linux.py``,
``windows.py``; the parts macOS and Linux share are in ``posix.py``).

A method this class leaves as it is raises ``NotBuiltForPlatform``: the
system's class has no implementation of it yet. Its docstring here says what
the method does; the stub's docstring in that system's class says what a
real implementation has to do there.

Cheap to import: the standard library only, and the system modules
(``fcntl``, ``msvcrt``, ``signal``, ``subprocess``, AppKit) load inside the
methods that use them. A hook imports this package.
"""

from __future__ import annotations


class NotBuiltForPlatform(NotImplementedError):
    """``what`` is not built for ``platform`` (the app's OS name) yet."""

    def __init__(self, what: str, platform: str):
        self.what = what
        self.platform = platform
        super().__init__(f"{what} is not built for {platform} yet")


class TerminalDidNotOpen(Exception):
    """The system's terminal was asked to open and did not."""


class AppDidNotOpen(Exception):
    """A desktop app was asked to open a link and did not."""


# The two places a person works with an agent (``core/places.py``): its
# command line in a terminal, or its desktop app.
CLI, APP = "cli", "app"
# Set by the script of every terminal Orbit opens (``terminal_script``) for
# the agent it starts: the session-start hook then knows Orbit opened that
# session, not the person, and does not learn the terminal from it
# (``places.note_terminal``). One of Orbit's own names (``ORBITAL_PLUGIN_*``):
# never in ``launch_env()``, never handed to a program Orbit runs.
OPENED_ENV = "ORBITAL_PLUGIN_OPENED"
# How many of a process's ancestors ``in_terminal`` looks at past the process
# itself: the shell an agent runs its hook command in, the agent, and the
# agent's own parent (a launcher it runs under).
TERMINAL_ANCESTORS = 3


class HostOS:
    """One operating system. ``name`` is the app's name for it
    (``daemon_v2.models.detect_os``: macos, windows, linux)."""

    name: str = "unknown"
    # Whether ``open_terminal`` is built here (checked before work that is
    # only worth doing when a terminal then opens on it).
    opens_terminal: bool = False

    def _not_built(self, what: str):
        raise NotBuiltForPlatform(what, self.name)

    # ---- folders and the program ------------------------------------------

    def app_data_dir(self) -> str:
        """The Orbital app's own data folder (``agent_os/desktop/migration.py``
        ``_get_data_dir``)."""
        self._not_built("the app's data folder")

    def installed_program(self) -> str:
        """Where the installer puts the ``orbit`` command, with ``~`` for
        the home folder (``~/.local/bin/orbit`` on macOS)."""
        self._not_built("the installed program's place")

    def program_on_login_path(self, command: str, timeout: float) -> tuple[bool, str | None]:
        """Whether the user's login shell, as a terminal opens it, finds
        ``command``: ``(found, where)``."""
        self._not_built("finding the program on the login shell's path")

    def login_which(self, command: str) -> str | None:
        """Where the user's login shell, as a terminal opens it, finds
        ``command`` (the shell's search path read once and kept a while,
        so a process started with a short one, as at login, finds what the
        person's own terminal finds). None: not found there."""
        self._not_built("reading the login shell's path")

    def launch_env(self) -> dict:
        """The environment a terminal or a desktop app Orbit opens is
        started with: the login session's own base (home, user, locale, the
        system's bare search path), never this process's, whatever started
        it. A terminal's login shell then sets the rest from the person's
        own files, as in a terminal they open (``core/session_env.py``)."""
        self._not_built("the login session's environment")

    def login_env(self) -> dict:
        """What the person's login shell, as a terminal opens it, builds
        from ``launch_env()``: the environment of a program Orbit runs
        itself on the person's behalf. Read once and kept a while."""
        self._not_built("the login shell's environment")

    def app_support_dir(self, home: str) -> str:
        """Where desktop apps keep their own data, under ``home`` (an agent's
        module adds its app's folder name)."""
        self._not_built("the desktop apps' data folder")

    # ---- the command forms the plugin packages use ------------------------
    #
    # ``program`` below is the program as a package names it: ``program_ref()``
    # (the installer's place, expanded by the agent's shell), or one path
    # quoted by ``quote()`` (a scratch try-out). ``args`` is the rest of the
    # command line (``hook codex``, ``mcp codex``, ``view``).

    def program_ref(self) -> str:
        """The installed program as a command line in a package names it."""
        self._not_built("naming the installed program in a package")

    def quote(self, arg: str) -> str:
        """One argument quoted for the shell a package's command runs in."""
        self._not_built("quoting a command for the agent's shell")

    def hook_line(self, program: str, args: str) -> str:
        """The one line every hook registers: runs the program, and is a
        completed hook with no output when the program is missing or
        broken."""
        self._not_built("the hook command line")

    def tool_server_argv(self, program: str, args: str) -> list[str]:
        """The tool server's command and arguments, for a program named by
        ``program_ref()`` (it needs a shell to be expanded)."""
        self._not_built("the tool server command")

    def background_line(self, program: str, args: str) -> str:
        """A command line that starts the program in the background, its
        output thrown away, and returns at once (the ``view`` skill)."""
        self._not_built("the background command line")

    # ---- locks ------------------------------------------------------------

    def lock_exclusive(self, fd: int) -> None:
        """Wait for an exclusive advisory lock on the open file ``fd``,
        released when it is closed. May raise ``OSError``."""
        self._not_built("an exclusive file lock")

    def try_lock_exclusive(self, fh) -> None:
        """An exclusive lock on the open file object ``fh`` now, released
        when it is closed or the process ends, however it ends. Raises
        ``OSError`` when another process holds it."""
        self._not_built("a non-blocking file lock")

    # ---- the hook's watchdog ----------------------------------------------

    def start_watchdog(self, seconds: float, fire) -> None:
        """Call ``fire()`` (in the main thread) once ``seconds`` have passed,
        unless ``stop_watchdog()`` comes first."""
        self._not_built("the hook watchdog")

    def stop_watchdog(self) -> None:
        """Cancel ``start_watchdog``."""
        self._not_built("the hook watchdog")

    # ---- signals ----------------------------------------------------------

    def on_terminate(self, handler) -> None:
        """Call ``handler()`` when the process is asked to terminate (the
        dashboard in a browser). The same call on every system."""
        import signal
        signal.signal(signal.SIGTERM, lambda _signum, _frame: handler())

    def ignore_interrupt(self) -> None:
        """Let Ctrl-C in the terminal pass this process by (a reading worker:
        its parent decides when it ends). The same call on every system."""
        import signal
        try:
            signal.signal(signal.SIGINT, signal.SIG_IGN)
        except (ValueError, OSError):
            pass

    def hold_stop_signals(self) -> None:
        """Keep Ctrl-C and terminate from this thread and every thread it
        starts after this, so ``watch_stop_signals`` can take them (the
        window's main thread runs its event loop and would not see them)."""
        self._not_built("holding the stop signals")

    def watch_stop_signals(self, on_stop) -> None:
        """Start a thread that waits for Ctrl-C or terminate, held by
        ``hold_stop_signals``, and then calls ``on_stop()``."""
        self._not_built("watching the stop signals")

    # ---- processes, terminals, the file manager, the window ---------------

    def popen_new_session(self, argv, **kwargs):
        """``subprocess.Popen(argv, **kwargs)`` with the child in a session of
        its own: it outlives this process and is not stopped by this
        terminal's Ctrl-C."""
        self._not_built("starting a process in a session of its own")

    def process_alive(self, pid: int) -> bool:
        """Whether a process with this pid runs now (signals nothing; an
        agent's status file is trusted only while its process lives)."""
        self._not_built("telling whether a process runs")

    def terminal_script(self, folder: str, argv: list[str], unset=()) -> str:
        """The script a terminal runs: unset the variables named in
        ``unset``, set ``OPENED_ENV`` (Orbit opened this session), go to
        ``folder``, run ``argv``. Every value is quoted; the script deletes
        itself first."""
        self._not_built("a terminal script")

    def open_terminal(self, folder: str, argv: list[str], *, state: str, run=None,
                      terminal: str | None = None, spawn=None, unset=(),
                      behind: bool = False) -> str:
        """Open a terminal window in ``folder`` running ``argv``
        (``terminal_script``, with ``unset``), in ``terminal`` (an id of
        ``terminals()``; None: the system's own), falling back to the
        system's own when that one does not open. ``behind``: without
        bringing the terminal to the front, where the terminal allows it (a
        task sent from the launcher, which works on its own). The terminal is started
        with ``launch_env()``, never this process's environment. ``state``:
        the plugin's state folder, where a script may be written. ``run``:
        ``subprocess.run``'s stand-in, ``spawn``: ``popen_new_session``'s
        (each given ``env=``). The id of the terminal that opened; raises
        ``TerminalDidNotOpen`` when none did."""
        self._not_built("opening a terminal")

    # ---- the person's terminals (core/places.py) ---------------------------

    def terminals(self) -> list[dict]:
        """The terminal programs on this computer that Orbit can open a
        command in, ``[{"id", "name"}]``, the system's own first."""
        self._not_built("listing the terminals")

    def terminal_of_env(self, env) -> str | None:
        """The id of the terminal a process runs in, from its environment
        (what the terminal sets for its shells), or None: not one Orbit
        knows. Cheap: a hook asks it."""
        return None

    def in_terminal(self, pid: int | None = None) -> bool:
        """Whether the session process ``pid`` (None: this one) belongs to
        runs in a terminal: the process, or one of its nearest
        ``TERMINAL_ANCESTORS`` ancestors (the agent that ran it), has a
        controlling terminal. Not the process alone: an agent starts its
        hooks in a session of their own, so a hook's own terminal answers
        nothing even in a terminal window. An agent's background server, a
        desktop app's session and a run a service started have none,
        whatever their environment says. Cheap: a hook asks it."""
        self._not_built("telling whether a session runs in a terminal")

    def default_terminal(self, installed: list[str]) -> str | None:
        """The terminal a command-line start opens in before the person has
        used one Orbit saw: of ``installed`` (ids), the one third-party
        terminal when there is exactly one, else the system's own."""
        self._not_built("choosing a terminal")

    # ---- desktop apps ------------------------------------------------------

    def open_link(self, url: str, app: str | None = None, run=None) -> None:
        """Hand ``url`` (an app's own link) to the desktop app at ``app``
        (its path; None: whichever app takes the link). An app that is not
        running yet is started with ``launch_env()`` (an app opened this
        way inherits the opener's environment). Raises ``AppDidNotOpen``."""
        self._not_built("opening a desktop app's link")

    def open_app(self, app: str, run=None) -> None:
        """Open the desktop app at ``app`` (its path) as it is, nothing handed
        to it: started with ``launch_env()`` when it is not running, else
        brought forward. Raises ``AppDidNotOpen``."""
        self._not_built("opening a desktop app")

    def app_icon(self, app: str, px: int, run=None) -> bytes | None:
        """The icon of the installed app at ``app`` (its path) as Finder
        shows it, as a ``px`` square PNG with the system's margin around
        the icon's body left out (so it fills the square as the agents'
        marks fill theirs); None when it has none or cannot be read."""
        self._not_built("a desktop app's icon")

    def reveal_argv(self, target: str, is_root: bool) -> list[str] | str | None:
        """The command that shows ``target`` in the file manager
        (``files_v2.py:637-655`` ``_reveal_argv``); ``is_root``: it is the
        project folder itself, which is opened rather than selected."""
        self._not_built("showing a file in the file manager")

    def reveal(self, target: str, is_root: bool) -> None:
        """Show ``target`` in the file manager (``files_v2.py:658-681``
        ``_spawn_reveal``, its log line left out). Raises ``OSError`` or a
        ``subprocess.SubprocessError`` when it cannot."""
        self._not_built("showing a file in the file manager")

    def bring_to_front(self) -> None:
        """Bring this process's window in front of other apps."""
        self._not_built("bringing the window to the front")

    def guard_window_bridge(self, origin, names) -> bool:
        """Before the dashboard window is made: its page's way into Python
        (pywebview's ``js_api``) answers only messages from the window's
        main frame at ``origin()`` (the host's origin, asked each time)
        that call one of ``names``; a frame inside the page (an agent's
        HTML in the file viewer) reaches nothing. True when this system
        does so; here nothing is guarded (False): pywebview's own bridge
        stands."""
        return False

    def app_id(self, app: str) -> str | None:
        """The id the system knows the installed app at ``app`` (its path)
        by, which ``bring_app_forward`` takes: the app a start opened, for the
        program that holds the person's click (a start's answer, ``front``).
        None: not known here (nothing is brought forward)."""
        return None

    def terminal_app_id(self, terminal: str) -> str | None:
        """``app_id`` of the terminal ``terminal`` (an id ``open_terminal``
        answers). None: not known here."""
        return None

    def bring_app_forward(self, app_id: str, *, timeout: float = 20.0) -> None:
        """From a program the person just used, whose own window loop runs
        (the dashboard window): the app ``app_id`` that a start just opened
        or reused comes to the front once it has a window on screen (its
        newest running copy, which a terminal started as a new process is),
        waiting at most ``timeout`` seconds on a thread of its own. Another
        program cannot take the focus for itself; this one hands it on."""
        self._not_built("bringing an app to the front")

    # ---- starting at login (the launcher's switch) --------------------------

    def start_at_login(self, argv: list[str] | None, *, label: str = "",
                       folder: str | None = None, env: dict | None = None) -> None:
        """Start ``argv`` each time the user logs in, under the name
        ``label``, with ``env`` added to its environment; None stops doing so
        (``host.start_at_login``, the launcher's switch). ``folder``: where
        the system keeps such entries, when not its own place (a test)."""
        self._not_built("starting at login")

    def starts_at_login(self, *, label: str = "", folder: str | None = None) -> bool:
        """Whether ``start_at_login`` is on for ``label``."""
        self._not_built("starting at login")

    # ---- the launcher (launcher.py) ----------------------------------------

    def launcher_shell(self, controller):
        """The launcher's native shell: the mark resting on the desktop, the
        panel it opens, the menu-bar item it can be put away into, its menu.
        ``controller`` is ``launcher.Launcher``; the shell calls it for what
        the person does and it calls the shell back (``run()`` holds the
        main thread until the launcher ends)."""
        self._not_built("the launcher's windows")

    def make_launcher_app(self, folder: str, argv: list[str], *, name: str = "Orbit",
                          bundle_id: str = "dev.orbit.app", env: dict | None = None) -> str:
        """Write a minimal application named Orbit into ``folder`` that runs
        ``argv`` when it is opened; returns its path."""
        self._not_built("the launcher's application")

    def pass_focus_to(self, pid: int) -> None:
        """From the launcher's own process, which the person just used: let
        the app with ``pid`` come to the front (it may be starting)."""
        self._not_built("passing the focus to another app")

    def drive_roots(self) -> list[str] | None:
        """The roots of a system with several (Windows' drive letters) that
        exist, for the folder browser's top level; None on a system with one
        root (``/``)."""
        return None
