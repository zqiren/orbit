# SPDX-License-Identifier: GPL-3.0-or-later
"""The file viewer's HTML pages in the system's WebKit, the engine of the
dashboard's real window (pywebview, as ``app.py`` opens it), on a scratch
host (docs/build/html-artifact-report.md).

    uv run python tools/html_webkit_check.py '<address with its token>' <project id>

Opens one hidden pywebview window on the address (never the owner's host:
pass the scratch host's address, ``tools/pages_dev.py --scratch``'s), then,
for each page of ``tools/html_artifact_fixture.py``, opens its file page and
reports what the page shows: the frame's address (``src``) or the app's copy
(``srcdoc``), the note for a page that needs its server, and, for the
hostile page (``probe/attack.html`` and ``probe/unlisted.html``), what each
of its attempts got (the page posts them to the dashboard, which is the one
thing a sandboxed frame may do). Writes nothing; the window's storage is
private (``private_mode``). No stills: pywebview takes none.
"""

from __future__ import annotations

import json
import sys
import threading
import time

PAGES = ["reports/weekly-summary.html", "prototypes/launcher/index.html", "site/index.html",
         "web/launcher.html", "probe/attack.html", "probe/unlisted.html"]

STATE = """(() => { const f = document.querySelector('[data-testid=file-view] iframe[data-oframe]')
  || document.querySelector('[data-testid=file-view] iframe');
  const n = document.querySelector('[data-testid=html-note]');
  return JSON.stringify({ frame: f ? (f.getAttribute('src') ? 'src' : f.hasAttribute('srcdoc') ? 'srcdoc' : 'empty') : null,
    note: n ? n.dataset.kind : null, hint: !!document.querySelector('[data-ohint]:not([style*=none])') &&
      getComputedStyle(document.querySelector('[data-ohint]')).display !== 'none',
    browser: !!document.querySelector('[data-testid=html-browser]'), attack: window.__attack || null }); })()"""

LISTEN = """(() => { window.__attack = null; window.addEventListener('message', (e) => {
  if (e.data && e.data.attack) window.__attack = e.data.attack; }); return 1; })()"""


def main() -> int:
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    address, project = sys.argv[1], sys.argv[2]
    import webview
    window = webview.create_window("Orbit scratch check", address, width=1200, height=860, hidden=True)
    results: dict = {}

    def run():
        window.events.loaded.wait(20)
        time.sleep(1)
        for rel in PAGES:
            # within the page (the router follows the address's hash): pywebview's load_url waits for a
            # hidden window to be shown, which it never is; run_js, as evaluate_js wraps the code in an eval
            # the pages' policy refuses
            window.run_js("location.hash = " + json.dumps(f"#project={project}&file={rel}"))
            time.sleep(0.4)
            window.run_js(LISTEN)
            got = None
            start = time.monotonic()
            while time.monotonic() - start < 10:
                raw = window.run_js(STATE)
                got = json.loads(raw) if isinstance(raw, str) else {"frame": None, "note": None, "attack": None}
                ready = got["frame"] in ("src", "srcdoc") or got["note"]
                if ready and (not rel.startswith("probe/") or got["attack"]):
                    break
                if ready and rel.startswith("probe/") and time.monotonic() - start > 2 and got["attack"] is None:
                    # the frame ran before the listener: run it again
                    window.run_js("(() => { const f = document.querySelector('[data-testid=file-view] iframe[data-oframe]')"
                                       " || document.querySelector('[data-testid=file-view] iframe');"
                                       " if (f.getAttribute('src')) f.src = f.getAttribute('src');"
                                       " else { const d = f.srcdoc; f.srcdoc = d + ' '; } return 1; })()")
                time.sleep(0.25)
            got["ms"] = round((time.monotonic() - start) * 1000)
            results[rel] = got
            print(rel, "done", flush=True)
        window.destroy()

    threading.Thread(target=run, daemon=True).start()
    webview.start(private_mode=True)
    for rel, got in results.items():
        attack = got.pop("attack", None)
        print(rel, json.dumps(got))
        for k, v in (attack or {}).items():
            if k != "done":
                print("   tried", k, "=>", v)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
