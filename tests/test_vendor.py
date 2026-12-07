# SPDX-License-Identifier: GPL-3.0-or-later
"""The lifted app code: unedited, as recorded in the manifest, and cheap to
import on the hook path."""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(ROOT, "vendor")

# The documented stand-ins (docs/architecture.md §7, §15): hand-made files in
# place of app modules that import far more than the plugin uses, each listed
# and explained in tools/sync_from_app.py (REPLACED).
EMPTY_STANDINS = {"agent_os/agent/__init__.py", "agent_os/agent/transports/__init__.py"}
STANDINS = EMPTY_STANDINS | {"agent_os/agent/transports/sdk_transport.py"}


def _manifest() -> dict:
    with open(os.path.join(VENDOR, "MANIFEST.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _sha(path: str) -> str:
    with open(os.path.join(VENDOR, path), "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def test_every_lifted_file_matches_its_manifest_hash():
    m = _manifest()
    assert len(m["commit"]) == 40
    for entry in m["files"]:
        assert _sha(entry["path"]) == entry["sha256"], entry["path"]


def test_the_replaced_files_are_the_listed_stand_ins():
    replaced = _manifest()["replaced"]
    assert {r["path"] for r in replaced} == STANDINS
    for r in replaced:
        assert r["sha256"] == _sha(r["path"]) and r["app_sha256"] != r["sha256"], r["path"]
        assert r["reason"], r["path"]
    for path in EMPTY_STANDINS:
        assert os.path.getsize(os.path.join(VENDOR, path)) == 0
    # The SDK transport stand-in holds one class with one method, nothing else.
    import ast
    with open(os.path.join(VENDOR, "agent_os/agent/transports/sdk_transport.py"), "rb") as fh:
        tree = ast.parse(fh.read())
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    assert [c.name for c in classes] == ["SDKTransport"]
    assert [m.name for m in classes[0].body if isinstance(m, ast.FunctionDef)] == ["claude_project_slug"]
    assert not [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.Assign))]


def test_nothing_in_vendor_is_unaccounted_for():
    m = _manifest()
    listed = {e["path"] for e in m["files"]} | {r["path"] for r in m["replaced"]}
    on_disk = set()
    for dirpath, dirs, files in os.walk(VENDOR):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            rel = os.path.relpath(os.path.join(dirpath, name), VENDOR).replace(os.sep, "/")
            if rel != "MANIFEST.json":
                on_disk.add(rel)
    assert on_disk == listed


def test_lifted_files_keep_the_app_licence():
    with open(os.path.join(VENDOR, "LICENSE"), encoding="utf-8") as fh:
        assert "GNU GENERAL PUBLIC LICENSE" in fh.read(200)
    with open(os.path.join(VENDOR, "NOTICE"), encoding="utf-8") as fh:
        assert "GNU General Public License" in fh.read()
    # The headers travel with the bytes (the hash test); none says otherwise.
    headed = 0
    for entry in _manifest()["files"]:
        if entry["path"].endswith(".py"):
            with open(os.path.join(VENDOR, entry["path"]), encoding="utf-8") as fh:
                lines = [ln for ln in fh.read(600).splitlines() if "SPDX-License-Identifier" in ln]
            assert all(ln.endswith("GPL-3.0-or-later") for ln in lines), entry["path"]
            headed += bool(lines)
    assert headed >= 20


def _modules_after(code: str) -> list[str]:
    out = subprocess.run(
        [sys.executable, "-c", code + "\nimport sys, json\n"
         "print(json.dumps(sorted(m for m in sys.modules if m.startswith('agent_os'))))"],
        capture_output=True, text=True, check=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_hook_path_modules_do_not_import_the_agent_loop():
    loaded = _modules_after(
        "import agent_os.daemon_v2.recap, agent_os.onboarding.text_clean\n"
        "import agent_os.agent.memory_entries, agent_os.agent.project_paths")
    assert "agent_os.agent.loop" not in loaded
    assert "agent_os.agent.session" not in loaded
    assert "agent_os.onboarding.history" not in loaded  # the scan stays off the hook path


def test_scan_modules_import_with_only_the_lifted_files():
    loaded = _modules_after("import orbital_plugin.core.scan")
    assert "agent_os.agent.loop" not in loaded
    assert "agent_os.onboarding.sources.codex" in loaded


def _vendored_modules() -> list[str]:
    m = _manifest()
    out = []
    for entry in m["files"] + m["replaced"]:
        path = entry["path"]
        if path.startswith("agent_os/") and path.endswith(".py"):
            mod = path[:-3].replace("/", ".")
            out.append(mod[:-len(".__init__")] if mod.endswith(".__init__") else mod)
    return sorted(out)


def test_every_vendored_module_imports_in_a_fresh_interpreter():
    """With only this project's dependencies (pyyaml, zstandard, pywebview):
    each module on its own, so a missing module-level import cannot hide
    behind one an earlier import pulled in."""
    mods = _vendored_modules()
    assert len(mods) >= 45
    script = ("import subprocess, sys, json\n"
              "bad = []\n"
              "for m in json.loads(sys.argv[1]):\n"
              "    r = subprocess.run([sys.executable, '-c', 'import ' + m], capture_output=True,"
              " text=True)\n"
              "    if r.returncode:\n"
              "        bad.append([m, (r.stderr.strip().splitlines() or [''])[-1]])\n"
              "print(json.dumps(bad))\n")
    out = subprocess.run([sys.executable, "-c", script, json.dumps(mods)], capture_output=True,
                         text=True, check=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []


def test_session_listing_pulls_in_no_transport_but_the_stand_in():
    loaded = _modules_after(
        "from agent_os.onboarding.session_import import list_native_sessions\n"
        "import tempfile; list_native_sessions(tempfile.gettempdir(), claude_dir='/nonexistent',"
        " codex_dir='/nonexistent', history_dir='/nonexistent')\n"
        "from agent_os.onboarding.session_import import _claude_dirs\n"
        "_claude_dirs(tempfile.gettempdir(), '/nonexistent')")
    transports = [m for m in loaded if m.startswith("agent_os.agent.transports")]
    assert transports == ["agent_os.agent.transports", "agent_os.agent.transports.sdk_transport"]
    assert "agent_os.agent.loop" not in loaded


# --------------------------------------------------------------------------
# The web files: the setup's Projects step and the project page's file viewer
# --------------------------------------------------------------------------

WEB = os.path.join(ROOT, "web")
_RELATIVE_IMPORT = re.compile(
    r"""(?:import|export)\s[^'"]*?from\s*['"](\.[^'"]*)['"]"""
    r"""|import\s*['"](\.[^'"]*)['"]"""
    r"""|import\(\s*['"](\.[^'"]*)['"]\s*\)""", re.S)


def _web_sources() -> list[str]:
    return [e["path"] for e in _manifest()["files"]
            if e["path"].startswith("web/src/") and e["path"].endswith((".ts", ".tsx"))]


def test_every_relative_import_in_the_vendored_web_files_is_vendored():
    """The copied components keep their whole import closure, so each one
    builds unedited (a missing file would need a hand-made stand-in)."""
    listed = {e["path"] for e in _manifest()["files"]}
    missing = []
    seen = 0
    for path in _web_sources():
        with open(os.path.join(VENDOR, path), encoding="utf-8") as fh:
            source = fh.read()
        for match in _RELATIVE_IMPORT.finditer(source):
            seen += 1
            spec = next(g for g in match.groups() if g).split("?")[0]
            base = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
            candidates = [base] if posixpath.splitext(base)[1] in (".ts", ".tsx", ".css") else \
                [base + ext for ext in (".ts", ".tsx", "/index.ts", "/index.tsx")]
            if not any(c in listed for c in candidates):
                missing.append(f"{path} -> {spec}")
    assert missing == [] and seen >= 100
    viewer = {"web/src/components/FileExplorer.tsx", "web/src/components/FilePreview.tsx",
              "web/src/components/preview/PdfPreview.tsx", "web/vendor/xlsx-0.20.3.tgz"}
    assert viewer <= listed


def _marked_block(text: str, start: str, end: str | None = None) -> str:
    lines = text.splitlines(keepends=True)
    i = next(n for n, line in enumerate(lines) if line.startswith(start))
    if end is None:  # the app's file: through the function's closing brace
        j = next(n for n in range(i, len(lines)) if lines[n] == "}\n")
        return "".join(lines[i:j + 1])
    j = next(n for n in range(i, len(lines)) if lines[n].startswith(end))
    return "".join(lines[i + 1:j])


def test_the_pdfjs_assets_plugin_is_the_apps_verbatim():
    """web/vite.config.ts carries the app's pdf.js assets plugin between two
    marker lines; it must equal the app's at the synced commit
    (vendor/web/vite.config.ts, kept only for this comparison)."""
    with open(os.path.join(WEB, "vite.config.ts"), encoding="utf-8") as fh:
        ours = _marked_block(fh.read(), "// >>> app web/vite.config.ts: pdfjsAssets",
                             "// <<< app web/vite.config.ts: pdfjsAssets")
    with open(os.path.join(VENDOR, "web", "vite.config.ts"), encoding="utf-8") as fh:
        theirs = _marked_block(fh.read(), "// Spec 090: pdf.js loads")
    assert "function pdfjsAssets(): Plugin" in ours
    assert ours == theirs
    with open(os.path.join(WEB, "vite.config.ts"), encoding="utf-8") as fh:
        assert "pdfjsAssets()" in fh.read().split("// <<< app web/vite.config.ts: pdfjsAssets")[1]


def test_sheetjs_installs_from_the_vendored_file():
    """The app installs SheetJS from a file in its repository, not the npm
    registry; the dashboard installs the same file."""
    with open(os.path.join(WEB, "package.json"), encoding="utf-8") as fh:
        deps = json.load(fh)["dependencies"]
    assert deps["xlsx"] == "file:../vendor/web/vendor/xlsx-0.20.3.tgz"
    assert os.path.isfile(os.path.join(WEB, deps["xlsx"][len("file:"):]))
