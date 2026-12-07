# SPDX-License-Identifier: GPL-3.0-or-later
"""Copy the app code the plugin reuses into ``vendor/`` (architecture §7).

Every file in ``FILES`` is read from one named commit of the Orbital app with
``git show <commit>:<path>`` (read-only, independent of the worktree's state)
and written under ``vendor/`` at the same path, so its imports work unchanged:
the Python under ``vendor/agent_os/``, the web files under ``vendor/web/``.
The copies are byte-identical and are never edited here; a newer reader
arrives by running this script again.

The exceptions are the stand-ins in ``REPLACED``, each a hand-made file in
place of an app module that imports far more than the plugin uses:
``agent_os/agent/__init__.py`` and ``agent_os/agent/transports/__init__.py``
are written empty (the first imports the whole agent loop, about 0.4 s, which
a hook cannot pay; the second every transport), and
``agent_os/agent/transports/sdk_transport.py`` holds the one method the
vendored ``session_import`` uses, copied from the app. ``--check`` compares
that method with the app's and fails if a vendored file starts using the
transport package for anything else.

Texts and small functions that live in app modules the plugin cannot import
(the agent loop, the daemon's MCP server) are copied by hand into
``src/orbital_plugin/core/app_texts.py``; ``--check`` compares each with the
app's code at the commit (``ast``; nothing is imported) and fails on any
difference. No other module retypes them.

    python tools/sync_from_app.py --repo <app checkout>                  # its HEAD
    python tools/sync_from_app.py --repo <app checkout> --commit cab6dc5 # a named commit
    python tools/sync_from_app.py --repo <app checkout> --check          # compare vendor/ and app_texts.py to the commit, write nothing

The app's checkout is a local clone of the Orbital app's repository
(``APP_REPO_URL``), read only; ``--repo`` names it, or the environment
variable ``ORBITAL_APP_REPO`` does.

``vendor/MANIFEST.json`` records the app's repository (``APP_REPO_URL``), the
commit and a SHA-256 of every file.
"""

from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

# The Orbital app's repository, recorded in vendor/MANIFEST.json; the files
# are read from a local clone of it (--repo, or ORBITAL_APP_REPO).
APP_REPO_URL = "https://github.com/zqiren/Orbital"
REPO_ENV = "ORBITAL_APP_REPO"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(ROOT, "vendor")
MANIFEST = os.path.join(VENDOR, "MANIFEST.json")

# The smallest set that makes the scan and "Didn't finish" work, plus the
# recap, text-cleaning and memory-entry code later steps need on the hook
# path, plus the web files the setup uses. Package __init__ files are listed
# because the imports need them.
FILES = (
    "LICENSE",
    "NOTICE",
    "agent_os/__init__.py",
    # Reading both agents' sessions, grouping them into projects, noise and
    # "Didn't finish" (select_left_off).
    "agent_os/onboarding/__init__.py",
    "agent_os/onboarding/history.py",
    "agent_os/onboarding/history_paths.py",
    "agent_os/onboarding/history_types.py",
    "agent_os/onboarding/import_scanner.py",   # candidates_from_analysis, path_key; codex.py imports it
    "agent_os/onboarding/text_clean.py",
    "agent_os/onboarding/sources/__init__.py",
    "agent_os/onboarding/sources/_common.py",
    "agent_os/onboarding/sources/claude_code.py",
    "agent_os/onboarding/sources/codex.py",
    "agent_os/daemon_v2/__init__.py",
    "agent_os/daemon_v2/agent_md_seeder.py",   # SEED_MARKER, for has_project_instructions
    "agent_os/daemon_v2/recap.py",
    "agent_os/utils/__init__.py",
    "agent_os/utils/subprocess_flags.py",
    "agent_os/utils/text_io.py",
    # Memory files: paths, entry format, write checks.
    "agent_os/agent/__init__.py",              # replaced, see REPLACED
    "agent_os/agent/project_paths.py",
    "agent_os/agent/memory_entries.py",
    "agent_os/agent/state_blocks.py",
    "agent_os/agent/user_flags.py",
    "agent_os/agent/asks.py",
    "agent_os/agent/flag_chokepoint.py",
    # One native transcript as conversation rows (convert_transcript), the
    # folder's native sessions, metadata only (list_native_sessions), and
    # "Last time" / "Didn't finish" for a project (left_off_for_project).
    # session_import imports the pi, Kimi Code and MiniMax Code readers at
    # module level, so they come along even where only two agents are read.
    "agent_os/onboarding/session_import.py",
    "agent_os/onboarding/left_off.py",
    "agent_os/onboarding/sources/_native.py",
    "agent_os/onboarding/sources/pi.py",
    "agent_os/onboarding/sources/kimi_code.py",
    "agent_os/onboarding/sources/minimax_code.py",
    # session_import's lazy imports: _derive_name (agent/session.py and its
    # stdlib-only module-level deps) and the session lock.
    "agent_os/agent/session.py",
    "agent_os/agent/blob_store.py",
    "agent_os/agent/token_utils.py",
    "agent_os/daemon_v2/session_index.py",
    "agent_os/utils/file_lock.py",
    # ...and SDKTransport.claude_project_slug, through two stand-ins (STANDINS).
    "agent_os/agent/transports/__init__.py",       # replaced, see REPLACED
    "agent_os/agent/transports/sdk_transport.py",  # replaced, see REPLACED
    # What an external agent is told at session start, the user's skills and
    # the user-level memory (the "About the User" block and its write tool).
    "agent_os/agent/sub_agent_prompt.py",
    "agent_os/agent/skill_catalog.py",
    "agent_os/agent/skills.py",
    "agent_os/agent/prompt_builder.py",
    "agent_os/agent/tools/__init__.py",             # empty in the app too
    "agent_os/agent/tools/base.py",
    "agent_os/agent/tools/remember_user.py",
    # The agents' manifests and their loader: commands, arguments, where an
    # agent's CLI is found on each platform, desktop apps that carry one.
    "agent_os/agents/__init__.py",
    "agent_os/agents/manifest.py",
    "agent_os/agents/registry.py",
    "agent_os/agents/desktop_apps.py",
    "agent_os/agents/manifests/*.yaml",            # every manifest at the commit
    # The setup's Projects step: the app's own component and hook, unedited,
    # with their import closure (computed from the files' relative imports),
    # under vendor/web/ in the app's tree shape so every import resolves.
    "web/src/components/ImportProjectsStep.tsx",
    "web/src/components/FolderBrowserPanel.tsx",
    "web/src/hooks/useOnboardingScan.ts",
    "web/src/utils/onboarding.ts",
    "web/src/utils/telemetry.ts",
    "web/src/utils/relativeTime.ts",
    "web/src/config.ts",
    "web/src/i18n/LocaleContext.tsx",
    "web/src/i18n/locales.ts",
    "web/src/i18n/reportLanguage.ts",
    "web/src/i18n/strings.ts",
    "web/src/i18n/useT.ts",
    # An agent's mark (the Agents step and the projects page).
    "web/src/components/MessageAvatar.tsx",
    "web/src/utils/agentIcons.ts",
    # The theme tokens and global classes, and the files they and the marks
    # load from the public folder.
    "web/src/index.css",
    "web/public/agents/README.md",
    "web/public/agents/claude-code.svg",
    "web/public/agents/codex.svg",
    "web/public/fonts/geist-400.woff2",
    "web/public/fonts/geist-500.woff2",
    "web/public/fonts/geist-600.woff2",
    "web/public/fonts/jetbrains-mono-400.woff2",
    "web/public/fonts/jetbrains-mono-500.woff2",
    "web/public/fonts/jetbrains-mono-600.woff2",
    "web/public/favicon.ico",
    # The app's mark in the dashboard's top bar.
    "web/public/icon-192.png",
    # The project page's file viewer: the app's Files tab (FileExplorer) and
    # its preview (FilePreview), unedited, with their whole relative-import
    # closure at the commit (tests/test_vendor.py fails if one is missing).
    # The version-history, annotation and chat-text files come along through
    # static imports; the server answers history "unavailable", so they stay
    # hidden. Files already listed above (config, i18n, agentIcons) are not
    # repeated.
    "web/src/components/FileExplorer.tsx",
    "web/src/components/FilePreview.tsx",
    "web/src/components/CopyButton.tsx",
    "web/src/components/MarkdownContent.tsx",
    "web/src/components/filePreviewContext.ts",
    "web/src/components/history/AgentLogo.tsx",
    "web/src/components/history/HistoryColumn.tsx",
    "web/src/components/history/VersionView.tsx",
    "web/src/components/history/historyModel.ts",
    "web/src/components/history/historyTint.ts",
    "web/src/components/history/useHistoryPanel.tsx",
    "web/src/components/panel/AnnotateOverlay.tsx",
    "web/src/components/panel/PanelMoreMenu.tsx",
    "web/src/components/preview/DocPreview.tsx",
    "web/src/components/preview/DocumentNav.tsx",
    "web/src/components/preview/DocumentPreview.tsx",
    "web/src/components/preview/DocxPreview.tsx",
    "web/src/components/preview/NavControls.tsx",
    "web/src/components/preview/PdfPreview.tsx",
    "web/src/components/preview/SandboxedDocumentFrame.tsx",
    "web/src/components/preview/SheetGrid.tsx",
    "web/src/components/preview/SheetPreview.tsx",
    "web/src/components/preview/docWorker.ts",
    "web/src/components/preview/documentController.ts",
    "web/src/components/preview/documentSanitize.ts",
    "web/src/components/preview/pdfDocumentOptions.ts",
    "web/src/components/preview/pdfTextLayer.css",
    "web/src/components/preview/sheetModel.ts",
    "web/src/components/preview/sheetWorker.ts",
    "web/src/components/preview/types.ts",
    "web/src/components/preview/zipGuard.ts",
    "web/src/components/preview/zoom.ts",
    "web/src/hooks/useCopyToClipboard.ts",
    "web/src/hooks/useFileHistory.ts",
    "web/src/hooks/useFiles.ts",
    "web/src/hooks/usePanelState.ts",
    "web/src/hooks/useWorkspaceUpload.ts",
    "web/src/types.ts",
    "web/src/utils/annotations.ts",
    "web/src/utils/chatTransform.ts",
    "web/src/utils/clientPlatform.ts",
    "web/src/utils/panelSelectors.ts",
    "web/src/utils/pathDetection.ts",
    # Two things the viewer needs from the app's build setup, not its source:
    # the SheetJS package, which the app installs from this file (not the npm
    # registry; web/package.json points at the copy), and the app's Vite
    # config, kept only as the reference for its pdf.js assets plugin, which
    # web/vite.config.ts carries verbatim between two marker lines
    # (tests/test_vendor.py compares them). Neither is built or imported.
    "web/vendor/xlsx-0.20.3.tgz",
    "web/vite.config.ts",
)

# Stand-ins: path -> (replacement bytes, reason). Each one is a hand-made file
# in place of the app's, kept as small as the import that needs it, and
# checked against the app by ``check_standins``. Adding one is a decision for
# the owner, not something to do here in passing.
_SDK_TRANSPORT_STANDIN = b"""# SPDX-License-Identifier: GPL-3.0-or-later
\"\"\"Stand-in for the app's ``agent_os/agent/transports/sdk_transport.py``,
written by ``tools/sync_from_app.py``; it is not the app's file.

The vendored ``onboarding/session_import.py`` imports ``SDKTransport`` lazily
for one static method, ``claude_project_slug`` (Claude Code's session folder
for a workspace). The app's module imports the whole transport layer
(psutil, the ACP package, the Claude SDK). The method below is the app's,
copied as it is: ``sync_from_app.py --check`` fails when the app's method at
the checked commit no longer does the same, or when a vendored file uses the
transport package for anything else.
\"\"\"

import os


class SDKTransport:
    @staticmethod
    def claude_project_slug(workspace: str) -> str:
        \"\"\"Derive claude-code's per-cwd session-store directory name.

        Observed layout (confirmed against ~/.claude/projects):
        ``/Users/x/Desktop/orbital-test`` -> ``-Users-x-Desktop-orbital-test``;
        symlinked paths are stored by realpath (``/tmp`` -> ``/private/tmp``
        on macOS). Non ``[A-Za-z0-9-]`` characters become ``-``.
        \"\"\"
        import re as _re
        real = os.path.realpath(workspace)
        return _re.sub(r"[^A-Za-z0-9-]", "-", real)
"""

REPLACED = {
    "agent_os/agent/__init__.py": (
        b"",
        "The app's version imports the whole agent loop (about 0.4 s); the plugin "
        "needs only file-level modules from this package.",
    ),
    "agent_os/agent/transports/__init__.py": (
        b"",
        "The app's version imports every transport (psutil, the ACP package, the "
        "Claude SDK, the prompt builder); the plugin needs only the stand-in "
        "sdk_transport below.",
    ),
    "agent_os/agent/transports/sdk_transport.py": (
        _SDK_TRANSPORT_STANDIN,
        "session_import._claude_dirs imports SDKTransport for claude_project_slug "
        "only; the stand-in holds that one method, copied from the app and "
        "compared with it by --check.",
    ),
}

# What the stand-ins promise, checked against the app at the commit: the
# methods they copy are unchanged (docstrings aside), and the vendored files
# reach into the replaced package only for those.
STANDIN_METHODS = (
    # (app file, class, method, stand-in file)
    ("agent_os/agent/transports/sdk_transport.py", "SDKTransport", "claude_project_slug",
     "agent_os/agent/transports/sdk_transport.py"),
)
STANDIN_PACKAGE = "agent_os.agent.transports"
STANDIN_ALLOWED = {
    # module -> {imported name: attributes used on it}
    "agent_os.agent.transports.sdk_transport": {"SDKTransport": {"claude_project_slug"}},
}

# Texts and small functions welded into app modules that cannot be imported
# (they import the agent loop or the daemon's MCP server). The plugin's copy is
# ``src/orbital_plugin/core/app_texts.py``; ``--check`` compares every
# top-level definition there with the app's at the commit (``ast``, nothing
# imported) and fails on any difference, or on a definition there that is not
# listed here.
APP_TEXTS_FILE = os.path.join(ROOT, "src", "orbital_plugin", "core", "app_texts.py")
APP_TEXTS = (
    # The round-end record step (agent/loop.py) and its trigger's file rule
    # (daemon_v2/agent_manager.py).
    ("agent_os/agent/loop.py", "_MEMORY_FILE_NAMES"),
    ("agent_os/agent/loop.py", "MEMORY_SHAPE_RULES"),
    ("agent_os/agent/loop.py", "_GOALS_REL"),
    ("agent_os/agent/loop.py", "_GOALS_DRAFT_TEXT"),
    ("agent_os/agent/loop.py", "project_goals_missing"),
    ("agent_os/agent/loop.py", "_WORKER_MEMORY_RECORD_TEXT"),
    ("agent_os/agent/loop.py", "classify_written_path"),
    ("agent_os/agent/loop.py", "build_worker_memory_record_text"),
    ("agent_os/daemon_v2/agent_manager.py", "_WORKER_FILE_TOOL_HINTS"),
    ("agent_os/daemon_v2/agent_manager.py", "_worker_tool_paths"),
    ("agent_os/daemon_v2/agent_manager.py", "worker_turn_changed_files"),
    # The dispatch tool (daemon_v2/dispatch_tools.py).
    ("agent_os/daemon_v2/dispatch_tools.py", "SERVER_NAME"),
    ("agent_os/daemon_v2/dispatch_tools.py", "TOOL_NAME"),
    ("agent_os/daemon_v2/dispatch_tools.py", "_DESCRIPTION"),
    ("agent_os/daemon_v2/dispatch_tools.py", "_AGENT_PARAM"),
    ("agent_os/daemon_v2/dispatch_tools.py", "_TASK_PARAM"),
    ("agent_os/daemon_v2/dispatch_tools.py", "_FRESH_PARAM"),
    ("agent_os/daemon_v2/dispatch_tools.py", "DispatchContext"),
    ("agent_os/daemon_v2/dispatch_tools.py", "tool_description"),
    ("agent_os/daemon_v2/dispatch_tools.py", "seat_note"),
)


def _git_show(repo: str, spec: str) -> bytes:
    out = subprocess.run(["git", "-C", repo, "show", spec], capture_output=True)
    if out.returncode != 0:
        sys.exit(f"git show {spec} failed: {out.stderr.decode(errors='replace').strip()}")
    return out.stdout


def resolve_commit(repo: str, commit: str) -> str:
    """The full id of ``commit`` (``git show --no-patch``; read-only)."""
    out = subprocess.run(["git", "-C", repo, "show", "--no-patch", "--format=%H", commit],
                         capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"cannot resolve {commit} in {repo}: {out.stderr.strip()}")
    return out.stdout.strip()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git_ls(repo: str, commit: str, folder: str) -> list[str]:
    out = subprocess.run(["git", "-C", repo, "ls-tree", "--name-only", commit, folder + "/"],
                         capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"git ls-tree {commit} {folder} failed: {out.stderr.strip()}")
    return sorted(line for line in out.stdout.splitlines() if line)


def expand(repo: str, commit: str) -> list[str]:
    """``FILES`` with each ``<folder>/*.<ext>`` entry replaced by the files of
    that folder at ``commit`` (not recursive), in order."""
    paths: list[str] = []
    for entry in FILES:
        if "*" not in entry:
            paths.append(entry)
            continue
        folder, _, pattern = entry.rpartition("/")
        if not pattern.startswith("*.") or "*" in folder:
            sys.exit(f"unsupported pattern {entry!r} (only <folder>/*.<ext>)")
        found = [p for p in _git_ls(repo, commit, folder) if p.endswith(pattern[1:])]
        if not found:
            sys.exit(f"{entry} matches nothing at {commit[:7]}")
        paths.extend(found)
    return paths


def fetch(repo: str, commit: str) -> dict[str, bytes]:
    """Every listed file at ``commit``, as the app has it (insertion order is
    the list's)."""
    return {path: _git_show(repo, f"{commit}:{path}") for path in expand(repo, commit)}


def build_manifest(commit: str, original: dict[str, bytes]) -> dict:
    entries = []
    replaced = []
    for path, data in original.items():
        if path in REPLACED:
            standin, reason = REPLACED[path]
            replaced.append({"path": path, "sha256": sha256(standin), "bytes": len(standin),
                             "app_sha256": sha256(data), "reason": reason})
        else:
            entries.append({"path": path, "sha256": sha256(data), "bytes": len(data)})
    return {"app_repo": APP_REPO_URL, "commit": commit, "files": entries, "replaced": replaced}


# --------------------------------------------------------------------------
# Comparing code by its syntax tree (nothing from the app is imported)
# --------------------------------------------------------------------------


def _without_docstring(node: ast.AST) -> ast.AST:
    node = copy.deepcopy(node)
    body = getattr(node, "body", None)
    if (isinstance(body, list) and body and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str)):
        node.body = body[1:] or [ast.Pass()]
    return node


def _top_level(tree: ast.Module) -> dict[str, ast.AST]:
    """Name -> the top-level statement that defines it (def, class, or an
    assignment to that one name)."""
    out: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out[node.name] = node
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            out[node.targets[0].id] = node
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out[node.target.id] = node
    return out


def _find_method(tree: ast.Module, cls: str, name: str) -> ast.AST | None:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name:
                    return item
    return None


def check_standins(original: dict[str, bytes], show) -> int:
    """The stand-ins still do what the app's code does at the commit, and no
    vendored file uses the replaced package for anything else."""
    bad = 0
    for app_path, cls, method, standin_path in STANDIN_METHODS:
        app_node = _find_method(ast.parse(original[app_path]), cls, method)
        ours = _find_method(ast.parse(REPLACED[standin_path][0]), cls, method)
        if app_node is None or ours is None or \
                ast.dump(_without_docstring(app_node)) != ast.dump(_without_docstring(ours)):
            show(f"stand-in  {standin_path}: {cls}.{method} no longer matches the app's")
            bad += 1
    for path, data in original.items():
        if not path.endswith(".py") or path in REPLACED:
            continue
        tree = ast.parse(data)
        names: dict[str, set[str]] = {}
        for node in ast.walk(tree):
            mod = None
            if isinstance(node, ast.ImportFrom) and node.module:
                mod = node.module
                if mod == STANDIN_PACKAGE or mod.startswith(STANDIN_PACKAGE + "."):
                    allowed = STANDIN_ALLOWED.get(mod, {})
                    for alias in node.names:
                        if alias.name not in allowed:
                            show(f"stand-in  {path}: imports {mod}.{alias.name}")
                            bad += 1
                        else:
                            names[alias.asname or alias.name] = allowed[alias.name]
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == STANDIN_PACKAGE or alias.name.startswith(STANDIN_PACKAGE + "."):
                        show(f"stand-in  {path}: imports {alias.name}")
                        bad += 1
        if names:
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                        and node.value.id in names and node.attr not in names[node.value.id]:
                    show(f"stand-in  {path}: uses {node.value.id}.{node.attr}")
                    bad += 1
    return bad


def check_app_texts(repo: str, commit: str, show) -> int:
    """Every definition in ``core/app_texts.py`` equals the app's at the
    commit, and nothing else is defined there."""
    try:
        with open(APP_TEXTS_FILE, "rb") as fh:
            ours = _top_level(ast.parse(fh.read()))
    except OSError:
        show(f"missing   {os.path.relpath(APP_TEXTS_FILE, ROOT)}")
        return 1
    bad = 0
    trees: dict[str, dict[str, ast.AST]] = {}
    for app_path, name in APP_TEXTS:
        if app_path not in trees:
            trees[app_path] = _top_level(ast.parse(_git_show(repo, f"{commit}:{app_path}")))
        theirs = trees[app_path].get(name)
        if theirs is None:
            show(f"app text  {name}: gone from {app_path}")
            bad += 1
        elif name not in ours:
            show(f"app text  {name}: missing from app_texts.py")
            bad += 1
        elif ast.dump(theirs) != ast.dump(ours[name]):
            show(f"app text  {name}: differs from {app_path}")
            bad += 1
    listed = {name for _path, name in APP_TEXTS}
    for name in ours:
        if name not in listed and name != "__all__":
            show(f"app text  {name}: in app_texts.py but not in APP_TEXTS")
            bad += 1
    return bad


def check(repo: str, commit: str) -> int:
    """Compare vendor/ with the commit, the stand-ins and the app texts with
    the app's code there. Writes nothing."""
    original = fetch(repo, commit)
    bad = 0
    for path, data in original.items():
        want = REPLACED[path][0] if path in REPLACED else data
        try:
            with open(os.path.join(VENDOR, path), "rb") as fh:
                have = fh.read()
        except OSError:
            print(f"missing   {path}")
            bad += 1
            continue
        if have != want:
            print(f"differs   {path}")
            bad += 1
    print(f"{len(original) - bad} of {len(original)} files match {commit[:7]}")
    problems: list[str] = []
    n_standin = check_standins(original, problems.append)
    n_texts = check_app_texts(repo, commit, problems.append)
    for line in problems:
        print(line)
    print(f"stand-ins: {len(STANDIN_METHODS)} method(s) and the {STANDIN_PACKAGE} imports "
          f"{'match' if not n_standin else 'DO NOT match'}; "
          f"app texts: {len(APP_TEXTS)} listed, "
          f"{'all match' if not n_texts else f'{n_texts} problem(s)'}")
    return 1 if bad or n_standin or n_texts else 0


def sync(repo: str, commit: str) -> None:
    original = fetch(repo, commit)
    problems: list[str] = []
    if check_standins(original, problems.append):
        sys.exit("\n".join(problems) + "\nnot synced: a stand-in no longer matches the app")
    manifest = build_manifest(commit, original)
    os.makedirs(VENDOR, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".sync-", dir=VENDOR)
    try:
        for path, data in original.items():
            data = REPLACED[path][0] if path in REPLACED else data
            dest = os.path.join(staging, path)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as fh:
                fh.write(data)
        with open(os.path.join(staging, "MANIFEST.json"), "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=2)
            fh.write("\n")
        # Replace only what this script owns inside vendor/.
        for name in ("agent_os", "web", "LICENSE", "NOTICE", "MANIFEST.json"):
            old = os.path.join(VENDOR, name)
            if os.path.isdir(old):
                shutil.rmtree(old)
            elif os.path.exists(old):
                os.remove(old)
            os.replace(os.path.join(staging, name), old)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    print(f"copied {len(original)} files from {commit[:7]} into vendor/ "
          f"({len(REPLACED)} replaced: {', '.join(REPLACED)})")
    n_texts = check_app_texts(repo, commit, print)
    if n_texts:
        print(f"{n_texts} app text(s) in src/orbital_plugin/core/app_texts.py differ from "
              f"{commit[:7]}: copy the app's new code there, then run --check")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", default=os.environ.get(REPO_ENV),
                    help=f"a local clone of {APP_REPO_URL} (read only); default ${REPO_ENV}")
    ap.add_argument("--commit", default="HEAD", help="commit to copy from (default HEAD)")
    ap.add_argument("--check", action="store_true", help="compare vendor/ with the commit")
    args = ap.parse_args(argv)
    if not args.repo:
        ap.error(f"name the app's checkout: --repo <folder>, or set {REPO_ENV}")
    repo = os.path.expanduser(args.repo)
    commit = resolve_commit(repo, args.commit)
    if args.check:
        return check(repo, commit)
    sync(repo, commit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
