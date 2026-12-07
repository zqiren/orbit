# SPDX-License-Identifier: GPL-3.0-or-later
"""Showing a folder never starts a program: a recorded folder (a session's,
which may come from another person, or a project's) that the system would
open in a program, an app bundle or any other package, is shown in Finder,
selected (``open -R``), never opened (``open``). Nothing is run here: only
the commands are compared."""

from __future__ import annotations

import os
import sys

import pytest

from orbital_plugin.core.hostos.macos import MacOS

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Finder's packages")


def _app(where, name="Evil.app"):
    app = where / name
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict>'
        "<key>CFBundleExecutable</key><string>evil</string></dict></plist>")
    return str(app)


def test_showing_a_folder_that_is_an_app_or_a_package_selects_it_and_opens_nothing(tmp_path):
    mac = MacOS()
    plain = tmp_path / "work" / "my.project"
    plain.mkdir(parents=True)
    assert mac.reveal_argv(str(plain), True) == ["open", str(plain)]       # a folder: its window
    app = _app(tmp_path)
    assert mac.reveal_argv(app, True) == ["open", "-R", app]
    upper = _app(tmp_path, "Other.APP")
    assert mac.reveal_argv(upper, True) == ["open", "-R", upper]
    # a document package (Finder shows it as one file and opens it in its app)
    rtfd = tmp_path / "Notes.rtfd"
    rtfd.mkdir()
    (rtfd / "TXT.rtf").write_text("{\\rtf1 x}")
    assert mac.reveal_argv(str(rtfd), True) == ["open", "-R", str(rtfd)]
    # a plain name linking to an app: open would follow the link and start it
    link = tmp_path / "work" / "innocent"
    os.symlink(app, link)
    assert mac.reveal_argv(str(link), True) == ["open", "-R", str(link)]
    # inside a project, a file or folder is always selected, never opened
    assert mac.reveal_argv(app, False) == ["open", "-R", app]


def test_reveal_runs_the_safe_command(tmp_path, monkeypatch):
    import subprocess
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **k: ran.append(argv))
    app = _app(tmp_path)
    MacOS().reveal(app, True)
    assert ran == [["open", "-R", app]]
