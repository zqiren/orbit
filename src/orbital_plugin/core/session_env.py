# SPDX-License-Identifier: GPL-3.0-or-later
"""What an agent Orbit opens for the person is started with: the person's
own environment, never the host's.

The host can be started by anything: a login item, a terminal, the Orbital
app, or a command inside another agent's session. Whatever started it, a
session Orbit opens is the person's own, as if they had opened a terminal
and typed the agent's command (seen live, 2026-11-26: a host started from
inside a Claude Code session handed its ``CLAUDECODE``,
``CLAUDE_CODE_CHILD_SESSION`` and messaging socket on, and the Claude Code
it opened saved no transcript). So:

* **What a terminal or a desktop app is opened with** is the login
  session's own base (``HostOS.launch_env``: home, user, locale, the bare
  system path), and the terminal's login shell sets the rest from the
  person's own files, as a terminal they open does. Nothing of this
  process's environment passes.
* **The script the terminal runs** also unsets every mark named here
  (``unset_names``), in case the terminal itself was started from a
  session.
* **A program Orbit runs itself** (an agent's server that takes a landed
  session) gets what the person's login shell builds from that base
  (``for_program``).
* **The host and the launcher** drop the marks when they start
  (``scrub``), so their own children and the plugin's "started by the
  Orbital app" checks (``core/app_session.py``) see what the person's
  session would; Orbit's own overrides stay, the host needs them.

Which variables mark a session is each agent's fact (``AgentAdapter.
session_env``), and the app's is ``app_session.APP_ENV``. An entry is a
name (``CLAUDECODE``), a family (``CLAUDE_CODE_*``: dropped where the
person's shell sets its own again after, never unset by the script, since
some of it is the person's own settings), or a name with the one value
that makes it a mark (``GIT_EDITOR=true``, ``AI_AGENT=claude-code*``: a
person's own ``GIT_EDITOR`` stays).
"""

from __future__ import annotations

import os
import re

from orbital_plugin.core import app_session

# Orbit's own overrides (``core/paths.py`` and the readers' scratch homes):
# never handed to an agent the person works in, kept by the host.
ORBIT_ENV = ("ORBITAL_PLUGIN_*", "ORBITAL_HISTORY_HOME", "ORBITAL_CODEX_HOME", "ORBITAL_CODEX_SOCKET")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def markers() -> tuple[str, ...]:
    """Every agent's session marks, then the Orbital app's."""
    from orbital_plugin.core import agents
    out: list[str] = []
    for a in agents.ALL:
        out += [n for n in a.session_env if n not in out]
    return (*out, *(n for n in app_session.APP_ENV if n not in out))


def _hit(name: str, value: str, pattern: str) -> bool:
    if "=" in pattern:
        want_name, want = pattern.split("=", 1)
        if name != want_name:
            return False
        return value.startswith(want[:-1]) if want.endswith("*") else value == want
    return name.startswith(pattern[:-1]) if pattern.endswith("*") else name == pattern


def matches(name: str, value: str, patterns) -> bool:
    """Whether the variable ``name`` set to ``value`` is one of ``patterns``."""
    return any(_hit(name, value, p) for p in patterns)


def without(env, patterns) -> dict:
    """``env`` with every variable ``patterns`` matches left out."""
    return {k: v for k, v in env.items() if not matches(k, v, patterns)}


def _own_names() -> tuple[str, ...]:
    from orbital_plugin.core import paths
    return (paths.STATE_ENV, paths.SCAN_HOME_ENV, paths.APP_DATA_ENV, paths.APP_PID_DIR_ENV,
            paths.USER_MEMORY_ENV, paths.STATIC_ENV, app_session._DISPATCHED_ENV)


def unset_names() -> tuple[str, ...]:
    """What a terminal's script unsets before it runs the agent, after the
    person's shell has set its own: every mark and override named in full,
    and every name with its marking value (``HostOS.terminal_script``
    unsets that one only while it has that value); never a family."""
    out: list[str] = []
    for n in (*markers(), *ORBIT_ENV, *_own_names()):
        if not n.endswith("*") or "=" in n:
            if _NAME.match(n.split("=", 1)[0]) and n not in out:
                out.append(n)
    return tuple(out)


def for_program() -> dict:
    """The environment of a program Orbit starts itself on the person's
    behalf: their login shell's (``HostOS.login_env``, built from the
    login session's base, so only what the person's own files set is
    there), with no mark named in full and none of Orbit's overrides; where
    the system has no login shell built, this process's without any mark."""
    from orbital_plugin.core import hostos
    try:
        env = hostos.current().login_env()
    except hostos.NotBuiltForPlatform:
        return without(os.environ, (*markers(), *ORBIT_ENV))
    return without(env, (*unset_names(), *ORBIT_ENV))


def scrub(environ=None) -> list[str]:
    """Remove every session's marks from ``environ`` (this process's by
    default); Orbit's own overrides stay. The names removed, sorted."""
    environ = os.environ if environ is None else environ
    gone = sorted(k for k, v in list(environ.items()) if matches(k, v, markers()))
    for k in gone:
        environ.pop(k, None)
    return gone
