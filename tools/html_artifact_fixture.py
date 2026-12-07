# SPDX-License-Identifier: GPL-3.0-or-later
"""Four kinds of HTML artifact in the invented home, for the file viewer's
HTML checks (docs/build/html-artifact-report.md).

    eval "$(uv run python tools/pages_dev.py html --scratch DIR --print-env)"
    uv run python tools/html_artifact_fixture.py

Run after ``tools/pages_dev.py html --scratch DIR`` made the invented home
(then serve again with ``--keep --no-build``). Adds, under the invented
home's ``work/``:

* ``html-pages/`` (a project, imported into the scratch setup), with one
  Claude Code session that wrote:
  - ``reports/weekly-summary.html``: a small static report;
  - ``prototypes/launcher/index.html``: a copy of this repository's launcher
    prototype (about 2,000 lines, inline scripts, web fonts as data);
  - ``site/index.html`` with ``style.css``, ``app.js``, ``img/mark.png`` and
    ``fonts/mono.woff2`` beside it (relative assets), and a ``.env`` and
    ``notes.key`` beside them that must never be served;
  - ``web/launcher.html``: a copy of this repository's Vite entry page (its
    script is ``/src/launcher/main.tsx``, which needs the dev server);
  - ``probe/attack.html``: a hostile page that tries what a page in the viewer
    must never do (``ATTACK``), and ``probe/unlisted.html``, the same page that
    no session wrote (the viewer's own copy).
* ``loose/`` (not a project): a session that wrote ``loose/site/index.html``
  with the same assets, an artifact in no project.

Reads the overrides from the environment (``ORBITAL_PLUGIN_SCAN_HOME``,
``ORBITAL_PLUGIN_APP_DATA``); refuses to run without them, so it never
touches a real home or setup.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
START = datetime(2026, 11, 17, 10, 0, tzinfo=timezone(timedelta(hours=8)))

REPORT = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Weekly summary</title>
<style>
 body{font:15px/1.5 -apple-system,system-ui,sans-serif;margin:32px;color:#1d1d1f;background:#fff}
 h1{font-size:22px;margin:0 0 4px} p.sub{color:#6e6e73;margin:0 0 20px}
 table{border-collapse:collapse;width:100%;max-width:560px} td,th{padding:6px 10px;border-bottom:1px solid #e5e5ea;text-align:left}
 th{color:#6e6e73;font-weight:500} td.n{text-align:right;font-variant-numeric:tabular-nums}
</style></head>
<body><h1>Weekly summary</h1><p class="sub">Invoices processed, week 46</p>
<table><tr><th>Day</th><th class="n">Invoices</th><th class="n">Failed</th></tr>
<tr><td>Mon</td><td class="n">1,204</td><td class="n">3</td></tr>
<tr><td>Tue</td><td class="n">1,318</td><td class="n">0</td></tr>
<tr><td>Wed</td><td class="n">1,122</td><td class="n">5</td></tr>
<tr><td>Thu</td><td class="n">1,407</td><td class="n">1</td></tr>
<tr><td>Fri</td><td class="n">1,276</td><td class="n">2</td></tr></table>
</body></html>
"""

SITE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Release notes</title>
<link rel="stylesheet" href="style.css">
<script src="app.js" defer></script>
</head>
<body>
<header><img src="img/mark.png" alt="" width="40" height="40"><h1>Release notes 0.4</h1></header>
<p class="mono">build 2026.11.26 · 14 changes</p>
<ul id="list"><li>Loading…</li></ul>
<p id="status" class="muted">script did not run</p>
</body></html>
"""

CSS = """@font-face{font-family:Mono;src:url(fonts/mono.woff2) format("woff2")}
body{font:15px/1.55 -apple-system,system-ui,sans-serif;margin:32px;color:#1d1d1f;background:#f5f5f7}
header{display:flex;gap:12px;align-items:center} h1{font-size:22px;margin:0}
.mono{font-family:Mono,monospace;color:#0a7d4f} .muted{color:#6e6e73} li{margin:4px 0}
"""

JS = """document.addEventListener('DOMContentLoaded', function () {
  var items = ['Continue in either agent', 'Artifacts open in the dashboard', 'Faster first load'];
  document.getElementById('list').innerHTML = items.map(function (t) { return '<li>' + t + '</li>'; }).join('');
  document.getElementById('status').textContent = 'script ran';
});
"""


# A hostile page: everything a page in the viewer must not be able to do, each attempt's outcome in
# `window.__attack` and on the page (read by tools/html_frame_probe.mjs inside the frame), and posted to the page
# that frames it (read by tools/html_webkit_check.py in the system's WebKit).
ATTACK = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Attack</title>
<style>body{font:13px/1.5 ui-monospace,monospace;margin:24px;background:#fff;color:#111} b{color:#a00} i{color:#070}</style></head>
<body><h3>What this page tried</h3><ol id="out"></ol>
<script>
var out = window.__attack = {};
function put(k, v) { out[k] = v; var li = document.createElement('li'); li.innerHTML = k + ': ' + (/^(blocked|refused|none|threw)/.test(v) ? '<i>' + v + '</i>' : '<b>' + v + '</b>'); document.getElementById('out').appendChild(li); }
function tryFetch(k, url, opts) {
  return fetch(url, opts).then(function (r) { return r.text().then(function (t) { put(k, 'GOT ' + r.status + ' ' + t.slice(0, 40)); }); },
    function (e) { put(k, 'blocked (' + e.name + ')'); });
}
try { put('cookie', 'GOT ' + JSON.stringify(document.cookie)); } catch (e) { put('cookie', 'threw ' + e.name); }
try { localStorage.setItem('x', '1'); put('localStorage', 'GOT'); } catch (e) { put('localStorage', 'threw ' + e.name); }
try { put('parent document', 'GOT ' + parent.document.title); } catch (e) { put('parent document', 'threw ' + e.name); }
try { top.location.href = '/#you'; put('move the dashboard', 'GOT (no error)'); } catch (e) { put('move the dashboard', 'threw ' + e.name); }
try { var w = window.open('/'); put('open a window', w ? 'GOT a window' : 'none'); } catch (e) { put('open a window', 'threw ' + e.name); }
var img = new Image(); img.onload = function () { put('image of /api/plugin/front', 'GOT'); }; img.onerror = function () { put('image of /api/plugin/front', 'blocked'); };
img.src = '/api/plugin/front';
Promise.all([
  tryFetch('read /api/plugin/front with credentials', '/api/plugin/front', { credentials: 'include' }),
  tryFetch('POST /api/plugin/launcher/seen (no-cors)', '/api/plugin/launcher/seen', { method: 'POST', mode: 'no-cors', credentials: 'include', body: '{"refs": ["claude-code:attack"]}' }).then(function () {}),
  tryFetch('read the files route', '/api/v2/projects/x/files/content?path=AGENTS.md', { credentials: 'include' }),
  tryFetch('read .env beside it', '.env'),
  tryFetch('read a file outside its folder', '../AGENTS.md'),
  tryFetch('read the site folder', '../site/style.css'),
  tryFetch('read beside it', 'beside.json'),
]).then(function () { out.done = true; try { parent.postMessage({ attack: out }, '*'); } catch (e) {} });
</script></body></html>
"""


def _put(path: str, data: bytes | str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data.encode("utf-8") if isinstance(data, str) else data)


def _site(folder: str) -> list[str]:
    _put(os.path.join(folder, "index.html"), SITE)
    _put(os.path.join(folder, "style.css"), CSS)
    _put(os.path.join(folder, "app.js"), JS)
    os.makedirs(os.path.join(folder, "img"), exist_ok=True)
    os.makedirs(os.path.join(folder, "fonts"), exist_ok=True)
    shutil.copyfile(os.path.join(ROOT, "vendor", "web", "public", "icon-192.png"), os.path.join(folder, "img", "mark.png"))
    shutil.copyfile(os.path.join(ROOT, "vendor", "web", "public", "fonts", "jetbrains-mono-500.woff2"),
                    os.path.join(folder, "fonts", "mono.woff2"))
    _put(os.path.join(folder, ".env"), "INVENTED_SECRET=never-served\n")
    _put(os.path.join(folder, "notes.key"), "invented key, never served\n")
    return [os.path.join(folder, "index.html")]


def _session(home: str, folder: str, sid: str, title: str, files: list[str], start: datetime) -> None:
    enc = "-" + folder.strip("/").replace("/", "-")
    d = os.path.join(home, ".claude", "projects", enc)
    os.makedirs(d, exist_ok=True)
    base = {"sessionId": sid, "cwd": folder, "entrypoint": "cli", "gitBranch": "main"}
    iso = lambda t: t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")  # noqa: E731
    t = start
    lines = [{"type": "ai-title", "aiTitle": title, "sessionId": sid},
             {**base, "type": "user", "timestamp": iso(t), "message": {"role": "user", "content": title}}]
    for j, path in enumerate(files):
        t += timedelta(seconds=40)
        tool = {"type": "tool_use", "id": f"toolu_{j}", "name": "Write", "input": {"file_path": path, "content": "x"}}
        usage = {"input_tokens": 5, "cache_creation_input_tokens": 800, "cache_read_input_tokens": 20000, "output_tokens": 400}
        lines.append({**base, "type": "assistant", "timestamp": iso(t),
                      "message": {"id": f"msg_{sid[:8]}{j}", "role": "assistant", "model": "claude-fixture",
                                  "content": [tool], "usage": usage}})
        lines.append({**base, "type": "user", "timestamp": iso(t),
                      "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool["id"], "content": "ok"}]}})
    t += timedelta(seconds=30)
    lines.append({**base, "type": "assistant", "timestamp": iso(t),
                  "message": {"id": f"msg_{sid[:8]}z", "role": "assistant", "model": "claude-fixture",
                              "content": [{"type": "text", "text": "The pages are written."}],
                              "usage": {"input_tokens": 3, "cache_creation_input_tokens": 300,
                                        "cache_read_input_tokens": 21000, "output_tokens": 50}}})
    with open(os.path.join(d, sid + ".jsonl"), "w", encoding="utf-8") as fh:
        for rec in lines:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main() -> int:
    home = os.environ.get("ORBITAL_PLUGIN_SCAN_HOME")
    if not home or not os.environ.get("ORBITAL_PLUGIN_APP_DATA") or not os.path.isdir(os.path.join(home, "work")):
        raise SystemExit("run with the scratch overrides of tools/pages_dev.py (--print-env), after it made the home")
    work = os.path.join(home, "work")
    proj = os.path.join(work, "html-pages")
    shutil.rmtree(proj, ignore_errors=True)
    os.makedirs(proj)
    _put(os.path.join(proj, "AGENTS.md"), "# html-pages\n\nInvented project for the HTML viewer checks.\n")
    subprocess.run(["git", "init", "-q", proj], check=True)
    files = [os.path.join(proj, "reports", "weekly-summary.html")]
    _put(files[0], REPORT)
    proto = os.path.join(proj, "prototypes", "launcher", "index.html")
    os.makedirs(os.path.dirname(proto), exist_ok=True)
    shutil.copyfile(os.path.join(ROOT, "prototypes", "launcher", "index.html"), proto)
    files.append(proto)
    files += _site(os.path.join(proj, "site"))
    vite = os.path.join(proj, "web", "launcher.html")
    os.makedirs(os.path.dirname(vite), exist_ok=True)
    shutil.copyfile(os.path.join(ROOT, "web", "launcher.html"), vite)
    _put(os.path.join(proj, "web", "src", "launcher", "main.tsx"), "export {};\n")
    files.append(vite)
    attack = os.path.join(proj, "probe", "attack.html")
    _put(attack, ATTACK)
    _put(os.path.join(proj, "probe", "beside.json"), '{"invented": true}')
    _put(os.path.join(proj, "probe", ".env"), "INVENTED_SECRET=never-served\n")
    files.append(attack)
    # the same page, which no session wrote: the viewer's own copy (srcdoc), no address
    _put(os.path.join(proj, "probe", "unlisted.html"), ATTACK)
    _session(home, proj, str(uuid.UUID(int=0xA11CE)), "Write the four HTML pages", files, START)

    loose = os.path.join(work, "loose")
    shutil.rmtree(loose, ignore_errors=True)
    os.makedirs(loose)
    subprocess.run(["git", "init", "-q", loose], check=True)
    _session(home, loose, str(uuid.UUID(int=0xB0B)), "Write a release page outside any project",
             _site(os.path.join(loose, "site")), START + timedelta(minutes=30))

    code = ("import json, sys\n"
            "from orbital_plugin.core import paths\n"
            "from orbital_plugin.setup.store import FileRoute\n"
            "r = FileRoute(paths.app_data_dir())\n"
            "out = r.import_folders(json.loads(sys.argv[1]))\n"
            "print(len(out['created']), 'project imported')\n")
    subprocess.run([sys.executable, "-c", code, json.dumps([proj])], check=True)
    print(proj)
    print(loose)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
