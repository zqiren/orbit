# SPDX-License-Identifier: GPL-3.0-or-later
"""Room left per agent, for the launcher's picker: the share of each usage
window left and, for a used-up window, when it comes back.

Two sources, read only, newest wins per window:

* **The agent's own session files**, through its adapter (``room``): what
  the agent itself recorded the last time it ran (docs/evidence/agent-quota/
  REPORT.md). An adapter that cannot say gives None.
* **The Orbital app's ``quota.json``** in the app's data folder
  (``agent_os/daemon_v2/quota_store.py``: ``{"version": 1, "snapshots":
  {slug: {"observed_at", "windows": [{"kind", "used_pct", "resets_at"}]}}}``),
  which the app keeps from the agents' own answers while it runs. It holds
  no secrets.

A window whose reset time has passed has reset: it counts as free (none of
it used), as the launcher's design reads a figure. A window with no figure
is null, never zero. Nothing here names an agent.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from orbital_plugin.core import paths

QUOTA_FILE = "quota.json"


def _ts(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _pct(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return None
    return round(min(max(float(value), 0.0), 100.0), 1)


def app_snapshots(path: str | None = None) -> dict[str, dict]:
    """``{slug: {"observed_at", "windows"}}`` from the app's ``quota.json``;
    {} when there is none or it cannot be read."""
    path = path or os.path.join(paths.app_data_dir(), QUOTA_FILE)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    snaps = data.get("snapshots") if isinstance(data, dict) and data.get("version") == 1 else None
    out = {}
    for slug, snap in (snaps or {}).items():
        if isinstance(snap, dict) and _ts(snap.get("observed_at")) \
                and isinstance(snap.get("windows"), list):
            out[slug] = {"observed_at": snap["observed_at"], "windows": snap["windows"]}
    return out


def merge(*figures: dict | None) -> list[dict]:
    """The windows of ``figures`` (each ``{"observed_at", "windows"}``,
    ``source`` optional), one per kind, the newest observation of each."""
    best: dict[str, dict] = {}
    for fig in figures:
        if not fig:
            continue
        at = _ts(fig.get("observed_at"))
        if at is None:
            continue
        for w in fig.get("windows") or []:
            kind = w.get("kind") if isinstance(w, dict) else None
            if not isinstance(kind, str) or not kind:
                continue
            old = best.get(kind)
            if old is None or at > old["_at"]:
                best[kind] = {"kind": kind, "used_pct": _pct(w.get("used_pct")),
                              "resets_at": w.get("resets_at") if _ts(w.get("resets_at")) else None,
                              "observed_at": fig["observed_at"], "source": fig.get("source"),
                              "_at": at}
    return list(best.values())


def shape(windows: list[dict], now: datetime) -> dict | None:
    """What the launcher reads off the windows (``merge``): per window the
    share left (``left_pct``; a passed reset is free), whether its reset has
    passed; overall the binding share left (the smallest), whether the agent
    is out (a window used up and not reset yet) and when it is back (the
    latest reset of the used-up windows). None: no window at all."""
    if not windows:
        return None
    out = []
    for w in sorted(windows, key=lambda x: x["kind"]):
        reset = _ts(w["resets_at"])
        passed = reset is not None and reset <= now
        used = 0.0 if passed else w["used_pct"]
        out.append({"kind": w["kind"], "used_pct": used,
                    "left_pct": None if used is None else round(100.0 - used, 1),
                    "resets_at": w["resets_at"], "reset_passed": passed,
                    "observed_at": w["observed_at"], "source": w["source"]})
    lefts = [w["left_pct"] for w in out if w["left_pct"] is not None]
    used_up = [w for w in out if w["used_pct"] is not None and w["used_pct"] >= 100.0]
    backs = [w["resets_at"] for w in used_up if w["resets_at"]]
    return {"windows": out, "left_pct": min(lefts) if lefts else None,
            "out": bool(used_up), "back_at": max(backs, key=lambda v: _ts(v)) if backs else None,
            "observed_at": max((w["observed_at"] for w in out), key=lambda v: _ts(v))}


def of_agent(adapter, sessions, now: datetime, app: dict | None = None) -> dict | None:
    """One agent's room: its adapter's figure from ``sessions`` (its
    ``HistorySession``s, newest first) and the app's snapshot for its slug
    (``app``: ``app_snapshots()``), newest wins per window."""
    try:
        own = adapter.room(sessions)
    except Exception:       # a reader's failure is no figure, never an error
        own = None
    if own:
        own = {**own, "source": "sessions"}
    snap = (app or {}).get(adapter.slug)
    if snap:
        snap = {**snap, "source": "app"}
    return shape(merge(own, snap), now)
