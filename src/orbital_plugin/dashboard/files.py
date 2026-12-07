# SPDX-License-Identifier: GPL-3.0-or-later
"""The addresses the Orbital app's file viewer calls
(``web/src/components/FileExplorer.tsx``, ``FilePreview.tsx``,
``hooks/useFiles.ts``, ``hooks/useFileHistory.ts``,
``hooks/useWorkspaceUpload.ts``), answered with the app's shapes.

A rewrite of the app's ``agent_os/api/routes/files_v2.py`` and
``history.py`` at ``cab6dc5`` (they import FastAPI); the line numbers named
below are those files'. Kept exactly: the path check (realpath on both
sides, a trailing separator, so ``..``, absolute paths, symlinks pointing out
and sibling prefixes never leave the project folder), the size limits, the
envelopes, the error statuses and their ``detail`` words.

Departures, each because the plugin has no daemon behind it:

* ``POST files/upload`` is refused (403): the dashboard offers no upload.
* A slides, Numbers or Pages file (``core/artifacts.py`` ``DOCUMENTS`` with
  no previewer) is always the viewer's file card, never read as text.
* File history is "unavailable", the app's own answer when its file history
  is not running (``history.py`` ``_status``), which the viewer hides
  (``historyVisible``: nothing shows without ``has_changes``).
* ``PUT files/content`` keeps the previous version (``core/memory``'s
  backups) and names the change in an ``X-Orbital-Undo`` header, so the page
  can offer Undo; the body is the app's ``{path, size}``. The app records the
  save in its file history; there is none here.
"""

from __future__ import annotations

import base64
import mimetypes
import os
import subprocess
from urllib.parse import quote

from orbital_plugin.core import artifacts, hostos, memory
from orbital_plugin.server import HTTPError, Response
from orbital_plugin.server.http import SANDBOXED_CSP

# files_v2.py:51-55
MAX_PREVIEW_BYTES = 512_000  # 500KB
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10MB
MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024  # 50MB

# files_v2.py:62-69
DOCUMENT_FORMATS = {
    ".pdf": ("pdf", "application/pdf"),
    ".doc": ("doc", "application/msword"),
    ".docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ".xls": ("xls", "application/vnd.ms-excel"),
    ".csv": ("csv", "text/csv"),
}
# files_v2.py:71
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}
# files_v2.py:77
HTML_EXTENSIONS = {".html", ".htm"}
# files_v2.py:153-158
_RESOLVE_SKIP_DIRS = {"node_modules", "__pycache__", "venv", "dist", "build"}
MAX_RESOLVE_MATCHES = 20
MAX_RESOLVE_SCAN = 50_000
# history/rules.py:40
OFFICE_EXTENSIONS = frozenset({".docx", ".xlsx", ".pptx"})

# The JSON body of a save carries up to MAX_UPLOAD_BYTES of content, escaped.
SAVE_BODY_BYTES = 2 * MAX_UPLOAD_BYTES + (1 << 16)


def _missing(name: str, where: str = "query"):
    # FastAPI's answer for a required parameter that is not there.
    raise HTTPError(422, [{"type": "missing", "loc": [where, name], "msg": "Field required",
                           "input": None}])


def _bool(value: str | None) -> bool:
    # FastAPI's bool query parsing.
    if value is None:
        return False
    v = value.strip().lower()
    if v in ("1", "true", "on", "yes", "t", "y"):
        return True
    if v in ("0", "false", "off", "no", "f", "n"):
        return False
    raise HTTPError(422, [{"type": "bool_parsing", "loc": ["query", "document_preview"],
                           "msg": "Input should be a valid boolean", "input": value}])


def resolve_path(dash, project_id: str, path: str) -> tuple[str, str]:
    """files_v2.py:89-115 ``_resolve_path``."""
    try:
        project = dash.project(project_id)
    except HTTPError:
        raise HTTPError(404, "Project not found")
    workspace = project["workspace"]
    target = os.path.normpath(os.path.join(workspace, path))
    real_ws = os.path.realpath(workspace)
    real_target = os.path.realpath(target)
    if real_target != real_ws and not real_target.startswith(real_ws + os.sep):
        raise HTTPError(400, "Path outside workspace")
    return workspace, target


def read_text_capped(target: str) -> str:
    """files_v2.py:218-243 ``_read_text_capped``."""
    with open(target, "rb") as f:
        data = f.read(MAX_PREVIEW_BYTES)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        cut_by_cap = len(data) == MAX_PREVIEW_BYTES
        incomplete_tail = (
            e.end == len(data)
            and len(data) - e.start <= 3
            and e.reason == "unexpected end of data"
        )
        if not (cut_by_cap and incomplete_tail):
            raise
        text = data[: e.start].decode("utf-8")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def etag_matches(if_none_match: str | None, etag: str) -> bool:
    """files_v2.py:560-565 ``_etag_matches``."""
    if not if_none_match:
        return False
    if if_none_match.strip() == "*":
        return True
    return etag in {tag.strip().removeprefix("W/") for tag in if_none_match.split(",")}


def _media(target: str) -> str:
    return mimetypes.guess_type(target)[0] or "application/octet-stream"


def _with_charset(ctype: str) -> str:
    # Starlette's FileResponse adds the charset to a text/* type.
    return ctype + "; charset=utf-8" if ctype.startswith("text/") and "charset" not in ctype else ctype


def _content_disposition(name: str) -> str:
    # Starlette's FileResponse(filename=..., content_disposition_type="inline").
    quoted = quote(name)
    if quoted != name:
        return f"inline; filename*=utf-8''{quoted}"
    return f'inline; filename="{name}"'


def content_of(target: str, path: str, *, size: int, revision: str, document_preview: bool,
               preview_url: str, download_url: str | None,
               binary_download_url: str | None) -> dict:
    """files_v2.py:246-379 after the revision check: the viewer's
    ``FileContent`` of one file, the addresses its bytes are read from
    given (``files/content`` names the project's; ``dashboard/feed.py`` an
    artifact's in no project, which has no download address)."""
    ext = os.path.splitext(target)[1].lower()
    mime_type = _media(target)
    document = DOCUMENT_FORMATS.get(ext) if document_preview else None
    if document is not None:
        doc_format, doc_mime = document
        envelope = {
            "path": path, "type": "document", "format": doc_format, "mime": doc_mime,
            "size": size, "revision": revision, "content": "", "truncated": False,
            "preview_url": preview_url,
        }
        if download_url is not None:
            envelope["download_url"] = download_url
        if size > MAX_DOWNLOAD_BYTES:
            envelope["preview_unavailable"] = "too_large"
        return envelope
    if ext in IMAGE_EXTENSIONS:
        try:
            with open(target, "rb") as f:
                data = f.read()
            content_b64 = base64.b64encode(data).decode("ascii")
        except OSError as e:
            raise HTTPError(400, f"Cannot read file: {e}")
        return {"path": path, "content": content_b64, "type": "image", "mime": mime_type,
                "size": size, "revision": revision}
    if ext in HTML_EXTENSIONS:
        try:
            content = read_text_capped(target)
        except (UnicodeDecodeError, ValueError, OSError) as e:
            raise HTTPError(400, f"Cannot read file: {e}")
        return {"path": path, "content": content, "type": "html", "mime": "text/html",
                "size": size, "revision": revision, "truncated": size > MAX_PREVIEW_BYTES}
    try:
        if ext in artifacts.DOCUMENTS:
            # a deck, Numbers or Pages file has no previewer: the file's card,
            # never its bytes read as text (a small one can decode)
            raise ValueError(ext)
        content = read_text_capped(target)
        return {"path": path, "content": content, "type": "text", "size": size,
                "revision": revision, "truncated": size > MAX_PREVIEW_BYTES}
    except (UnicodeDecodeError, ValueError):
        content_b64 = ""
        if size <= MAX_DOWNLOAD_BYTES:
            try:
                with open(target, "rb") as f:
                    content_b64 = base64.b64encode(f.read()).decode("ascii")
            except OSError:
                pass
        out = {"path": path, "type": "binary", "mime": mime_type, "size": size,
               "revision": revision, "content": content_b64}
        if binary_download_url is not None:
            out["download_url"] = binary_download_url
        return out
    except OSError as e:
        raise HTTPError(400, f"Cannot read file: {e}")


def preview_response(target: str, req) -> Response:
    """files_v2.py:568-631 after the path check: a document's bytes for the
    viewer's previewers (``files/preview``; ``dashboard/feed.py`` for an
    artifact in no project)."""
    document = DOCUMENT_FORMATS.get(os.path.splitext(target)[1].lower())
    if document is None:
        raise HTTPError(415, "preview_unavailable: unsupported")
    doc_format, doc_mime = document
    st = os.stat(target)
    if st.st_size > MAX_DOWNLOAD_BYTES:
        raise HTTPError(413, "preview_unavailable: too_large")
    if req.headers.get("x-via-relay") == "true":
        try:
            with open(target, "rb") as f:
                data = f.read(MAX_DOWNLOAD_BYTES + 1)
        except OSError as e:
            raise HTTPError(400, f"Cannot read file: {e}")
        if len(data) > MAX_DOWNLOAD_BYTES:
            raise HTTPError(413, "preview_unavailable: too_large")
        return {"path": req.arg("path"), "format": doc_format, "mime": doc_mime, "size": len(data),
                "encoding": "base64", "content": base64.b64encode(data).decode("ascii")}
    etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
    headers = {"ETag": etag, "Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"}
    if etag_matches(req.headers.get("if-none-match"), etag):
        return Response(304, headers=headers)
    headers["Content-Disposition"] = _content_disposition(os.path.basename(target))
    return Response(file=target, length=st.st_size, content_type=_with_charset(doc_mime),
                    headers=headers)


# --------------------------------------------------------------------------
# The routes
# --------------------------------------------------------------------------


def register(server, dash) -> None:
    base = "/api/v2/projects/{project_id}/files"

    @server.route("GET", base)
    def list_files(req):
        """files_v2.py:118-150."""
        path = req.arg("path", "")
        _ws, target = resolve_path(dash, req.params["project_id"], path)
        if not os.path.isdir(target):
            raise HTTPError(404, "Directory not found")
        entries = []
        for name in sorted(os.listdir(target)):
            full = os.path.join(target, name)
            if os.path.isdir(full):
                entries.append({"name": name, "type": "directory"})
            else:
                try:
                    st = os.stat(full)
                    entries.append({"name": name, "type": "file", "size": st.st_size,
                                    "modified_at": st.st_mtime})
                except OSError:
                    entries.append({"name": name, "type": "file", "size": 0})
        return {"path": path, "entries": entries}

    @server.route("GET", base + "/resolve")
    def resolve_file(req):
        """files_v2.py:161-215."""
        path = req.arg("path")
        if path is None:
            _missing("path")
        workspace, target = resolve_path(dash, req.params["project_id"], path)
        rel = path.replace("\\", "/")
        while rel.startswith("./"):
            rel = rel[2:]
        if os.path.isfile(target):
            rel_exact = os.path.relpath(target, workspace).replace(os.sep, "/")
            return {"path": path, "matches": [rel_exact]}
        suffix_parts = [p for p in rel.split("/") if p]
        if not suffix_parts:
            return {"path": path, "matches": []}
        basename = suffix_parts[-1]
        matches: list[str] = []
        scanned = 0
        capped = False
        for dirpath, dirnames, filenames in os.walk(workspace):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in _RESOLVE_SKIP_DIRS]
            for name in filenames:
                scanned += 1
                if scanned > MAX_RESOLVE_SCAN or len(matches) >= MAX_RESOLVE_MATCHES:
                    capped = True
                    break
                if name != basename:
                    continue
                rel_file = os.path.relpath(os.path.join(dirpath, name), workspace).replace(os.sep, "/")
                if rel_file.split("/")[-len(suffix_parts):] == suffix_parts:
                    matches.append(rel_file)
            if capped:
                break
        return {"path": path, "matches": sorted(matches)}

    @server.route("GET", base + "/content")
    def get_content(req):
        """files_v2.py:246-379."""
        project_id = req.params["project_id"]
        path = req.arg("path")
        if path is None:
            _missing("path")
        document_preview = _bool(req.arg("document_preview"))
        if_revision = req.arg("if_revision")
        _ws, target = resolve_path(dash, project_id, path)
        if not os.path.isfile(target):
            raise HTTPError(404, "File not found")
        st = os.stat(target)
        size = st.st_size
        revision = f"{st.st_mtime_ns:x}-{st.st_size:x}"
        if if_revision is not None and if_revision == revision:
            return {"path": path, "revision": revision, "unchanged": True}
        encoded_path = quote(path, safe="/")
        return content_of(
            target, path, size=size, revision=revision, document_preview=document_preview,
            preview_url=f"/api/v2/projects/{project_id}/files/preview?path={encoded_path}&v={revision}",
            download_url=f"/api/v2/projects/{project_id}/files/download?path={encoded_path}",
            binary_download_url=f"/api/v2/projects/{project_id}/files/download?path={path}")

    @server.route("PUT", base + "/content", max_body=SAVE_BODY_BYTES)
    def put_content(req):
        """files_v2.py:382-414; plus a kept previous version (module
        docstring)."""
        body = req.json()
        if not isinstance(body.get("path"), str):
            _missing("path", "body")
        if not isinstance(body.get("content"), str):
            _missing("content", "body")
        _ws, target = resolve_path(dash, req.params["project_id"], body["path"])
        if not os.path.isfile(target):
            raise HTTPError(404, "File not found")
        ext = os.path.splitext(target)[1].lower()
        if ext in IMAGE_EXTENSIONS:
            raise HTTPError(415, "Not an editable text file")
        data = body["content"].encode("utf-8")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPError(413, "Content too large")
        try:
            write_id = memory.save_file(_ws, target, data, state=dash.state)
        except memory.MemoryError as e:
            raise HTTPError(e.status, e.detail)
        headers = {"X-Orbital-Undo": write_id} if write_id else {}
        return Response.json({"path": body["path"], "size": len(data)}, headers=headers)

    @server.route("POST", base + "/upload")
    def upload(req):
        # files_v2.py:417 is not offered: the dashboard does not add files.
        dash.project(req.params["project_id"])
        raise HTTPError(403, "Upload is not offered in the dashboard")

    @server.route("GET", base + "/download")
    def download(req):
        """files_v2.py:549-557."""
        path = req.arg("path")
        if path is None:
            _missing("path")
        _ws, target = resolve_path(dash, req.params["project_id"], path)
        if not os.path.isfile(target):
            raise HTTPError(404, "File not found")
        # sandboxed: an agent's HTML or SVG opened here never runs as the dashboard
        return Response(file=target, content_type=_with_charset(_media(target)),
                        headers={"Cache-Control": "no-store", "Content-Security-Policy": SANDBOXED_CSP})

    @server.route("GET", base + "/preview")
    def preview(req):
        """files_v2.py:568-631."""
        path = req.arg("path")
        if path is None:
            _missing("path")
        _ws, target = resolve_path(dash, req.params["project_id"], path)
        if not os.path.isfile(target):
            raise HTTPError(404, "File not found")
        return preview_response(target, req)

    @server.route("POST", base + "/reveal")
    def reveal(req):
        """files_v2.py:684-713."""
        if "true" in (req.headers.get_all("x-via-relay") or []):
            raise HTTPError(403, "Reveal is only available on the computer running Orbit")
        body = req.json()
        path = body.get("path", "")
        if not isinstance(path, str):
            raise HTTPError(422, "path must be a string")
        workspace, target = resolve_path(dash, req.params["project_id"], path)
        if not os.path.exists(target):
            raise HTTPError(404, "Path not found")
        # files_v2.py:634 ``_REVEAL_PLATFORMS`` and its 501: the systems
        # with a file manager to show it in (core/hostos: macOS; Windows
        # written, never run).
        is_root = os.path.realpath(target) == os.path.realpath(workspace)
        try:
            hostos.current().reveal(target, is_root)
        except hostos.NotBuiltForPlatform:
            raise HTTPError(501, "Reveal not supported on this platform")
        except (OSError, subprocess.SubprocessError):
            raise HTTPError(500, "Could not open the file manager")
        return {"revealed": True, "path": path}

    # -- file history: unavailable (history.py) ------------------------------

    def _status() -> dict:
        # history.py:86-89 ``_status`` with no file history running.
        return {"status": "unavailable", "reason": "not_running"}

    def _rel(project_id: str, path: str) -> str:
        """history.py:72-79 ``_rel``."""
        workspace, target = resolve_path(dash, project_id, path)
        real_ws = os.path.realpath(workspace)
        real_target = os.path.join(os.path.realpath(os.path.dirname(target)), os.path.basename(target))
        rel = os.path.relpath(real_target, real_ws)
        if rel == "." or rel.startswith(".."):
            raise HTTPError(400, "Path outside workspace")
        return rel.replace(os.sep, "/")

    hist = base + "/history"

    @server.route("GET", hist + "/status")
    def history_status(req):
        """history.py:106-120 with no store."""
        dash.project(req.params["project_id"])
        return {**_status(), "has_changes": False, "store_bytes": 0, "tracked_files": 0,
                "skipped": {}}

    @server.route("GET", hist)
    def history_list(req):
        """history.py:123-136 with no store."""
        path = req.arg("path")
        if path is None:
            _missing("path")
        rel = _rel(req.params["project_id"], path)
        return {"path": rel, **_status(),
                "whole_file_only": os.path.splitext(rel)[1].lower() in OFFICE_EXTENSIONS,
                "versions": []}

    @server.route("GET", hist + "/view")
    def history_view(req):
        """history.py:156-173: 409 with the status when there is no store."""
        path = req.arg("path")
        if path is None:
            _missing("path")
        _rel(req.params["project_id"], path)
        raise HTTPError(409, _status())

    @server.route("GET", hist + "/turn")
    def history_turn(req):
        """history.py:176-191 with no store."""
        dash.project(req.params["project_id"])
        sid = req.arg("session_id")
        if sid is None:
            _missing("session_id")
        if req.arg("from_ts") is None:
            _missing("from_ts")
        return {**_status(), "session_id": sid, "files": [], "no_history": 0}

    @server.route("POST", hist + "/restore")
    def history_restore(req):
        """history.py:194-211: 409 with the status when history is not running."""
        dash.project(req.params["project_id"])
        raise HTTPError(409, _status())

    @server.route("POST", hist + "/name")
    def history_name(req):
        """history.py:214-222: 409 with the status when there is no store."""
        dash.project(req.params["project_id"])
        raise HTTPError(409, _status())
