# SPDX-License-Identifier: GPL-3.0-or-later
"""``tools/build_release.py``: the bundle names no folder of the machine that
built it (the build's temporary folder, the builder's home). Measured on a
real bundle of 2026-11-27: 470 files named the build's temporary folder
(every compiled module, pip's two command scripts, ``direct_url.json``) and
358 named the builder's home (the library's name and the build data of the
uv-installed Python it was made from, and that Python's own compiled
modules). Each step is checked here on a small folder of its own.

The release's address is one value given to the build (``--base-url``),
written into ``install.sh``, the page and the ready-to-paste prompts with no
mark left; ``install.sh`` stops with one line, writing nothing, on anything
but an Apple-silicon Mac."""

from __future__ import annotations

import importlib.util
import marshal
import os
import py_compile
import shutil
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _br():
    spec = importlib.util.spec_from_file_location(
        "build_release", os.path.join(REPO, "tools", "build_release.py"))
    br = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(br)
    return br


def _bundle(tmp_path):
    """A bundle's root in a build folder: ``<work>/py/cpython/``."""
    work = tmp_path / "orbit-release-x"
    root = work / "py" / "cpython"
    (root / "bin").mkdir(parents=True)
    (root / "lib" / "python3.12" / "site-packages").mkdir(parents=True)
    return str(work), str(root)


def test_pip_s_records_of_the_build_folder_are_dropped(tmp_path):
    br = _br()
    work, root = _bundle(tmp_path)
    py = os.path.join(root, "bin", "python3")
    with open(py, "w") as fh:
        fh.write("binary")
    os.symlink("python3", os.path.join(root, "bin", "python"))
    for name in ("orbit", "bottle"):        # pip's scripts: the build folder's Python
        with open(os.path.join(root, "bin", name), "w") as fh:
            fh.write(f"#!{py}\nimport sys\n")
    with open(os.path.join(root, "bin", "own"), "w") as fh:
        fh.write("#!/bin/sh\necho own\n")
    info = os.path.join(root, "lib", "python3.12", "site-packages", "orbital_plugin-0.0.1.dist-info")
    os.makedirs(info)
    for name in ("direct_url.json", "RECORD", "METADATA"):
        with open(os.path.join(info, name), "w") as fh:
            fh.write(f'{{"url": "file://{work}/wheel/x.whl"}}' if name == "direct_url.json" else "x")
    gone = br.drop_build_records(root, work)
    assert sorted(gone) == ["bin/bottle", "bin/orbit",
                            "lib/python3.12/site-packages/orbital_plugin-0.0.1.dist-info/direct_url.json"]
    assert sorted(os.listdir(os.path.join(root, "bin"))) == ["own", "python", "python3"]
    assert sorted(os.listdir(info)) == ["METADATA", "RECORD"]


def _code(pyc: str):
    with open(pyc, "rb") as fh:
        return marshal.loads(fh.read()[16:])


@pytest.mark.skipif(sys.version_info[:2] != (3, 12), reason="the bundle's Python is 3.12")
def test_modules_are_compiled_without_the_build_folder(tmp_path):
    br = _br()
    work, root = _bundle(tmp_path)
    lib = os.path.join(root, "lib", "python3.12")
    src = os.path.join(lib, "site-packages", "m.py")
    with open(src, "w") as fh:
        fh.write("X = 1\n")
    # One the Python came with, compiled where uv installed it.
    std = os.path.join(lib, "s.py")
    with open(std, "w") as fh:
        fh.write("Y = 2\n")
    py_compile.compile(std, dfile="/Users/someone/.local/share/uv/python/cpython/lib/python3.12/s.py")
    assert br.compile_ahead(sys.executable, root) == []
    for path, rel in ((src, "lib/python3.12/site-packages/m.py"), (std, "lib/python3.12/s.py")):
        pyc = os.path.join(os.path.dirname(path), "__pycache__",
                           os.path.basename(path)[:-3] + ".cpython-312.pyc")
        assert _code(pyc).co_filename == rel
        with open(pyc, "rb") as fh:
            data = fh.read()
        assert work.encode() not in data and b"/Users/someone" not in data
    assert br.machine_paths(root, [work, "/Users/someone"]) == []


def _sysconfig(root: str, prefix: str) -> str:
    path = os.path.join(root, "lib", "python3.12", "_sysconfigdata__darwin_darwin.py")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("# system configuration generated and used by the sysconfig module\n"
                 "build_time_vars = {\n"
                 f'    "BINDIR": "{prefix}/bin",\n'
                 "    \"CONFIG_ARGS\": \"'--prefix=/install' '--enable-shared'\",\n"
                 f'    "LIBDIR": "{prefix}/lib",\n'
                 f'    "prefix": "{prefix}",\n'
                 "}\n")
    return path


def test_a_python_uv_installed_gets_install_back(tmp_path):
    br = _br()
    _work, root = _bundle(tmp_path)
    uv = "/Users/someone/.local/share/uv/python/cpython-3.12.11-macos-aarch64-none"
    path = _sysconfig(root, uv)
    assert br.undo_uv_paths(root) == uv
    text = open(path, encoding="utf-8").read()
    assert uv not in text
    assert '"prefix": "/install"' in text and '"LIBDIR": "/install/lib"' in text
    # python-build-standalone's own archive: nothing to do
    assert br.undo_uv_paths(root) is None
    assert open(path, encoding="utf-8").read() == text


@pytest.mark.skipif(not (shutil.which("otool") and shutil.which("install_name_tool")),
                    reason="macOS's own tools")
def test_the_library_of_a_python_uv_installed_is_renamed_and_still_loads(tmp_path):
    br = _br()
    _work, root = _bundle(tmp_path)
    lib = os.path.join(sys.base_prefix, "lib", "libpython3.12.dylib")
    if not os.path.isfile(lib):
        pytest.skip("this Python has no shared library")
    ident = subprocess.run(["otool", "-D", lib], capture_output=True, text=True,
                           check=True).stdout.splitlines()[-1].strip()
    if ident.startswith(br.PBS_PREFIX + "/"):
        pytest.skip("this Python was not installed by uv")
    prefix = ident[:-len("/lib/libpython3.12.dylib")]
    copy = os.path.join(root, "lib", "libpython3.12.dylib")
    shutil.copy2(lib, copy)
    _sysconfig(root, prefix)
    assert br.undo_uv_paths(root) == prefix
    got = subprocess.run(["otool", "-D", copy], capture_output=True, text=True,
                         check=True).stdout.splitlines()[-1].strip()
    assert got == "/install/lib/libpython3.12.dylib"
    assert subprocess.run(["codesign", "--verify", copy], capture_output=True).returncode == 0
    assert br.machine_paths(root, [prefix]) == []


def test_files_that_name_this_machine_s_folders_are_found(tmp_path):
    br = _br()
    work, root = _bundle(tmp_path)
    home = "/Users/someone"
    files = {"a.txt": f"see {home}/notes", "b.bin": b"\x00\x01" + work.encode() + b"/x\x00",
             "c.txt": "/Users/someone2/elsewhere and /Users/someones", "d.txt": "/var/folders and /tmp",
             "e.txt": f"ends with {home}"}
    for name, data in files.items():
        with open(os.path.join(root, name), "wb") as fh:
            fh.write(data if isinstance(data, bytes) else data.encode())
    os.symlink(os.path.join(home, "x"), os.path.join(root, "link"))
    assert br.machine_paths(root, [work, home, "", "/"]) == ["a.txt", "b.bin", "e.txt"]


# --------------------------------------------------------------------------
# The address, the page and the prompts
# --------------------------------------------------------------------------

GITHUB = "https://github.com/someone/orbit/releases/latest/download"


def test_the_address_is_checked():
    br = _br()
    assert br.base_url(GITHUB + "/") == GITHUB
    assert br.base_url("  " + GITHUB + "  ") == GITHUB
    assert br.base_url("http://127.0.0.1:18734/a/b/releases/latest/download") \
        == "http://127.0.0.1:18734/a/b/releases/latest/download"
    for bad in ("", "github.com/someone/orbit", "ftp://example.com/x",
                "http://example.com/x",                 # http only on this machine
                GITHUB + "?x=1", GITHUB + "#x",
                GITHUB + "/$(id)", GITHUB + '/"x', GITHUB + "/a b", GITHUB + "/`x`",
                "https://example.com/x}y"):
        with pytest.raises(ValueError):
            br.base_url(bad)


def _texts(br, url=GITHUB):
    with open(br.PROMPT_DOC, encoding="utf-8") as fh:
        prompt_doc = fh.read()
    with open(br.PAGE_DOC, encoding="utf-8") as fh:
        page_doc = fh.read()
    return br.texts(url, prompt_doc, page_doc)


def test_the_build_writes_the_address_everywhere_and_leaves_no_mark():
    br = _br()
    made = _texts(br)
    assert sorted(made) == ["README.md", "install.sh", "prompt-en.txt", "prompt-zh.txt"]
    command = f"curl -fsSL {GITHUB}/install.sh | sh && ~/.local/bin/orbit first-run"
    for name in ("prompt-zh.txt", "prompt-en.txt", "README.md"):
        assert command in made[name], name
    for name, text in made.items():
        assert "{{" not in text and "}}" not in text.replace("${ORBIT_BASE_URL:-", ""), name
    assert f'BASE="${{ORBIT_BASE_URL:-{GITHUB}}}"' in made["install.sh"]
    # The page carries both prompts whole, Chinese first.
    page = made["README.md"]
    assert made["prompt-zh.txt"].strip() in page and made["prompt-en.txt"].strip() in page
    assert page.index(made["prompt-zh.txt"].strip()) < page.index(made["prompt-en.txt"].strip())
    assert made["prompt-zh.txt"].startswith("帮我装上 Orbit")
    assert made["prompt-en.txt"].startswith("Set up Orbit for me.")
    # The owner's words: "continue", never "resume"; never "saves tokens".
    for name in ("README.md", "prompt-en.txt"):
        low = made[name].lower()
        assert "resume" not in low and "saves tokens" not in low and "save tokens" not in low


def test_a_page_or_prompt_that_keeps_a_mark_stops_the_build():
    br = _br()
    with open(br.PROMPT_DOC, encoding="utf-8") as fh:
        prompt_doc = fh.read()
    with pytest.raises(ValueError, match="README.md"):
        br.texts(GITHUB, prompt_doc, "# Orbit\n{{PROMPT_ZH}}\n{{SOMETHING}}\n")
    with pytest.raises(ValueError, match="install-prompt.md"):
        br.texts(GITHUB, "## 中文\nno block\n", "{{PROMPT_ZH}}")


def test_the_release_s_files_are_flat_asset_names():
    """A GitHub release serves its assets by their own name, flat, at
    ``<repo>/releases/latest/download/<name>``; ``install.sh`` asks for the
    archive by the name the build gives it."""
    br = _br()
    assert br.ARCHIVE == "orbit-macos-arm64.tar.gz"
    assert f"NAME={br.ARCHIVE}\n" in br.INSTALL_SH
    assert 'curl -fsSL "$BASE/$NAME"' in br.INSTALL_SH      # -L: GitHub redirects twice
    for name in (br.ARCHIVE, "install.sh", "SHA256SUMS"):
        assert "/" not in name and name == name.strip()


def _shim(folder, name, script):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path, "w") as fh:
        fh.write("#!/bin/sh\n" + script + "\n")
    os.chmod(path, 0o755)


@pytest.mark.parametrize("system,machine,arm64", [
    ("Linux", "x86_64", None), ("Linux", "aarch64", None), ("Darwin", "x86_64", None),
    ("Darwin", "x86_64", "0"), ("MINGW64_NT-10.0", "x86_64", None)])
def test_install_sh_on_anything_but_an_apple_silicon_mac_says_so_and_changes_nothing(
        tmp_path, system, machine, arm64):
    br = _br()
    script = tmp_path / "install.sh"
    script.write_text(br.texts(GITHUB, open(br.PROMPT_DOC, encoding="utf-8").read(),
                               "{{PROMPT_ZH}}")["install.sh"])
    shims = str(tmp_path / "shims")
    _shim(shims, "uname", f'case "$1" in -m) echo {machine};; *) echo {system};; esac')
    _shim(shims, "sysctl", f"echo {arm64}" if arm64 is not None else "exit 1")
    _shim(shims, "curl", "echo curl ran >&2; exit 9")
    home = tmp_path / "home"
    home.mkdir()
    done = subprocess.run(["/bin/sh", str(script)], capture_output=True, text=True,
                          env={"HOME": str(home), "PATH": shims + ":/usr/bin:/bin"})
    assert done.returncode == 1
    assert done.stdout == ""
    assert done.stderr == "Orbit is for Apple-silicon Macs only for now. Nothing was installed.\n"
    assert list(home.iterdir()) == []


@pytest.mark.parametrize("machine,arm64", [("arm64", "1"), ("x86_64", "1")])
def test_install_sh_goes_on_on_an_apple_silicon_mac_also_under_rosetta(tmp_path, machine, arm64):
    br = _br()
    script = tmp_path / "install.sh"
    script.write_text(br.texts(GITHUB, open(br.PROMPT_DOC, encoding="utf-8").read(),
                               "{{PROMPT_ZH}}")["install.sh"])
    shims = str(tmp_path / "shims")
    _shim(shims, "uname", f'case "$1" in -m) echo {machine};; *) echo Darwin;; esac')
    _shim(shims, "sysctl", f"echo {arm64}")
    _shim(shims, "curl", 'echo "curl $*" >&2; exit 9')       # stops it at the download
    home = tmp_path / "home"
    home.mkdir()
    done = subprocess.run(["/bin/sh", str(script)], capture_output=True, text=True,
                          cwd=str(tmp_path), env={"HOME": str(home), "PATH": shims + ":/usr/bin:/bin"})
    assert done.returncode == 9
    assert f"curl -fsSL {GITHUB}/orbit-macos-arm64.tar.gz -o " in done.stderr
    assert "Apple-silicon" not in done.stderr
