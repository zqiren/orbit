# SPDX-License-Identifier: GPL-3.0-or-later
"""An HTML file in the file viewer (dashboard/html.py, server/http.py): its
page at its own address (``/frame/<key>/…``) for a listed artifact only,
what sits beside it served from its own folder's tree only, what a page
that needs its server is told, opening it in the browser, and the server
refusing every request another page makes, whatever the cookie. Invented
files and sessions only; nothing is opened (the opener is replaced)."""

from __future__ import annotations

import os
import time
from urllib.parse import quote

import pytest

from orbital_plugin import app as plugin_app
from orbital_plugin.core import events, hostos, paths, search
from orbital_plugin.dashboard import html
from orbital_plugin.setup.store import FileRoute
from test_dash_pages import cc, cc_path
from test_front import _write
from test_server import Client

SID = "55555555-0000-4000-8000-000000000001"
LOOSE = "55555555-0000-4000-8000-000000000002"
NOW = "2026-11-17T06:00:00Z"

VITE = """<!doctype html><html><head><script>document.documentElement.dataset.theme='light'</script></head>
<body><div id="root"></div><script type="module" src="/src/launcher/main.tsx"></script></body></html>"""
SITE = """<!doctype html><html><head><link rel="stylesheet" href="style.css"><script src="app.js"></script></head>
<body><img src="img/mark.png"><h1>Release notes</h1></body></html>"""


def _put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data.encode() if isinstance(data, str) else data)


@pytest.fixture
def html_world(tmp_path, monkeypatch):
    """``(client, server, project id, project folder, loose folder)``: a
    project whose Claude Code session wrote ``site/index.html`` (with a
    stylesheet, a script, an image, a font, a ``.env``, a key file and a
    hidden folder beside it) and ``web/launcher.html`` (a Vite entry page);
    ``other.html`` that no session wrote; a folder in no project whose
    session wrote ``page.html``."""
    home = str(tmp_path / "home")
    proj = os.path.join(home, "work", "proj")
    loose = os.path.join(home, "work", "loose")
    site = os.path.join(proj, "site")
    _put(os.path.join(site, "index.html"), SITE)
    _put(os.path.join(site, "style.css"), "h1{color:green}")
    _put(os.path.join(site, "app.js"), "console.log(1)")
    _put(os.path.join(site, "img", "mark.png"), b"\x89PNG invented")
    _put(os.path.join(site, "fonts", "mono.woff2"), b"wOF2 invented")
    _put(os.path.join(site, ".env"), "SECRET=invented")
    _put(os.path.join(site, "notes.key"), "invented key")
    _put(os.path.join(site, ".git", "config"), "[core]")
    _put(os.path.join(site, "sub", "page.md"), "# not a page asset")
    _put(os.path.join(proj, "web", "launcher.html"), VITE)
    _put(os.path.join(proj, "outside.css"), "body{}")
    _put(os.path.join(proj, "other.html"), "<p>no session wrote this</p>")
    _put(os.path.join(loose, "page.html"), "<p>loose</p>")
    _put(os.path.join(loose, "page.css"), "p{}")
    _write(cc_path(home, proj, SID), [
        cc(SID, proj, "2026-11-16T09:00:00Z", "user", text="Write the release page and the launcher page"),
        cc(SID, proj, "2026-11-16T09:00:05Z", "assistant",
           tools=[("Write", {"file_path": os.path.join(site, "index.html"), "content": "x"}),
                  ("Write", {"file_path": os.path.join(proj, "web", "launcher.html"), "content": "x"})]),
        cc(SID, proj, "2026-11-16T09:00:09Z", "assistant", text="Both pages are written."),
    ])
    _write(cc_path(home, loose, LOOSE), [
        cc(LOOSE, loose, "2026-11-16T10:00:00Z", "user", text="Write a page here"),
        cc(LOOSE, loose, "2026-11-16T10:00:05Z", "assistant",
           tools=[("Write", {"file_path": os.path.join(loose, "page.html"), "content": "x"})]),
        cc(LOOSE, loose, "2026-11-16T10:00:09Z", "assistant", text="Written."),
    ])
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    monkeypatch.setenv(events.NOW_ENV, NOW)
    pid = FileRoute(paths.app_data_dir()).import_folders([proj])["created"][0]["project_id"]
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    state = paths.state_dir()
    try:
        assert live.wait(30) and live.wait_tokens(30)
        end = time.monotonic() + 30
        while time.monotonic() < end and not (search.status(state)["complete"]
                                               and search.status(state)["sessions"] == 2):
            time.sleep(0.05)
        yield Client(srv), srv, pid, proj, loose
    finally:
        srv.shutdown()


def _q(p):
    return quote(p, safe="")


def _frame(c, pid, path):
    return c.get(f"/api/plugin/html?project={pid}&path={_q(path)}")


def test_what_a_page_needs():
    assert html.needs(VITE) == {"kind": "dev-server", "script": "/src/launcher/main.tsx"}
    built = '<script type="module" crossorigin src="/assets/launcher-DgNZLqMz.js"></script>'
    assert html.needs(built) == {"kind": "server", "script": "/assets/launcher-DgNZLqMz.js"}
    assert html.needs("<script src='/@vite/client' type=module></script>")["kind"] == "dev-server"
    assert html.needs("<script type=module src=main.jsx></script>")["kind"] == "dev-server"
    # a page that runs from its file: inline, beside it, from a CDN
    for ok in ("<script>1</script>", SITE, '<script src="https://cdn.example/chart.js"></script>',
               '<script src="//cdn.example/x.js"></script>', "<p>no script</p>"):
        assert html.needs(ok) is None, ok


def test_a_listed_html_artifact_is_drawn_at_its_own_address_with_its_folder(html_world):
    c, srv, pid, proj, _loose = html_world
    info = _frame(c, pid, "site/index.html")
    assert info["needs"] is None and info["frame"].startswith("/frame/") and info["frame"].endswith("/index.html")
    base = info["frame"].rsplit("/", 1)[0]
    # the frame needs no cookie (the sandboxed page has none to send) and comes with its own policy
    bare = Client(srv, cookie=None)
    status, body, resp = bare.call("GET", info["frame"])
    assert status == 200 and body == SITE.encode()
    csp = resp.getheader("Content-Security-Policy")
    assert csp.startswith("sandbox allow-scripts;") and "allow-same-origin" not in csp
    own = f"http://127.0.0.1:{srv.port}{base}/"
    for d in ("script-src", "style-src", "img-src", "font-src", "connect-src", "frame-src", "base-uri"):
        assert f"{d} {own}" in csp, d
    assert "form-action 'none'" in csp and "default-src 'none'" in csp
    assert f"frame-ancestors http://127.0.0.1:{srv.port} http://localhost:{srv.port}" in csp
    assert "frame-ancestors 'none'" not in csp            # not also held to the pages' own policy
    assert resp.getheader("Access-Control-Allow-Origin") == "*"
    # what sits beside it, by the kinds a page loads
    for rel, ctype in (("style.css", "text/css"), ("app.js", "text/javascript"), ("img/mark.png", "image/png"),
                       ("fonts/mono.woff2", "font/woff2"), ("index.html", "text/html")):
        status, _body, resp = bare.call("GET", f"{base}/{rel}")
        assert status == 200 and resp.getheader("Content-Type").startswith(ctype), rel
    # and nothing else
    os.symlink(os.path.join(proj, "outside.css"), os.path.join(proj, "site", "link.css"))
    for rel in (".env", "notes.key", ".git/config", "sub/page.md", "../outside.css", "..%2Foutside.css",
                "%2E%2E/outside.css", "link.css", "img/../../outside.css", "", "img", "img/", "./style.css",
                "%2Fetc%2Fhosts", "..\\outside.css"):
        status, body, _ = bare.call("GET", f"{base}/{rel}")
        assert status == 404, rel
        assert b"SECRET" not in (body if isinstance(body, bytes) else b"")
    assert bare.call("GET", "/frame/not-a-key/index.html")[0] == 404
    assert bare.call("GET", "/frame/")[0] == 404
    # the dashboard's own routes still want the cookie
    assert bare.call("GET", "/api/plugin/front")[0] == 403


def test_a_page_that_needs_its_dev_server_says_so(html_world):
    c, _srv, pid, _proj, _loose = html_world
    info = _frame(c, pid, "web/launcher.html")
    assert info["needs"] == {"kind": "dev-server", "script": "/src/launcher/main.tsx"}
    assert info["frame"]                                     # still drawn (its inline script runs)


def test_only_a_listed_artifact_gets_an_address(html_world, monkeypatch):
    c, srv, pid, proj, loose = html_world
    # a file no session wrote: the viewer's copy stays, no address
    assert _frame(c, pid, "other.html") == {"path": "other.html", "frame": None, "needs": None}
    # outside the folder through the project's route: refused as the files route refuses it
    assert c.call("GET", f"/api/plugin/html?project={pid}&path={_q('../loose/page.html')}")[0] == 400
    assert c.call("GET", f"/api/plugin/html?project={pid}&path={_q('site/style.css')}")[0] == 415
    # in no project: only what the index lists
    got = c.get(f"/api/plugin/html?path={_q(os.path.join(loose, 'page.html'))}")
    assert got["frame"].endswith("/page.html")
    assert Client(srv, cookie=None).call("GET", got["frame"].rsplit("/", 1)[0] + "/page.css")[0] == 200
    for bad in (os.path.join(proj, "other.html"), "/etc/hosts", "page.html"):
        assert c.call("GET", f"/api/plugin/html?path={_q(bad)}")[0] in (400, 404), bad
    # the same address for the same file, a new one for another
    assert _frame(c, pid, "site/index.html")["frame"] == _frame(c, pid, "site/index.html")["frame"]


def test_a_page_right_in_the_home_folder_gets_no_assets(html_world, monkeypatch):
    c, srv, pid, proj, _loose = html_world
    monkeypatch.setenv("HOME", os.path.join(proj, "site"))
    info = _frame(c, pid, "site/index.html")
    bare = Client(srv, cookie=None)
    assert bare.call("GET", info["frame"])[0] == 200
    assert bare.call("GET", info["frame"].rsplit("/", 1)[0] + "/style.css")[0] == 404
    monkeypatch.setenv("HOME", os.path.join(proj, "site", "img"))          # home below the folder: too wide too
    assert bare.call("GET", info["frame"].rsplit("/", 1)[0] + "/style.css")[0] == 404


def test_the_keys_kept_are_the_newest():
    frames = html.Frames(keep=2)
    a, b, c = (frames.address(f"/invented/{n}/page.html") for n in "abc")
    assert len({a, b, c}) == 3
    with pytest.raises(Exception):
        frames.resolve(a)
    assert frames.address("/invented/c/page.html") == c


def test_another_page_cannot_use_the_windows_credentials(html_world):
    """A sandboxed page (``Origin: null``), a page on another port of this
    machine (same-site: cookies do not keep to a port) or anywhere else is
    refused, with the cookie, on every route; a link the person followed
    still opens the pages."""
    c, srv, pid, _proj, _loose = html_world
    for headers in ({"Origin": "null"}, {"Origin": "http://127.0.0.1:5173"}, {"Origin": "https://evil.example"},
                    {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"},
                    {"Sec-Fetch-Site": "same-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"},
                    {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe"}):
        for method, path, body in (("GET", "/api/plugin/front", None),
                                   ("GET", f"/api/v2/projects/{pid}/files/content?path=site%2Fstyle.css", None),
                                   ("POST", "/api/plugin/html/open", {"project": pid, "path": "site/index.html"}),
                                   ("POST", "/api/plugin/launcher/seen", {"refs": []}),
                                   ("GET", "/", None)):
            status, got, _ = c.call(method, path, body, headers=headers)
            assert status == 403 and got == {"detail": "not from this page"}, (headers, path)
    # this server's own pages, and a link followed from elsewhere (it can read nothing)
    assert c.call("GET", "/api/plugin/front", headers={"Origin": f"http://127.0.0.1:{srv.port}"})[0] == 200
    assert c.call("GET", "/api/plugin/front", headers={"Origin": f"http://localhost:{srv.port}"})[0] == 200
    assert c.call("GET", "/api/plugin/front", headers={"Sec-Fetch-Site": "same-origin"})[0] == 200
    assert c.call("GET", "/", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate",
                                       "Sec-Fetch-Dest": "document"})[0] == 200
    # the frame's own address answers any origin (it is its own key), never with the dashboard's data
    info = _frame(c, pid, "site/index.html")
    status, body, _ = Client(srv, cookie=None).call("GET", info["frame"], headers={"Origin": "null",
                                                                                  "Sec-Fetch-Site": "cross-site"})
    assert status == 200 and body == SITE.encode()
    # the frame's prefix takes GET only: a POST there is refused as any other foreign request
    assert Client(srv, cookie=None).call("POST", info["frame"], {}, headers={"Origin": "null"})[0] == 403
    with pytest.raises(ValueError):
        srv.add_open("/api/plugin/", lambda req: None)


def test_open_in_the_browser(html_world, monkeypatch):
    c, _srv, pid, proj, loose = html_world
    opened = []
    mac = hostos.for_platform("darwin")
    monkeypatch.setattr(hostos, "current", lambda: mac)
    monkeypatch.setattr(type(mac), "open_link", lambda self, url, app=None, run=None: opened.append(url))
    assert c.call("POST", "/api/plugin/html/open", {"project": pid, "path": "site/index.html"})[0] == 200
    assert c.call("POST", "/api/plugin/html/open", {"path": os.path.join(loose, "page.html")})[0] == 200
    from urllib.parse import unquote
    assert [os.path.realpath(unquote(u.removeprefix("file://"))) for u in opened] == \
        [os.path.realpath(os.path.join(proj, "site", "index.html")), os.path.realpath(os.path.join(loose, "page.html"))]
    assert all(u.startswith("file:///") for u in opened)
    for body in ({"project": pid, "path": "site/style.css"}, {"project": pid, "path": "../loose/page.html"},
                 {"path": "/etc/hosts"}, {"project": pid, "path": "gone.html"}, {}):
        assert c.call("POST", "/api/plugin/html/open", body)[0] in (400, 404, 415, 422), body
    assert len(opened) == 2


def test_a_file_at_the_download_address_never_runs_as_the_dashboard(html_world):
    """The files route's raw answer (``files/download``) is the file's own
    type: an agent's HTML or SVG opened there would run as the dashboard's
    own page, with its credentials, unless it is sandboxed as a frame is."""
    c, _srv, pid, proj, _loose = html_world
    _put(os.path.join(proj, "site", "evil.svg"), '<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>')
    for rel in ("site/evil.svg", "site/index.html"):
        status, _body, resp = c.call("GET", f"/api/v2/projects/{pid}/files/download?path={_q(rel)}")
        csp = resp.getheader("Content-Security-Policy") or ""
        assert status == 200 and csp.startswith("sandbox;") and "allow-same-origin" not in csp, rel
        assert "frame-ancestors 'none'" in csp and "default-src 'self'" in csp, rel


def test_open_in_the_browser_never_opens_a_program_behind_an_html_name(html_world, monkeypatch):
    """The system opens a link by what it points to (a ``.html`` link to a
    ``.command`` opens Terminal, which runs it): only a file that is HTML
    once its links are followed is opened, and by its own path."""
    c, _srv, pid, proj, _loose = html_world
    opened = []
    mac = hostos.for_platform("darwin")
    monkeypatch.setattr(hostos, "current", lambda: mac)
    monkeypatch.setattr(type(mac), "open_link", lambda self, url, app=None, run=None: opened.append(url))
    _put(os.path.join(proj, "tools", "run.command"), "#!/bin/sh\necho invented\n")
    os.chmod(os.path.join(proj, "tools", "run.command"), 0o755)
    os.symlink(os.path.join(proj, "tools", "run.command"), os.path.join(proj, "site", "report.html"))
    status, _got, _ = c.call("POST", "/api/plugin/html/open", {"project": pid, "path": "site/report.html"})
    assert status == 415 and opened == []
    # a link to another HTML file inside the project still opens: that file
    os.symlink(os.path.join(proj, "site", "index.html"), os.path.join(proj, "site", "same.html"))
    assert c.call("POST", "/api/plugin/html/open", {"project": pid, "path": "site/same.html"})[0] == 200
    from urllib.parse import unquote
    assert [unquote(u.removeprefix("file://")) for u in opened] == [os.path.realpath(os.path.join(proj, "site", "index.html"))]
