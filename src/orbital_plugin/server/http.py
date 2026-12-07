# SPDX-License-Identifier: GPL-3.0-or-later
"""A small HTTP server on the standard library, for one page on this
machine.

* Binds ``127.0.0.1`` only, on a free port.
* **Every** request, pages and API alike, must name this server as its
  ``Host`` (``127.0.0.1:<port>`` or ``localhost:<port>``), which defeats DNS
  rebinding, and must carry this run's token.
* The token arrives once, in the URL the command opens
  (``/?token=…``). That first load sets it as an HttpOnly, SameSite=Strict
  cookie and redirects to the same page without it; the app's components
  make plain same-origin ``fetch`` calls, which then carry the cookie.

* A request another page made is refused, cookie or not: an ``Origin``
  that is not this server's (a sandboxed frame's is ``null``), or a
  ``Sec-Fetch-Site`` of ``cross-site`` or ``same-site`` (a page on another
  port of this machine is same-site, and cookies do not keep to a port),
  except a top-level navigation (a link the person followed, which can
  read nothing). So a page shown in the file viewer can never reach the
  API with the window's credentials, whatever a browser does with the
  cookie.
* A route added with ``add_open(prefix, handler)`` takes every GET under
  that prefix with no cookie and from any origin (the Host check still
  holds): the file viewer's frames (``dashboard/html.py``), which are
  their own key.

Routes are ``(method, path)`` pairs registered by the packages that own
them. A path is exact, or has ``{name}`` segments that match one path
segment each (``/api/v2/projects/{project_id}/files``); the decoded values
arrive in ``Request.params``. Exact paths win over patterns. Every route,
exact or not, is reached only after the Host and token checks.

A handler returns a JSON-ready object (sent as 200), a ``(status, object)``
pair, a :class:`Response` (raw bytes, a file, or JSON with extra headers),
or raises :class:`HTTPError`; the error body is ``{"detail": …}``, the shape
the app's ``api()`` helper reads (``detail`` may be any JSON value, as the
app's own routes send), and ``kind`` beside it when the error names one: a
word a page chooses its own words by (the start routes' refusals).

A request body is capped at ``MAX_BODY_BYTES`` unless its route asks for
more (``add(..., max_body=n)``).
"""

from __future__ import annotations

import hmac
import json
import logging
import mimetypes
import os
import secrets
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 1 << 20
_FILE_CHUNK = 1 << 16

# The same policy for every page: nothing loads from anywhere but here. The
# inline theme stamp in index.html (the app's own) needs 'unsafe-inline'. The
# file viewer's PDF engine compiles its image decoders from WebAssembly files
# served here (/pdfjs-<version>/wasm/), which needs 'wasm-unsafe-eval' (it
# allows WebAssembly only, not eval); without it pdf.js falls back to slower
# JavaScript decoders and logs a refusal.
_CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; connect-src 'self'; font-src 'self'; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
# The same policy for a file's raw bytes (the files route's download): a
# page there (an agent's HTML or SVG) runs in an opaque origin, as in a
# sandboxed frame, never as this server's own page with its cookie.
SANDBOXED_CSP = "sandbox; " + _CSP

_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
          ".svg": "image/svg+xml", ".woff2": "font/woff2", ".json": "application/json",
          ".html": "text/html", ".png": "image/png", ".ico": "image/x-icon",
          ".map": "application/json"}


class HTTPError(Exception):
    def __init__(self, status: int, detail, *, kind: str | None = None):
        super().__init__(detail if isinstance(detail, str) else json.dumps(detail))
        self.status = status
        self.detail = detail
        self.kind = kind


class Response:
    """An answer that is not plain JSON: raw ``body`` bytes, or the file at
    ``file`` streamed (``length`` bytes from its start), with
    ``content_type`` and extra ``headers``. ``Response.json`` is JSON with
    extra headers. ``status`` 304 sends no body."""

    def __init__(self, status: int = 200, body: bytes = b"", *, content_type: str | None = None,
                 headers: dict[str, str] | None = None, file: str | None = None,
                 length: int | None = None):
        self.status = status
        self.body = body
        self.content_type = content_type
        self.headers = dict(headers or {})
        self.file = file
        self.length = length

    @classmethod
    def json(cls, payload, status: int = 200, headers: dict[str, str] | None = None) -> "Response":
        return cls(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   content_type="application/json; charset=utf-8", headers=headers)


class Request:
    def __init__(self, method: str, path: str, query: dict[str, list[str]],
                 headers, body: bytes, params: dict[str, str] | None = None):
        self.method = method
        self.path = path
        self.query = query
        self.headers = headers
        self.body = body
        self.params = params or {}

    def arg(self, name: str, default: str | None = None) -> str | None:
        values = self.query.get(name)
        return values[0] if values else default

    def json(self) -> dict:
        if not self.body:
            return {}
        try:
            data = json.loads(self.body)
        except ValueError:
            raise HTTPError(400, "the body is not JSON")
        if not isinstance(data, dict):
            raise HTTPError(400, "the body is not a JSON object")
        return data


class LocalServer:
    """One server per run. ``start()`` serves in a background thread;
    ``serve_forever()`` serves on the calling thread."""

    COOKIE_PREFIX = "orbital_plugin_"

    def __init__(self, static_dir: str | None, *, port: int = 0, token: str | None = None):
        self.static_dir = os.path.realpath(static_dir) if static_dir else None
        self.token = token or secrets.token_urlsafe(32)
        self._routes: dict[tuple[str, str], object] = {}
        # (method, path segments, handler), in the order added.
        self._patterns: list[tuple[str, tuple[str, ...], object]] = []
        self._limits: dict[tuple[str, str], int] = {}
        # (prefix, handler): GET under the prefix, no cookie, any origin.
        self._open: list[tuple[str, object]] = []
        # Called with no arguments each time the pages are opened (a token in
        # the address is redeemed): the front page's visit.
        self.on_open: list = []
        self._thread: threading.Thread | None = None
        self.httpd = _Server(("127.0.0.1", port), _Handler)
        self.httpd.app = self
        self.port = self.httpd.server_address[1]
        self.cookie_name = f"{self.COOKIE_PREFIX}{self.port}"
        self.allowed_hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    # -- routes ----------------------------------------------------------

    def add(self, method: str, path: str, handler, *, max_body: int | None = None) -> None:
        method = method.upper()
        if "{" in path:
            segs = tuple(path.strip("/").split("/"))
            self._patterns = [p for p in self._patterns if not (p[0] == method and p[1] == segs)]
            self._patterns.append((method, segs, handler))
        else:
            self._routes[(method, path)] = handler
        if max_body is not None:
            self._limits[(method, path)] = max_body

    def add_open(self, prefix: str, handler) -> None:
        """GET and HEAD under ``prefix`` (it ends with ``/``) reach
        ``handler`` with no cookie and from any origin; the handler is its
        own authority (a key in the path)."""
        if not prefix.startswith("/") or not prefix.endswith("/") or prefix.startswith("/api/"):
            raise ValueError("an open prefix is /<name>/, outside /api/")
        self._open = [o for o in self._open if o[0] != prefix] + [(prefix, handler)]

    def open_handler(self, path: str):
        return next((h for p, h in self._open if path.startswith(p)), None)

    def foreign(self, headers, method: str) -> bool:
        """Whether another page made this request (module docstring)."""
        origin = headers.get("Origin")
        if origin is not None and origin not in {f"http://{h}" for h in self.allowed_hosts}:
            return True
        site = (headers.get("Sec-Fetch-Site") or "").lower()
        if site in ("cross-site", "same-site"):
            navigation = (method in ("GET", "HEAD") and (headers.get("Sec-Fetch-Mode") or "") == "navigate"
                          and (headers.get("Sec-Fetch-Dest") or "") == "document")
            return not navigation
        return False

    def route(self, method: str, path: str, *, max_body: int | None = None):
        def deco(fn):
            self.add(method, path, fn, max_body=max_body)
            return fn
        return deco

    @staticmethod
    def _match(segs: tuple[str, ...], parts: list[str]) -> dict[str, str] | None:
        if len(segs) != len(parts):
            return None
        params: dict[str, str] = {}
        for seg, part in zip(segs, parts):
            if seg.startswith("{") and seg.endswith("}"):
                if not part:
                    return None
                params[seg[1:-1]] = unquote(part)
            elif seg != part:
                return None
        return params

    def resolve(self, method: str, path: str):
        """``(handler, params, route path)`` for a request, or None."""
        handler = self._routes.get((method, path))
        if handler is not None:
            return handler, {}, path
        parts = path.strip("/").split("/")
        for m, segs, h in self._patterns:
            if m != method:
                continue
            params = self._match(segs, parts)
            if params is not None:
                return h, params, "/" + "/".join(segs)
        return None

    def handler_for(self, method: str, path: str):
        hit = self.resolve(method, path)
        return hit[0] if hit else None

    def body_limit(self, method: str, path: str) -> int:
        hit = self.resolve("GET" if method == "HEAD" else method, path)
        if hit is None:
            return MAX_BODY_BYTES
        return self._limits.get((method, hit[2]), MAX_BODY_BYTES)

    def has_path(self, path: str) -> bool:
        if any(p == path for _m, p in self._routes):
            return True
        parts = path.strip("/").split("/")
        return any(self._match(segs, parts) is not None for _m, segs, _h in self._patterns)

    # -- addresses -------------------------------------------------------

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def url(self, path: str = "/") -> str:
        """The address to open: carries the token, once."""
        sep = "&" if "?" in path else "?"
        return f"{self.origin}{path}{sep}{urlencode({'token': self.token})}"

    def token_ok(self, value: str | None) -> bool:
        return bool(value) and hmac.compare_digest(value.encode(), self.token.encode())

    # -- lifecycle -------------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self.httpd.serve_forever, name="orbital-server",
                                        kwargs={"poll_interval": 0.2}, daemon=True)
        self._thread.start()

    def serve_forever(self) -> None:
        self.httpd.serve_forever(poll_interval=0.2)

    def shutdown(self) -> None:
        # shutdown() waits for serve_forever to return, so it may only be
        # called while the loop runs on another thread.
        if self._thread is not None:
            self.httpd.shutdown()
            self._thread.join(timeout=5)
        self.httpd.server_close()


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    app: LocalServer

    def handle_error(self, request, client_address):
        # A client that went away before its answer (a window closed while
        # it waited for the host's next message) is not an error.
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    protocol_version = "HTTP/1.1"
    server_version = "orbital-plugin"
    sys_version = ""

    def log_message(self, format, *args):  # noqa: A002 - the stdlib's name
        logger.debug("%s - %s", self.address_string(), format % args)

    # -- dispatch --------------------------------------------------------

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("HEAD")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _cookie_token(self) -> str | None:
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            name, _, value = part.strip().partition("=")
            if name == self.server.app.cookie_name:
                return value
        return None

    def _dispatch(self, method: str) -> None:
        app = self.server.app
        split = urlsplit(self.path)
        path = split.path or "/"
        query = parse_qs(split.query, keep_blank_values=True)
        # Read the body first so a refused request still leaves the
        # connection in a clean state.
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > app.body_limit(method, path):
            self._send_json(413, {"detail": "body too large"}, close=True)
            return
        body = self.rfile.read(length) if length else b""

        if (self.headers.get("Host") or "") not in app.allowed_hosts:
            self._send_json(403, {"detail": "wrong host"})
            return
        if method in ("GET", "HEAD"):
            keyed = app.open_handler(path)
            if keyed is not None:
                self._run(keyed, Request(method, path, query, self.headers, body), head=method == "HEAD")
                return
        if app.foreign(self.headers, method):
            self._send_json(403, {"detail": "not from this page"})
            return
        url_token = (query.get("token") or [None])[0]
        if url_token is not None and method in ("GET", "HEAD") and app.token_ok(url_token):
            # First load: keep the token as a cookie, and drop it from the
            # address so it is not left in history or a copied link.
            rest = {k: v for k, v in query.items() if k != "token"}
            target = path + (f"?{urlencode(rest, doseq=True)}" if rest else "")
            for fn in list(app.on_open):
                try:
                    fn()
                except Exception:
                    traceback.print_exc(file=sys.stderr)
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Set-Cookie", f"{app.cookie_name}={app.token}; Path=/; HttpOnly; "
                                           "SameSite=Strict")
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        if not app.token_ok(self._cookie_token()):
            self._send_json(403, {"detail": "this page was not opened by orbit"})
            return

        hit = app.resolve("GET" if method == "HEAD" else method, path)
        if hit is not None:
            handler, params, _route = hit
            self._run(handler, Request(method, path, query, self.headers, body, params),
                      head=method == "HEAD")
            return
        if path.startswith("/api/"):
            if app.has_path(path):
                self._send_json(405, {"detail": "method not allowed"})
            else:
                self._send_json(404, {"detail": "not found"})
            return
        if method not in ("GET", "HEAD"):
            self._send_json(405, {"detail": "method not allowed"})
            return
        self._static(path, head=method == "HEAD")

    def _run(self, handler, request: Request, *, head: bool) -> None:
        try:
            out = handler(request)
        except HTTPError as e:
            self._send_json(e.status, {"detail": e.detail, **({"kind": e.kind} if e.kind else {})})
            return
        except Exception:
            traceback.print_exc(file=sys.stderr)
            self._send_json(500, {"detail": "internal error"})
            return
        if isinstance(out, Response):
            self._send_response(out, head=head)
            return
        status, payload = out if isinstance(out, tuple) else (200, out)
        if status == 204:
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        self._send_json(status, payload, head=head)

    # -- answers ---------------------------------------------------------

    def _common_headers(self, own_csp: bool = False) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if not own_csp:
            # an answer with its own policy (a frame's) is not also held to the pages'
            self.send_header("Content-Security-Policy", _CSP)

    def _send_json(self, status: int, payload, *, head: bool = False, close: bool = False) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._common_headers()
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if not head:
            self.wfile.write(data)

    def _static(self, path: str, *, head: bool) -> None:
        root = self.server.app.static_dir
        if not root or not os.path.isfile(os.path.join(root, "index.html")):
            self._send_bytes(503, b"The pages are not built. Run: pnpm -C web install && "
                                  b"pnpm -C web build", "text/plain; charset=utf-8", head=head)
            return
        rel = path.lstrip("/")
        target = os.path.realpath(os.path.join(root, rel)) if rel else root
        inside = target == root or target.startswith(root + os.sep)
        if not inside:
            self._send_json(404, {"detail": "not found"})
            return
        if os.path.isdir(target) or (not os.path.exists(target) and "." not in
                                     os.path.basename(rel)):
            # A page of the single-page app (/, /setup): its index.
            target = os.path.join(root, "index.html")
        if not os.path.isfile(target):
            self._send_json(404, {"detail": "not found"})
            return
        ext = os.path.splitext(target)[1].lower()
        ctype = _TYPES.get(ext) or mimetypes.guess_type(target)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/json",):
            ctype += "; charset=utf-8"
        with open(target, "rb") as fh:
            data = fh.read()
        # Hashed build assets never change; the index always may.
        cache = ("public, max-age=31536000, immutable"
                 if "/assets/" in target.replace(os.sep, "/") else "no-store")
        self._send_bytes(200, data, ctype, head=head, cache=cache)

    def _send_response(self, out: Response, *, head: bool) -> None:
        if out.file is not None:
            try:
                fh = open(out.file, "rb")
            except OSError:
                self._send_json(404, {"detail": "File not found"})
                return
            with fh:
                length = out.length if out.length is not None else os.fstat(fh.fileno()).st_size
                self.send_response(out.status)
                self.send_header("Content-Type", out.content_type or "application/octet-stream")
                self.send_header("Content-Length", str(length))
                for k, v in out.headers.items():
                    self.send_header(k, v)
                if "Cache-Control" not in out.headers:
                    self.send_header("Cache-Control", "no-store")
                self._common_headers("Content-Security-Policy" in out.headers)
                self.end_headers()
                if head:
                    return
                left = length
                while left > 0:
                    chunk = fh.read(min(_FILE_CHUNK, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            return
        body = b"" if out.status == 304 else out.body
        self.send_response(out.status)
        if out.status != 304:
            self.send_header("Content-Type", out.content_type or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        for k, v in out.headers.items():
            self.send_header(k, v)
        if "Cache-Control" not in out.headers:
            self.send_header("Cache-Control", "no-store")
        self._common_headers("Content-Security-Policy" in out.headers)
        self.end_headers()
        if not head and body:
            self.wfile.write(body)

    def _send_bytes(self, status: int, data: bytes, ctype: str, *, head: bool,
                    cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self._common_headers()
        self.end_headers()
        if not head:
            self.wfile.write(data)
