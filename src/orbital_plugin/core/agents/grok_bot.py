# SPDX-License-Identifier: GPL-3.0-or-later
"""Grok Bot (``Grok Bot.app``): found, and started only by opening its app
(``app_only``); not read, not plugged into.

An Electron app, ``com.anysphere.sand`` 0.78.1 (Anysphere, the maker of
Cursor), schemes ``grokbot`` and ``sand``, no document types and no command
line on the path. Found when the app is (``find_app``). No way to open it at
a folder, read in its bundle (2026-11-26, not run): its ``grokbot://app/v1/``
routes (``open``, ``prompt``, ``thread``, ``task``, ...) take no folder or
workspace, and it has no ``open-file`` handler. So the launcher's line opens
the app itself (``open -a``) and says so.
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import DesktopOnly


class GrokBot(DesktopOnly):
    slug = "grok-bot"
    name = "Grok Bot"
    bundle = "Grok Bot.app"
    bundle_id = "com.anysphere.sand"
    executable = "Contents/MacOS/Grok Bot"
    app_only = True


ADAPTER = GrokBot()
