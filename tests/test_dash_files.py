# SPDX-License-Identifier: GPL-3.0-or-later
"""The file viewer's addresses (the app's ``files_v2.py`` and ``history.py``
contract) on the plugin's server: every ``type`` of a file's content,
``if_revision``, save, download, document bytes with ETag and 304, reveal,
history as "unavailable", upload refused, and the path check."""

from __future__ import annotations

import base64
import os

import pytest

from orbital_plugin.core import hostos
from orbital_plugin.dashboard import files as files_mod
from test_dash_pages import PDF, PNG, dash_world  # noqa: F401  (fixture)


def _base(pid):
    return f"/api/v2/projects/{pid}/files"


def test_list_and_resolve(dash_world):  # noqa: F811
    _srv, c, _home, pid, _ws = dash_world
    root = c.get(_base(pid))
    assert root["path"] == ""
    names = {e["name"]: e for e in root["entries"]}
    assert names["src"] == {"name": "src", "type": "directory"}
    assert names["README.md"]["type"] == "file" and names["README.md"]["size"] > 0
    assert isinstance(names["README.md"]["modified_at"], float)
    assert [e["name"] for e in root["entries"]] == sorted(names)
    assert c.get(_base(pid) + "?path=src")["entries"] == [
        {"name": "app.py", "type": "file", "size": 12,
         "modified_at": c.get(_base(pid) + "?path=src")["entries"][0]["modified_at"]}]
    assert c.call("GET", _base(pid) + "?path=nope")[:2] == (404, {"detail": "Directory not found"})
    assert c.get(_base(pid) + "/resolve?path=app.py") == {"path": "app.py", "matches": ["src/app.py"]}
    assert c.get(_base(pid) + "/resolve?path=src/app.py") == {"path": "src/app.py",
                                                             "matches": ["src/app.py"]}
    assert c.get(_base(pid) + "/resolve?path=none.md")["matches"] == []
    assert c.call("GET", _base(pid) + "/resolve")[0] == 422


def test_every_content_type(dash_world):  # noqa: F811
    _srv, c, _home, pid, _ws = dash_world
    get = lambda p, q="": c.get(f"{_base(pid)}/content?path={p}{q}")  # noqa: E731
    text = get("README.md")
    assert text["type"] == "text" and text["content"] == "# Proj\n\nInvented.\n"
    assert text["truncated"] is False and set(text) == {"path", "content", "type", "size",
                                                        "revision", "truncated"}
    assert get("README.md", f"&if_revision={text['revision']}") == {
        "path": "README.md", "revision": text["revision"], "unchanged": True}
    html = get("page.html")
    assert html["type"] == "html" and html["mime"] == "text/html"
    img = get("img/logo.png")
    assert img["type"] == "image" and base64.b64decode(img["content"]) == PNG
    assert img["mime"] == "image/png"
    doc = get("docs/spec.pdf", "&document_preview=1")
    assert doc["type"] == "document" and doc["format"] == "pdf" and doc["content"] == ""
    assert doc["preview_url"] == (f"/api/v2/projects/{pid}/files/preview?path=docs/spec.pdf"
                                  f"&v={doc['revision']}")
    assert doc["download_url"] == f"/api/v2/projects/{pid}/files/download?path=docs/spec.pdf"
    assert "preview_unavailable" not in doc
    csv = get("data.csv", "&document_preview=1")
    assert csv["type"] == "document" and csv["format"] == "csv"
    assert get("data.csv")["type"] == "text"          # without the opt-in: the old shape
    binary = get("blob.bin")
    assert binary["type"] == "binary" and len(base64.b64decode(binary["content"])) == 1024
    assert binary["download_url"] == f"/api/v2/projects/{pid}/files/download?path=blob.bin"
    assert c.call("GET", f"{_base(pid)}/content?path=missing.md")[:2] == (404, {"detail": "File not found"})


def test_a_large_text_file_is_capped_by_bytes(dash_world):  # noqa: F811
    _srv, c, _home, pid, ws = dash_world
    with open(os.path.join(ws, "big.md"), "w", encoding="utf-8") as fh:
        fh.write("汉" * 200_000)                     # 600,000 bytes
    out = c.get(f"{_base(pid)}/content?path=big.md")
    assert out["truncated"] and len(out["content"].encode()) <= files_mod.MAX_PREVIEW_BYTES
    assert out["content"] == "汉" * (files_mod.MAX_PREVIEW_BYTES // 3)


def test_save_rules(dash_world):  # noqa: F811
    _srv, c, _home, pid, ws = dash_world
    url = f"{_base(pid)}/content"
    assert c.call("PUT", url, {"path": "new.md", "content": "x"})[:2] == (404, {"detail": "File not found"})
    assert c.call("PUT", url, {"path": "img/logo.png", "content": "x"})[:2] == (
        415, {"detail": "Not an editable text file"})
    big = "x" * (files_mod.MAX_UPLOAD_BYTES + 1)
    assert c.call("PUT", url, {"path": "notes.txt", "content": big})[:2] == (413, {"detail": "Content too large"})
    assert c.call("PUT", url, {"path": "notes.txt"})[0] == 422
    ok = "y" * files_mod.MAX_UPLOAD_BYTES              # a 10 MB body passes the server's cap
    assert c.call("PUT", url, {"path": "notes.txt", "content": ok})[0] == 200
    assert os.path.getsize(os.path.join(ws, "notes.txt")) == files_mod.MAX_UPLOAD_BYTES


def test_download_and_document_bytes(dash_world):  # noqa: F811
    _srv, c, _home, pid, _ws = dash_world
    status, body, resp = c.call("GET", f"{_base(pid)}/download?path=img/logo.png")
    assert status == 200 and body == PNG and resp.getheader("Content-Type") == "image/png"
    status, body, resp = c.call("GET", f"{_base(pid)}/preview?path=docs/spec.pdf")
    assert status == 200 and body == PDF
    assert resp.getheader("Content-Type") == "application/pdf"
    etag = resp.getheader("ETag")
    assert etag.startswith('"') and resp.getheader("Cache-Control") == "no-cache"
    assert resp.getheader("Content-Disposition") == 'inline; filename="spec.pdf"'
    status, body, resp = c.call("GET", f"{_base(pid)}/preview?path=docs/spec.pdf",
                                headers={"If-None-Match": etag})
    assert status == 304 and body == b"" and resp.getheader("ETag") == etag
    status, body, _ = c.call("GET", f"{_base(pid)}/preview?path=docs/spec.pdf",
                             headers={"X-Via-Relay": "true"})
    assert status == 200 and body["encoding"] == "base64" and base64.b64decode(body["content"]) == PDF
    assert c.call("GET", f"{_base(pid)}/preview?path=README.md")[:2] == (
        415, {"detail": "preview_unavailable: unsupported"})
    status, _b, resp = c.call("HEAD", f"{_base(pid)}/download?path=img/logo.png")
    assert status == 200 and resp.getheader("Content-Length") == str(len(PNG))


def test_reveal_runs_the_apps_command_and_never_leaves_the_folder(dash_world, monkeypatch):  # noqa: F811
    _srv, c, _home, pid, ws = dash_world
    calls = []
    mac = hostos.for_platform("darwin")
    monkeypatch.setattr(mac, "reveal", lambda t, root: calls.append((t, root)))
    monkeypatch.setattr(hostos, "_current", mac)
    assert c.call("POST", f"{_base(pid)}/reveal", {"path": "src/app.py"})[:2] == (
        200, {"revealed": True, "path": "src/app.py"})
    assert c.call("POST", f"{_base(pid)}/reveal", {})[1] == {"revealed": True, "path": ""}
    assert calls == [(os.path.join(ws, "src", "app.py"), False), (ws, True)]
    assert mac.reveal_argv("/w/a", False) == ["open", "-R", "/w/a"]
    assert mac.reveal_argv("/w", True) == ["open", "/w"]
    assert c.call("POST", f"{_base(pid)}/reveal", {"path": "../"})[0] == 400
    assert c.call("POST", f"{_base(pid)}/reveal", {"path": "gone"})[0] == 404
    assert c.call("POST", f"{_base(pid)}/reveal", {"path": ""}, headers={"X-Via-Relay": "true"})[0] == 403
    assert len(calls) == 2
    # A system with no file manager built (files_v2.py:634): 501, nothing run.
    monkeypatch.setattr(hostos, "_current", hostos.for_platform("linux"))
    assert c.call("POST", f"{_base(pid)}/reveal", {"path": "src/app.py"})[:2] == (
        501, {"detail": "Reveal not supported on this platform"})


def test_history_is_unavailable_the_way_the_viewer_hides(dash_world):  # noqa: F811
    _srv, c, _home, pid, _ws = dash_world
    h = f"{_base(pid)}/history"
    assert c.get(h + "/status") == {"status": "unavailable", "reason": "not_running",
                                    "has_changes": False, "store_bytes": 0, "tracked_files": 0,
                                    "skipped": {}}
    assert c.get(h + "?path=docs/x.docx") == {"path": "docs/x.docx", "status": "unavailable",
                                             "reason": "not_running", "whole_file_only": True,
                                             "versions": []}
    assert c.call("GET", h + "/view?path=README.md")[:2] == (
        409, {"detail": {"status": "unavailable", "reason": "not_running"}})
    assert c.get(h + "/turn?session_id=s&from_ts=2026-11-17T00:00:00Z") == {
        "status": "unavailable", "reason": "not_running", "session_id": "s", "files": [],
        "no_history": 0}
    assert c.call("POST", h + "/restore", {"items": []})[0] == 409
    assert c.call("POST", h + "/name", {"path": "a", "sha": "b"})[0] == 409
    assert c.call("GET", h + "?path=.")[0] == 400


def test_upload_is_not_offered(dash_world):  # noqa: F811
    _srv, c, _home, pid, ws = dash_world
    before = sorted(os.listdir(ws))
    status, body, _ = c.call("POST", f"{_base(pid)}/upload?path=/uploads/", {"x": 1})
    assert status == 403 and sorted(os.listdir(ws)) == before


@pytest.mark.parametrize("path", ["../outside.txt", "..", "/etc/hosts", "src/../../outside.txt",
                                  "link-out/secret.txt", "../proj-evil/secret.txt", "out-link"])
def test_no_request_leaves_the_project_folder(dash_world, tmp_path, path):  # noqa: F811
    _srv, c, _home, pid, ws = dash_world
    outside = os.path.join(os.path.dirname(ws), "outside.txt")
    with open(outside, "w") as fh:
        fh.write("outside\n")
    evil = os.path.join(os.path.dirname(ws), "proj-evil")
    os.makedirs(evil, exist_ok=True)
    with open(os.path.join(evil, "secret.txt"), "w") as fh:
        fh.write("secret\n")
    if not os.path.lexists(os.path.join(ws, "link-out")):
        os.symlink(evil, os.path.join(ws, "link-out"))
        os.symlink(outside, os.path.join(ws, "out-link"))
    q = f"path={path}"
    for method, url, body in (
        ("GET", f"{_base(pid)}?{q}", None),
        ("GET", f"{_base(pid)}/resolve?{q}", None),
        ("GET", f"{_base(pid)}/content?{q}", None),
        ("GET", f"{_base(pid)}/download?{q}", None),
        ("GET", f"{_base(pid)}/preview?{q}", None),
        ("PUT", f"{_base(pid)}/content", {"path": path, "content": "pwned"}),
        ("POST", f"{_base(pid)}/reveal", {"path": path}),
    ):
        status, payload, _ = c.call(method, url, body)
        assert status == 400 and payload == {"detail": "Path outside workspace"}, (method, url, status)
    assert open(outside).read() == "outside\n"
    assert open(os.path.join(evil, "secret.txt")).read() == "secret\n"
