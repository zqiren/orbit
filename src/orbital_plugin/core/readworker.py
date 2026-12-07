# SPDX-License-Identifier: GPL-3.0-or-later
"""One reading process of a first read (``core/firstread.py``).

``python -m orbital_plugin.core.readworker`` reads tasks from stdin, one JSON
line each, ``[id, kind, agent, path]``, and answers each on stdout with
``[id, ok, result]``:

* ``h``: the app's reader of that agent (``core/scan.SOURCES``), the session
  as the app's scanner stores it (``session_to_dict``, None for a file that
  holds no session);
* ``t``: the agent's token reader (``core/agents``), the file's figures;
* ``k``: the agent's token reader's ``order_key``.

``ok`` is false when the reader raised, as a reader can on a damaged file:
the window's process treats that as the scanner and the token reader do;
null when the result cannot be sent: that process reads the file itself.
The same code reads the same files as in the window's process, so what comes
back is what that process would have read itself.

It ends when stdin closes: the window's process closing it once there is
nothing more to read, or ending (with the window), which closes it too. So
nothing keeps reading once the window is gone. Ctrl-C in a terminal goes to
the window's process, not here.
"""

from __future__ import annotations

import json
import os
import sys
import time

# A development knob (docs/build/pages-live-report.md): seconds to wait
# before each file, so a first read on a small invented home lasts long
# enough to be watched. Never set by the plugin.
DELAY_ENV = "ORBITAL_PLUGIN_READ_DELAY"


def main() -> int:
    from orbital_plugin.core import hostos
    hostos.current().ignore_interrupt()
    from agent_os.onboarding.history import session_to_dict

    from orbital_plugin.core import agents
    from orbital_plugin.core.scan import SOURCES

    sources = {src.agent: src for src in SOURCES}
    tokens = {a.slug: a.tokens for a in agents.readable() if a.tokens is not None}
    try:
        delay = max(0.0, float(os.environ.get(DELAY_ENV) or 0))
    except ValueError:
        delay = 0.0
    for stream in (sys.stdin, sys.stdout):     # whatever the locale of a window opened from the Dock
        try:
            stream.reconfigure(encoding="utf-8", errors="strict")
        except (AttributeError, ValueError):
            pass
    out = sys.stdout
    for line in sys.stdin:
        try:
            tid, kind, agent, path = json.loads(line)
        except (ValueError, TypeError):
            continue
        if delay and kind != "k":
            time.sleep(delay)
        ok, result = True, None
        try:
            if kind == "h":
                parsed = sources[agent].read(path)
                result = session_to_dict(parsed) if parsed else None
            elif kind == "t":
                result = tokens[agent].read(path)
            elif kind == "k":
                result = tokens[agent].order_key(path)
        except Exception:
            ok, result = False, None
        try:
            text = json.dumps([tid, ok, result], ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            text = json.dumps([tid, None, None])     # not JSON: the window's process reads it
        try:
            out.write(text)
            out.write("\n")
            out.flush()
        except (OSError, ValueError):
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
