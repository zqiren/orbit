# SPDX-License-Identifier: GPL-3.0-or-later
"""The operating system the plugin runs on, one class per system
(``base.HostOS``): macOS (``macos.py``), Windows (``windows.py``), and Linux
for every other system (``linux.py``); macOS and Linux share ``posix.py``.

Everything that differs between operating systems lives in this package;
the rest of the plugin asks ``current()`` and never reads ``sys.platform``,
``os.name`` or ``platform.system()``, nor imports ``fcntl``, ``msvcrt`` or
AppKit (``tests/test_hostos.py`` holds it to that). macOS is built; what
Windows and Linux do not have yet raises ``NotBuiltForPlatform``.

Not named ``platform``: the standard library has one, and so does the setup
page (``setup/platform.py``, the folder browser's routes).

Cheap to import, a hook imports it: ``current()`` loads one system's module,
and the system modules load inside the methods that use them.
"""

from __future__ import annotations

import sys

from orbital_plugin.core.hostos.base import (  # noqa: F401  (the layer's public names)
    APP, CLI, OPENED_ENV, AppDidNotOpen, HostOS, NotBuiltForPlatform, TerminalDidNotOpen,
)

# ``sys.platform`` -> (module, class). Anything else is Linux, as the app's
# ``detect_os`` and data folder have it.
_SYSTEMS = {"darwin": ("macos", "MacOS"), "win32": ("windows", "Windows")}
_OTHER = ("linux", "Linux")

_current: HostOS | None = None


def for_platform(platform: str) -> HostOS:
    """A new instance of the class for ``platform`` (a ``sys.platform``
    value), whatever system this is."""
    import importlib
    module, cls = _SYSTEMS.get(platform, _OTHER)
    return getattr(importlib.import_module(f"{__name__}.{module}"), cls)()


def current() -> HostOS:
    """The system this process runs on (one instance per process)."""
    global _current
    if _current is None:
        _current = for_platform(sys.platform)
    return _current
