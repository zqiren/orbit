# SPDX-License-Identifier: GPL-3.0-or-later
"""Sessions the Orbital app started: the plugin does nothing in them.

The Orbital desktop app drives Claude Code and Codex as its own workers, in
the same project folders, and those sessions load the user's enabled
plugins. The app already loads, records and dispatches for them, so there
every hook answers "do nothing" and the tool server lists no tools. A
session the user started, and a session the plugin itself dispatched, are
unaffected.

What tells them apart (read in the Orbital app's repository,
https://github.com/zqiren/Orbital, and checked live;
docs/build/agent-side-2-report.md):

* **The app's own process.** The desktop entry point (``agent_os/desktop/
  main.py`` ``start_daemon``) sets ``AGENT_OS_DATA_DIR``, ``AGENT_OS_PORT``
  and ``AGENT_OS_SPA_DIR`` in the daemon's environment, and macOS gives a
  process launched from the app bundle ``__CFBundleIdentifier=
  com.orbital.desktop``. Every worker the daemon spawns inherits them
  (the SDK merges its ``env`` over ``os.environ``; the Codex app-server is
  started with ``os.environ`` plus the spawn env). ``under_app`` is that
  test. It alone is not enough: a terminal command run by any app worker
  inherits it too.
* **Per agent**, the adapter's ``app_started``: how that agent shows it was
  driven by the app (Claude Code: the SDK entry point; Codex: the app's
  spawn attribution variables or the rollout's ``originator``).

Standard library only, a few variable lookups: a hook pays nothing for it.
"""

from __future__ import annotations

import os

# Set by the app's desktop entry point (and its isolated dev daemon) in the
# daemon's own environment.
APP_PROCESS_ENV = ("AGENT_OS_DATA_DIR", "AGENT_OS_PORT", "AGENT_OS_SPA_DIR")
# macOS: the bundle a process was launched from.
BUNDLE_ENV = "__CFBundleIdentifier"
APP_BUNDLE_ID = "com.orbital.desktop"
# The plugin's own dispatched children (core/dispatch.py DISPATCHED_ENV).
_DISPATCHED_ENV = "ORBITAL_PLUGIN_DISPATCHED"
# Everything the app's daemon and its workers carry (read in the Orbital app's
# repository, https://github.com/zqiren/Orbital: the desktop entry point's ``AGENT_OS_*``, the
# worker jobs' ``ORBITAL_PROJECT_ID``, ``ORBITAL_SESSION_ID``,
# ``ORBITAL_AGENT``, ``ORBITAL_DISPATCH_*``, ``ORBITAL_JOB_*``; the app is a
# PyInstaller build, ``scripts/build-macos.sh``, whose bootloader leaves
# ``_PYI_*`` to every child, seen live in a terminal started under it): a
# process that has them was started under the app
# (``core/session_env.py``'s forms). The app's bundle id is a mark only
# with that value.
APP_ENV = ("AGENT_OS_*", "ORBITAL_PROJECT_ID", "ORBITAL_SESSION_ID", "ORBITAL_AGENT",
           "ORBITAL_DISPATCH_*", "ORBITAL_JOB_*", "_PYI_ARCHIVE_FILE", "_PYI_PARENT_PROCESS_LEVEL",
           "_PYI_APPLICATION_HOME_DIR", "_PYI_*", f"{BUNDLE_ENV}={APP_BUNDLE_ID}")


def under_app(env=None) -> bool:
    """Whether this process descends from the Orbital app's daemon."""
    env = os.environ if env is None else env
    return any(env.get(name) for name in APP_PROCESS_ENV) \
        or env.get(BUNDLE_ENV) == APP_BUNDLE_ID


def started_by_app(adapter, event=None, env=None) -> bool:
    """Whether the session behind this hook call (``event``) or tool server
    (no event) was started by the Orbital app. A session the plugin
    dispatched never is: the plugin started it. Never raises."""
    env = os.environ if env is None else env
    if adapter is None or env.get(_DISPATCHED_ENV):
        return False
    try:
        return bool(adapter.app_started(env, event, under_app(env)))
    except Exception:
        return False
