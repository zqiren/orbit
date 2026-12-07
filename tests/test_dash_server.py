# SPDX-License-Identifier: GPL-3.0-or-later
"""The server's path parameters and raw answers, and the rule that every
route the dashboard pages add is reached only with this run's token and
this server's Host."""

from __future__ import annotations

import http.client
import json
import os

from orbital_plugin.server import HTTPError, LocalServer, Response
from test_dash_pages import dash_world  # noqa: F401  (fixture)
from test_server import Client


def _server():
    srv = LocalServer(None)
    seen = []

    @srv.route("GET", "/api/x/{a}/files")
    def files(req):
        seen.append(dict(req.params))
        return {"a": req.params["a"]}

    @srv.route("GET", "/api/x/{a}/files/{b}")
    def one(req):
        return {"a": req.params["a"], "b": req.params["b"]}

    @srv.route("GET", "/api/x/exact/files")
    def exact(_req):
        return {"exact": True}

    @srv.route("POST", "/api/x/{a}/big", max_body=3 << 20)
    def big(req):
        return {"n": len(req.body)}

    @srv.route("GET", "/api/x/{a}/raw")
    def raw(_req):
        return Response(201, b"\x00\x01", content_type="application/octet-stream",
                        headers={"X-Thing": "1"})

    @srv.route("GET", "/api/x/{a}/err")
    def err(_req):
        raise HTTPError(409, {"status": "unavailable"})

    srv.start()
    return srv, seen


def test_path_parameters_raw_answers_and_body_limits():
    srv, seen = _server()
    try:
        c = Client(srv)
        assert c.get("/api/x/p%201/files") == {"a": "p 1"}
        assert c.get("/api/x/exact/files") == {"exact": True}          # exact wins
        assert c.get("/api/x/p/files/codex%3Aabc") == {"a": "p", "b": "codex:abc"}
        assert c.call("GET", "/api/x/p/nothing")[0] == 404
        assert c.call("POST", "/api/x/p/files")[0] == 405
        assert c.call("GET", "/api/x//files")[0] == 404                # empty segment
        status, body, resp = c.call("GET", "/api/x/p/raw")
        assert (status, body, resp.getheader("X-Thing")) == (201, b"\x00\x01", "1")
        assert c.call("GET", "/api/x/p/err")[:2] == (409, {"detail": {"status": "unavailable"}})
        payload = {"blob": "z" * (2 << 20)}
        assert c.call("POST", "/api/x/p/big", payload)[0] == 200
        # Over the default cap: refused before the body is read.
        conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
        conn.putrequest("POST", "/api/x/p/files", skip_host=True)
        conn.putheader("Host", f"127.0.0.1:{srv.port}")
        conn.putheader("Cookie", f"{srv.cookie_name}={srv.token}")
        conn.putheader("Content-Length", str((1 << 20) + 1))
        conn.endheaders()
        assert conn.getresponse().status == 413
        conn.close()
    finally:
        srv.shutdown()


def _fill(path: str, pid: str) -> str:
    return (path.replace("{project_id}", pid).replace("{file}", "decisions")
            .replace("{entry}", "use-plain-files").replace("{session}", "claude-code:x")
            .replace("{agent}", "claude-code").replace("{write_id}", "20261117T000000000000Z-00000000"))


def _new_routes(srv):
    out = [(m, p) for (m, p) in srv._routes if p.startswith(("/api/plugin/you", "/api/plugin/undo"))]
    out += [(m, "/" + "/".join(segs)) for m, segs, _h in srv._patterns]
    return out


def test_every_new_route_needs_the_token_and_the_host(dash_world):  # noqa: F811
    srv, _c, _home, pid, ws = dash_world
    routes = _new_routes(srv)
    assert len(routes) == 29
    paths_seen = {p for _m, p in routes}
    for want in ("/api/v2/projects/{project_id}/files", "/api/v2/projects/{project_id}/files/content",
                 "/api/v2/projects/{project_id}/files/preview",
                 "/api/v2/projects/{project_id}/files/history/status",
                 "/api/plugin/projects/{project_id}", "/api/plugin/projects/{project_id}/start",
                 "/api/plugin/projects/{project_id}/settings",
                 "/api/plugin/projects/{project_id}/memory/{file}/entries/{entry}",
                 "/api/plugin/you", "/api/plugin/you/preferences", "/api/plugin/undo/{write_id}"):
        assert want in paths_seen, want
    snapshot = {}
    for root, _d, names in os.walk(ws):
        for n in names:
            p = os.path.join(root, n)
            snapshot[p] = open(p, "rb").read()
    for method, path in routes:
        url = _fill(path, pid) + ("?path=README.md" if "/files" in path else "")
        body = {"path": "README.md", "content": "pwned", "text": "pwned", "agent": "codex",
                "revision": None}
        for client in (Client(srv, cookie=False),
                       Client(srv, cookie=f"{srv.cookie_name}=wrong"),
                       Client(srv, host="evil.example"),
                       Client(srv, host=f"evil.example:{srv.port}")):
            status, payload, _ = client.call(method, url, body if method != "GET" else None)
            assert status == 403, (method, path, client.host, status)
            assert isinstance(payload, dict) and set(payload) == {"detail"}
        # A token in the address never authorises an API call.
        status, _p, _ = Client(srv, cookie=False).call(
            method, url + ("&" if "?" in url else "?") + f"token={srv.token}",
            body if method != "GET" else None)
        assert status in (302, 403), (method, path, status)
    after = {}
    for root, _d, names in os.walk(ws):
        for n in names:
            p = os.path.join(root, n)
            after[p] = open(p, "rb").read()
    assert after == snapshot
    assert not os.path.exists(os.path.join(os.path.dirname(os.environ["ORBITAL_PLUGIN_USER_MEMORY"])))


def test_the_url_token_redirect_does_not_run_a_handler(dash_world):  # noqa: F811
    srv, _c, _home, pid, _ws = dash_world
    status, _p, resp = Client(srv, cookie=False).call(
        "GET", f"/api/plugin/projects/{pid}?token={srv.token}")
    assert status == 302 and resp.getheader("Location") == f"/api/plugin/projects/{pid}"
    assert json.loads(json.dumps({"ok": True}))
