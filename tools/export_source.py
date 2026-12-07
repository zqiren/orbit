# SPDX-License-Identifier: GPL-3.0-or-later
"""Write the public source snapshot: the code and its tests, from one commit,
into a plain folder with no history.

    python tools/export_source.py --out <empty folder> [--ref HEAD]

Only files git tracks at ``--ref`` are read (``git ls-tree``, ``git
cat-file``), never the working tree, so an untracked or changed file cannot
slip in. What is taken is an explicit list: the folders and files in
``FOLDERS`` and ``FILES``, the few files outside them named one by one in
``EXTRA`` (each with what needs it), minus the files in ``EXCLUDED``.
``vendor/LICENSE`` is also written as the root ``LICENSE``, and the root
``.gitignore`` is ``GITIGNORE``, not the private one. The root
``README.md`` is the install page ``tools/build_release.py`` makes for
``PUBLIC_URL``, followed by ``SOURCE_SECTION``.

The export ends with a scan of everything written, and exits non-zero,
naming file and line, on: a name of the machine's user (``deny_words``), a
home folder ``/Users/<name>/`` whose name is not in ``INVENTED_HOMES``, an
email address that is not a ``noreply`` or a placeholder, something shaped
like a key or token, a file over ``MAX_BYTES`` not in ``BIG_OK``, or a
picture or film not in ``MEDIA_OK``, or a ``.gitignore`` with a word of
``GITIGNORE_DENY``. It prints how many files and bytes were
written.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import importlib.util
import os
import re
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The address the release is served from (the public repository's releases).
PUBLIC_URL = "https://github.com/zqiren/orbit/releases/latest/download"

# Taken whole: every tracked file below these folders.
FOLDERS = ("src/", "plugin/", "web/", "vendor/", "tests/", "tools/")
# Taken by name at the root.
FILES = ("pyproject.toml", "uv.lock", "THIRD_PARTY_NOTICES.md")
# The snapshot's own .gitignore, in place of the private one (which also
# names folders that exist only in the private repository): the machine's
# and the build's ignores only.
GITIGNORE = """\
# Local environments and tool caches
.venv/
__pycache__/
*.pyc
.pytest_cache/
.ruff_cache/
.mypy_cache/
node_modules/
.DS_Store
.playwright-mcp/

# Build output at the root
/build/
/dist/
# The web build (pnpm -C web build), served by the program; rebuilt from web/
/src/orbital_plugin/static/
"""
# Words the exported .gitignore must not have (they would name private folders).
GITIGNORE_DENY = (b"owner", b"evidence", b"uploads", b"orbital/")
# Outside the list above, each named with what needs it. Nothing else under
# docs/ is ever taken.
EXTRA = {
    # tools/build_release.py reads the prompt's two texts from it (PROMPT_DOC);
    # tests/test_build_release.py builds the prompts and the page from it.
    "docs/install-prompt.md": "tools/build_release.py (PROMPT_DOC), tests/test_build_release.py",
    # tools/build_release.py makes the release's README.md from it (PAGE_DOC),
    # and this tool makes the snapshot's README.md from it.
    "docs/release-readme.md": "tools/build_release.py (PAGE_DOC), tools/export_source.py",
}
# Inside the list above but left out, each with why.
EXCLUDED: dict[str, str] = {}
# Written under a second name too: the licence at the root, where people look.
# vendor/LICENSE and vendor/NOTICE stay where they are (pyproject.toml's
# license-files and tests/test_vendor.py name them there).
COPIES = {"vendor/LICENSE": "LICENSE"}

# --------------------------------------------------------------------------
# The scan
# --------------------------------------------------------------------------

# Names of a home folder that are invented in tests and comments; any other
# ``/Users/<name>/`` fails the export. ``someone2`` is the neighbour of
# ``someone`` that tests/test_build_release.py must not match.
INVENTED_HOMES = frozenset({"x", "a", "me", "you", "admin", "someone", "someone2"})
MAX_BYTES = 2 * 1024 * 1024
# Files over MAX_BYTES that are allowed, each with why.
BIG_OK = {
    "vendor/web/vendor/xlsx-0.20.3.tgz": "SheetJS, which the app installs from this file "
                                         "and web/package.json points at (pnpm install)",
}
MEDIA_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".mov", ".mp4")
# Pictures allowed, each with why; any other picture or film fails the export.
MEDIA_OK = {
    "vendor/web/public/icon-192.png": "the Orbital app's mark, copied from the app "
                                      "(tools/sync_from_app.py), shown in the dashboard",
}
# The owner's own names, kept as SHA-256 of the lowercased word so that the
# public scanner does not carry them. A file fails when one of its words
# (a run of letters and digits) hashes to one of these. The user running the
# export and the name of their home folder are looked for as they are, as
# any part of a word (``deny_words``).
DENY_HASHES = frozenset({
    "d5b55124ebf664eecf33643fa9627635d175d96406fed6ebf084d6073084dfa2",
    "0f59a1c32e714827114d0d0e0f205c6fef9d5e9c01cdb1405901cfa256bfd0cb",
})
# Bounded, so a long line without an ``@`` costs little.
EMAIL = re.compile(rb"[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@([A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.[A-Za-z]{2,24})\b")
# Placeholder domains (RFC 2606 and their like).
EMAIL_OK_DOMAINS = ("example.com", "example.org", "example.net", "example", "test", "invalid",
                    "localhost")
HOME = re.compile(rb"/Users/([^/\s\"'`<>(){}\[\]$*]+)/")
SECRETS = (
    ("key sk-", re.compile(rb"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}")),
    ("token ghp_", re.compile(rb"(?<![A-Za-z0-9])ghp_[A-Za-z0-9]{20,}")),
    ("token xox", re.compile(rb"(?<![A-Za-z0-9])xox[abposr]-[A-Za-z0-9-]{10,}")),
    ("key AKIA", re.compile(rb"(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}(?![0-9A-Z])")),
    ("private key", re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)
WORD = re.compile(rb"[A-Za-z0-9]+")


def _hash(word: bytes) -> str:
    return hashlib.sha256(word.lower()).hexdigest()


def deny_words() -> list[bytes]:
    """The running user's name and their home folder's name, looked for as
    any part of a word, when they are not one of the invented names."""
    names = {getpass.getuser(), os.path.basename(os.path.expanduser("~").rstrip("/"))}
    return sorted(n.lower().encode() for n in names
                  if n and len(n) >= 3 and n.lower() not in INVENTED_HOMES)


def _is_binary(data: bytes) -> bool:
    return b"\0" in data[:8192]


def scan_file(rel: str, data: bytes, words: list[bytes], hashes=DENY_HASHES,
              allowed_homes: dict | None = None) -> list[str]:
    """What is wrong with one exported file, one ``<rel>:<line>: <what>`` per
    finding. ``allowed_homes`` collects the invented home names seen."""
    found: list[str] = []
    if len(data) > MAX_BYTES and rel not in BIG_OK:
        found.append(f"{rel}: {len(data)} bytes, over {MAX_BYTES} and not in BIG_OK")
    if rel.lower().endswith(MEDIA_EXT) and rel not in MEDIA_OK:
        found.append(f"{rel}: a picture or film not in MEDIA_OK")
    binary = _is_binary(data)
    lines = [data] if binary else data.split(b"\n")
    for n, line in enumerate(lines, 1):
        where = rel if binary else f"{rel}:{n}"
        low = line.lower()
        if rel == ".gitignore":
            for w in GITIGNORE_DENY:
                if w in low:
                    found.append(f"{where}: {w.decode()!r} in the .gitignore")
        for w in words:
            if w in low:
                found.append(f"{where}: the user's name {w.decode()!r}")
        if hashes:
            for m in WORD.finditer(line):
                if _hash(m.group()) in hashes:
                    found.append(f"{where}: one of the owner's names (DENY_HASHES)")
        if binary:
            continue
        for m in HOME.finditer(line) if b"/Users/" in line else ():
            name = m.group(1).decode("utf-8", "replace")
            if name in INVENTED_HOMES:
                if allowed_homes is not None:
                    allowed_homes[name] = allowed_homes.get(name, 0) + 1
            else:
                found.append(f"{where}: a home folder /Users/{name}/")
        for m in EMAIL.finditer(line) if b"@" in line else ():
            addr = m.group().decode("utf-8", "replace")
            domain = m.group(1).decode("ascii", "replace").lower()
            if "noreply" in addr.lower() or any(domain == d or domain.endswith("." + d)
                                                for d in EMAIL_OK_DOMAINS):
                continue
            found.append(f"{where}: an email address {addr}")
        for what, pat in SECRETS:
            if pat.search(line):
                found.append(f"{where}: something shaped like a {what}")
    return found


def scan(root: str, words: list[bytes] | None = None, hashes=DENY_HASHES):
    """Every file under ``root``: (findings, invented home names seen with
    their counts)."""
    words = deny_words() if words is None else words
    findings: list[str] = []
    homes: dict[str, int] = {}
    for dirpath, dirs, files in os.walk(root):
        dirs.sort()
        for f in sorted(files):
            path = os.path.join(dirpath, f)
            with open(path, "rb") as fh:
                data = fh.read()
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            findings += scan_file(rel, data, words, hashes, homes)
    return findings, homes


# --------------------------------------------------------------------------
# The export
# --------------------------------------------------------------------------


def _git(repo: str, *args: str, data: bytes | None = None) -> bytes:
    out = subprocess.run(["git", "-C", repo, *args], input=data, capture_output=True)
    if out.returncode != 0:
        sys.exit(f"git {' '.join(args)}: {out.stderr.decode(errors='replace').strip()}")
    return out.stdout


def tracked(repo: str, ref: str) -> dict[str, tuple[str, str]]:
    """Every file git tracks at ``ref``: path -> (mode, blob id)."""
    out = {}
    for rec in _git(repo, "ls-tree", "-r", "-z", "--full-tree", ref).split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        mode, kind, blob = meta.decode().split()
        if kind == "blob":
            out[path.decode("utf-8")] = (mode, blob)
    return out


def selected(paths) -> list[str]:
    """The allow-list applied to ``paths``."""
    return sorted(p for p in paths if p not in EXCLUDED and (
        p.startswith(FOLDERS) or p in FILES or p in EXTRA))


def _read_blobs(repo: str, blobs: list[str]) -> dict[str, bytes]:
    out = subprocess.run(["git", "-C", repo, "cat-file", "--batch"],
                         input="".join(b + "\n" for b in blobs).encode(),
                         capture_output=True, check=True).stdout
    got, i = {}, 0
    for blob in blobs:
        nl = out.index(b"\n", i)
        oid, _kind, size = out[i:nl].decode().split()
        start = nl + 1
        got[oid] = out[start:start + int(size)]
        i = start + int(size) + 1
    return got


def _build_release(repo: str):
    spec = importlib.util.spec_from_file_location(
        "build_release", os.path.join(repo, "tools", "build_release.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SOURCE_SECTION = """
---

## 源代码

这个仓库里是 Orbit 的源代码和测试。

- `src/orbital_plugin/`：Orbit 本身（命令行、钩子、仪表盘的服务端）。
- `plugin/`：Claude Code、Codex 等智能体安装用的插件包，由 `tools/render_packages.py` 生成。
- `web/`：仪表盘和启动器的网页前端。
- `vendor/`：从 [Orbital 应用](https://github.com/zqiren/Orbital)原样复制过来的代码，由 `tools/sync_from_app.py` 写入，不在这里修改。
- `tests/`：Python 测试，`tests/fixtures/` 里是编造的会话数据。
- `tools/`：生成、同步、打包用的脚本。

运行测试（需要 [uv](https://docs.astral.sh/uv/)、Node.js 22.18 或更高版本和 pnpm）：

```
uv sync
uv run pytest
cd web && node --test tests/*.test.ts
```

构建发布包（只支持 Apple 芯片的 Mac）：先 `cd web && pnpm install && pnpm build`，再运行

```
uv run python tools/build_release.py --base-url <发布地址> --python <python-build-standalone 3.12 压缩包> --wheels <依赖 wheel 文件夹>
```

`uv run python tools/build_release.py --help` 列出全部选项。

许可证：GPL-3.0-or-later，见 `LICENSE`。

## Source

This repository holds Orbit's source code and tests.

- `src/orbital_plugin/`: Orbit itself (the command, the hooks, the dashboard's server).
- `plugin/`: the plugin packages Claude Code, Codex and the other agents install, written by `tools/render_packages.py`.
- `web/`: the dashboard's and the launcher's web front end.
- `vendor/`: code copied unchanged from the [Orbital app](https://github.com/zqiren/Orbital) by `tools/sync_from_app.py`; never edited here.
- `tests/`: the Python tests; `tests/fixtures/` holds invented sessions.
- `tools/`: scripts that generate, sync and build.

Run the tests (needs [uv](https://docs.astral.sh/uv/), Node.js 22.18 or later and pnpm):

```
uv sync
uv run pytest
cd web && node --test tests/*.test.ts
```

Build the release (Apple-silicon Macs only): first `cd web && pnpm install && pnpm build`, then run

```
uv run python tools/build_release.py --base-url <release address> --python <python-build-standalone 3.12 tarball> --wheels <folder of dependency wheels>
```

`uv run python tools/build_release.py --help` lists every option.

License: GPL-3.0-or-later, see `LICENSE`.
"""


def readme(repo: str, files: dict[str, bytes]) -> str:
    """The install page for ``PUBLIC_URL``, as the release build writes it,
    from the exported copies of its two documents, and the source section."""
    br = _build_release(repo)
    page = br.texts(PUBLIC_URL, files["docs/install-prompt.md"].decode("utf-8"),
                    files["docs/release-readme.md"].decode("utf-8"))["README.md"]
    return page.rstrip("\n") + "\n" + SOURCE_SECTION


def export(repo: str, ref: str, out: str) -> list[str]:
    """Write the snapshot of ``ref`` into ``out`` (missing or empty). The
    paths written, relative to ``out``."""
    if os.path.exists(out) and os.listdir(out):
        sys.exit(f"{out} is not empty; give a new or empty folder")
    have = tracked(repo, ref)
    missing = [p for p in (*FILES, *EXTRA, *COPIES) if p not in have]
    if missing:
        sys.exit(f"not tracked at {ref}: {', '.join(missing)}")
    paths = selected(have)
    blobs = _read_blobs(repo, sorted({have[p][1] for p in paths}))
    files = {p: blobs[have[p][1]] for p in paths}
    written = []

    def put(rel: str, data: bytes, mode: str = "100644") -> None:
        dest = os.path.join(out, *rel.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if mode == "120000":
            os.symlink(data.decode("utf-8"), dest)
        else:
            with open(dest, "wb") as fh:
                fh.write(data)
            if mode == "100755":
                os.chmod(dest, 0o755)
        written.append(rel)

    for p in paths:
        put(p, files[p], have[p][0])
    for src, dest in COPIES.items():
        put(dest, files[src])
    put("README.md", readme(repo, files).encode("utf-8"))
    put(".gitignore", GITIGNORE.encode("utf-8"))
    return sorted(written)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, help="a new or empty folder")
    ap.add_argument("--ref", default="HEAD", help="the commit to export (default HEAD)")
    ap.add_argument("--repo", default=REPO, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    out = os.path.abspath(args.out)
    commit = _git(args.repo, "rev-parse", "--verify", args.ref + "^{commit}").decode().strip()
    written = export(args.repo, commit, out)
    size = sum(os.lstat(os.path.join(out, p)).st_size for p in written)
    print(f"exported {len(written)} files, {size / 1e6:.1f} MB ({size} bytes), "
          f"from {commit[:12]} into {out}")
    print(f"added outside the folders: {', '.join(EXTRA)}; "
          f"excluded: {', '.join(EXCLUDED) or 'nothing'}")
    findings, homes = scan(out)
    print("home folders allowed as invented: "
          + (", ".join(f"/Users/{n}/ ({c})" for n, c in sorted(homes.items())) or "none seen")
          + f"; allow-list: {', '.join(sorted(INVENTED_HOMES))}")
    if findings:
        print(f"scan FAILED: {len(findings)} finding(s)", file=sys.stderr)
        for f in findings:
            print("  " + f, file=sys.stderr)
        return 1
    print("scan: nothing found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
