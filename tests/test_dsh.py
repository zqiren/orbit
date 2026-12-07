# SPDX-License-Identifier: GPL-3.0-or-later
"""DeepSeek Harness (dsh): its sessions read from an invented store (both
log encodings, every way a turn ends, the files each tool wrote, a
sub-agent's session), and Orbit living inside it: the hook dialect Orbit's
own dsh plugin speaks, load / continue / record through the real hook, the
Orbital app's own sessions left alone, the install recipe, how to tell it is
installed, and the package in plugin/dsh."""

from __future__ import annotations

import json
import os
import subprocess

import pytest
import zstandard
from agent_side import event, make_project, run_hook

from orbital_plugin.core import agents, events
from orbital_plugin.core.agents import dsh as dsh_mod
from orbital_plugin.core.agents import dsh_log, dsh_package, package

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DSH = agents.get("dsh")
T0 = 1795600000000        # epoch ms


# --------------------------------------------------------------------------
# An invented store
# --------------------------------------------------------------------------


def _hdr(sid, cwd, **extra):
    return {"type": "session", "version": 4, "id": sid, "createdAt": T0, "cwd": cwd,
            "isSeeded": False, "delegationDepth": 0, **extra}


class Log:
    def __init__(self, sid, cwd, **extra):
        self.recs = [_hdr(sid, cwd, **extra)]
        self.seq = 0

    def add(self, rtype, data, dt=0):
        self.recs.append({"type": rtype, "seq": self.seq, "time": T0 + 1000 * self.seq + dt,
                          "data": data})
        self.seq += 1
        return self

    def user(self, text, kind="user"):
        return self.add("user/message", {"role": "user", "id": f"m{self.seq}",
                                         "content": [{"type": "text", "text": text}],
                                         "source": {"kind": kind}})

    def say(self, *blocks, turn=1, step=1):
        content = [b if isinstance(b, dict) else {"type": "text", "text": b} for b in blocks]
        return self.add("assistant/message", {"turn": turn, "step": step, "message": {
            "role": "assistant", "id": f"a{self.seq}", "content": content,
            "source": {"kind": "model", "provider": "p", "model": "m"}},
            "stream": [{"type": "chunk", "big": "x" * 50}]})

    def result(self, cid, *, error=False, meta=None):
        data = {"turn": 1, "step": 1, "message": {"role": "tool", "toolCallId": cid,
                                                  "isError": error, "content": [],
                                                  "source": {"kind": "tool", "callId": cid}}}
        if meta is not None:
            data["meta"] = meta
        return self.add("tool/result", data)

    def end(self, kind="completed", **extra):
        return self.add("turn/end", {"turn": 1, "reason": {"kind": kind, **extra}})

    def title(self, text):
        return self.add("session/title", {"title": text, "messageSeqs": [], "source": {"kind": "fallback"}})

    def write(self, root, *, compressed=True, generation=4):
        cwd = self.recs[0]["cwd"]
        folder = os.path.join(root, "sessions", "--" + cwd.strip("/").replace("/", "-") + "--",
                              self.recs[0]["id"])
        os.makedirs(folder, exist_ok=True)
        lines = [json.dumps(r, ensure_ascii=False) + "\n" for r in self.recs]
        name = f"session.v{generation}.jsonl"
        path = os.path.join(folder, name + (".zstd" if compressed else ""))
        if compressed:
            # One frame per write batch, as the harness writes it.
            c = zstandard.ZstdCompressor()
            with open(path, "wb") as fh:
                for i in range(0, len(lines), 3):
                    fh.write(c.compress("".join(lines[i:i + 3]).encode("utf-8")))
        else:
            with open(path, "w", encoding="utf-8") as fh:
                fh.writelines(lines)
        open(os.path.join(folder, "session.lock"), "w").close()
        return path


def call(cid, name, args):
    return {"type": "tool-call", "id": cid, "name": name, "arguments": json.dumps(args)}


@pytest.fixture
def store(tmp_path, monkeypatch):
    home = tmp_path / "home"
    root = home / ".dsh"
    root.mkdir(parents=True)
    monkeypatch.setenv("DSH_HOME", str(root))
    monkeypatch.setenv("ORBITAL_PLUGIN_SCAN_HOME", str(home))
    work = str(tmp_path / "work" / "shop")
    os.makedirs(work, exist_ok=True)
    return str(home), str(root), work


def _session_a(work):
    patch = ("*** Begin Patch\n*** Add File: docs/new.md\n+hi\n*** Update File: src/a.py\n@@\n-x\n+y\n"
             "*** Delete File: old.txt\n*** End Patch\n")
    return (Log("session-aaaa", work)
            .add("permission/preset", {"preset": "workspace-write"})
            .user("<system-reminder>runtime</system-reminder>", kind="runtime-context")
            .user("Fix the price parser")
            .user("# Orbit: loaded", kind="orbit")
            .title("Fix the price parser")
            .say({"type": "reasoning", "text": "secret thinking"}, "Looking.",
                 call("c1", "write", {"file_path": "prices.py", "content": "BIG" * 100}))
            .result("c1", meta={"operation": "create", "path": os.path.join(work, "prices.py")})
            .say(call("c2", "write", {"file_path": "README.md", "content": "x"}), step=2)
            .result("c2", meta={"operation": "update", "path": os.path.join(work, "README.md")})
            .say(call("c3", "edit", {"file_path": "denied.py", "old_string": "a", "new_string": "b"}),
                 step=3)
            .result("c3", error=True)
            .say(call("c4", "apply_patch", {"input": patch}), step=4)
            .result("c4")
            .say(call("c5", "str_replace_editor", {"command": "create", "path": "notes/n.txt",
                                                   "file_text": "z"}), step=5)
            .result("c5")
            .say(call("c6", "bash", {"command": "ls"}), step=6)
            .result("c6")
            .say("Fixed: prices.py now reads cents.", step=7)
            .end()
            .title("Price parser fix"))


def test_sessions_are_read_with_folder_title_times_and_files(store):
    home, root, work = store
    a_path = _session_a(work).write(root)
    (Log("session-bbbb", work).user("Second one").say("Working").end("aborted", reason={"kind": "user"})
     .write(root, compressed=False))
    (Log("session-cccc", work).user("Third").end("error", error={"message": "Insufficient Balance"})
     .write(root))
    # A sub-agent of A: not listed; its file is A's.
    (Log("session-child", work, origin="subagent", parentSession="session-aaaa", delegationDepth=1)
     .user("sub task").say(call("k1", "write", {"file_path": "sub.py", "content": "q"}))
     .result("k1", meta={"operation": "create", "path": os.path.join(work, "sub.py")}).end()
     .write(root))
    reader = DSH.reader()
    files = reader.session_files(home)
    assert len(files) == 4 and all(os.path.basename(f).startswith("session.v4.jsonl") for f in files)
    got = {s.native_id: s for s in (reader.read(f) for f in files) if s is not None}
    assert set(got) == {"session-aaaa", "session-bbbb", "session-cccc"}
    a = got["session-aaaa"]
    assert a.cwd == work and a.title == "Price parser fix"          # the latest title
    assert a.first_user_text == "Fix the price parser" and a.user_turns == 1   # only the person's words
    assert a.started_at.startswith("2026-") and a.ended_at > a.started_at
    assert a.stop is None
    assert set(a.creates) == {os.path.join(work, p) for p in
                              ("prices.py", "docs/new.md", "notes/n.txt", "sub.py")}
    assert set(a.edits) == {os.path.join(work, p) for p in ("README.md", "src/a.py")}
    assert os.path.join(work, "denied.py") not in a.edits             # the call failed
    assert got["session-bbbb"].stop.cause == "interrupted"
    assert got["session-cccc"].stop.cause == "usage_limit"
    # The conversation, the short session, and each write with its time.
    conv = DSH.conversation(a_path)
    assert conv is not None and len(conv.rows) >= 2
    items = DSH.session_items(a_path)
    assert items[0].text == "Fix the price parser"
    assert not any("secret thinking" in (i.text or "") for i in items)
    assert any(i.writes for i in items)
    times = dict(DSH.write_times(a_path))
    assert os.path.join(work, "prices.py") in times and os.path.join(work, "sub.py") in times
    assert DSH.actions_after_last_words(a_path) == []
    # The folder's sessions, as the app lists them.
    listed = reader.folder_sessions(work, home)
    assert {n.native_id if hasattr(n, "native_id") else n.id for n in listed} >= {"session-aaaa"}


def test_the_highest_generation_is_read_and_a_torn_frame_keeps_what_came_before(store):
    home, root, work = store
    log = Log("session-dddd", work).user("old words").end()
    log.write(root, generation=3)
    path = Log("session-dddd", work).user("new words").end().write(root)
    assert DSH.reader().session_files(home) == [path]
    assert DSH.reader().read(path).first_user_text == "new words"
    with open(path, "ab") as fh:
        fh.write(zstandard.ZstdCompressor().compress(b'{"type": "turn/start"}\n')[:-4])
    assert DSH.reader().read(path).first_user_text == "new words"
    assert dsh_log.find_log("session-dddd") == path
    assert dsh_log.find_log("../x") is None


def test_the_record_gate_reads_the_last_round(store):
    home, root, work = store
    path = (_session_a(work).user("now the docs")
            .say(call("d1", "edit", {"file_path": "docs/new.md", "old_string": "a", "new_string": "b"}))
            .result("d1", meta={"operation": "update", "path": os.path.join(work, "docs/new.md")})
            .say(call("d2", "write", {"file_path": "orbital/PROJECT_STATE.md", "content": "s"}))
            .result("d2").end().write(root))
    rows = DSH.last_round_tool_rows(path)
    assert rows == [{"name": "edit", "arguments": {"file_path": os.path.join(work, "docs/new.md")}},
                    {"name": "write", "arguments": {"file_path": os.path.join(work, "orbital/PROJECT_STATE.md")}}]
    assert DSH.round_changes(path, work) == (["docs/new.md"], True)
    first = _session_a(work).write(root)
    changed, memory = DSH.round_changes(first, work)
    assert set(changed) == {"prices.py", "README.md", "docs/new.md", "src/a.py", "notes/n.txt"}
    assert memory is False


# --------------------------------------------------------------------------
# The dialect
# --------------------------------------------------------------------------


def test_the_dialect_reads_the_plugin_s_input_and_answers_in_its_shape(store):
    home, root, work = store
    path = Log("session-eeee", work).user("hi").write(root)
    d = DSH.dialect
    ev = d.parse(json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "session-eeee",
                             "cwd": work, "transcript_path": None, "prompt": "continue",
                             "earlier_user_messages": 0, "profile": "headless"}))
    assert ev.kind == agents.PROMPT and ev.transcript_path == path   # found by its id
    # The plugin counted the person's messages in the live session.
    assert DSH.has_earlier_user_message(ev.transcript_path, "continue") is False
    d.parse(json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": "session-eeee",
                        "cwd": work, "transcript_path": path, "prompt": "more",
                        "earlier_user_messages": 2}))
    assert DSH.has_earlier_user_message(path, "more") is True
    stop = d.parse(json.dumps({"hook_event_name": "Stop", "session_id": "s", "cwd": work,
                               "stop_hook_active": True}))
    assert stop.kind == agents.ROUND_END and stop.second_firing
    assert d.render(ev, agents.AddContext("ctx", "Orbit · x")).stdout == json.dumps(
        {"context": "ctx", "notice": "Orbit · x"}, ensure_ascii=False)
    assert d.render(stop, agents.BlockStop("record")).stdout == '{"steer": "record"}'
    assert d.render(stop, agents.Notice("n")).stdout == '{"notice": "n"}'
    assert d.render(stop, agents.NOTHING).stdout == ""
    assert d.parse("not json") is None and d.parse('{"hook_event_name": "Other"}') is None


def test_the_orbital_app_s_own_sessions_are_left_alone():
    ev = DSH.dialect.parse(json.dumps({"hook_event_name": "SessionStart", "session_id": "s",
                                       "cwd": "/w", "profile": "acp"}))
    assert DSH.app_started({}, ev, True) is True
    assert DSH.app_started({}, ev, False) is False         # not under the app's daemon
    ev2 = DSH.dialect.parse(json.dumps({"hook_event_name": "Stop", "session_id": "s", "cwd": "/w",
                                        "profile": "headless", "transcript_path":
                                        "/w/orbital/sub_agents/dsh/dsh-sessions/x/s/session.v4.jsonl.zstd"}))
    assert DSH.app_started({}, ev2, True) is True
    ev3 = DSH.dialect.parse(json.dumps({"hook_event_name": "Stop", "session_id": "s", "cwd": "/w",
                                        "profile": "desktop"}))
    assert DSH.app_started({}, ev3, True) is False


# --------------------------------------------------------------------------
# Through the real hook
# --------------------------------------------------------------------------


def _dsh_event(kind, cwd, **fields):
    data = json.loads(event(kind, cwd, **fields))
    data["profile"] = "headless"
    return json.dumps(data)


def test_load_continue_and_record_through_the_hook(store, tmp_path):
    home, root, _work = store
    ws = make_project(str(tmp_path))
    out = run_hook("dsh", _dsh_event("start", ws, session_id="session-new"))
    assert "The invented parser reads two formats." in out["context"]
    assert out["notice"].startswith("Orbit · Demo")
    # A later message is never the shortcut; the first "continue" with nothing
    # to continue from gives nothing more than the load (load is at the start).
    out = run_hook("dsh", _dsh_event("prompt", ws, session_id="session-new", prompt="continue",
                                     earlier_user_messages=1))
    assert out == ""
    # A round that wrote a file ends with the record step; its second firing
    # is never blocked.
    path = (Log("session-new", ws).user("make it").say(call("w1", "write", {"file_path": "src/x.py",
                                                                             "content": "1"}))
            .result("w1", meta={"operation": "create", "path": os.path.join(ws, "src/x.py")})
            .say("done").end().write(root))
    out = run_hook("dsh", _dsh_event("stop", ws, session_id="session-new", transcript_path=path))
    assert out["steer"].startswith("[Orbital memory]") and "src/x.py" in out["steer"]
    out = run_hook("dsh", _dsh_event("stop", ws, session_id="session-new", transcript_path=path,
                                     again=True))
    assert "steer" not in (out or {})
    assert [e["event"] for e in events.read()][-1] in ("record", "record_ask")


def test_the_continue_word_carries_another_agent_s_session(store, tmp_path, monkeypatch):
    home, _root, _work = store
    ws = make_project(str(tmp_path))
    from agent_side import claude_say, claude_user, write_jsonl
    slug = ws.replace("/", "-")
    write_jsonl(os.path.join(home, ".claude", "projects", slug, "cc-1.jsonl"),
                [dict(claude_user("Write the invented marmalade parser"), sessionId="cc-1", cwd=ws),
                 dict(claude_say("The marmalade parser is half done."), sessionId="cc-1", cwd=ws)])
    out = run_hook("dsh", _dsh_event("prompt", ws, session_id="session-z", prompt="continue",
                                     earlier_user_messages=0))
    assert "marmalade" in out["context"] and out["notice"]


def test_a_dsh_session_is_in_its_folder_s_list_and_its_recap_prints(store, tmp_path, capsys):
    # The folder listing "continue", the list and `orbit recap` pick from:
    # first-run names the newest session of another agent with this recap
    # command, which said "No such session in this folder." for a dsh one.
    from orbital_plugin.core import recap
    from orbital_plugin.core.agents import native
    home, root, work = store
    (Log("dsh-folder-1", work).user("Write the invented README section").say("Half written.")
     .end().title("README section").write(root))
    listed = native.list_sessions(work, ["dsh"])
    assert [(x.native.agent, x.native.native_id) for x in listed] == [("dsh", "dsh-folder-1")]
    assert recap.run_cli(folder=work, session="dsh:dsh-folder-1", for_agent="codex") == 0
    assert "README section" in capsys.readouterr().out


def test_every_agent_orbit_reads_has_a_folder_listing():
    from orbital_plugin.core.agents import native
    # The table's, or the reader's own folder listing (named only in its module).
    assert all(native._own_listing(slug) is not None for slug in agents.readable_slugs())


# --------------------------------------------------------------------------
# Installing
# --------------------------------------------------------------------------


def test_the_install_recipe_and_how_to_tell_it_is_installed(store, monkeypatch):
    home, root, _work = store
    monkeypatch.setattr(type(DSH), "find_command", lambda self: "/Apps/dsh")
    # The desktop profile only once the desktop app has made it.
    assert DSH.install_profiles() == ("headless",)
    os.makedirs(os.path.join(root, "profiles", "desktop"))
    with open(os.path.join(root, "profiles", "desktop", "package.json"), "w") as fh:
        json.dump({"name": "dsh-profile-desktop", "dependencies": {},
                   "dsh": {"profile": {"bundles": ["@deepseek-ai/dsh-base"]}}}, fh)
    assert DSH.install_profiles() == ("headless", "desktop")
    steps = DSH.install_commands("/m")
    assert [s.argv for s in steps] == [
        ("/Apps/dsh", "plugin", "--profile", p, "add", "link:/m/dsh") for p in ("headless", "desktop")]
    assert all(s.stdin_devnull for s in steps)
    assert DSH.plugged_in() is False and DSH.uninstall_commands() == []
    # What the harness's own install writes: the dependency and the bundle.
    with open(os.path.join(root, "profiles", "desktop", "package.json"), "w") as fh:
        json.dump({"name": "dsh-profile-desktop", "dependencies": {"orbit-dsh": "link:/m/dsh"},
                   "dsh": {"profile": {"bundles": ["@deepseek-ai/dsh-base", "orbit-dsh"]}}}, fh)
    assert DSH.plugged_in() is True and DSH.user_step() is None
    assert [s.argv for s in DSH.uninstall_commands()] == [
        ("/Apps/dsh", "plugin", "--profile", "desktop", "remove", "orbit-dsh")]
    # Switched off on its Plugins page: an override row in the profile's patch.
    with open(os.path.join(root, "profiles", "desktop", "cordis.patch.yml"), "w") as fh:
        fh.write("- id: agent-default-model\n  config: {}\n- id: orbit\n  disabled: true\n")
    assert DSH.plugged_in() is False and "switched off" in DSH.user_step()
    # Never the Orbital app's profile, never the home-level patch.
    assert all("acp" not in s.argv for s in steps)


def test_the_package_in_plugin_dsh_is_what_the_adapter_renders():
    want = package.files(DSH)
    root = os.path.join(REPO, "plugin", "dsh")
    for rel, text in want.items():
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            assert fh.read() == text, rel
    on_disk = {os.path.relpath(os.path.join(d, f), root) for d, _s, fs in os.walk(root) for f in fs}
    assert on_disk == set(want)
    manifest = json.loads(want["package.json"])
    assert manifest["dsh"]["bundle"]["patch"] == "./cordis.patch.yml"
    assert not manifest.get("dependencies") and "scripts" not in manifest
    assert '"\\"$HOME/.local/bin/orbit\\" hook dsh 2>/dev/null || true"' in want["cordis.patch.yml"]
    # A scratch copy names another program and carries the state variables.
    copy = package.files(DSH, program="/opt/o/bin/orbit", env={"ORBITAL_PLUGIN_HOME": "/s"})
    assert "/opt/o/bin/orbit hook dsh" in copy["cordis.patch.yml"]
    assert '"ORBITAL_PLUGIN_HOME": "/s"' in copy["cordis.patch.yml"]
    assert copy["index.js"] == dsh_package.INDEX_JS


def test_the_plugin_parses_as_javascript(tmp_path):
    import shutil
    node = shutil.which("node")
    if node is None:
        pytest.skip("no node on this machine")
    f = tmp_path / "index.mjs"
    f.write_text(dsh_package.INDEX_JS)
    done = subprocess.run([node, "--check", str(f)], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr


def test_the_hook_path_loads_no_heavy_code():
    code = ("import sys; from orbital_plugin.core.agents import dsh; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in "
            "('agent_os', 'yaml', 'zstandard')))")
    out = subprocess.run([os.path.join(REPO, ".venv", "bin", "python"), "-c", code],
                         capture_output=True, text=True, timeout=30)
    assert out.stdout.strip() == "[]"
    assert dsh_mod.DshDialect.can_block_stop and dsh_mod.DshDialect.fires_twice
