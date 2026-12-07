# SPDX-License-Identifier: GPL-3.0-or-later
"""The operating-system layer (``core/hostos``): one class per system, the
rule that nothing outside it reads the platform or imports a system's own
modules, what is built on macOS, what Windows and Linux leave as stubs, and
that a hook pays for none of it."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys

import pytest

from orbital_plugin.core import agents, hostos
from orbital_plugin.core.agents import package
from orbital_plugin.core.hostos.linux import Linux
from orbital_plugin.core.hostos.macos import MacOS
from orbital_plugin.core.hostos.posix import Posix
from orbital_plugin.core.hostos.windows import Windows

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO, "src", "orbital_plugin")
LAYER = os.path.join(SRC, "core", "hostos") + os.sep

# --------------------------------------------------------------------------
# Nothing outside core/hostos branches on the system
# --------------------------------------------------------------------------

# Modules that exist on one system only.
SYSTEM_MODULES = {"fcntl", "msvcrt", "AppKit", "PyObjCTools", "Foundation", "winreg", "_winapi",
                  "platform"}
# ``<name>.<attr>`` reads that tell the systems apart.
PLATFORM_READS = {("sys", "platform"), ("os", "name"), ("platform", "system"),
                  ("os", "startfile")}
# Signal calls one system has and another lacks.
POSIX_ONLY = {"SIGALRM", "ITIMER_REAL", "setitimer", "pthread_sigmask", "sigwait"}


def system_mentions(src: str, skip: str = LAYER) -> list[tuple[str, int, str]]:
    """(file, line, what) for each platform read or system-only import in
    ``src``'s modules outside ``skip``."""
    found = []
    for dirpath, _dirs, files in os.walk(src):
        for name in files:
            path = os.path.join(dirpath, name)
            if not name.endswith(".py") or path.startswith(skip):
                continue
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            rel = os.path.relpath(path, src)
            for node in ast.walk(tree):
                what = None
                if isinstance(node, ast.Import):
                    hit = [a.name for a in node.names if a.name.split(".")[0] in SYSTEM_MODULES]
                    what = f"import {hit[0]}" if hit else None
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    root = node.module.split(".")[0]
                    if root in SYSTEM_MODULES:
                        what = f"from {node.module} import"
                    elif any((node.module, a.name) in PLATFORM_READS for a in node.names):
                        what = f"from {node.module} import {node.names[0].name}"
                elif isinstance(node, ast.Attribute):
                    if isinstance(node.value, ast.Name) and (node.value.id, node.attr) in PLATFORM_READS:
                        what = f"{node.value.id}.{node.attr}"
                    elif node.attr in POSIX_ONLY:
                        what = node.attr
                elif isinstance(node, ast.keyword) and node.arg == "start_new_session":
                    what = "start_new_session"
                if what:
                    found.append((rel, getattr(node, "lineno", 0), what))
    return found


def test_nothing_outside_core_hostos_tells_the_systems_apart():
    """No module of the plugin outside ``core/hostos`` reads ``sys.platform``,
    ``os.name`` or ``platform.system``, or imports ``fcntl``, ``msvcrt`` or
    AppKit (``vendor/`` is the app's own code, copied as it is)."""
    assert system_mentions(SRC) == []


def test_the_rule_catches_each_kind(tmp_path):
    (tmp_path / "bad.py").write_text(
        "import sys, os, signal, subprocess\nimport fcntl\nfrom msvcrt import locking\n"
        "from AppKit import NSApplication\nfrom sys import platform\nimport platform as p\n"
        "a = sys.platform == 'darwin'\nb = os.name\nsignal.setitimer(signal.ITIMER_REAL, 1)\n"
        "subprocess.Popen(['x'], start_new_session=True)\n")
    whats = {w for _f, _l, w in system_mentions(str(tmp_path), skip=str(tmp_path / "none"))}
    assert whats == {"import fcntl", "from msvcrt import", "from AppKit import",
                     "from sys import platform", "import platform", "sys.platform", "os.name",
                     "setitimer", "ITIMER_REAL", "start_new_session"}


# --------------------------------------------------------------------------
# One class per system
# --------------------------------------------------------------------------

ALL = {"darwin": MacOS, "win32": Windows, "linux": Linux, "freebsd14": Linux}


@pytest.mark.parametrize("platform,cls", ALL.items())
def test_each_system_is_made_here(platform, cls):
    host = hostos.for_platform(platform)
    assert type(host) is cls and isinstance(host, hostos.HostOS)
    assert host.name == {MacOS: "macos", Windows: "windows", Linux: "linux"}[cls]
    assert isinstance(host.app_data_dir(), str)


def test_the_current_system_is_one_instance():
    assert hostos.current() is hostos.current()
    want = ALL.get(sys.platform, Linux)
    assert type(hostos.current()) is want


def test_macos_and_linux_share_the_posix_parts():
    assert issubclass(MacOS, Posix) and issubclass(Linux, Posix) and not issubclass(Windows, Posix)
    mac, lin = MacOS(), Linux()
    for method, args in (("program_ref", ()), ("installed_program", ()), ("quote", ("a b",)),
                         ("hook_line", ("P", "hook codex")), ("tool_server_argv", ("P", "mcp x")),
                         ("background_line", ("P", "view")),
                         ("terminal_script", ("/w", ["/bin/a", "b c"]))):
        assert getattr(mac, method)(*args) == getattr(lin, method)(*args)


def test_the_app_data_folder_per_system(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert MacOS().app_data_dir() == os.path.join(str(tmp_path), "Library", "Application Support",
                                                  "Orbital")
    assert Linux().app_data_dir() == os.path.join(str(tmp_path), ".orbital")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    assert Windows().app_data_dir() == os.path.join(str(tmp_path / "Roaming"), "Orbital")


# --------------------------------------------------------------------------
# macOS: the forms the packages register, exactly as before the layer
# --------------------------------------------------------------------------


def test_macos_command_forms_are_the_final_text():
    mac = MacOS()
    p = mac.program_ref()
    assert p == '"$HOME/.local/bin/orbit"'
    assert mac.hook_line(p, "hook codex") == '"$HOME/.local/bin/orbit" hook codex 2>/dev/null || true'
    assert mac.tool_server_argv(p, "mcp codex") == [
        "/bin/sh", "-c", 'exec "$HOME/.local/bin/orbit" mcp codex']
    assert mac.background_line(p, "view") == '"$HOME/.local/bin/orbit" view >/dev/null 2>&1 &'
    assert mac.quote("/opt/my orbit/orbit") == "'/opt/my orbit/orbit'"
    assert mac.installed_program() == os.path.join("~", ".local", "bin", "orbit")


def test_the_release_installs_where_the_layer_says():
    """``tools/build_release.py``'s ``install.sh`` (macOS only, not part of
    the layer) links the command where the packages and ``orbit status``
    look for it."""
    spec = importlib.util.spec_from_file_location("build_release",
                                                  os.path.join(REPO, "tools", "build_release.py"))
    br = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(br)
    assert 'BIN="$HOME/.local/bin"' in br.INSTALL_SH and 'ln -sf "$DEST/orbit" "$BIN/orbit"' in br.INSTALL_SH
    assert MacOS().program_ref() == '"$HOME/.local/bin/orbit"'
    assert os.path.expanduser(MacOS().installed_program()) == os.path.join(
        os.path.expanduser("~"), ".local", "bin", "orbit")


def test_macos_reveal_and_terminal_commands():
    mac = MacOS()
    assert mac.reveal_argv("/w/a", False) == ["open", "-R", "/w/a"]
    assert mac.reveal_argv("/w", True) == ["open", "/w"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX locks")
def test_the_posix_locks(tmp_path):
    host = hostos.for_platform("darwin")
    path = str(tmp_path / "x.lock")
    with open(path, "a+") as a, open(path, "a+") as b:
        host.try_lock_exclusive(a)
        with pytest.raises(OSError):
            host.try_lock_exclusive(b)
    with open(path, "a+") as b:
        host.try_lock_exclusive(b)          # released when the holder closed
    fd = os.open(path, os.O_RDWR)
    try:
        host.lock_exclusive(fd)
    finally:
        os.close(fd)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_the_posix_watchdog_fires_and_stops():
    code = ("import time\nfrom orbital_plugin.core.hostos.macos import MacOS\nh = MacOS()\n"
            "h.start_watchdog(5, lambda: print('early'))\nh.stop_watchdog()\n"
            "h.start_watchdog(0.1, lambda: print('fired'))\ntime.sleep(2)\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10)
    assert out.stdout.split() == ["fired"]


# --------------------------------------------------------------------------
# Windows: stubs, what degrades as before, and what is written but never run
# --------------------------------------------------------------------------

# Every Windows stub, with arguments to call it with. Each must raise the
# named error, never answer with a Unix form.
WINDOWS_STUBS = {
    "installed_program": (),
    "program_on_login_path": ("orbit", 1.0),
    "program_ref": (),
    "quote": ("a b",),
    "hook_line": ("P", "hook codex"),
    "tool_server_argv": ("P", "mcp codex"),
    "background_line": ("P", "view"),
    "terminal_script": ("/w", ["/bin/a"]),
    "open_terminal": ("/w", ["/bin/a"]),
    "start_at_login": (["orbit", "serve"],),
    "process_alive": (1,),
    "in_terminal": (),
}
# Where the code before the layer did nothing on Windows: still nothing.
WINDOWS_DEGRADES = {
    "lock_exclusive": (0,),
    "start_watchdog": (1.0, lambda: None),
    "stop_watchdog": (),
    "hold_stop_signals": (),
    "watch_stop_signals": (lambda: None,),
    "bring_to_front": (),
}


@pytest.mark.parametrize("method", WINDOWS_STUBS)
def test_windows_stubs_raise_the_named_error(method, tmp_path):
    args = WINDOWS_STUBS[method]
    kwargs = {"state": str(tmp_path)} if method == "open_terminal" else {}
    with pytest.raises(hostos.NotBuiltForPlatform) as e:
        getattr(Windows(), method)(*args, **kwargs)
    assert e.value.platform == "windows" and "not built for windows" in str(e.value)
    assert getattr(Windows, method).__doc__.startswith("Stub.")


@pytest.mark.parametrize("method", WINDOWS_DEGRADES)
def test_windows_keeps_degrading_where_callers_rely_on_it(method):
    assert getattr(Windows(), method)(*WINDOWS_DEGRADES[method]) is None
    assert getattr(Windows, method).__doc__.startswith("Degrades, as before")


def test_windows_written_never_run():
    w = Windows()
    assert w.reveal_argv("C:\\w\\a.py", False) == 'explorer /select,"C:\\w\\a.py"'
    assert w.reveal_argv("C:\\w", True) is None
    assert isinstance(w.drive_roots(), list)
    for method in ("app_data_dir", "try_lock_exclusive", "reveal_argv", "reveal", "drive_roots"):
        assert "Written, never run on Windows" in getattr(Windows, method).__doc__
    assert MacOS().drive_roots() is None and Linux().drive_roots() is None


def test_windows_never_renders_the_unix_package(monkeypatch):
    """Rendering on Windows stops at the first command form instead of
    writing ``$HOME``, ``/dev/null`` and ``/bin/sh`` into the package."""
    monkeypatch.setattr(hostos, "_current", Windows())
    a = agents.get("codex")
    for render in (package.hooks_json, package.tool_server_json, package.files):
        with pytest.raises(hostos.NotBuiltForPlatform):
            render(a)


# --------------------------------------------------------------------------
# Linux: the POSIX parts; macOS-only pieces are stubs
# --------------------------------------------------------------------------


@pytest.mark.parametrize("method,args", [("open_terminal", ("/w", ["/bin/a"])),
                                         ("reveal_argv", ("/w", False)),
                                         ("reveal", ("/w", False)),
                                         ("in_terminal", ())])
def test_linux_stubs_raise_the_named_error(method, args, tmp_path):
    kwargs = {"state": str(tmp_path)} if method == "open_terminal" else {}
    with pytest.raises(hostos.NotBuiltForPlatform) as e:
        getattr(Linux(), method)(*args, **kwargs)
    assert e.value.platform == "linux"
    assert getattr(Linux, method).__doc__.startswith("Stub")
    assert Linux().bring_to_front() is None          # nothing, as before


# --------------------------------------------------------------------------
# A hook pays for none of it
# --------------------------------------------------------------------------


def test_the_layer_loads_one_system_and_nothing_heavy():
    code = ("from orbital_plugin.core import hostos\nh = hostos.current()\nh.name\n"
            "import sys, json\nprint(json.dumps(sorted(sys.modules)))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    mods = set(json.loads(out.stdout.strip().splitlines()[-1]))
    layer = {m for m in mods if m.startswith("orbital_plugin.core.hostos")}
    own = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
    assert layer - {"orbital_plugin.core.hostos", "orbital_plugin.core.hostos.base",
                    "orbital_plugin.core.hostos.posix"} == {f"orbital_plugin.core.hostos.{own}"}
    assert not mods & {"AppKit", "PyObjCTools", "objc", "webview", "uuid", "shlex"}
    assert not [m for m in mods if m.startswith(("orbital_plugin.dashboard", "orbital_plugin.server"))]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_process_alive_signals_nothing():
    """Signal 0 only checks: this process is alive, an ended child is not."""
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    h = hostos.current()
    assert h.process_alive(os.getpid()) is True
    assert h.process_alive(p.pid) is False and h.process_alive(0) is False
