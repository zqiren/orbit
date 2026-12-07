# SPDX-License-Identifier: GPL-3.0-or-later
"""The Orbital desktop app, seen from Orbit: is it installed here, and what
the dashboard's one link to it does (docs/architecture.md §42).

Installed means its bundle is here: ``Orbital.app`` in ``/Applications`` or
``~/Applications`` whose ``CFBundleIdentifier`` is the app's own
(``app_session.APP_BUNDLE_ID``, ``com.orbital.desktop``; the app's
``agent_os/desktop/agentos-macos.spec``). The bundle is what gets opened, so
it alone decides. The app's data folder and its process files
(``paths.app_data_dir``, ``paths.app_pid_dir``) do not: they outlive an
uninstall, and an app installed but never started has none. They decide one
thing: a run pointed at scratch app data (either override set) is a test or
a scratch host, and never finds the person's own app; such a run names the
bundle it may use in ``ORBITAL_PLUGIN_APP_BUNDLE`` (a path; empty: none).

What the link does: installed, the app opened as from the Dock (``open -a``,
nothing handed to it), on its home list. The app offers no way to be opened
onto a project from outside (no URL scheme, no open-file handler, any
argument it does not know makes it exit, no route that moves its window), so
``on_project`` is false; when it gains one, only this module changes. Not
installed, the app's site in the browser.
"""

from __future__ import annotations

import os

from orbital_plugin.core import paths
from orbital_plugin.core.app_session import APP_BUNDLE_ID

APP_BUNDLE_ENV = "ORBITAL_PLUGIN_APP_BUNDLE"
BUNDLE_NAME = "Orbital.app"
APP_DIRS = ("/Applications", "~/Applications")
SITE = "https://orbital.top/?from=orbit"


def _is_orbital(path: str) -> bool:
    import plistlib
    try:
        with open(os.path.join(path, "Contents", "Info.plist"), "rb") as fh:
            info = plistlib.load(fh)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False
    return isinstance(info, dict) and info.get("CFBundleIdentifier") == APP_BUNDLE_ID


def app() -> str | None:
    """The installed app's bundle, or None."""
    named = os.environ.get(APP_BUNDLE_ENV)
    if named is not None:
        return named if named and _is_orbital(named) else None
    if os.environ.get(paths.APP_DATA_ENV) or os.environ.get(paths.APP_PID_DIR_ENV):
        return None
    for folder in APP_DIRS:
        path = os.path.join(os.path.expanduser(folder), BUNDLE_NAME)
        if _is_orbital(path):
            return path
    return None


def plan() -> dict:
    """Where the link goes now: ``to`` ``app`` (``app``, its bundle) or
    ``site`` (``url``)."""
    found = app()
    if found:
        return {"to": "app", "app": found, "on_project": False}
    return {"to": "site", "url": SITE}


def open_link(project: str | None, *, dry_run: bool = False, run=None) -> dict:
    """Follow the link for ``project`` (the dashboard's project id, which is
    the app's own: both read the app's ``projects.json``). The answer says
    where it went and the command; with the app, ``front`` is its bundle id,
    which the dashboard's own window brings forward (the host, a background
    program, cannot). Raises ``hostos.NotBuiltForPlatform`` or
    ``hostos.AppDidNotOpen``."""
    from orbital_plugin.core import hostos
    host = hostos.current()
    out = {**plan(), "project": project}
    # the command, as macOS runs it (``open``); other systems name none
    mac = host.name == "macos"
    if out["to"] == "app":
        out["argv"] = host.open_app_argv(out["app"]) if mac else None
        if not dry_run:
            host.open_app(out["app"], run=run)
            out["front"] = APP_BUNDLE_ID
    else:
        out["argv"] = ["open", out["url"]] if mac else None
        if not dry_run:
            host.open_link(out["url"], run=run)
    out["opened"] = not dry_run
    return out
