# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the self-contained release for this Mac: its own Python 3.12, the
plugin's wheel and its dependencies, the marketplace folder both agents
install from (inside the wheel, ``orbital_plugin/marketplace``), a launcher,
and ``install.sh``. Built locally only; nothing is published.

    .venv/bin/python tools/build_release.py \\
        --base-url https://github.com/<owner>/<repo>/releases/latest/download \\
        --python <python-build-standalone cpython-3.12 macOS tarball> \\
        --wheels <folder of dependency wheels> [--out dist/release]

``--base-url`` is the one public address: the folder (a GitHub release's
``latest/download``) that serves ``install.sh`` and the archive under their
own flat names. With ``--texts-only`` (and no ``--python``, ``--wheels``)
only the files that name the address are written again, beside an archive
already built, so an archive that was tried can be given its address later.

Writes into ``--out`` (git-ignored ``dist/``):

* ``orbit-macos-arm64.tar.gz``: one folder, ``orbit/``, holding the
  Python with the plugin installed into its own ``site-packages`` and
  ``orbit/orbit``, the launcher ``install.sh`` links into
  ``~/.local/bin``;
* ``install.sh``: on an Apple-silicon Mac only (anything else gets one
  line and no change), unpacks that archive into ``~/.local/share/orbit``
  (from beside itself, else from the address, or ``$ORBIT_BASE_URL``) and
  links the command;
* ``SHA256SUMS``: the archive's and ``install.sh``'s;
* ``README.md``: the page the prompt is copied from (the README of the
  public releases repository), from ``docs/release-readme.md``;
* ``prompt-zh.txt``, ``prompt-en.txt``: the prompt ready to paste, from
  ``docs/install-prompt.md``.

The release's assets are the archive, ``install.sh`` and ``SHA256SUMS``.
Nothing written keeps the address mark ``{{INSTALL_URL}}`` or any other
``{{...}}``: the build stops if one does.

Trimmed, as docs/evidence/one-paste-install/REPORT.md §4 measured: pip and
the other installers, PyObjC's test suite, Tcl/Tk and tkinter, IDLE, the
test suite, headers and manual pages. Every module is compiled ahead, so a
hook never compiles on first use.

Nothing in the archive names a folder of the machine that built it (the
build's own temporary folder, the builder's home): the modules are
compiled with the build folder stripped from their recorded names, pip's
own records of the install (its command scripts in ``bin/``, whose first
line is the build folder's Python, and ``direct_url.json``) are removed, a
Python uv installed gets python-build-standalone's own ``/install`` back
where uv wrote its install folder (``undo_uv_paths``), and the build stops
when a file still names one (``machine_paths``).

No network: ``--python`` and ``--wheels`` are files already on this machine
(the dependency wheels can be made with ``pip download``); ``uv build
--offline`` makes the plugin's own wheel. One build per Mac architecture.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import re
import tarfile
import tempfile
import urllib.parse

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = "python3.12"

LAUNCHER = """#!/bin/sh
# Orbit: its own Python, nothing else needed.
D="$(cd "$(dirname "$(readlink "$0" || echo "$0")")" 2>/dev/null && pwd)"
[ -x "$D/bin/python3" ] || D="$HOME/.local/share/orbit"
exec "$D/bin/python3" -I -c 'import sys; from orbital_plugin.cli import main; sys.exit(main())' "$@"
"""

# The address mark, in the prompt, the page and ``install.sh``.
URL_MARK = "{{INSTALL_URL}}"
PROMPT_DOC = os.path.join(REPO, "docs", "install-prompt.md")
PAGE_DOC = os.path.join(REPO, "docs", "release-readme.md")
# The one build there is (``arch()`` on the Mac that builds it).
ARCHIVE = "orbit-macos-arm64.tar.gz"

# Only an Apple-silicon Mac, told apart also in a shell under Rosetta (whose
# ``uname -m`` says x86_64); anything else is told so in one line before
# anything is written, and the exit stops the prompt's ``&& orbit first-run``.
INSTALL_SH = r"""#!/bin/sh
# Orbit installer for Apple-silicon Macs: curl -fsSL {{INSTALL_URL}}/install.sh | sh
# Puts the orbit command in ~/.local/bin; it brings its own Python.
set -e
BASE="${ORBIT_BASE_URL:-{{INSTALL_URL}}}"
NAME=orbit-macos-arm64.tar.gz
if [ "$(uname -s)" != Darwin ] || { [ "$(uname -m)" != arm64 ] &&
    [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" != 1 ]; }; then
  echo "Orbit is for Apple-silicon Macs only for now. Nothing was installed." >&2
  exit 1
fi
DEST="$HOME/.local/share/orbit"; BIN="$HOME/.local/bin"
mkdir -p "$HOME/.local/share" "$BIN"
HERE=""
[ -f "$0" ] && HERE="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
if [ -n "$HERE" ] && [ -f "$HERE/$NAME" ]; then
  ARCHIVE="$HERE/$NAME"
else
  ARCHIVE="$TMP/$NAME"
  curl -fsSL "$BASE/$NAME" -o "$ARCHIVE"
fi
rm -rf "$DEST.new"; mkdir "$DEST.new"
tar xzf "$ARCHIVE" -C "$DEST.new" --strip-components 1
rm -rf "$DEST"; mv "$DEST.new" "$DEST"
ln -sf "$DEST/orbit" "$BIN/orbit"
echo "Installed: $BIN/orbit ($("$BIN/orbit" --version))"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Note: $BIN is not on this shell's PATH; Orbit's hooks find it anyway." ;; esac
"""

# Removed from the bundle (paths relative to its root; globs allowed).
TRIM = [
    "bin/pip*", "bin/idle*", "bin/pydoc*", "bin/2to3*", "bin/python3*-config",
    "include", "share", "lib/pkgconfig", "lib/tcl*", "lib/tk*", "lib/itcl*", "lib/thread*",
    "lib/libtcl*", "lib/libtk*",
    f"lib/{PY}/config-3.12-darwin", f"lib/{PY}/test", f"lib/{PY}/idlelib",
    f"lib/{PY}/tkinter", f"lib/{PY}/turtledemo", f"lib/{PY}/ensurepip", f"lib/{PY}/lib2to3",
    f"lib/{PY}/lib-dynload/_tkinter*", f"lib/{PY}/lib-dynload/_test*",
    f"lib/{PY}/lib-dynload/xxlimited*", f"lib/{PY}/lib-dynload/_xxtestfuzz*",
    f"lib/{PY}/site-packages/pip", f"lib/{PY}/site-packages/pip-*",
    f"lib/{PY}/site-packages/setuptools*", f"lib/{PY}/site-packages/_distutils_hack",
    f"lib/{PY}/site-packages/PyObjCTest", f"lib/{PY}/site-packages/*/PyObjCTest",
]


def run(argv, **kw):
    print("+", " ".join(str(a) for a in argv), flush=True)
    subprocess.run([str(a) for a in argv], check=True, **kw)


def arch() -> str:
    return {"arm64": "arm64", "x86_64": "x86_64"}.get(platform.machine(), platform.machine())


def build_wheel(out: str) -> str:
    """The plugin's wheel, with the marketplace folder rendered fresh first."""
    run([sys.executable, os.path.join(REPO, "tools", "render_packages.py")],
        stdout=subprocess.DEVNULL)
    if not os.path.isfile(os.path.join(REPO, "src", "orbital_plugin", "static", "index.html")):
        sys.exit("The web build is missing: run `pnpm -C web build` first.")
    run(["uv", "build", "--wheel", "--offline", "--out-dir", out], cwd=REPO)
    (wheel,) = [os.path.join(out, f) for f in os.listdir(out) if f.endswith(".whl")]
    return wheel


def unpack_python(tarball: str, dest: str) -> str:
    with tarfile.open(tarball) as tf:
        tf.extractall(dest, filter="tar")
    tops = [d for d in os.listdir(dest) if os.path.isdir(os.path.join(dest, d))
            and not d.startswith(".")]
    if len(tops) != 1:
        sys.exit(f"{tarball}: expected one folder at the top, found {tops}")
    root = os.path.join(dest, tops[0])
    if os.path.isdir(os.path.join(root, "install")):      # a "full" archive
        root = os.path.join(root, "install")
    if not os.path.isfile(os.path.join(root, "bin", "python3")):
        sys.exit(f"{tarball} has no bin/python3")
    # A Python uv downloaded carries this marker (PEP 668); this one is the
    # bundle's own, so the plugin goes into its site-packages.
    marker = os.path.join(root, "lib", PY, "EXTERNALLY-MANAGED")
    if os.path.exists(marker):
        os.remove(marker)
    undo_uv_paths(root)
    return root


# python-build-standalone's install folder, which its archives record.
PBS_PREFIX = "/install"


def _build_prefix(path: str) -> str | None:
    """``prefix`` of a ``_sysconfigdata_*.py`` (a dict literal, read as data)."""
    import ast
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "build_time_vars" for t in node.targets):
            value = ast.literal_eval(node.value)
            prefix = value.get("prefix") if isinstance(value, dict) else None
            return prefix if isinstance(prefix, str) else None
    return None


def undo_uv_paths(root: str) -> str | None:
    """A Python uv installed (``uv python install``, the one a machine
    with no network has) has uv's install folder, under the builder's home,
    where python-build-standalone wrote ``/install``: in its build data
    (``_sysconfigdata_*.py``) and in its shared library's own name. Both are
    put back; the library is signed again (ad hoc, as it was). Returns the
    folder that was replaced, or None when the Python records ``/install``."""
    import glob
    datas = glob.glob(os.path.join(root, "lib", PY, "_sysconfigdata_*.py"))
    prefix = None
    for path in datas:
        prefix = prefix or _build_prefix(path)
    if not prefix or prefix == PBS_PREFIX:
        return None
    for path in datas:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace(prefix, PBS_PREFIX))
    for lib in glob.glob(os.path.join(root, "lib", "libpython*.dylib")):
        if os.path.islink(lib):
            continue
        try:
            ident = subprocess.run(["otool", "-D", lib], capture_output=True, text=True,
                                   check=True).stdout.splitlines()[-1].strip()
            if ident.startswith(prefix + "/"):
                run(["install_name_tool", "-id", PBS_PREFIX + ident[len(prefix):], lib],
                    stderr=subprocess.DEVNULL)
                run(["codesign", "--force", "--sign", "-", lib])
        except (OSError, subprocess.CalledProcessError, IndexError):
            pass            # machine_paths stops the build if the name is still there
    return prefix


def drop_build_records(root: str, work: str) -> list[str]:
    """pip's records of this install that name the build folder: the command
    scripts it wrote in ``bin/`` (their first line is the build folder's
    Python, gone once the build ends: they cannot run; the command is
    ``orbit/orbit``) and ``direct_url.json`` (where the wheel was). The
    files removed, relative to ``root``."""
    import glob
    gone = []
    stamp = ("#!" + work).encode()
    bindir = os.path.join(root, "bin")
    for name in sorted(os.listdir(bindir)) if os.path.isdir(bindir) else []:
        path = os.path.join(bindir, name)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        with open(path, "rb") as fh:
            first = fh.readline()
        if first.startswith(stamp):
            os.remove(path)
            gone.append(os.path.relpath(path, root))
    for path in glob.glob(os.path.join(root, "lib", PY, "site-packages", "*.dist-info",
                                       "direct_url.json")):
        os.remove(path)
        gone.append(os.path.relpath(path, root))
    return gone


def compile_ahead(python: str, root: str) -> list[str]:
    """Every module compiled ahead (``-f``: also the ones a Python came with,
    compiled where it was installed), each recording its name relative to
    the bundle (``-s``), not the build folder. The files that are not Python
    (a few templates in the dependencies; compileall says so with its exit
    code, which is not a failure)."""
    done = subprocess.run([python, "-I", "-m", "compileall", "-f", "-q", "-j", "0",
                           "-s", root, os.path.join(root, "lib", PY)],
                          capture_output=True, text=True)
    bad = [ln for ln in done.stdout.splitlines() if ln.startswith("*** Error compiling")]
    return [b.split("'")[1] for b in bad if "'" in b]


def machine_paths(root: str, folders: list[str]) -> list[str]:
    """The files under ``root`` that name one of ``folders`` (the build's
    own folder, the builder's home), relative to ``root``."""
    needles = sorted({f.rstrip(os.sep).encode() for f in folders
                      if f and f.rstrip(os.sep) not in ("", os.sep)}, key=len)
    hits = []
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            path = os.path.join(dirpath, f)
            if os.path.islink(path):
                continue
            with open(path, "rb") as fh:
                data = fh.read()
            if any(n + b"/" in data or data.endswith(n) for n in needles):
                hits.append(os.path.relpath(path, root))
    return sorted(hits)


def trim(root: str) -> None:
    import glob
    for pattern in TRIM:
        for path in glob.glob(os.path.join(root, pattern)):
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
    # macOS resource-fork copies (``._name``) some archives carry.
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            if f.startswith("._"):
                os.remove(os.path.join(dirpath, f))
    # The dependencies' own test suites.
    for dirpath, dirs, _files in os.walk(os.path.join(root, "lib", PY, "site-packages")):
        for d in [d for d in dirs if d == "tests"]:
            shutil.rmtree(os.path.join(dirpath, d))
            dirs.remove(d)


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------
# The texts that name the address
# --------------------------------------------------------------------------

LOOPBACK = ("127.0.0.1", "localhost", "::1")


def base_url(given: str) -> str:
    """The address, checked: ``https`` (``http`` only on this machine, for a
    local try-out), a host, no query or fragment, no trailing ``/``, and
    nothing a shell or a Markdown line would read as its own (it goes into
    ``install.sh``'s ``${ORBIT_BASE_URL:-...}`` and the prompt's command).
    ``ValueError`` names what is wrong."""
    url = (given or "").strip().rstrip("/")
    bad = sorted({c for c in url if c.isspace() or c in "\"'`$\\{}()<>|;&*?[]!#"})
    if bad:
        raise ValueError(f"the address has characters a shell reads: {' '.join(bad)}")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise ValueError("the address must start with https:// and name a host")
    if parts.scheme == "http" and parts.hostname not in LOOPBACK:
        raise ValueError("an http:// address is only for this machine (127.0.0.1); use https://")
    if parts.query or parts.fragment:
        raise ValueError("the address is a folder: no ? or # part")
    return url


def prompts(doc: str) -> dict[str, str]:
    """The prompt's two texts in ``docs/install-prompt.md``: the first code
    block under the heading that starts ``## 中文`` (``zh``, the source of
    truth) and under the one that starts ``## English`` (``en``)."""
    out: dict[str, str] = {}
    for lang, heading in (("zh", "## 中文"), ("en", "## English")):
        m = re.search(r"^" + re.escape(heading) + r".*?^```\n(.*?)^```", doc, re.M | re.S)
        if not m:
            raise ValueError(f"no code block under {heading!r} in install-prompt.md")
        out[lang] = m.group(1).rstrip("\n") + "\n"
    return out


def left_marks(text: str) -> list[str]:
    return sorted(set(re.findall(r"\{\{[A-Z_]+\}\}", text)))


def texts(url: str, prompt_doc: str, page_doc: str) -> dict[str, str]:
    """Every file that names the address, by its name in ``--out``:
    ``install.sh``, ``README.md``, ``prompt-zh.txt``, ``prompt-en.txt``.
    ``ValueError`` when one keeps a ``{{...}}`` mark."""
    said = prompts(prompt_doc)
    page = (page_doc.replace("{{PROMPT_ZH}}", said["zh"].rstrip("\n"))
            .replace("{{PROMPT_EN}}", said["en"].rstrip("\n")))
    out = {"install.sh": INSTALL_SH, "README.md": page,
           "prompt-zh.txt": said["zh"], "prompt-en.txt": said["en"]}
    out = {k: v.replace(URL_MARK, url) for k, v in out.items()}
    for name, text in out.items():
        marks = left_marks(text)
        if marks:
            raise ValueError(f"{name} still has {', '.join(marks)}")
    return out


def write_texts(out: str, url: str) -> list[str]:
    """Write ``texts`` and ``SHA256SUMS`` (the archive's and ``install.sh``'s)
    into ``out``, where the archive already is. The files written."""
    with open(PROMPT_DOC, encoding="utf-8") as fh:
        prompt_doc = fh.read()
    with open(PAGE_DOC, encoding="utf-8") as fh:
        page_doc = fh.read()
    made = texts(url, prompt_doc, page_doc)
    for name, text in made.items():
        with open(os.path.join(out, name), "w", encoding="utf-8") as fh:
            fh.write(text)
    os.chmod(os.path.join(out, "install.sh"), 0o755)
    with open(os.path.join(out, "SHA256SUMS"), "w") as fh:
        for f in (ARCHIVE, "install.sh"):
            fh.write(f"{sha256(os.path.join(out, f))}  {f}\n")
    return [*made, "SHA256SUMS"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base-url", required=True,
                    help="the public address install.sh and the archive are served from, "
                         "https://github.com/<owner>/<repo>/releases/latest/download")
    ap.add_argument("--python", help="python-build-standalone 3.12 tarball")
    ap.add_argument("--wheels", help="folder of the dependencies' wheels")
    ap.add_argument("--texts-only", action="store_true",
                    help="only write the files that name the address, beside an archive "
                         "already in --out")
    ap.add_argument("--out", default=os.path.join(REPO, "dist", "release"))
    args = ap.parse_args()
    try:
        url = base_url(args.base_url)
    except ValueError as e:
        ap.error(f"--base-url: {e}")
    out = os.path.abspath(args.out)
    if args.texts_only:
        if args.python or args.wheels:
            ap.error("--texts-only builds no archive: leave out --python and --wheels")
        if not os.path.isfile(os.path.join(out, ARCHIVE)):
            ap.error(f"--texts-only: no {ARCHIVE} in {out}")
    elif not (args.python and args.wheels):
        ap.error("--python and --wheels are needed to build the archive (or --texts-only)")
    elif arch() != "arm64":
        sys.exit(f"the release is for Apple silicon; this Mac is {arch()}")
    # The texts first: a prompt or a page that cannot be made stops the
    # build before the long part.
    try:
        texts(url, open(PROMPT_DOC, encoding="utf-8").read(),
              open(PAGE_DOC, encoding="utf-8").read())
    except (OSError, ValueError) as e:
        sys.exit(str(e))
    os.makedirs(out, exist_ok=True)
    if not args.texts_only:
        build_archive(args.python, args.wheels, out)
    for f in write_texts(out, url):
        print(os.path.join(out, f))
    size = os.path.getsize(os.path.join(out, ARCHIVE)) / 1e6
    print(f"{os.path.join(out, ARCHIVE)}  {size:.1f} MB")
    print(f"The prompt's command: curl -fsSL {url}/install.sh | sh")
    return 0


def build_archive(python_tarball: str, wheels_folder: str, out: str) -> None:
    """``orbit-macos-arm64.tar.gz`` in ``out``."""
    name = ARCHIVE
    with tempfile.TemporaryDirectory(prefix="orbit-release-") as work:
        wheel = build_wheel(os.path.join(work, "wheel"))
        root = unpack_python(os.path.abspath(python_tarball), os.path.join(work, "py"))
        python = os.path.join(root, "bin", "python3")
        wheels = os.path.abspath(wheels_folder)
        # The plugin's own wheel from this build, never an older one beside
        # the dependencies.
        deps = os.path.join(work, "deps")
        os.makedirs(deps)
        for f in os.listdir(wheels):
            if f.endswith(".whl") and not f.startswith("orbital_plugin-"):
                shutil.copy2(os.path.join(wheels, f), deps)
        run([python, "-m", "pip", "install", "--no-index", "--no-compile", "--find-links", deps,
             "--disable-pip-version-check", "--no-warn-script-location", wheel],
            env={**os.environ, "PIP_NO_INPUT": "1", "PYTHONNOUSERSITE": "1"})
        trim(root)
        drop_build_records(root, work)
        bad = compile_ahead(python, root)
        print(f"compiled ahead; {len(bad)} file(s) not Python: "
              + ", ".join(os.path.basename(b) for b in bad))
        with open(os.path.join(root, "orbit"), "w") as fh:
            fh.write(LAUNCHER)
        os.chmod(os.path.join(root, "orbit"), 0o755)
        # Smoke: the bundle answers, with its own marketplace.
        run([os.path.join(root, "orbit"), "--version"])
        check = subprocess.run(
            [python, "-I", "-c", "from orbital_plugin.core import install; "
             "print(install.marketplace_dir())"], capture_output=True, text=True, check=True)
        if "site-packages/orbital_plugin/marketplace" not in check.stdout:
            sys.exit(f"the bundle's marketplace is not its own: {check.stdout.strip()}")
        # Nothing shipped names this machine's folders.
        home = os.path.expanduser("~")
        named = machine_paths(root, [work, os.path.realpath(work), home, os.path.realpath(home)])
        if named:
            sys.exit(f"{len(named)} file(s) in the bundle name a folder of this machine "
                     f"({work} or {home}), first: " + ", ".join(named[:10]))
        stage = os.path.join(work, "stage")
        os.makedirs(stage)
        os.rename(root, os.path.join(stage, "orbit"))
        archive = os.path.join(out, name)
        with tarfile.open(archive, "w:gz", compresslevel=6) as tf:
            tf.add(os.path.join(stage, "orbit"), arcname="orbit")


if __name__ == "__main__":
    sys.exit(main())
