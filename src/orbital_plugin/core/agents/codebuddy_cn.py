# SPDX-License-Identifier: GPL-3.0-or-later
"""CodeBuddy CN (Tencent's desktop editor, ``CodeBuddy CN.app``): found and
started in its app; not read or plugged into.

A VS Code fork (``com.tencent.codebuddycn`` 4.12.0) with the CodeBuddy agent
built in; no command line of its own on the path, so no terminal place.
Found when the app is (``find_app``).

**Started** (``opens_in_app``): ``open -a "CodeBuddy CN" <folder>``, the
folder handed to the app (``app_link`` answers the folder itself). Its
``Info.plist`` declares folders (``public.folder``) as documents it opens as
their editor, as VS Code does: the app opens a window on that folder, its
agent panel inside, nothing typed. Read from the bundle, never run. Its own
link scheme (``codebuddycn://``: ``/prompt`` prefills after a confirmation,
no folder, evidence/desktop-harnesses §2.7) is not used. No reader (its
conversations under ``CodeBuddyExtension/Data``, folder mapping unknown), no
plug-in side, no session of another agent continued in it (``receives`` is
off).
"""

from __future__ import annotations

from orbital_plugin.core.agents.base import DesktopOnly


class CodeBuddyCn(DesktopOnly):
    slug = "codebuddy-cn"
    name = "CodeBuddy CN"
    bundle = "CodeBuddy CN.app"
    bundle_id = "com.tencent.codebuddycn"
    executable = "Contents/MacOS/Electron"
    opens_in_app = True

    def app_link(self, folder: str | None, *, session: str | None = None) -> str | None:
        # The folder itself: ``open -a <app> <folder>``. No session of its own
        # is ever opened from here; no folder: no link (the app itself).
        return folder if session is None and folder else None


ADAPTER = CodeBuddyCn()
