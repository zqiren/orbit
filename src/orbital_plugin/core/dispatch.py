# SPDX-License-Identifier: GPL-3.0-or-later
"""Dispatch: hand a task to another agent in the project and return its
answer (architecture §4 "Dispatch").

The tool has the app's name, description and parameter texts, word for word
(``app_texts``). The other agent runs headless in the project folder
(``adapter.dispatch_command``, built on its ``headless_command``), with
stdin closed; how its answer is read differs per agent
(``adapter.read_headless_output``).

**A dispatched session cannot dispatch again.** Its environment carries
``DISPATCHED_ENV`` (the dispatcher's agent slug); its tool server leaves
``dispatch`` out, its start hook loads the app's unpinned contract (a
dispatched worker does not write the memory files), and its end hook does
not ask to record. The files it changed are noted for the dispatcher's next
end of round instead (``record.note_dispatched_changes``).

**``fresh``.** ``fresh=false`` continues the session this tool server
started earlier with that agent (each agent's own resume of one session by
its id: the id comes back with the answer). The tool server lives as long
as the dispatcher's session, so "earlier" means earlier in the same
session. With no such session, or with ``fresh=true``, a new session
starts. Each agent's "continue the latest session in this folder" is not
used: in a folder the user works in, the latest session is likely their
own.

**Permissions.** A headless run cannot ask anyone. The dispatched agent may
edit files in the project folder (adapter data: Claude Code's
``acceptEdits``, Codex's ``workspace-write`` sandbox) and otherwise runs
only what its own settings already allow.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time

from orbital_plugin.core import agents, hostos

DISPATCHED_ENV = "ORBITAL_PLUGIN_DISPATCHED"
TIMEOUT_ENV = "ORBITAL_PLUGIN_DISPATCH_TIMEOUT"
DEFAULT_TIMEOUT_S = 1800.0
# The answer handed back is cut here (the dispatcher's context is not a log).
MAX_ANSWER_CHARS = 60_000


def is_dispatched() -> bool:
    return bool(os.environ.get(DISPATCHED_ENV))


def targets(self_slug: str, hidden: list[str] | tuple[str, ...] = ()) -> list[str]:
    """The agents this one can hand work to: ones Orbit can start, not
    hidden in the shared setup, with a headless command, and not itself (the
    app lists only the others, ``tool_description``)."""
    out = []
    for a in agents.startable():
        if a.slug == self_slug or a.slug in hidden:
            continue
        if a.capabilities().get("dispatch_to"):
            out.append(a.slug)
    return out


def tool_schema(self_slug: str, targets_: list[str]) -> dict:
    """The MCP tool definition, from the app's texts."""
    from orbital_plugin.core import app_texts as t
    ctx = t.DispatchContext(project_id="", session_id="", handle=self_slug,
                            agents=tuple([self_slug, *targets_]))
    return {
        "name": t.TOOL_NAME,
        "description": t.tool_description(ctx),
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent": {"type": "string", "description": t._AGENT_PARAM, "enum": list(targets_)},
                "task": {"type": "string", "description": t._TASK_PARAM},
                "fresh": {"type": "boolean", "description": t._FRESH_PARAM, "default": False},
            },
            "required": ["agent", "task"],
        },
    }


def _timeout() -> float:
    try:
        return float(os.environ.get(TIMEOUT_ENV) or DEFAULT_TIMEOUT_S)
    except ValueError:
        return DEFAULT_TIMEOUT_S


def resolve_argv(adapter, argv: tuple[str, ...]) -> list[str] | None:
    """``argv`` with its command found: as given when it is on the PATH,
    else where ``find_command()`` finds the agent."""
    out = list(argv)
    if not out:
        return None
    if os.path.isabs(out[0]) or shutil.which(out[0]):
        return out
    found = adapter.find_command()
    if not found:
        return None
    out[0] = found
    return out


class Runner:
    """One per tool server (one per dispatcher session)."""

    def __init__(self, self_slug: str, workspace: str):
        self.self_slug = self_slug
        self.workspace = workspace
        self.children: dict[str, str] = {}       # agent slug -> native id of the session started
        self._procs: dict[object, subprocess.Popen] = {}
        self._lock = threading.Lock()

    def cancel(self, key) -> None:
        with self._lock:
            proc = self._procs.get(key)
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

    def run(self, agent: str, task: str, fresh: bool = False, *, key=None,
            allowed: list[str] | None = None) -> dict:
        """``{"ok", "answer", "agent", "session", "resumed", "seconds",
        "changed"}``; ``ok`` False with ``error`` when it could not run."""
        started = time.monotonic()
        allowed = allowed if allowed is not None else targets(self.self_slug)
        adapter = agents.get(agent) if isinstance(agent, str) else None
        if adapter is None or agent not in allowed:
            return {"ok": False, "error": f"unknown agent {agent!r}; use one of: "
                    + ", ".join(allowed), "agent": agent}
        if not isinstance(task, str) or not task.strip():
            return {"ok": False, "error": "the task is empty", "agent": agent}
        resume = None if fresh else self.children.get(agent)
        launch = adapter.dispatch_command(task, resume=resume)
        argv = resolve_argv(adapter, launch.argv) if launch is not None else None
        if not argv:
            return {"ok": False, "error": f"{agents.name_of(agent)} was not found on this machine",
                    "agent": agent}
        env = {**os.environ, DISPATCHED_ENV: self.self_slug}
        try:
            proc = hostos.current().popen_new_session(
                argv, cwd=self.workspace, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        except OSError as e:
            return {"ok": False, "error": f"could not start {agents.name_of(agent)}: {e}",
                    "agent": agent}
        with self._lock:
            self._procs[key] = proc
        try:
            out, err = proc.communicate(timeout=_timeout())
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
            return {"ok": False, "error": f"{agents.name_of(agent)} did not finish in "
                    f"{int(_timeout())} s", "agent": agent,
                    "seconds": round(time.monotonic() - started, 1)}
        finally:
            with self._lock:
                self._procs.pop(key, None)
        stdout = out.decode("utf-8", "replace")
        answer, native, ok = adapter.read_headless_output(stdout)
        if native:
            self.children[agent] = native
        if not answer and proc.returncode != 0:
            tail = err.decode("utf-8", "replace").strip().splitlines()[-3:]
            answer = "\n".join(tail)
            ok = False
        changed: list[str] = []
        if native:
            try:
                path = adapter.headless_session_file(native, self.workspace)
                gate = adapter.round_changes(path, self.workspace) if path else None
                if gate:
                    changed = list(gate[0])
            except Exception:
                changed = []
        if len(answer) > MAX_ANSWER_CHARS:
            answer = answer[:MAX_ANSWER_CHARS] + "\n[... cut ...]"
        return {"ok": bool(ok) and proc.returncode == 0, "answer": answer, "agent": agent,
                "session": f"{agent}:{native}" if native else None,
                "resumed": resume is not None, "seconds": round(time.monotonic() - started, 1),
                "changed": changed, "exit_code": proc.returncode}
