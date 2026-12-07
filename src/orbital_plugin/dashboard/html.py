# SPDX-License-Identifier: GPL-3.0-or-later
"""An HTML file in the file viewer: where its page runs, what it needs, and
opening it in the person's browser.

The app's viewer (``FilePreview.tsx``, unedited) draws an HTML file as a
copy of its text in a sandboxed frame (``srcdoc``, ``sandbox=
"allow-scripts"``). A copy has no address, so nothing beside the file loads
(its stylesheet, script, images, fonts): the page is half drawn, or blank.
For a file the index lists as an artifact, the frame is pointed at the file
itself instead, at ``/frame/<key>/<name>`` (``web/src/dashboard/files/
htmlFrame.ts`` does that from outside the viewer), so what sits beside it
loads as it would from its folder.

``GET /frame/<key>/<path>`` (``LocalServer.add_open``: no cookie, any
origin; the key is the authority):

* ``key`` names one HTML file, given out only by ``GET /api/plugin/html``
  (behind the cookie) and only for a file the index lists as an artifact (a
  project's: ``project.artifact``; one in no project: ``Feed.listed``),
  nothing else on disk.
* ``path`` is that file, or a file in its own folder's tree: the files
  route's rule (realpath on both sides, a trailing separator, so ``..``,
  absolute paths, symlinks pointing out and sibling prefixes never leave
  the folder), no part that starts with ``.`` (``.env``, ``.git``,
  ``.ssh``), and only the kinds a page loads (``ASSETS``). A file whose
  folder is the home folder, or above it, gets no assets: only itself.
* Every answer carries the page's own policy (``_policy``): the sandbox
  (an opaque origin, whatever frames it or if it is opened on its own),
  loads only from its own key's folder (plus the scripts and images from
  ``https:`` the app's viewer allows, ``FilePreview.tsx`` ``HTML_IFRAME_
  CSP``), no forms, no frames of others, framed only by the dashboard. With
  the server's refusal of any request another page makes (``server/
  http.py``), the page cannot reach ``/api/`` with the window's
  credentials, read a file outside its folder, or move the dashboard (the
  sandbox has no ``allow-top-navigation`` or ``allow-popups``).

``GET /api/plugin/html?project=&path=`` (or ``?path=<absolute>`` for an
artifact in no project): ``{"frame": address | None, "needs": None |
{"kind": "dev-server" | "server", "script": src}}``. ``needs`` says the
page's script cannot run from its file: a module the browser cannot run
(``.ts``, ``.tsx``, ``.jsx``, ``.vue``, ``.svelte``, Vite's ``/@…``), or one
at the root of a server (``/src/main.js``, a built ``/assets/…``). The viewer
then says so over the frame and offers the source and the browser.

``POST /api/plugin/html/open {project?, path}``: the file opened in the
person's browser (the system's app for HTML files), for the same files the
viewer reads.
"""

from __future__ import annotations

import os
import secrets
import threading
from collections import OrderedDict
from urllib.parse import quote, unquote

from orbital_plugin.core import hostos
from orbital_plugin.server import HTTPError, Response

PREFIX = "/frame/"
KEEP = 256

# What a page loads, by its extension.
ASSETS = {
    ".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".csv": "text/csv; charset=utf-8", ".map": "application/json; charset=utf-8",
    ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif", ".ico": "image/x-icon",
    ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
    ".mp4": "video/mp4", ".webm": "video/webm", ".mp3": "audio/mpeg", ".wav": "audio/wav",
    ".ogg": "audio/ogg", ".wasm": "application/wasm",
}
HTML = (".html", ".htm")

def needs(html: str) -> dict | None:
    """Whether the page's script cannot run from its file (module
    docstring); the first such script (``core/artifacts.py`` ``page_needs``,
    which also keeps such a page a command wrote off the artifacts)."""
    from orbital_plugin.core.artifacts import page_needs
    return page_needs(html)


def _inside(target: str, root: str) -> bool:
    return target == root or target.startswith(root.rstrip(os.sep) + os.sep)


class Frames:
    """The keys given out this run: one per HTML file, the newest ``KEEP``."""

    def __init__(self, keep: int = KEEP):
        self.keep = keep
        self._lock = threading.Lock()
        self._by_key: OrderedDict[str, tuple[str, str]] = OrderedDict()
        self._by_file: dict[str, str] = {}

    def address(self, path: str) -> str:
        real = os.path.realpath(path)
        with self._lock:
            key = self._by_file.get(real)
            if key is None:
                key = secrets.token_urlsafe(18)
                self._by_file[real] = key
                self._by_key[key] = (os.path.dirname(real), os.path.basename(real))
                while len(self._by_key) > self.keep:
                    old, (folder, name) = self._by_key.popitem(last=False)
                    self._by_file.pop(os.path.join(folder, name), None)
            else:
                self._by_key.move_to_end(key)
        return f"{PREFIX}{key}/{quote(os.path.basename(real))}"

    def resolve(self, path: str) -> tuple[str, str, str]:
        """``(key, file, content type)`` for a request under ``/frame/``, or
        404 (module docstring)."""
        rest = path[len(PREFIX):]
        key, _, sub = rest.partition("/")
        with self._lock:
            got = self._by_key.get(key)
        if got is None or not sub:
            raise HTTPError(404, "not found")
        root, entry = got
        parts = [unquote(p) for p in sub.split("/")]
        if any(not p or p.startswith(".") or "\\" in p or "\x00" in p for p in parts):
            raise HTTPError(404, "not found")
        rel = "/".join(parts)
        if rel != entry and _too_wide(root):
            raise HTTPError(404, "not found")
        target = os.path.realpath(os.path.join(root, *parts))
        if not _inside(target, root) or target == root or not os.path.isfile(target):
            raise HTTPError(404, "not found")
        inner = os.path.relpath(target, root).split(os.sep)
        if any(p.startswith(".") for p in inner):
            raise HTTPError(404, "not found")
        ctype = ASSETS.get(os.path.splitext(target)[1].lower())
        if ctype is None:
            raise HTTPError(404, "not found")
        return key, target, ctype


def _too_wide(root: str) -> bool:
    """A file right in the home folder, or above it: its folder's tree is
    everything the person has, so it gets no assets."""
    home = os.path.realpath(os.path.expanduser("~"))
    return root == os.sep or _inside(home, root)


def _policy(origin_host: str, key: str) -> str:
    own = f"http://{origin_host}{PREFIX}{key}/"
    return ("sandbox allow-scripts; default-src 'none'; "
            f"script-src {own} 'unsafe-inline' https:; style-src {own} 'unsafe-inline'; "
            f"img-src {own} data: blob: https:; font-src {own} data:; media-src {own} data: blob:; "
            f"connect-src {own}; frame-src {own}; base-uri {own}; form-action 'none'; "
            "frame-ancestors " + " ".join(f"http://{h}" for h in _hosts(origin_host)))


def _hosts(origin_host: str) -> list[str]:
    port = origin_host.rsplit(":", 1)[-1]
    return [f"127.0.0.1:{port}", f"localhost:{port}"]


def register(server, dash, feed) -> Frames:
    """The routes above. ``feed`` is ``dashboard.feed.Feed`` (its
    ``listed``: an artifact in no project)."""
    from orbital_plugin.dashboard import files, project
    frames = Frames()

    def _artifact(req_project: str | None, path) -> str | None:
        """The absolute path when it is a listed artifact on disk, else None."""
        if not isinstance(path, str) or not path:
            raise HTTPError(422, "path is required")
        if req_project:
            got = project.artifact(dash, req_project, path)
            return got["path"] if got.get("is_artifact") and got.get("exists") else None
        feed.listed(path)
        return path if os.path.isfile(path) else None

    def _readable(req_project: str | None, path) -> str:
        """The file the viewer reads for this request (its own rules), or an
        error: by its real path, which is HTML too. The system opens a link
        by what it points to, so ``page.html`` linking to a ``.command``
        would open Terminal and run it."""
        if req_project and isinstance(path, str) and not os.path.isabs(path):
            _ws, target = files.resolve_path(dash, req_project, path)
        else:
            target = _artifact(req_project, path)
            if target is None:
                raise HTTPError(404, "File not found")
        real = os.path.realpath(target)
        if not os.path.isfile(real):
            raise HTTPError(404, "File not found")
        if any(os.path.splitext(p)[1].lower() not in HTML for p in (target, real)):
            raise HTTPError(415, "not an HTML file")
        return real

    @server.route("GET", "/api/plugin/html")
    def html_info(req):
        pid, path = req.arg("project") or None, req.arg("path")
        target = _readable(pid, path)
        try:
            text = files.read_text_capped(target)
        except (UnicodeDecodeError, ValueError, OSError):
            text = ""
        listed = _artifact(pid, path) if pid else target
        return {"path": path, "frame": frames.address(listed) if listed else None, "needs": needs(text)}

    @server.route("POST", "/api/plugin/html/open")
    def html_open(req):
        body = req.json()
        pid = body.get("project") if isinstance(body.get("project"), str) else None
        target = _readable(pid or None, body.get("path"))
        try:
            hostos.current().open_link("file://" + quote(target))
        except hostos.NotBuiltForPlatform:
            raise HTTPError(501, "Opening a file in the browser is not supported on this platform")
        except hostos.AppDidNotOpen as e:
            raise HTTPError(500, str(e) or "the browser did not open")
        return {"opened": True, "path": body.get("path")}

    def serve(req):
        key, target, ctype = frames.resolve(req.path)
        host = req.headers.get("Host") or ""
        return Response(200, file=target, content_type=ctype, headers={
            "Content-Security-Policy": _policy(host, key),
            "Access-Control-Allow-Origin": "*",
            "Cross-Origin-Resource-Policy": "cross-origin",
            "Cache-Control": "no-store",
        })

    server.add_open(PREFIX, serve)
    return frames
