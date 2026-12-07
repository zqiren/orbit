# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the plugin keeps its own state, whose agent stores it reads, and
where the Orbital app keeps the setup both products share.

The plugin writes to its state folder and, through setup, to the app's
project registry and settings (``setup/store.py``). The agents' own stores
are read, never written.
"""

from __future__ import annotations

import os

# The plugin's own folder: settings and rebuildable caches.
STATE_ENV = "ORBITAL_PLUGIN_HOME"
# The home whose agent stores are read (tests point it at a fake one).
SCAN_HOME_ENV = "ORBITAL_PLUGIN_SCAN_HOME"
# The Orbital app's data folder (projects.json, settings.json).
APP_DATA_ENV = "ORBITAL_PLUGIN_APP_DATA"
# The folder holding the app's daemon.pid and daemon.pid.meta (~/orbital).
APP_PID_DIR_ENV = "ORBITAL_PLUGIN_APP_PID_DIR"
# The app's user-level memory file (~/orbital/user_memory.md): the
# preferences the dashboard's centre page reads and saves.
USER_MEMORY_ENV = "ORBITAL_PLUGIN_USER_MEMORY"
# The built pages the window serves (default: the package's static/). Lets a
# development run serve a build of its own (docs/build/pages-dev.md).
STATIC_ENV = "ORBITAL_PLUGIN_STATIC"


def state_dir() -> str:
    return os.environ.get(STATE_ENV) or os.path.join(os.path.expanduser("~"), ".orbital-plugin")


def scan_home() -> str | None:
    """The overridden home, or None for the app's own default (``~``)."""
    return os.environ.get(SCAN_HOME_ENV) or None


def home() -> str:
    """The home folder the plugin works in: the scan override, else ``~``."""
    return scan_home() or os.path.expanduser("~")


def default_app_data_dir() -> str:
    """The app's own data folder (``agent_os/desktop/migration.py``
    ``_get_data_dir``), per system (``core/hostos``)."""
    from orbital_plugin.core import hostos
    return hostos.current().app_data_dir()


def default_app_pid_dir() -> str:
    """Where the app writes ``daemon.pid`` (``agent_os/utils/pid_file.py``)."""
    return os.path.join(os.path.expanduser("~"), "orbital")


def default_user_memory_path() -> str:
    """The app's default user memory file (``agent_manager.py``, the
    ``user_memory_path`` fallback; ``settings_store.py`` reads the same)."""
    return os.path.join(os.path.expanduser("~"), "orbital", "user_memory.md")


def user_memory_path(configured: str | None = None) -> str:
    """The user memory file: the override, else the path the app's settings
    name (``configured``, the ``user_memory_path`` key), else the app's
    default."""
    return os.environ.get(USER_MEMORY_ENV) or configured or default_user_memory_path()


def app_data_dir() -> str:
    return os.environ.get(APP_DATA_ENV) or default_app_data_dir()


def app_pid_dir() -> str:
    return os.environ.get(APP_PID_DIR_ENV) or default_app_pid_dir()


def app_overrides_mismatched() -> bool:
    """One of the two app overrides is set without the other. A run pointed
    at a scratch data folder must not find the real app's daemon (or the
    other way round), so the commands that write refuse to start."""
    return bool(os.environ.get(APP_DATA_ENV)) != bool(os.environ.get(APP_PID_DIR_ENV))


def static_dir(default: str) -> str:
    """The folder of built pages to serve: the override, else ``default``
    (the package's own ``static/``)."""
    return os.environ.get(STATIC_ENV) or default
