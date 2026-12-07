# SPDX-License-Identifier: GPL-3.0-or-later
"""Helpers for the agent side's tests (hooks, record, tool server): an
invented project registered in the test's own app data folder, invented
transcripts of both agents, and the hook run in-process or as a process.
No real session text anywhere."""

from __future__ import annotations

import json
import os
import subprocess
import sys

from orbital_plugin.core import paths

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROGRAM = os.path.join(REPO, ".venv", "bin", "orbit")
if not os.path.exists(PROGRAM):         # a .venv made before the rename
    PROGRAM = os.path.join(REPO, ".venv", "bin", "orbital")

RULE = "Every invented widget is painted teal because the fixture says so."

DECISIONS = f"""# DECISIONS

## Build
- {RULE}
  <!--mem id:widgets-teal created:2026-11-01 touched:2026-11-01-->
- Keep the parser in one file because it is small.
  <!--mem id:parser-one-file created:2026-11-02 touched:2026-11-02-->
"""

LESSONS = """# LESSONS

- Invented fixtures never hold real text.
  <!--mem id:fixtures-invented created:2026-11-03 touched:2026-11-03-->
"""

STATE = """# PROJECT_STATE

- The invented parser reads two formats.
"""


def register(projects: list[tuple[str, str]], *, scratch: list[str] = ()) -> None:
    """Write the app's registry in the test's app data folder: ``(name,
    workspace)`` each; ``scratch`` workspaces are marked as the app's
    scratch project."""
    data_dir = paths.app_data_dir()
    os.makedirs(data_dir, exist_ok=True)
    reg = {}
    for i, (name, ws) in enumerate(projects):
        reg[f"proj_{i}"] = {"project_id": f"proj_{i}", "name": name, "workspace": ws,
                            "is_scratch": ws in scratch}
    with open(os.path.join(data_dir, "projects.json"), "w", encoding="utf-8") as fh:
        json.dump(reg, fh)


def make_project(root: str, name: str = "Demo", *, memory: bool = True, goals: bool = True,
                 register_it: bool = True) -> str:
    ws = os.path.join(root, name.lower())
    os.makedirs(os.path.join(ws, "src"), exist_ok=True)
    if memory:
        orb = os.path.join(ws, "orbital")
        os.makedirs(os.path.join(orb, "instructions"), exist_ok=True)
        for fname, text in (("DECISIONS.md", DECISIONS), ("LESSONS.md", LESSONS),
                            ("PROJECT_STATE.md", STATE)):
            with open(os.path.join(orb, fname), "w", encoding="utf-8") as fh:
                fh.write(text)
        if goals:
            with open(os.path.join(orb, "instructions", "project_goals.md"), "w",
                      encoding="utf-8") as fh:
                fh.write("# Goals\n\nAn invented project for tests.\n")
    if register_it:
        register([(name, ws)])
    return ws


def event(kind: str, cwd: str, **fields) -> str:
    names = {"start": "SessionStart", "prompt": "UserPromptSubmit", "stop": "Stop"}
    data = {"hook_event_name": names[kind], "session_id": fields.pop("session_id", "sess-1"),
            "cwd": cwd, "transcript_path": fields.pop("transcript_path", "")}
    if kind == "start":
        data["source"] = fields.pop("source", "startup")
    if kind == "stop":
        data["stop_hook_active"] = fields.pop("again", False)
    data.update(fields)
    return json.dumps(data)


def run_hook(slug: str, payload: str, capsys=None) -> dict | str:
    """The hook in-process, through ``main``: its stdout parsed (a dict), or
    the raw text when it is not JSON."""
    import io

    from orbital_plugin import hooks
    old_stdin = sys.stdin
    sys.stdin = io.StringIO(payload)
    r, w = os.pipe()
    saved = os.dup(1)
    os.dup2(w, 1)
    try:
        hooks.main([slug])
    finally:
        os.dup2(saved, 1)
        os.close(saved)
        os.close(w)
        sys.stdin = old_stdin
    with os.fdopen(r, "rb") as fh:
        out = fh.read().decode("utf-8")
    try:
        return json.loads(out) if out.strip() else out
    except ValueError:
        return out


def run_hook_process(slug: str, payload: str, env: dict | None = None,
                     program: str = PROGRAM) -> subprocess.CompletedProcess:
    return subprocess.run([program, "hook", slug], input=payload.encode("utf-8"),
                          capture_output=True, env={**os.environ, **(env or {})}, timeout=30)


def write_jsonl(path: str, records: list[dict]) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


# ---- invented transcripts ---------------------------------------------------

def claude_user(text: str, ts: str = "2026-11-17T10:00:00Z") -> dict:
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}


def claude_write(path: str, ts: str = "2026-11-17T10:00:05Z") -> dict:
    return {"type": "assistant", "timestamp": ts, "message": {"id": "m1", "role": "assistant",
            "content": [{"type": "tool_use", "id": "t1", "name": "Write",
                         "input": {"file_path": path, "content": "x"}}]}}


def claude_say(text: str, ts: str = "2026-11-17T10:00:09Z") -> dict:
    return {"type": "assistant", "timestamp": ts, "message": {"id": "m2", "role": "assistant",
            "content": [{"type": "text", "text": text}]}}


def codex(rtype: str, payload: dict) -> dict:
    return {"timestamp": "2026-11-17T10:00:00Z", "type": rtype, "payload": payload}


def codex_user(text: str) -> dict:
    return codex("response_item", {"type": "message", "role": "user",
                                   "content": [{"type": "input_text", "text": text}]})


def codex_patch(path: str, turn: str = "u1") -> dict:
    return codex("response_item", {"type": "custom_tool_call", "name": "apply_patch",
                                   "turn_id": turn,
                                   "input": f"*** Begin Patch\n*** Add File: {path}\n+x\n*** End Patch"})
