# SPDX-License-Identifier: GPL-3.0-or-later
"""What macOS and Linux share: advisory locks (``fcntl``), the alarm-signal
watchdog, held stop signals, ``setsid`` children, a ``/bin/sh`` for every
command line a package registers, and the installer's ``~/.local/bin``.

Every method here is the code that ran on macOS before the layer existed,
moved unchanged; Linux has run it only as far as the test suite does.
"""

from __future__ import annotations

import os

from orbital_plugin.core.hostos.base import OPENED_ENV, HostOS

# Where ``install.sh`` puts the ``orbit`` command; the hooks, the tool server
# and the skills call it there. ``$HOME`` is expanded by the shell the agent
# runs the line in (both agents run a hook line through a shell; the tool
# server is started through /bin/sh). This text is final: Codex trusts a hook
# by its text, so a change makes every Codex user trust the hooks again.
PROGRAM_PATH = '"$HOME/.local/bin/orbit"'
SHELL = "/bin/sh"
# The installer's place, as a command printed for an agent names it.
INSTALLED = os.path.join("~", ".local", "bin", "orbit")
# The login shell probe's bare path and its shell when ``$SHELL`` is unset.
LOGIN_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
LOGIN_SHELL = "/bin/zsh"
# The login shell's search path (``login_path``): kept this long, and the
# shell given this long to answer.
LOGIN_PATH_SECONDS = 600.0
LOGIN_PATH_TIMEOUT = 8.0
_PATH_MARK = "__orbit_path__="
_login_path_cache: dict = {}
# What the login session gives every program it starts, and a terminal
# opened from the Dock or the menu has before its shell runs (``launch_env``;
# launchd's own on macOS, besides its bookkeeping): taken from this process,
# where they are the person's whatever started it. The locale's ``LC_*``
# too. ``SHELL`` is the login shell, ``PATH`` the bare system one.
_BASE_ENV = ("HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "SSH_AUTH_SOCK",
             "__CF_USER_TEXT_ENCODING")
_ENV_MARK = "__orbit_env__="
# Set by the shell for itself, never handed on: the folder it was in.
_SHELL_OWN = ("PWD", "OLDPWD", "SHLVL", "_")
_login_env_cache: dict = {}


class Posix(HostOS):
    name = "posix"

    # ---- folders and the program ------------------------------------------

    def installed_program(self) -> str:
        return INSTALLED

    def program_on_login_path(self, command: str, timeout: float) -> tuple[bool, str | None]:
        """The login shell starts from a bare environment (home, user,
        shell) so this process's own path does not leak in."""
        import subprocess
        shell = os.environ.get("SHELL") or LOGIN_SHELL
        env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "TERM", "LANG")
               if os.environ.get(k)}
        env.update({"SHELL": shell, "PATH": LOGIN_PATH})
        for flags in (["-l", "-i", "-c"], ["-l", "-c"]):
            try:
                done = subprocess.run([shell, *flags, f"command -v {command}"],
                                      capture_output=True, text=True, env=env,
                                      stdin=subprocess.DEVNULL, timeout=timeout)
            except (OSError, subprocess.SubprocessError):
                continue
            found = [ln.strip() for ln in done.stdout.splitlines() if ln.strip().startswith("/")]
            if done.returncode == 0 and found:
                return True, found[-1]
            if done.returncode in (0, 1):
                return False, None
        return False, None

    def login_shell(self) -> str:
        """The person's login shell: ``$SHELL``, else the password entry's
        (a process started at login may have no ``$SHELL``)."""
        shell = os.environ.get("SHELL")
        if shell:
            return shell
        try:
            import pwd
            return pwd.getpwuid(os.getuid()).pw_shell or LOGIN_SHELL
        except (ImportError, KeyError, OSError):
            return LOGIN_SHELL

    def login_path(self, timeout: float = LOGIN_PATH_TIMEOUT) -> str | None:
        """The search path the login shell sets, as a terminal opens it
        (login and interactive, from a bare environment, as
        ``program_on_login_path``), read once and kept ``LOGIN_PATH_SECONDS``.
        None when the shell does not say."""
        import time
        now = time.monotonic()
        got = _login_path_cache.get("path")
        if got is not None and now - got[0] < LOGIN_PATH_SECONDS:
            return got[1]
        import subprocess
        shell = self.login_shell()
        env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "TERM", "LANG")
               if os.environ.get(k)}
        env.update({"SHELL": shell, "PATH": LOGIN_PATH})
        found = None
        for flags in (["-l", "-i", "-c"], ["-l", "-c"]):
            try:
                done = subprocess.run([shell, *flags, f'printf "\\n{_PATH_MARK}%s\\n" "$PATH"'],
                                      capture_output=True, text=True, env=env,
                                      stdin=subprocess.DEVNULL, timeout=timeout)
            except (OSError, subprocess.SubprocessError):
                continue
            lines = [ln[len(_PATH_MARK):] for ln in done.stdout.splitlines()
                     if ln.startswith(_PATH_MARK)]
            if lines and lines[-1].strip():
                found = lines[-1].strip()
                break
        _login_path_cache["path"] = (now, found)
        return found

    def login_which(self, command: str) -> str | None:
        import shutil
        path = self.login_path()
        return shutil.which(command, path=path) if path else None

    def launch_env(self) -> dict:
        env = {k: v for k, v in os.environ.items()
               if (k in _BASE_ENV or k.startswith("LC_")) and v}
        env.update({"SHELL": self.login_shell(), "PATH": LOGIN_PATH})
        return env

    def login_env(self, timeout: float = LOGIN_PATH_TIMEOUT) -> dict:
        """The login shell (login and interactive, as a terminal opens it)
        started with ``launch_env()``, asked for its environment by this
        process's own interpreter, as JSON; kept ``LOGIN_PATH_SECONDS``.
        ``launch_env()`` when the shell does not say."""
        import time
        now = time.monotonic()
        got = _login_env_cache.get("env")
        if got is not None and now - got[0] < LOGIN_PATH_SECONDS:
            return dict(got[1])
        import json
        import shlex
        import subprocess
        import sys
        base = self.launch_env()
        ask = (f"exec {shlex.quote(sys.executable)} -I -c "
               + shlex.quote("import json, os, sys; sys.stdout.write('\\n' + "
                             f"{_ENV_MARK!r} + json.dumps(dict(os.environ)) + '\\n')"))
        found = None
        for flags in (["-l", "-i", "-c"], ["-l", "-c"]):
            try:
                done = subprocess.run([base["SHELL"], *flags, ask], capture_output=True,
                                      text=True, env=base, stdin=subprocess.DEVNULL,
                                      timeout=timeout, cwd=base.get("HOME") or "/")
            except (OSError, subprocess.SubprocessError):
                continue
            lines = [ln[len(_ENV_MARK):] for ln in done.stdout.splitlines()
                     if ln.startswith(_ENV_MARK)]
            try:
                env = json.loads(lines[-1]) if lines else None
            except ValueError:
                env = None
            if isinstance(env, dict) and env.get("PATH"):
                found = {str(k): str(v) for k, v in env.items() if k not in _SHELL_OWN}
                break
        found = found or base
        _login_env_cache["env"] = (now, found)
        return dict(found)

    # ---- the command forms the plugin packages use ------------------------

    def program_ref(self) -> str:
        return PROGRAM_PATH

    def quote(self, arg: str) -> str:
        import shlex
        return shlex.quote(arg)

    def hook_line(self, program: str, args: str) -> str:
        # The tail makes a missing or broken program a completed hook with no
        # output: without it both agents report a failed hook at every event
        # (seen live, docs/build/agent-side-report.md).
        return f"{program} {args} 2>/dev/null || true"

    def tool_server_argv(self, program: str, args: str) -> list[str]:
        # Started through the shell, so ``$HOME`` names the installer's
        # folder; ``exec`` leaves no shell in between.
        return [SHELL, "-c", f"exec {program} {args}"]

    def background_line(self, program: str, args: str) -> str:
        return f"{program} {args} >/dev/null 2>&1 &"

    # ---- locks ------------------------------------------------------------

    def lock_exclusive(self, fd: int) -> None:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX)

    def try_lock_exclusive(self, fh) -> None:
        import fcntl
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    # ---- the hook's watchdog ----------------------------------------------

    def start_watchdog(self, seconds: float, fire) -> None:
        import signal
        signal.signal(signal.SIGALRM, lambda _sig, _frame: fire())
        signal.setitimer(signal.ITIMER_REAL, seconds)

    def stop_watchdog(self) -> None:
        import signal
        signal.setitimer(signal.ITIMER_REAL, 0)

    # ---- signals ----------------------------------------------------------

    _STOPS = ("SIGINT", "SIGTERM")

    def _stops(self) -> set:
        import signal
        return {getattr(signal, s) for s in self._STOPS}

    def hold_stop_signals(self) -> None:
        import signal
        if hasattr(signal, "pthread_sigmask"):
            signal.pthread_sigmask(signal.SIG_BLOCK, self._stops())

    def watch_stop_signals(self, on_stop) -> None:
        import signal
        import threading
        if not hasattr(signal, "sigwait"):
            return
        stops = self._stops()

        def wait():
            signal.sigwait(stops)
            on_stop()
        threading.Thread(target=wait, name="orbital-signals", daemon=True).start()

    def app_support_dir(self, home: str) -> str:
        """The XDG data folder (``~/.config``); macOS overrides it."""
        return os.path.join(home, ".config")

    # ---- processes and terminals ------------------------------------------

    def popen_new_session(self, argv, **kwargs):
        import subprocess
        return subprocess.Popen(argv, start_new_session=True, **kwargs)

    def process_alive(self, pid: int) -> bool:
        """Signal 0: checked, never delivered."""
        if not isinstance(pid, int) or pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True             # it runs, as another user
        except OSError:
            return False
        return True

    def terminal_script(self, folder: str, argv: list[str], unset=()) -> str:
        """Every value is quoted by ``shlex``. The script removes itself and
        its folder, unsets ``unset`` (``NAME``, or ``NAME=VALUE``: only
        while it has that value, a trailing ``*`` any value starting so;
        anything that is not a name is left out), sets ``OPENED_ENV`` for
        the agent it starts (Orbit opened this session), then names the
        window after the folder and the program and clears what the
        terminal printed before it (a login line, the script's own path
        typed into the shell)."""
        import re
        import shlex
        title = "".join(c for c in f"{os.path.basename(folder.rstrip('/')) or folder} · "
                                    f"{os.path.basename(argv[0])}" if c.isprintable())
        names, cases = [], []
        for entry in unset:
            name, eq, value = entry.partition("=")
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                continue
            if not eq:
                names.append(name)
                continue
            glob = shlex.quote(value[:-1]) + "*" if value.endswith("*") else shlex.quote(value)
            cases.append(f'case "${{{name}-}}" in {glob}) unset {name};; esac\n')
        return ("#!/bin/sh\n"
                'rm -f -- "$0"; rmdir -- "${0%/*}" 2>/dev/null\n'
                + (f"unset {' '.join(names)}\n" if names else "")
                + "".join(cases)
                + f"export {OPENED_ENV}=1\n"
                + f"cd -- {shlex.quote(folder)} || exit 1\n"
                f"printf '\\033]0;%s\\007\\033[3J\\033[H\\033[2J' {shlex.quote(title)}\n"
                f"exec {shlex.join(argv)}\n")
