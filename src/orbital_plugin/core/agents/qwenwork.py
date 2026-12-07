# SPDX-License-Identifier: GPL-3.0-or-later
"""千问办公 (QwenWorkCN, Alibaba's desktop agent): found, and started only
by opening its app (``app_only``); not read, not plugged into.

``cn.qwenwork.desktop.mac`` 2.1.0, an Electron app with no command line on
the path. Found when the app is (``find_app``). No way to open it at a
folder, read in its bundle (2026-11-26, not run): ``qwenwork-cn://tasks/new``
takes only ``appId``, ``t``, ``prompt`` and ``appParams`` (any other
parameter is refused) and opens an empty new task in whichever local
project is selected in the app; no link names a folder; a folder handed to
it is ignored (its ``open-file`` takes ``.qwapp`` files only). So the
launcher's line opens the app itself (``open -a``) and says so. Its
sessions are plain files (``~/.qwenworkcn/projects/<folder>/<id>.jsonl``, in
Claude Code's record shape): a reader is a separate task.
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import DesktopOnly


class QwenWork(DesktopOnly):
    slug = "qwenwork"
    name = "千问办公"
    bundle = "QwenWorkCN.app"
    bundle_id = "cn.qwenwork.desktop.mac"
    executable = "Contents/MacOS/QwenWorkCN"
    app_only = True


ADAPTER = QwenWork()
