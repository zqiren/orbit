# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows. Not a port: the plugin has never run on Windows.

Three kinds of method here, each marked:

* **Written, never run on Windows**: code that existed before the layer
  (the app's ``%APPDATA%`` folder, the ``msvcrt`` lock, ``explorer
  /select``, the drive letters), moved in as it was.
* **Degrades, as before**: where the code before the layer did nothing on
  Windows and its callers rely on that (the blocking lock, the hook's
  watchdog, the held stop signals, the window's activation, the session of
  its own), it still does nothing.
* **Stub**: raises ``NotBuiltForPlatform``; the docstring says what a real
  one has to do.

In particular the command forms the plugin packages register are stubs, not
the Unix ones: ``"$HOME/…"``, ``2>/dev/null || true`` and ``/bin/sh`` mean
nothing to the shell a Windows agent runs a hook in.
"""

from __future__ import annotations

import os

from orbital_plugin.core.hostos.base import HostOS


class Windows(HostOS):
    name = "windows"

    # ---- folders and the program ------------------------------------------

    def app_data_dir(self) -> str:
        """Written, never run on Windows."""
        return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Orbital")

    def installed_program(self) -> str:
        """Stub. A real one is where a Windows installer puts ``orbit.exe``
        (for example under ``%LOCALAPPDATA%``), named the way the commands
        printed for an agent can run it."""
        self._not_built("the installed program's place")

    def program_on_login_path(self, command: str, timeout: float) -> tuple[bool, str | None]:
        """Stub. A real one asks a new shell (PowerShell's ``Get-Command``,
        or ``where.exe``) with the user's own PATH from the registry, not
        this process's."""
        self._not_built("finding the program on the login shell's path")

    def login_which(self, command: str) -> str | None:
        """Stub. A real one reads the user's own PATH from the registry
        (``HKCU\\Environment`` and the system's), not this process's, and
        looks ``command`` up there with ``PATHEXT``."""
        self._not_built("reading the login shell's path")

    def app_support_dir(self, home: str) -> str:
        """Stub. A real one is ``%APPDATA%`` (Roaming), where Electron
        desktop apps keep their data."""
        self._not_built("the desktop apps' data folder")

    # ---- the command forms the plugin packages use ------------------------

    def program_ref(self) -> str:
        """Stub. A real one names the installed program by a path the shell
        each agent runs its hooks in on Windows expands (not ``$HOME``)."""
        self._not_built("naming the installed program in a package")

    def quote(self, arg: str) -> str:
        """Stub. A real one quotes for that same shell (``shlex`` is
        POSIX-only)."""
        self._not_built("quoting a command for the agent's shell")

    def hook_line(self, program: str, args: str) -> str:
        """Stub. A real one runs the program and turns a missing or failing
        program into a completed hook with no output, in that shell's own
        form (there is no ``2>/dev/null || true``). Changing it later makes
        every Codex user trust the hooks again."""
        self._not_built("the hook command line")

    def tool_server_argv(self, program: str, args: str) -> list[str]:
        """Stub. A real one starts the program directly, or through that
        shell when the path needs expanding (there is no ``/bin/sh``)."""
        self._not_built("the tool server command")

    def background_line(self, program: str, args: str) -> str:
        """Stub. A real one starts the program detached and returns at once
        (``start "" /b …`` or ``Start-Process``), not with ``&``."""
        self._not_built("the background command line")

    # ---- locks ------------------------------------------------------------

    def lock_exclusive(self, fd: int) -> None:
        """Degrades, as before: no advisory lock; the callers' writes are
        still atomic (a single append, or a rename). A real one locks with
        ``msvcrt.locking(fd, LK_LOCK, 1)``, or ``LockFileEx``."""

    def try_lock_exclusive(self, fh) -> None:
        """Written, never run on Windows: one byte locked at the start."""
        import msvcrt
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)

    # ---- the hook's watchdog ----------------------------------------------

    def start_watchdog(self, seconds: float, fire) -> None:
        """Degrades, as before: no alarm signal, so no watchdog; the agent's
        own hook timeout still applies. A real one is a daemon
        ``threading.Timer`` that calls ``fire``."""

    def stop_watchdog(self) -> None:
        """Degrades, as before: nothing to stop."""

    # ---- signals ----------------------------------------------------------
    #
    # ``on_terminate`` and ``ignore_interrupt`` are the base class's: written,
    # never run on Windows.

    def hold_stop_signals(self) -> None:
        """Degrades, as before: no ``pthread_sigmask``. A real one closes the
        window on a console control event (``SetConsoleCtrlHandler``)."""

    def watch_stop_signals(self, on_stop) -> None:
        """Degrades, as before: no ``sigwait``; see ``hold_stop_signals``."""

    # ---- processes, terminals, the file manager, the window ---------------

    def popen_new_session(self, argv, **kwargs):
        """Degrades, as before: Python ignores ``start_new_session`` on
        Windows, so the child stays in this console's group. A real one
        passes ``creationflags=CREATE_NEW_PROCESS_GROUP`` (with
        ``DETACHED_PROCESS`` for a child that must outlive the console)."""
        import subprocess
        return subprocess.Popen(argv, start_new_session=True, **kwargs)

    def process_alive(self, pid: int) -> bool:
        """Stub. ``os.kill`` would end the process on Windows; a real one
        opens it with ``OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)`` and
        reads ``GetExitCodeProcess`` (``STILL_ACTIVE``)."""
        self._not_built("telling whether a process runs")

    def in_terminal(self, pid: int | None = None) -> bool:
        """Stub. A real one walks the process and its nearest ancestors
        (``CreateToolhelp32Snapshot`` for the parents) and asks whether one
        of them is attached to a console (``AttachConsole``, then
        ``GetConsoleWindow``)."""
        self._not_built("telling whether a session runs in a terminal")

    def terminal_script(self, folder: str, argv: list[str], unset=()) -> str:
        """Stub. A real one is a ``.cmd`` (or PowerShell) script that deletes
        itself, clears the variables in ``unset``, sets ``OPENED_ENV``,
        changes to ``folder`` and runs ``argv``, each value quoted for that
        shell."""
        self._not_built("a terminal script")

    def open_terminal(self, folder: str, argv: list[str], *, state: str, run=None,
                      terminal: str | None = None, spawn=None, unset=(),
                      behind: bool = False) -> str:
        """Stub. A real one writes ``terminal_script`` to the state folder
        and opens it in the chosen terminal: Windows Terminal (``wt -d
        <folder>``), else a new console (``CREATE_NEW_CONSOLE``), started
        with the user's own environment (from the registry's user and
        system variables, as Explorer gives a program), not this
        process's."""
        self._not_built("opening a terminal")

    def terminals(self) -> list[dict]:
        """Stub. A real one lists Windows Terminal (``wt.exe`` on the path,
        an App Execution Alias) and the console host, and others found in
        the uninstall registry."""
        self._not_built("listing the terminals")

    def default_terminal(self, installed: list[str]) -> str | None:
        """Stub. A real one prefers Windows Terminal when installed."""
        self._not_built("choosing a terminal")

    def open_link(self, url: str, app: str | None = None, run=None) -> None:
        """Stub. A real one hands the link to the shell (``os.startfile``
        or ``ShellExecuteW`` with ``open``), which routes it to the app
        registered for its scheme."""
        self._not_built("opening a desktop app's link")

    def reveal_argv(self, target: str, is_root: bool) -> str | None:
        """Written, never run on Windows. None: open the folder itself
        (``os.startfile``)."""
        return None if is_root else f'explorer /select,"{target}"'

    def reveal(self, target: str, is_root: bool) -> None:
        """Written, never run on Windows."""
        import subprocess
        argv = self.reveal_argv(target, is_root)
        if argv is None:
            startfile = getattr(os, "startfile", None)
            if startfile is None:
                raise OSError("os.startfile is unavailable")
            startfile(target)
            return
        subprocess.run(argv, check=False, timeout=10, capture_output=True)

    def start_at_login(self, argv: list[str] | None, *, label: str = "",
                       folder: str | None = None, env: dict | None = None) -> None:
        """Stub. A real one writes the command under
        ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run`` (or a
        shortcut in the Startup folder), started detached; None removes it."""
        self._not_built("starting at login")

    def starts_at_login(self, *, label: str = "", folder: str | None = None) -> bool:
        """Stub. A real one reads the ``Run`` value it wrote."""
        self._not_built("starting at login")

    def launcher_shell(self, controller):
        """Stub. A real one is a small always-on-top, tool-style window
        (``WS_EX_TOOLWINDOW``, no taskbar button) holding the mark, a panel
        with the Acrylic backdrop (``DwmSetWindowAttribute``), and a tray icon
        (``Shell_NotifyIcon``) with the same menu."""
        self._not_built("the launcher's windows")

    def make_launcher_app(self, folder: str, argv: list[str], *, name: str = "Orbit",
                          bundle_id: str = "dev.orbit.app", env: dict | None = None) -> str:
        """Stub. A real one writes a Start-menu shortcut (``.lnk``) named
        Orbit that runs ``argv``."""
        self._not_built("the launcher's application")

    def pass_focus_to(self, pid: int) -> None:
        """Stub. A real one calls ``AllowSetForegroundWindow(pid)`` while the
        launcher still has the foreground."""
        self._not_built("passing the focus to another app")

    def bring_app_forward(self, app_id: str, *, timeout: float = 20.0) -> None:
        """Stub. A real one calls ``AllowSetForegroundWindow`` for that
        application's process while this one has the foreground."""
        self._not_built("bringing an app to the front")

    def bring_to_front(self) -> None:
        """Degrades, as before: nothing; the window's own ``restore()`` and
        ``show()`` are all it gets. A real one calls
        ``SetForegroundWindow`` on the window's handle."""

    def drive_roots(self) -> list[str] | None:
        """Written, never run on Windows: every drive letter that exists."""
        import string
        from pathlib import Path
        return [f"{c}:\\" for c in string.ascii_uppercase if Path(f"{c}:\\").exists()]
