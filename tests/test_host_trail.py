# SPDX-License-Identifier: GPL-3.0-or-later
"""The trail (``trail.py``): what goes wrong in the host and the launcher is
written, with a time and a traceback, to ``host.log`` and ``launcher.log``
in the state folder, bounded, with no session text, even when the process
was started with its error stream going nowhere (a LaunchAgent, a detached
start)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import textwrap
import time

import pytest

from orbital_plugin import host as orbit_host
from orbital_plugin import trail
from orbital_plugin.core import paths

MAC = sys.platform == "darwin"
STAMP = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} (ERROR|WARNING|CRITICAL) \[\d+ ")


def _env():
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


# A host as ``orbit serve`` runs it, with three ways to fail added: a request
# handler that raises (its words would be session text), a background thread
# that dies, and a raw write to the error stream.
HOST_WITH_FAULTS = textwrap.dedent("""
    import sys, threading
    from orbital_plugin import host
    real = host._register

    def register(server, clients, facts, stop_host):
        real(server, clients, facts, stop_host)

        @server.route("GET", "/api/plugin/fault")
        def fault(_req):
            raise ValueError("SESSION-TEXT " + "x" * 5000)

        def die():
            raise RuntimeError("a background thread died")
        threading.Thread(target=die, name="refresh-like", daemon=True).start()
        print("raw words on the error stream", file=sys.stderr, flush=True)
        sys.stderr.buffer.write(b"bytes on the error stream\\n")
        sys.stderr.buffer.flush()
    host._register = register
    from orbital_plugin import cli
    sys.exit(cli.main(["serve"]))
""")


def test_a_detached_host_leaves_a_trail_of_what_went_wrong(tmp_path):
    state = paths.state_dir()
    os.makedirs(state, exist_ok=True)
    proc = subprocess.Popen([sys.executable, "-c", HOST_WITH_FAULTS], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_env())
    try:
        until = time.monotonic() + 20
        host = None
        while host is None and time.monotonic() < until:
            host = orbit_host.running(state)
            time.sleep(0.05)
        assert host is not None
        assert host.call("GET", "/api/plugin/fault?q=what+the+person+typed")[0] == 500
        time.sleep(0.3)
    finally:
        assert orbit_host.stop(state=state)
        proc.wait(10)
    with open(os.path.join(state, "host.log"), encoding="utf-8") as fh:
        text = fh.read()
    lines = text.splitlines()
    assert any(STAMP.match(x) for x in lines)
    # the handler's traceback, each line stamped, its words cut short
    assert "ValueError: SESSION-TEXT" in text and "x" * 1000 not in text
    assert "what the person typed" not in text and "what+the+person+typed" not in text
    # the thread that died, by name, with its traceback
    assert re.search(r"thread refresh-like ended on an error", text)
    assert "RuntimeError: a background thread died" in text
    assert "raw words on the error stream" in text and "bytes on the error stream" in text
    lines = [x for x in lines if x != "bytes on the error stream"]
    assert all(STAMP.match(x) or x.startswith(("  ", "builtins.", "(", "Traceback"))
               or not x.strip() for x in lines), text


def test_the_trail_is_bounded_and_rolls_once(tmp_path, monkeypatch):
    import logging
    monkeypatch.setattr(trail, "MAX_BYTES", 4096)
    before = logging.getLogger().handlers[:], logging.getLogger().level, sys.excepthook
    try:
        folder = tmp_path / "s"
        path = trail.start("host", str(folder), own_stderr=False)
        log = logging.getLogger("orbital_plugin.test")
        for i in range(400):
            log.warning("line %d %s", i, "y" * 40)
        files = sorted(os.listdir(folder))
        assert files == ["host.log", "host.log.1"]
        assert all(os.path.getsize(folder / f) <= 4096 + 200 for f in files)
        # the lifted readers' warnings stay out; their errors go in
        logging.getLogger("agent_os.reader").warning("unreadable file")
        logging.getLogger("agent_os.reader").error("reader broke")
        text = open(path, encoding="utf-8").read()
        assert "unreadable file" not in text and "reader broke" in text
    finally:
        root = logging.getLogger()
        for h in root.handlers[:]:
            root.removeHandler(h)
            h.close()
        for h in before[0]:
            root.addHandler(h)
        root.setLevel(before[1])
        sys.excepthook = before[2]
        import threading
        threading.excepthook = threading.__excepthook__


def test_a_trail_that_cannot_be_written_is_skipped(tmp_path):
    ro = tmp_path / "ro"
    ro.mkdir()
    os.chmod(ro, 0o500)
    try:
        assert trail.start("host", str(ro), own_stderr=False) is None
    finally:
        os.chmod(ro, 0o700)


@pytest.mark.skipif(not MAC, reason="PyObjC is macOS's")
def test_an_error_in_the_launcher_s_main_thread_is_in_its_trail(tmp_path):
    """What the launcher's shell runs on its main thread (a menu's choice, a
    timer, ``on_main``): AppKit swallows the exception without a word; the
    shell has PyObjC report it, and the trail keeps it."""
    code = textwrap.dedent("""
        import AppKit, sys
        from PyObjCTools import AppHelper
        from orbital_plugin import trail
        from orbital_plugin.core.hostos import macos_launcher as M
        trail.start("launcher", own_stderr=True)
        M.report_exceptions()
        app = AppKit.NSApplication.sharedApplication()
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)
        def boom():
            raise RuntimeError("a menu's choice failed")
        def done():
            app.stop_(None)
            app.postEvent_atStart_(AppKit.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
                AppKit.NSEventTypeApplicationDefined, (0, 0), 0, 0, 0, None, 0, 0, 0), True)
        AppHelper.callAfter(boom)
        AppHelper.callLater(0.3, done)
        app.run()
    """)
    subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_env(), timeout=30,
                   check=True)
    with open(os.path.join(paths.state_dir(), "launcher.log"), encoding="utf-8") as fh:
        text = fh.read()
    assert "RuntimeError: a menu's choice failed" in text
    assert any(STAMP.match(x) for x in text.splitlines())
