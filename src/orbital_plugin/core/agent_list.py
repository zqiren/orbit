# SPDX-License-Identifier: GPL-3.0-or-later
"""The agents list: every known agent found on this machine, with what Orbit
does with it (the three levels, ``core/agents``) and where it stands.
Computed on demand from the adapters and the agents' own files; nothing is
stored. ``orbit agents``, ``orbit status``, ``orbit first-run`` and ``GET
/api/plugin/agents`` all give this one list.

One entry per agent, in the registry's fixed order::

    {"slug", "name",
     "reads", "starts", "plugs",       # the levels: what Orbit can do with it
                                       # ("starts": here, see ``entry``)
     "plugged_in",  # Orbit installed and enabled in it; None: it does not plug
     "needs",       # what the user must still do themselves; None: nothing
     "sessions"}    # its sessions kept by the scan's rule; None: not read

Reads files only; starts no agent. Nothing here names an agent.
"""

from __future__ import annotations

import sys

from orbital_plugin.core import agents, paths, places


def entry(adapter, *, home: str | None = None, kept: dict | None = None) -> dict:
    """One agent's entry. ``home``: whose agent configuration is read (the
    plugin's scan home, else ``~``); ``kept``: sessions per read agent
    (``scan.kept_by_agent``), None when not counted.

    ``starts`` is whether Orbit can start it on this machine: its module
    can (``adapter.starts``) and a way to open it is found here, its
    command line or its desktop app (``places.found``, the launcher's own
    answer, ``dashboard/feed.py``), so the list never says "can be started"
    of an agent the launcher would not start."""
    reads = adapter.reads
    return {
        "slug": adapter.slug,
        "name": adapter.name,
        "reads": reads,
        "starts": bool(places.found(adapter)),
        "plugs": adapter.plugs,
        "plugged_in": adapter.plugged_in(home),
        "needs": adapter.user_step(home),
        "sessions": (kept or {}).get(adapter.slug) if reads and kept is not None else None,
    }


def listing(*, kept: dict | None = None, count: bool = True) -> list[dict]:
    """The list. ``kept``: the sessions per read agent when the caller has
    them (a scan it ran, the open window's history); otherwise they are
    counted here through the scan cache when ``count``, else left None."""
    # Where each agent can be opened here (``places.found``) is looked for
    # while the agents on this machine are found and their sessions counted,
    # so ``orbit status`` takes no longer: the login shell's path once, then
    # each desktop app (Spotlight, about 30 ms each) at once. ``places``
    # keeps what it found.
    looking = _look_for_places(agents.known())
    found = agents.found(paths.home())
    if kept is None and count:
        from orbital_plugin.core.scan import kept_counts
        kept = kept_counts()
    for t in looking:
        t.join()
    config_home = paths.scan_home()
    return [entry(a, home=config_home, kept=kept) for a in found]


def _look_for_places(adapters) -> list:
    """Threads that fill ``places``' keeping for ``places.found``: one for
    the programs (the first asks the login shell for its path, which the
    rest reuse), one per desktop app."""
    import threading
    starts = [a for a in adapters if a.starts]
    if not starts:
        return []

    def programs():
        for a in starts:
            if a.starts_in_terminal:
                places.program(a)
    threads = [threading.Thread(target=programs, daemon=True, name="orbit-list-programs")]
    threads += [threading.Thread(target=places.app_path, args=(a,), daemon=True,
                                 name="orbit-list-app") for a in starts if a.app_opens]
    for t in threads:
        t.start()
    return threads


def text(items: list[dict]) -> str:
    """The list for a person, one line per agent."""
    if not items:
        return "No agent Orbit knows was found on this machine."
    lines = []
    for e in items:
        parts = []
        if e["reads"]:
            n = e["sessions"]
            parts.append("sessions read" + (f" ({n})" if n is not None else ""))
        else:
            parts.append("sessions not read")
        if e["starts"]:
            parts.append("can be started")
        if e["plugs"]:
            parts.append("Orbit installed" if e["plugged_in"] else "Orbit not installed yet")
        else:
            parts.append("Orbit cannot be installed in it")
        lines.append(f"{e['name']}: " + ", ".join(parts))
        if e["needs"]:
            lines.append(f"  For the user: {e['needs']}")
    return "\n".join(lines)


def run_cli(*, as_json: bool = False, out=None) -> int:
    import json
    out = out or sys.stdout
    items = listing()
    if as_json:
        json.dump({"agents": items}, out, ensure_ascii=False, indent=1)
        out.write("\n")
    else:
        print(text(items), file=out)
    return 0
