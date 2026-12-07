# SPDX-License-Identifier: GPL-3.0-or-later
"""macOS: the shared POSIX parts (``posix.py``), and the terminals, desktop
apps' links, Finder, the app's Application Support folder and AppKit's
window activation.

The terminals (``TERMINALS``), each opened its own documented way, in the
folder, running the agent's command through the person's login shell (as
Terminal does, so the shell's own settings, the search path among them,
apply):

* **Terminal**: the script as a ``.command`` file, ``open -a Terminal``.
* **Ghostty** (``ghostty --help``: "On macOS, launching the terminal
  emulator from the CLI is not supported … Use ``open -na Ghostty.app``
  … ``--args``"): ``open -na Ghostty.app --args --working-directory=<folder>
  -e <shell> -l -i -c <script>``. A new Ghostty process per start, which
  quits with the command (the ``-e`` rule). Opening the script as a file
  instead asks for confirmation every time (Ghostty's ``openFile``).
* **iTerm2** (its scripting documentation): AppleScript ``create window with
  default profile command``; macOS asks the person once whether Orbit may
  control iTerm2.
* **kitty** (its invocation page: ``--directory``, the program as the
  trailing arguments; "On macOS use ``open -a kitty.app -n``"):
  ``open -na kitty.app --args --directory <folder> <shell> -l -i -c
  <script>``.
* **WezTerm** (``wezterm start``: ``--cwd``, the program after ``--``; it
  asks a running WezTerm to open it): the bundle's ``wezterm start``.
* **Alacritty** (its manual: ``--working-directory``, ``-e`` last):
  ``open -na Alacritty.app --args --working-directory <folder> -e …``.
* **Warp** documents no way to run a command from outside except a launch
  configuration kept in its own settings folder (``~/.warp``), which Orbit
  does not write: it is known (for what a session ran in) but not offered,
  and a start meant for it opens in Terminal.

Opened **behind** (a task sent from the launcher, ``open_terminal``'s
``behind``): the four opened through ``open`` get its ``-g`` ("Do not bring
the application to the foreground", open(1)): Terminal, Ghostty, kitty,
Alacritty. iTerm2's scripting and ``wezterm start`` have no such switch:
they are run as before, and whether they come forward is theirs.

Only Terminal and Ghostty were run on a real Mac; the rest follow their
documentation and were not run (``-g`` was not run on any of them).
"""

from __future__ import annotations

import os

from orbital_plugin.core.hostos.base import TERMINAL_ANCESTORS, AppDidNotOpen, TerminalDidNotOpen
from orbital_plugin.core.hostos.posix import Posix

# Where a terminal's script is written, under the plugin's state folder.
LAUNCH_DIR = "launch"
# The system's own terminal.
TERMINAL = "terminal"
# id -> (name, bundle ids, app names, TERM_PROGRAM values, opened by Orbit).
# The bundle id is what LaunchServices puts in ``__CFBundleIdentifier`` for
# the app and every shell it starts; TERM_PROGRAM is what the terminal sets.
TERMINALS = {
    "terminal": ("Terminal", ("com.apple.Terminal",), ("Terminal.app",), ("Apple_Terminal",), True),
    "ghostty": ("Ghostty", ("com.mitchellh.ghostty",), ("Ghostty.app",), ("ghostty",), True),
    "iterm": ("iTerm2", ("com.googlecode.iterm2",), ("iTerm.app",), ("iTerm.app",), True),
    "kitty": ("kitty", ("net.kovidgoyal.kitty",), ("kitty.app",), (), True),
    "wezterm": ("WezTerm", ("com.github.wez.wezterm",), ("WezTerm.app",), ("WezTerm",), True),
    "alacritty": ("Alacritty", ("org.alacritty",), ("Alacritty.app",), (), True),
    "warp": ("Warp", ("dev.warp.Warp-Stable",), ("Warp.app",), ("WarpTerminal",), False),
}
_BY_BUNDLE = {b: tid for tid, t in TERMINALS.items() for b in t[1]}
_BY_PROGRAM = {p: tid for tid, t in TERMINALS.items() for p in t[3]}
# Where apps are looked for (the system's own Terminal is in Utilities).
_APP_DIRS = ("/Applications", "/Applications/Utilities", "/System/Applications/Utilities",
             "~/Applications")
# A desktop app's icon (``MacOS.app_icon``): the icon Finder shows
# (``NSWorkspace.iconForFile:``) drawn into a square bitmap, written to
# stdout as PNG. Run as a child of its own so the host never loads AppKit
# (about 30 MB, and 2 s cold the first time). Since Big Sur an app icon's
# body is 824 of its 1024 points, centred, the rest its margin and shadow:
# the body is drawn to fill the square.
ICON_SCRIPT = """
import sys
import AppKit
app, px = sys.argv[1], int(sys.argv[2])
img = AppKit.NSWorkspace.sharedWorkspace().iconForFile_(app)
rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
    None, px, px, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
rep.setSize_((px, px))
AppKit.NSGraphicsContext.saveGraphicsState()
AppKit.NSGraphicsContext.setCurrentContext_(AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
AppKit.NSGraphicsContext.currentContext().setImageInterpolation_(AppKit.NSImageInterpolationHigh)
full = px * 1024 / 824
off = (px - full) / 2
img.drawInRect_fromRect_operation_fraction_(((off, off), (full, full)), ((0, 0), (0, 0)),
                                            AppKit.NSCompositingOperationCopy, 1.0)
AppKit.NSGraphicsContext.restoreGraphicsState()
sys.stdout.buffer.write(bytes(rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})))
"""
# A terminal started as a process of its own counts as opened once it is
# still running, or ended well, this long after it started.
SPAWN_WAIT = 1.5
# The script's name (``_script``): the folder's, at most this many characters.
SCRIPT_STEM_MAX = 100


# ``proc_pidinfo`` (libproc, in libSystem): the flavour that answers
# ``struct proc_bsdinfo`` (sys/proc_info.h), its size, and where its parent
# pid and controlling terminal's device are in it; ``NODEV``: no terminal.
_PIDTBSDINFO = 3
_BSDINFO_SIZE = 136
_BSDINFO_PPID = 16
_BSDINFO_TDEV = 108
_NODEV = 0xFFFFFFFF
_libsystem = None


def _bsd_info(pid: int) -> tuple[int, int | None] | None:
    """``(parent pid, controlling terminal's device or None)`` of ``pid``,
    or None when it cannot be read."""
    import ctypes
    import struct
    global _libsystem
    if _libsystem is None:
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64,
                                     ctypes.c_void_p, ctypes.c_int]
        lib.proc_pidinfo.restype = ctypes.c_int
        _libsystem = lib
    buf = ctypes.create_string_buffer(_BSDINFO_SIZE)
    if _libsystem.proc_pidinfo(pid, _PIDTBSDINFO, 0, buf, _BSDINFO_SIZE) != _BSDINFO_SIZE:
        return None
    (parent,) = struct.unpack_from("=I", buf.raw, _BSDINFO_PPID)
    (tdev,) = struct.unpack_from("=I", buf.raw, _BSDINFO_TDEV)
    return parent, (None if tdev == _NODEV else tdev)


def _bundle_id(app: str) -> str | None:
    import plistlib
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as fh:
            info = plistlib.load(fh)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return info.get("CFBundleIdentifier") if isinstance(info, dict) else None


def find_app(bundle_ids, names) -> str | None:
    """The path of an installed app with one of ``bundle_ids``, looked for
    by ``names`` in the usual folders."""
    for d in _APP_DIRS:
        for name in names:
            path = os.path.join(os.path.expanduser(d), name)
            if os.path.isdir(path) and _bundle_id(path) in bundle_ids:
                return path
    return None


def _shown_name(app: str) -> str | None:
    try:
        from Foundation import NSFileManager
        shown = str(NSFileManager.defaultManager().displayNameAtPath_(app))
    except Exception:
        return None
    return shown[:-4] if shown.endswith(".app") else shown or None


def _sh(arg: str) -> str:
    import shlex
    return shlex.quote(arg)


def _as(text: str) -> str:
    """``text`` inside an AppleScript string."""
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _came_up(proc) -> bool:
    """A terminal started as a process of its own: running after
    ``SPAWN_WAIT``, or ended with 0 (it handed the command to a running
    one)."""
    import subprocess
    try:
        return proc.wait(timeout=SPAWN_WAIT) == 0
    except subprocess.TimeoutExpired:
        return True


class MacOS(Posix):
    name = "macos"
    opens_terminal = True

    def app_data_dir(self) -> str:
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Orbital")

    def app_support_dir(self, home: str) -> str:
        return os.path.join(home, "Library", "Application Support")

    # ---- terminals ----------------------------------------------------------

    def terminals(self) -> list[dict]:
        """Each one by the name Finder shows (Terminal is 终端 on a Chinese
        system), else the table's."""
        out = []
        for tid, (name, ids, names, _progs, opened) in TERMINALS.items():
            app = find_app(ids, names) if opened else None
            if app:
                out.append({"id": tid, "name": _shown_name(app) or name})
        return out

    def terminal_of_env(self, env) -> str | None:
        """The bundle id first (inside tmux ``TERM_PROGRAM`` is tmux), then
        ``TERM_PROGRAM``, then the variables kitty and Alacritty set."""
        hit = _BY_BUNDLE.get(env.get("__CFBundleIdentifier") or "") \
            or _BY_PROGRAM.get(env.get("TERM_PROGRAM") or "")
        if hit:
            return hit
        if env.get("KITTY_WINDOW_ID"):
            return "kitty"
        if env.get("ALACRITTY_WINDOW_ID") or env.get("ALACRITTY_SOCKET"):
            return "alacritty"
        return None

    def in_terminal(self, pid: int | None = None) -> bool:
        """Each process's parent and controlling terminal from the kernel
        (``proc_pidinfo``, ``PROC_PIDTBSDINFO``: one call each, no child
        process; ``ps`` reads the same ``e_tdev`` for its TTY column), from
        the process up, at most ``TERMINAL_ANCESTORS`` steps, never past
        launchd. A process that cannot be read (gone, another user's) ends
        the walk: no terminal. Never raises."""
        try:
            pid = os.getpid() if pid is None else int(pid)
            for _ in range(TERMINAL_ANCESTORS + 1):
                if pid <= 1:
                    return False
                got = _bsd_info(pid)
                if got is None:
                    return False
                parent, tty = got
                if tty is not None:
                    return True
                pid = parent
        except Exception:       # noqa: BLE001 - a hook asks: no answer is "no terminal"
            pass
        return False

    def default_terminal(self, installed: list[str]) -> str | None:
        others = [t for t in installed if t != TERMINAL and TERMINALS.get(t, (0,) * 5)[4]]
        return others[0] if len(others) == 1 else TERMINAL

    def _script(self, folder: str, argv: list[str], state: str, unset=()) -> str:
        """The script, written as ``<state>/launch/<random>/<folder>.command``
        (executable; it removes itself and that folder when it runs): the
        file's name is what Terminal shows in the window's title."""
        import re
        import uuid
        d = os.path.join(state, LAUNCH_DIR, uuid.uuid4().hex[:12])
        os.makedirs(d, mode=0o700)
        stem = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.basename(folder.rstrip("/"))).strip("-.")
        # A folder's name may be as long as a file's may be: cut, so the
        # script's own name (with ``.command``) still is one.
        stem = stem[:SCRIPT_STEM_MAX].rstrip("-.")
        path = os.path.join(d, f"{stem or 'start'}.command")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(self.terminal_script(folder, argv, unset))
        return path

    def _open_in(self, tid: str, script: str, folder: str, run, spawn, env: dict,
                 behind: bool = False) -> bool:
        """Whether ``tid`` opened, running ``script`` in ``folder``; the
        terminal, when this starts it, started with ``env`` (``open`` hands
        its own environment to an app it starts, open(1)). ``behind``:
        ``open -g`` for the ones ``open`` starts."""
        g = ["-g"] if behind else []
        if tid == TERMINAL:
            return run(["open", *g, "-a", "Terminal", script], check=False, timeout=15,
                       capture_output=True, env=env).returncode == 0
        name, ids, names, _progs, opened = TERMINALS[tid]
        app = find_app(ids, names) if opened else None
        if app is None:
            return False
        shell = [self.login_shell(), "-l", "-i", "-c", f"exec {_sh(script)}"]
        if tid == "ghostty":
            argv = ["open", *g, "-na", app, "--args", f"--working-directory={folder}", "-e", *shell]
        elif tid == "kitty":
            argv = ["open", *g, "-na", app, "--args", "--directory", folder, *shell]
        elif tid == "alacritty":
            argv = ["open", *g, "-na", app, "--args", "--working-directory", folder, "-e", *shell]
        elif tid == "iterm":
            # iTerm2 splits the command as a shell would: every word quoted.
            command = " ".join(_sh(w) for w in shell)
            argv = ["osascript", "-e", f'tell application id "{ids[0]}" to create window with '
                                       f'default profile command "{_as(command)}"']
        elif tid == "wezterm":
            proc = spawn([os.path.join(app, "Contents", "MacOS", "wezterm"), "start", "--cwd",
                          folder, "--", *shell], env=env)
            return _came_up(proc)
        else:
            return False
        return run(argv, check=False, timeout=15, capture_output=True, env=env).returncode == 0

    def open_terminal(self, folder: str, argv: list[str], *, state: str, run=None,
                      terminal: str | None = None, spawn=None, unset=(),
                      behind: bool = False) -> str:
        """The script (``_script``) opened in ``terminal``, else in Terminal
        (``_open_in``, ``behind`` passed on), with ``launch_env()``; the id
        of the one that opened."""
        import subprocess
        if run is None:
            run = subprocess.run
        if spawn is None:
            def spawn(cmd, env=None):
                return self.popen_new_session(cmd, stdin=subprocess.DEVNULL,
                                              stdout=subprocess.DEVNULL,
                                              stderr=subprocess.DEVNULL, close_fds=True, env=env)
        script = self._script(folder, argv, state, unset)
        env = self.launch_env()
        order = [terminal] if terminal in TERMINALS and terminal != TERMINAL else []
        for tid in [*order, TERMINAL]:
            try:
                if self._open_in(tid, script, folder, run, spawn, env, behind):
                    return tid
            except (OSError, subprocess.SubprocessError):
                continue
        try:
            os.remove(script)
            os.rmdir(os.path.dirname(script))
        except OSError:
            pass
        raise TerminalDidNotOpen("Terminal did not open")

    # ---- desktop apps --------------------------------------------------------

    def open_link(self, url: str, app: str | None = None, run=None) -> None:
        """``open -a <app> <url>`` (``open <url>`` with no app): the link
        goes to that app, never another that claims the same scheme."""
        if run is None:
            import subprocess
            run = subprocess.run
        argv = ["open", "-a", app, url] if app else ["open", url]
        try:
            done = run(argv, check=False, timeout=15, capture_output=True, env=self.launch_env())
        except Exception as exc:
            raise AppDidNotOpen(str(exc)) from exc
        if done.returncode != 0:
            raise AppDidNotOpen("the app did not open")

    def open_app(self, app: str, run=None) -> None:
        """``open -a <app>``: the app started (with ``launch_env()``) or
        brought forward, as from the Dock."""
        if run is None:
            import subprocess
            run = subprocess.run
        try:
            done = run(self.open_app_argv(app), check=False, timeout=15, capture_output=True,
                       env=self.launch_env())
        except Exception as exc:
            raise AppDidNotOpen(str(exc)) from exc
        if done.returncode != 0:
            raise AppDidNotOpen("the app did not open")

    def open_app_argv(self, app: str) -> list[str]:
        return ["open", "-a", app]

    def app_icon(self, app: str, px: int, run=None) -> bytes | None:
        """``ICON_SCRIPT`` in a child of this interpreter (``-I``: nothing
        of the environment's Python settings), its PNG read from stdout."""
        import subprocess
        import sys
        if not app.endswith(".app") or not os.path.isdir(app):
            return None
        run = run or subprocess.run
        try:
            done = run([sys.executable, "-I", "-c", ICON_SCRIPT, app, str(int(px))],
                       capture_output=True, timeout=20, check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        out = done.stdout or b""
        return out if done.returncode == 0 and out.startswith(b"\x89PNG\r\n\x1a\n") else None

    def reveal_argv(self, target: str, is_root: bool) -> list[str]:
        """A folder itself (``is_root``) is opened in its own Finder window,
        unless the system would open it in a program (``is_package``: an app
        bundle starts, a document package opens in its app): then it is
        selected in its folder, as everything else is. A recorded folder may
        come from another person's session."""
        if is_root and not self.is_package(target):
            return ["open", target]
        return ["open", "-R", target]

    @staticmethod
    def is_package(target: str) -> bool:
        """Whether ``target``, its links followed as ``open`` follows them, is
        a folder macOS treats as one item opened by a program (Foundation's
        ``NSURLIsPackageKey``: bundles by their extension or flag, document
        packages); any ``.app`` at all. Unreadable: a package (never
        opened)."""
        real = os.path.realpath(target)
        if not os.path.isdir(real):
            return False
        if real.lower().rstrip("/").endswith(".app"):
            return True
        try:
            from Foundation import NSURL, NSURLIsPackageKey
            ok, value, _err = NSURL.fileURLWithPath_(real).getResourceValue_forKey_error_(
                None, NSURLIsPackageKey, None)
        except Exception:
            return True
        return bool(value) if ok else True

    def reveal(self, target: str, is_root: bool) -> None:
        import subprocess
        subprocess.run(self.reveal_argv(target, is_root), check=False, timeout=10,
                       capture_output=True)

    # ---- start at login: a per-user LaunchAgent ------------------------------

    def launch_agents_dir(self, folder: str | None = None) -> str:
        return folder or os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents")

    def login_item_path(self, label: str, folder: str | None = None) -> str:
        return os.path.join(self.launch_agents_dir(folder), f"{label}.plist")

    def login_item(self, argv: list[str], label: str, env: dict | None = None) -> dict:
        """The LaunchAgent: ``argv`` once at each login, in the person's own
        graphical session only, never kept alive or restarted by launchd."""
        item = {"Label": label, "ProgramArguments": [str(a) for a in argv], "RunAtLoad": True,
                "ProcessType": "Interactive", "LimitLoadToSessionType": "Aqua"}
        if env:
            item["EnvironmentVariables"] = {str(k): str(v) for k, v in env.items()}
        return item

    def start_at_login(self, argv: list[str] | None, *, label: str = "",
                       folder: str | None = None, env: dict | None = None) -> None:
        """A LaunchAgent property list in ``~/Library/LaunchAgents``, which
        launchd reads at the next login; None removes it. It is not loaded
        now (``RunAtLoad`` would start a second launcher at once), and
        removing it does not unload one launchd already loaded at this
        login, which would end the launcher it started. ``SMAppService``
        replaces this once Orbit ships as a signed app."""
        import plistlib
        path = self.login_item_path(label, folder)
        if argv is None:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "wb") as fh:
            plistlib.dump(self.login_item(argv, label, env), fh)
        os.replace(path + ".tmp", path)

    def starts_at_login(self, *, label: str = "", folder: str | None = None) -> bool:
        import plistlib
        try:
            with open(self.login_item_path(label, folder), "rb") as fh:
                item = plistlib.load(fh)
        except (OSError, ValueError, plistlib.InvalidFileException):
            return False
        return isinstance(item, dict) and item.get("Label") == label and bool(
            item.get("ProgramArguments"))

    # ---- the launcher ------------------------------------------------------

    def launcher_shell(self, controller):
        """AppKit and WebKit through PyObjC (``macos_launcher.py``)."""
        from orbital_plugin.core.hostos.macos_launcher import MacLauncherShell
        return MacLauncherShell(controller)

    def make_launcher_app(self, folder: str, argv: list[str], *, name: str = "Orbit",
                          bundle_id: str = "dev.orbit.app", env: dict | None = None) -> str:
        """``<folder>/<name>.app``: an ``Info.plist`` (no Dock icon,
        ``LSUIElement``), a shell script that runs ``argv`` with ``env``, and
        the mark as its icon. Unsigned; it is made on this machine, so it
        carries no quarantine. An existing bundle of another app is never
        replaced."""
        from orbital_plugin.core.hostos.macos_launcher import make_app
        return make_app(folder, argv, name=name, bundle_id=bundle_id, env=env)

    def app_id(self, app: str) -> str | None:
        """Its bundle id (``Info.plist``)."""
        return _bundle_id(app) if app else None

    def terminal_app_id(self, terminal: str) -> str | None:
        t = TERMINALS.get(terminal)
        return t[1][0] if t else None

    def bring_app_forward(self, app_id: str, *, timeout: float = 20.0) -> None:
        """Through AppKit (``macos_launcher.bring_app_forward``), the hand-
        over on the window loop's main thread."""
        from PyObjCTools import AppHelper

        from orbital_plugin.core.hostos.macos_launcher import bring_app_forward
        bring_app_forward(app_id, AppHelper.callAfter, timeout=timeout)

    def pass_focus_to(self, pid: int) -> None:
        """Let the app ``pid`` be the active one: this process yields its
        activation to it (macOS 14 and later) and asks it to activate."""
        from orbital_plugin.core.hostos.macos_launcher import pass_focus
        pass_focus(pid)

    def preferred_language(self) -> str:
        from Foundation import NSLocale
        langs = NSLocale.preferredLanguages()
        return str(langs[0]) if langs else "en"

    def guard_window_bridge(self, origin, names) -> bool:
        """pywebview's bridge class replaced with one that checks each
        message's frame first (``macos_window.guard_bridge``)."""
        from orbital_plugin.core.hostos.macos_window import guard_bridge
        guard_bridge(origin, names)
        return True

    def bring_to_front(self) -> None:
        """Through AppKit, on the window's event loop; nothing when PyObjC is
        missing."""
        try:
            from AppKit import NSApplication
            from PyObjCTools import AppHelper
            AppHelper.callAfter(lambda: NSApplication.sharedApplication()
                                .activateIgnoringOtherApps_(True))
        except Exception:
            pass
