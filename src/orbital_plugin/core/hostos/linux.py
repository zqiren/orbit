# SPDX-License-Identifier: GPL-3.0-or-later
"""Linux, and any other system that is neither macOS nor Windows (the app
names them all linux): the shared POSIX parts (``posix.py``) and the app's
``~/.orbital`` data folder. Opening a terminal and showing a file in the file
manager are not built; bringing the window to the front does nothing, as
before the layer existed.

Nothing here has been run on Linux beyond the test suite.
"""

from __future__ import annotations

import os

from orbital_plugin.core.hostos.posix import Posix


class Linux(Posix):
    name = "linux"

    def app_data_dir(self) -> str:
        return os.path.join(os.path.expanduser("~"), ".orbital")

    def open_terminal(self, folder: str, argv: list[str], *, state: str, run=None,
                      terminal: str | None = None, spawn=None, unset=(),
                      behind: bool = False) -> str:
        """Stub. A real one finds the user's terminal (``$TERMINAL``, then
        ``x-terminal-emulator``, gnome-terminal, konsole, …) and starts it on
        ``terminal_script`` written to a file, with ``launch_env()``, as the
        macOS one does."""
        self._not_built("opening a terminal")

    def terminals(self) -> list[dict]:
        """Stub. A real one lists the terminals on the path (gnome-terminal,
        konsole, Ghostty, kitty, WezTerm, Alacritty, …)."""
        self._not_built("listing the terminals")

    def in_terminal(self, pid: int | None = None) -> bool:
        """Stub. A real one reads ``/proc/<pid>/stat`` (its ``tty_nr``, 0
        for none, and its parent) from the process up, as the macOS one
        reads the kernel's process record."""
        self._not_built("telling whether a session runs in a terminal")

    def default_terminal(self, installed: list[str]) -> str | None:
        """Stub. A real one reads ``$TERMINAL`` and the desktop's own
        default (``x-terminal-emulator``, the desktop's settings)."""
        self._not_built("choosing a terminal")

    def open_link(self, url: str, app: str | None = None, run=None) -> None:
        """Stub. A real one runs ``xdg-open <url>``."""
        self._not_built("opening a desktop app's link")

    def reveal_argv(self, target: str, is_root: bool):
        """Stub. A real one is the freedesktop file manager's ShowItems call
        (D-Bus ``org.freedesktop.FileManager1``) for a file, and
        ``xdg-open`` for the project folder."""
        self._not_built("showing a file in the file manager")

    def reveal(self, target: str, is_root: bool) -> None:
        """Stub: ``reveal_argv``."""
        self._not_built("showing a file in the file manager")

    def start_at_login(self, argv: list[str] | None, *, label: str = "",
                       folder: str | None = None, env: dict | None = None) -> None:
        """Stub. A real one writes an XDG autostart entry
        (``~/.config/autostart/orbit.desktop``) or a systemd user unit; None
        removes it."""
        self._not_built("starting at login")

    def starts_at_login(self, *, label: str = "", folder: str | None = None) -> bool:
        """Stub. A real one reads the autostart entry it wrote."""
        self._not_built("starting at login")

    def launcher_shell(self, controller):
        """Stub. A real one is a small undecorated, always-on-top window for
        the mark, a panel window, and a tray icon (StatusNotifierItem over
        D-Bus) with the same menu."""
        self._not_built("the launcher's windows")

    def make_launcher_app(self, folder: str, argv: list[str], *, name: str = "Orbit",
                          bundle_id: str = "dev.orbit.app", env: dict | None = None) -> str:
        """Stub. A real one writes ``~/.local/share/applications/orbit.desktop``
        running ``argv``."""
        self._not_built("the launcher's application")

    def pass_focus_to(self, pid: int) -> None:
        """Stub. A real one asks the window manager to activate the window
        (an activation token under Wayland, ``_NET_ACTIVE_WINDOW`` under X)."""
        self._not_built("passing the focus to another app")

    def bring_app_forward(self, app_id: str, *, timeout: float = 20.0) -> None:
        """Stub. A real one asks the window manager to activate the newest
        window of that application (an activation token under Wayland,
        ``_NET_ACTIVE_WINDOW`` under X)."""
        self._not_built("bringing an app to the front")

    def bring_to_front(self) -> None:
        """Does nothing, as before the layer existed: the window's own
        ``restore()`` and ``show()`` are all it gets. A real one asks the
        window manager to raise and focus the window."""
