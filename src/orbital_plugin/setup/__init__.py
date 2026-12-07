# SPDX-License-Identifier: GPL-3.0-or-later
"""First-run setup: the agents, then the projects, written to the setup the
plugin shares with the Orbital app (``store``). Once a person has set up
here, the app opens with nothing more to set up.

Whether setup shows on ``orbital view``: only when nothing is set up yet,
meaning no plugin marker and the app's own wizard not done.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from orbital_plugin.core import paths

MARKER_FILE = "setup.json"


def marker_path() -> str:
    return os.path.join(paths.state_dir(), MARKER_FILE)


def has_marker() -> bool:
    return os.path.isfile(marker_path())


def write_marker(route_kind: str) -> None:
    os.makedirs(paths.state_dir(), exist_ok=True)
    tmp = marker_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"done_at": datetime.now(timezone.utc).isoformat(), "route": route_kind}, fh)
        fh.write("\n")
    os.replace(tmp, marker_path())


def needs_setup(route=None) -> bool:
    """True when ``orbital view`` should run setup first: no plugin marker,
    and the app's wizard is not done (no credential cards and its key step
    not skipped). A person who already uses the app is not asked again."""
    if has_marker():
        return False
    from orbital_plugin.setup.store import StoreError, choose_route
    try:
        return not (route or choose_route()).wizard_done()
    except StoreError:
        return True
