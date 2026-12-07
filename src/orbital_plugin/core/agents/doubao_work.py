# SPDX-License-Identifier: GPL-3.0-or-later
"""豆包工作 (DoubaoWork, ByteDance's desktop agent): found, and started only
by opening its app (``app_only``); never read, not plugged into.

``com.work.pc.doubao`` 2.37.19, a Chromium shell with no command line of its
own (the ``doubao`` command line is ``doubao.py``). Found when the app is
(``find_app``). No way to open it at a folder, read in its bundle and
strings (2026-11-26, not run): its bare scheme becomes "active-chat", its one
outside route opens an https page, and no link reads a folder. So the
launcher's line opens the app itself (``open -a``) and says so. Its sessions
are on its vendor's servers: never read.
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import DesktopOnly


class DoubaoWork(DesktopOnly):
    slug = "doubao-work"
    name = "豆包工作"
    bundle = "DoubaoWork.app"
    bundle_id = "com.work.pc.doubao"
    executable = "Contents/MacOS/DoubaoWork"
    app_only = True


ADAPTER = DoubaoWork()
