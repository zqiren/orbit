# SPDX-License-Identifier: GPL-3.0-or-later
"""The plug-in half of the seam: the plugin's settings and routes, the two
packages in plugin/ as rendered from the adapters, the hook command lines,
the first-message and can-write readers, and ``orbital doctor`` against a
stand-in agent."""

from __future__ import annotations

import json
import os
import sys

import pytest

from agent_side import REPO, claude_user, codex, codex_user, make_project, write_jsonl
from orbital_plugin.core import agents, doctor, paths, settings
from orbital_plugin.core.agents import Launch, package
from orbital_plugin.core.agents.hooks import HookEvent


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------


def test_settings_default_and_survive_a_damaged_file(tmp_path):
    assert settings.read() == {"version": 1, "routes": {}, "record": {}}
    assert settings.record_on(str(tmp_path)) is True
    os.makedirs(paths.state_dir(), exist_ok=True)
    open(settings.settings_path(), "w").write("{broken")
    assert settings.read()["routes"] == {}
    settings.set_record(str(tmp_path), False)
    assert settings.record_on(str(tmp_path)) is False
    settings.set_record(str(tmp_path), True)
    assert settings.read()["record"] == {}                 # on is the default, not stored


def test_routes_nearest_first_and_by_the_app_s_folder_identity(tmp_path):
    a, b = tmp_path / "a", tmp_path / "a" / "b"
    b.mkdir(parents=True)
    settings.set_route(str(a), "/p/one")
    settings.set_route(str(b), None)
    assert settings.route_for(str(b / "c")) == (True, None)
    assert settings.route_for(str(a / "x")) == (True, "/p/one")
    assert settings.route_for(str(tmp_path)) == (False, None)
    os.symlink(a, tmp_path / "link")
    settings.set_route(str(tmp_path / "link"), "/p/two")          # same folder by realpath
    assert list(settings.routes().values()) == [None, "/p/two"] or \
        sorted(map(str, settings.routes().values())) == ["/p/two", "None"]
    settings.remove_route(str(b))
    assert settings.route_for(str(b)) == (True, "/p/two")
    with pytest.raises(ValueError):
        settings.set_route("relative", "/p")


# --------------------------------------------------------------------------
# The packages
# --------------------------------------------------------------------------


@pytest.mark.parametrize("slug", ["claude-code", "codex"])
def test_the_package_in_plugin_is_what_the_adapter_renders(slug):
    a = agents.get(slug)
    root = os.path.join(REPO, "plugin", a.install.package)
    want = package.files(a)
    for rel, text in want.items():
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            assert fh.read() == text, rel
    on_disk = {os.path.relpath(os.path.join(d, f), root)
               for d, _s, fs in os.walk(root) for f in fs}
    assert on_disk == set(want)


def test_the_marketplace_files_in_plugin_are_what_the_adapters_render():
    root = os.path.join(REPO, "plugin")
    want = package.marketplace_files()
    assert set(want) == {".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json"}
    for rel, text in want.items():
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            assert fh.read() == text, rel
        doc = json.loads(text)
        assert doc["name"] == package.MARKETPLACE_NAME
        (entry,) = doc["plugins"]
        source = entry["source"] if isinstance(entry["source"], str) else entry["source"]["path"]
        assert entry["name"] == "orbit" and os.path.isdir(os.path.join(root, source))
    # Nothing else sits beside the packages.
    top = {e for e in os.listdir(root)}
    assert top == {"claude-code", "codex", "minimax-code", "dsh", ".claude-plugin", ".agents"}


def test_an_orphaned_cache_copy_is_not_installed(tmp_path, monkeypatch):
    a = agents.get("claude-code")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    copy = tmp_path / "plugins" / "cache" / "m" / "orbit" / "0.0.1"
    copy.mkdir(parents=True)
    assert a.installed_package() == str(copy)
    (copy / ".orphaned_at").write_text("1")
    assert a.installed_package() is None


# The final text of every hook and of the tool server's command. Codex trusts
# a hook by its text: a change here makes every Codex user trust the hooks
# again, so this test is the gate for it.
FINAL_HOOK = '"$HOME/.local/bin/orbit" hook {slug} 2>/dev/null || true'
FINAL_SERVER = ["/bin/sh", "-c", 'exec "$HOME/.local/bin/orbit" mcp {slug}']


@pytest.mark.parametrize("slug", ["claude-code", "codex"])
def test_every_hook_is_the_one_registered_line(slug):
    a = agents.get(slug)
    assert a.install.hook_command == f"orbit hook {slug}"     # the shell form is core/hostos's
    hooks_json = package.hooks_json(a)["hooks"]
    assert set(hooks_json) == set(a.dialect.events.values())
    for groups in hooks_json.values():
        (handler,) = groups[0]["hooks"]
        assert handler["command"] == FINAL_HOOK.format(slug=slug) and handler["type"] == "command"
    server = package.tool_server_json(a)["mcpServers"]["orbit"]
    assert [server["command"], *server["args"]] == [p.format(slug=slug) for p in FINAL_SERVER]


@pytest.mark.parametrize("slug", ["claude-code", "codex"])
def test_the_hook_and_the_server_find_orbital_with_a_bare_path(slug, tmp_path):
    """The agent's own PATH lacks the installer's folder (a desktop app, a
    profile that never added it): the registered lines still reach
    ``$HOME/.local/bin/orbit``, and never another ``orbit`` on the path."""
    import subprocess
    a = agents.get(slug)
    bin_dir = tmp_path / ".local" / "bin"
    bin_dir.mkdir(parents=True)
    fake = bin_dir / "orbit"
    fake.write_text('#!/bin/sh\necho "ran $*"\n')
    fake.chmod(0o755)
    other = tmp_path / "npm-bin"
    other.mkdir()
    (other / "orbit").write_text('#!/bin/sh\necho "the other orbit"\n')
    (other / "orbit").chmod(0o755)
    env = {"HOME": str(tmp_path), "PATH": f"{other}:/usr/bin:/bin"}
    line = package.hooks_json(a)["hooks"][a.dialect.events[agents.SESSION_START]][0]["hooks"][0]
    out = subprocess.run(["/bin/sh", "-c", line["command"]], env=env, capture_output=True,
                         text=True, timeout=10)
    assert out.stdout.strip() == f"ran hook {slug}"
    server = package.tool_server_json(a)["mcpServers"]["orbit"]
    out = subprocess.run([server["command"], *server["args"]], env=env, capture_output=True,
                         text=True, timeout=10)
    assert out.stdout.strip() == f"ran mcp {slug}"
    # No orbital anywhere: the hook is a completed hook with no output.
    fake.unlink()
    out = subprocess.run(["/bin/sh", "-c", line["command"]], env=env, capture_output=True,
                         text=True, timeout=10)
    assert out.returncode == 0 and out.stdout == "" and out.stderr == ""


def test_a_local_copy_uses_another_program(tmp_path):
    a = agents.get("codex")
    prog = "/opt/my orbit/bin/orbit"
    package.write(a, str(tmp_path), program=prog)
    h = json.load(open(tmp_path / "hooks" / "hooks.json"))
    assert h["hooks"]["Stop"][0]["hooks"][0]["command"] == f"'{prog}' hook codex 2>/dev/null || true"
    m = json.load(open(tmp_path / a.install.tool_server))
    assert m["mcpServers"]["orbit"]["command"] == prog


# --------------------------------------------------------------------------
# What the hooks read per agent
# --------------------------------------------------------------------------


def test_first_message_readers(tmp_path):
    cc, cx = agents.get("claude-code"), agents.get("codex")
    assert cc.has_earlier_user_message(None, "continue") is None
    assert cc.has_earlier_user_message(str(tmp_path / "none.jsonl"), "continue") is False
    meta = {"type": "user", "isMeta": True, "message": {"role": "user", "content": "x"}}
    p = write_jsonl(str(tmp_path / "c.jsonl"), [meta, claude_user("continue")])
    assert cc.has_earlier_user_message(p, "continue") is False
    p = write_jsonl(str(tmp_path / "c2.jsonl"), [claude_user("continue"), claude_user("continue")])
    assert cc.has_earlier_user_message(p, "continue") is True
    p = write_jsonl(str(tmp_path / "x.jsonl"), [codex("session_meta", {"id": "t"}),
                                                codex_user("hello")])
    assert cx.has_earlier_user_message(p, "continue") is True
    assert cx.has_earlier_user_message(p, "hello") is False


def test_can_write_readers(tmp_path):
    cc, cx = agents.get("claude-code"), agents.get("codex")
    ev = lambda raw, tp=None: HookEvent(agent="x", kind="round_end", raw=raw,   # noqa: E731
                                        transcript_path=tp)
    assert cc.session_can_write(ev({"permission_mode": "plan"})) is False
    assert cc.session_can_write(ev({"permission_mode": "default"})) is True
    assert cc.session_can_write(ev({})) is None
    assert cx.session_can_write(ev({"sandbox_mode": "read-only"})) is False
    p = write_jsonl(str(tmp_path / "r.jsonl"), [
        codex("turn_context", {"sandbox_policy": {"type": "read-only"}}),
        codex("turn_context", {"sandbox_policy": {"type": "workspace-write"}})])
    assert cx.session_can_write(ev({}, p)) is True
    p = write_jsonl(str(tmp_path / "r2.jsonl"), [
        codex("turn_context", {"sandbox_policy": {"type": "read-only"}})])
    assert cx.session_can_write(ev({}, p)) is False
    assert cx.session_can_write(ev({}, str(tmp_path / "none"))) is None


# --------------------------------------------------------------------------
# orbital doctor
# --------------------------------------------------------------------------

STAND_IN = r"""
import json, os, subprocess, sys
prog = os.environ["STAND_IN_PROGRAM"]
cwd = os.getcwd()
if os.environ.get("STAND_IN_HOOKS") == "1":
    ev = {"hook_event_name": "SessionStart", "session_id": "d", "cwd": cwd, "source": "startup"}
    subprocess.run([prog, "hook", "claude-code"], input=json.dumps(ev).encode(), check=True)
msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
subprocess.run([prog, "mcp", "claude-code"], input="".join(json.dumps(m) + "\n" for m in msgs).encode(),
               capture_output=True, check=True)
print(json.dumps({"type": "result", "is_error": False, "result": "OK", "session_id": "d"}))
"""


@pytest.mark.parametrize("hooks_on", [True, False])
def test_doctor_reports_whether_the_hook_fired(tmp_path, monkeypatch, hooks_on):
    from agent_side import PROGRAM
    if not os.path.exists(PROGRAM):
        pytest.skip("no .venv/bin/orbital")
    script = tmp_path / "stand_in.py"
    script.write_text(STAND_IN)
    monkeypatch.setenv("STAND_IN_PROGRAM", PROGRAM)
    monkeypatch.setenv("STAND_IN_HOOKS", "1" if hooks_on else "0")
    a = agents.get("claude-code")
    monkeypatch.setattr(a, "dispatch_command",
                        lambda task, resume=None: Launch((sys.executable, str(script), "--", task),
                                                         True))
    r = doctor.check(a, timeout=60)
    assert r["ran"] and r["answer_ok"] and r["tool_server"] is True
    assert r["tools_listed"] == 0                 # the scratch folder is in no project
    assert r["start_hook"] is hooks_on
    assert (r["note"] is None) is hooks_on
    assert os.listdir(os.path.join(paths.state_dir(), doctor.DOCTOR_DIR)) == []   # cleaned up
