# SPDX-License-Identifier: GPL-3.0-or-later
"""``tools/export_source.py``: the public snapshot takes only the allow-list,
only from what git tracks at the commit, and its scan stops on a personal
name, a real home folder, an email address, a key, a big file or a picture.
Every name and secret below is invented, and each is put together from parts
so that this file passes the scan itself."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
import subprocess

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ex():
    spec = importlib.util.spec_from_file_location(
        "export_source", os.path.join(REPO, "tools", "export_source.py"))
    ex = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex)
    return ex


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    *args], check=True, capture_output=True)


def _write(root, rel, data):
    path = os.path.join(str(root), *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


PUBLIC = ["src/pkg/a.py", "plugin/p.json", "web/src/x.ts", "vendor/LICENSE", "vendor/NOTICE",
          "tests/test_t.py", "tools/run.sh", "pyproject.toml", "uv.lock",
          "THIRD_PARTY_NOTICES.md", ".gitignore"]
PRIVATE = ["docs/evidence/real.md", "docs/build/report.md", "docs/README.md", "prototypes/p.html",
           "orbital/PROJECT_STATE.md", "AGENTS.md", "uploads/u.txt", "shots/screen.png",
           "notes.md"]


# The private ignore file: it names folders only the private repository has.
PRIVATE_IGNORE = "# Text from the owner's real sessions\ndocs/evidence/x/\n*.pyc\n"


@pytest.fixture
def repo(tmp_path):
    """A small repository shaped like this one, committed, with an untracked
    file and an uncommitted change on top."""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    for rel in PUBLIC + PRIVATE:
        _write(r, rel, f"{rel}\n" if rel != ".gitignore" else PRIVATE_IGNORE)
    for rel in ("tools/build_release.py", "docs/install-prompt.md", "docs/release-readme.md"):
        shutil.copyfile(os.path.join(REPO, *rel.split("/")), _write(r, rel, ""))
    os.chmod(r / "tools" / "run.sh", 0o755)
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "x")
    _write(r, "src/pkg/untracked.py", "not tracked\n")
    _write(r, "src/pkg/a.py", "changed after the commit\n")
    return str(r)


def test_only_the_allow_list_is_exported_from_the_commit(repo, tmp_path):
    ex = _ex()
    out = str(tmp_path / "out")
    written = ex.export(repo, "HEAD", out)
    want = sorted(PUBLIC + ["tools/build_release.py", "docs/install-prompt.md",
                            "docs/release-readme.md", "LICENSE", "README.md"])
    assert written == want
    on_disk = sorted(os.path.relpath(os.path.join(d, f), out).replace(os.sep, "/")
                     for d, _dirs, files in os.walk(out) for f in files)
    assert on_disk == want
    # The committed text, not the working tree's change; the untracked file never.
    assert open(os.path.join(out, "src", "pkg", "a.py")).read() == "src/pkg/a.py\n"
    assert not os.path.exists(os.path.join(out, "src", "pkg", "untracked.py"))
    assert open(os.path.join(out, "LICENSE")).read() == "vendor/LICENSE\n"
    # The ignore file is the public one, not a copy of the private one.
    assert open(os.path.join(out, ".gitignore")).read() == ex.GITIGNORE
    assert os.stat(os.path.join(out, "tools", "run.sh")).st_mode & 0o111


def test_the_readme_is_the_install_page_for_the_public_address_then_the_source(repo, tmp_path):
    ex = _ex()
    out = str(tmp_path / "out")
    ex.export(repo, "HEAD", out)
    text = open(os.path.join(out, "README.md"), encoding="utf-8").read()
    br = ex._build_release(REPO)
    page = br.texts(ex.PUBLIC_URL, open(br.PROMPT_DOC, encoding="utf-8").read(),
                    open(br.PAGE_DOC, encoding="utf-8").read())["README.md"]
    assert text.startswith(page.rstrip("\n") + "\n")
    rest = text[len(page.rstrip("\n")):]
    assert rest.index("## 源代码") < rest.index("## Source")
    assert f"curl -fsSL {ex.PUBLIC_URL}/install.sh" in text and "{{" not in text
    for word in ("resume", "saves tokens"):
        assert word not in text.lower()


def test_a_folder_that_is_not_empty_is_refused(repo, tmp_path):
    ex = _ex()
    out = tmp_path / "out"
    _write(out, "keep.txt", "mine\n")
    with pytest.raises(SystemExit):
        ex.export(repo, "HEAD", str(out))
    assert os.listdir(out) == ["keep.txt"]


def test_the_export_of_a_clean_tree_passes_its_scan(repo, tmp_path, capsys):
    ex = _ex()
    assert ex.main(["--repo", repo, "--out", str(tmp_path / "out")]) == 0
    said = capsys.readouterr().out
    assert "exported 16 files" in said and "scan: nothing found" in said


def test_the_scan_catches_each_pattern(tmp_path):
    ex = _ex()
    name, hashed = "inventedname", "hashedname"
    hashes = frozenset({hashlib.sha256(hashed.encode()).hexdigest()})
    bad = {
        "name.txt": f"a path under {name.upper()}'s folder",
        "hashed.txt": f"see -Users-{hashed}-Desktop",
        "home.txt": "/Users/" + "jdoe/work",
        "mail.txt": "write to jane.doe" + "@" + "corp-mail.com",
        "sk.txt": "key = " + "sk-" + "A1b2" * 6,
        "ghp.txt": "ghp_" + "Z9" * 18,
        "xox.txt": "xoxb-" + "1234567890-abcdef",
        "akia.txt": "AKIA" + "ABCDEFGHIJKLMNOP",
        "pem.txt": "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
        ".gitignore": "*.pyc\n# the " + "owner's files\n",
        "bin.dat": b"\x00\x01" + name.encode() + b"\x00",
        "bin2.dat": b"\x00\x01-" + hashed.encode() + b"-\x00",
        "shot.png": b"\x89PNG",
        "film.mov": b"\x00",
        "big.txt": "x" * (ex.MAX_BYTES + 1),
    }
    root = tmp_path / "tree"
    for rel, data in bad.items():
        _write(root, rel, data)
    findings, _homes = ex.scan(str(root), words=[name.encode()], hashes=hashes)
    hit = {f.split(":")[0] for f in findings}
    assert hit == set(bad), sorted(set(bad) - hit)
    assert any(f.startswith("home.txt:1: a home folder /Users/" + "jdoe/") for f in findings)


def test_the_scan_lets_invented_and_placeholder_values_through(tmp_path):
    ex = _ex()
    root = tmp_path / "tree"
    _write(root, "ok.txt", "\n".join([
        "/Users/x/work and /Users/someone/notes",
        "Co-Authored-By: Claude <noreply" + "@anthropic.com>",
        "t" + "@example.com, a" + "@b.example.org",
        "task-list desk-top sha512-abc a@1.2.3 '@scope/pkg@4.5.6'",
        "AKIA short",
    ]))
    allowed = sorted(ex.MEDIA_OK)[0]
    _write(root, allowed, b"\x89PNG")
    findings, homes = ex.scan(str(root), words=[b"inventedname"], hashes=frozenset())
    assert findings == []
    assert homes == {"x": 1, "someone": 1}


def test_the_running_user_is_looked_for(monkeypatch):
    ex = _ex()
    monkeypatch.setattr(ex.getpass, "getuser", lambda: "Pat")
    monkeypatch.setattr(ex.os.path, "expanduser", lambda p: "/Users/patricia")
    assert ex.deny_words() == [b"pat", b"patricia"]
    monkeypatch.setattr(ex.getpass, "getuser", lambda: "me")
    monkeypatch.setattr(ex.os.path, "expanduser", lambda p: "/Users/me")
    assert ex.deny_words() == []


@pytest.mark.parametrize("line", ["# the " + "owner's notes", "docs/" + "evidence/", "/" + "uploads",
                                  "Orbital" + "/", "orbital" + "/sessions/"])
def test_the_scan_stops_an_ignore_file_that_names_private_folders(tmp_path, line):
    ex = _ex()
    root = tmp_path / "tree"
    _write(root, ".gitignore", ".venv/\n" + line + "\n")
    findings, _homes = ex.scan(str(root), words=[], hashes=frozenset())
    assert [f.split(": ")[0] for f in findings] == [".gitignore:2"]
    # The public ignore file passes.
    _write(root, ".gitignore", ex.GITIGNORE)
    assert ex.scan(str(root), words=[], hashes=frozenset())[0] == []
