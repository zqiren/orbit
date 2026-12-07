# SPDX-License-Identifier: GPL-3.0-or-later
"""The plugin's package for one agent, rendered from its adapter's install
shape (architecture §5): the manifest, the hooks, the tool server
registration and the two skills, ``view`` and ``continue``. ``plugin/<package>/`` in the
repository holds exactly what this renders (``tests/test_package.py``
checks it), and ``write(adapter, dest, program=...)`` writes a copy whose
commands use another program path (a scratch try-out with this
repository's ``.venv/bin/orbit``).

Every hook is the adapter's one command (``install.hook_command``), for
each of the dialect's events; the tool server is ``install.tool_command``.
The forms they are registered in (the shell around the hook, the tool
server's command, the skill's background ``view``) are the operating
system's (``core/hostos``). With ``program`` the leading ``orbit`` of both is
replaced by that path. The published package names the program by where the
installer puts it, on macOS ``$HOME/.local/bin/orbit`` (``program_ref``),
never by the agent's path: a hook works whatever path the agent was started
with (a desktop app, a shell profile that never added ``~/.local/bin``), and
another program called ``orbit`` that comes first on the path (an npm
package and a Homebrew cask have the name) is never run. With no program
there, the hook is a completed hook with no output. This text is final:
Codex trusts a hook by its text, so a change makes every Codex user trust
the hooks again.
"""

from __future__ import annotations

import json
import os
import shlex

from orbital_plugin.core import hostos

# The plugin, as the agents name it: ``/orbit:continue``, ``$orbit:view``, the
# tool server ``orbit``. "Orbit" is the plugin; "Orbital" stays the app.
PLUGIN_NAME = "orbit"
# The program the adapters' command lines start with (``orbit hook …``).
PROGRAM_NAME = "orbit"
VERSION = "0.0.1"
# The marketplace ``plugin/`` is, for both agents: ``orbit@orbit-local``.
MARKETPLACE_NAME = "orbit-local"
DESCRIPTION = ("Carry a project's context between agents: its memory loads at every session "
               "start, rounds that change files are recorded, and \"continue\" picks up the "
               "latest session from any agent.")
# A hook is given this long by the agent; the hook itself gives up far sooner
# (orbital_plugin.hooks.WATCHDOG_S).
HOOK_TIMEOUT_S = 30

# The skill that opens the dashboard. An agent lists a plugin's skills under
# the plugin's name, so ``view`` is ``/orbit:view`` in Claude Code and
# ``$orbit:view`` in Codex (each adapter's ``view_commands``), matching
# ``orbit view`` in a terminal. A skill named ``orbit`` would be
# ``/orbit:orbit``: a bare ``/orbit`` does not exist (seen live, as
# ``/orbital``).
VIEW_SKILL_NAME = "view"
SKILL = """---
name: view
description: Open the Orbit dashboard (the user's projects and the context their agents built up there), or pick up the latest session in this project from any agent. Use when the user types {view_command}, asks to see Orbit or its dashboard, or asks how to continue work from another agent.
---

# Orbit

**Open the dashboard** (the user types `{view_command}`). Run this in the shell, in the
background, and tell the user the window is opening (a second run brings the open window
forward):

```
{view_line}
```

**Continue work from another agent.** In a new session in this folder, the user types
`continue` (or `继续`) as the first message, and Orbit adds a recap of the latest session
in this project, from any agent. A session can be named after the word as
`<agent>:<session id>`. In this session, the `continue` tool of the `orbit` tool server
returns the same recap. To pick from every session on this machine, the user types
`{command}`.

Say "continue", never "resume": it is a new session that starts from a recap.
"""

# ``/continue``: the list of every local session, and the pick.
CONTINUE_SKILL = """---
name: continue
description: Orbit's list of every local session (this project's first, then the other projects'), to pick one and continue it here. Use when the user types {command} (alone, with "more", or with words), or answers that list with a number or <agent>:<session id>.
---

# Continue a session from the list

1. If Orbit already added the list to this message, show it to the user exactly as it
   is. Otherwise call the `continue` tool of the `orbit` tool server with `list: true`
   (`more: true` when the user typed "more", `words` set to any other words they typed
   after the command) and show its text exactly as it is. Add nothing else.
2. Stop and wait for the answer: a number from the list, or `<agent>:<session id>`.
3. If Orbit already added that session's recap to the answer, use it. Otherwise call
   `continue` with `session` set to the answer. Then say briefly where that work stands
   and carry on.

Say "continue", never "resume".
"""


# ``/init``: make the session's folder a project (``orbit init``).
INIT_SKILL = """---
name: init
description: Make this session's folder an Orbit project, so its memory loads at every session start and rounds that change files are recorded there. Use when the user types {init_command}, or asks to make this folder a project or keep Orbit's memory here.
---

# Make this folder a project

Run this in the shell, in this session's folder. It writes only Orbit's own files, outside
the folder; if your sandbox blocks it, ask the user to approve running it outside the sandbox.

```
{program} init
```

Tell the user in one line what it printed. From the next session in this folder, the project's
memory loads at the start; nothing is written into the folder until a round changes a file.
"""


def _program(program: str | None) -> str:
    """The program as a package's command names it: ``program`` quoted,
    else the installer's place (``program_ref``)."""
    host = hostos.current()
    return host.quote(program) if program else host.program_ref()


def _hook_line(command: str, program: str | None) -> str:
    """The hook ``command`` (``orbit <args>``) in the system's hook form,
    its leading ``orbit`` replaced by ``_program(program)``."""
    head, _sep, rest = command.partition(" ")
    if head != PROGRAM_NAME:
        return command
    return hostos.current().hook_line(_program(program), rest)


def hooks_json(adapter, program: str | None = None) -> dict:
    d = adapter.dialect
    line = _hook_line(adapter.install.hook_command, program)
    out: dict = {}
    timeout = adapter.install.hook_timeout or HOOK_TIMEOUT_S
    for kind, name in d.events.items():
        handler = {"type": "command", "command": line, "timeout": timeout,
                   **adapter.hook_handler_extra(kind)}
        out[name] = [{"hooks": [handler]}]
    return {"hooks": out}


def tool_server_json(adapter, program: str | None = None, env: dict | None = None) -> dict:
    line = adapter.install.tool_command.format(agent=adapter.slug)
    parts = shlex.split(line)
    if program and parts and parts[0] == PROGRAM_NAME:
        parts[0] = program
    elif parts and parts[0] == PROGRAM_NAME:
        # Named by the installer's place, which a shell expands.
        parts = hostos.current().tool_server_argv(_program(None), line.partition(" ")[2])
    server = {"command": parts[0], "args": parts[1:], **adapter.tool_server_extra()}
    if env:
        server["env"] = dict(env)
    return {"mcpServers": {PLUGIN_NAME: server}}


def files(adapter, program: str | None = None, env: dict | None = None) -> dict[str, str]:
    """``{path relative to the package folder: text}``. ``env``: variables
    the tool server is started with (a scratch try-out: an agent may not
    pass its own environment to a tool server)."""
    own = adapter.package_files(program=program, env=env)
    if own is not None:
        return own
    shape = adapter.install
    out = {
        shape.manifest: json.dumps(adapter.package_manifest(
            name=PLUGIN_NAME, version=VERSION, description=DESCRIPTION), indent=2) + "\n",
        shape.hooks: json.dumps(hooks_json(adapter, program), indent=2) + "\n",
    }
    if shape.tool_server:
        out[shape.tool_server] = json.dumps(tool_server_json(adapter, program, env),
                                            indent=2) + "\n"
    if shape.skills:
        command = adapter.continue_commands[0] if adapter.continue_commands else "/continue"
        view_command = adapter.view_commands[0] if adapter.view_commands else "/view"
        init_command = adapter.init_commands[0] if adapter.init_commands else "/init"
        prog = _program(program)
        out[os.path.join(shape.skills, VIEW_SKILL_NAME, "SKILL.md")] = SKILL.format(
            view_line=hostos.current().background_line(prog, "view"), command=command,
            view_command=view_command)
        out[os.path.join(shape.skills, "continue", "SKILL.md")] = CONTINUE_SKILL.format(
            command=command)
        out[os.path.join(shape.skills, "init", "SKILL.md")] = INIT_SKILL.format(
            program=prog, init_command=init_command)
    return out


def marketplace_files(adapters=None) -> dict[str, str]:
    """``{path relative to the marketplace root: text}``: each agent's
    marketplace file listing its package, the root being ``plugin/`` (so a
    package's source is ``./<package>``). Both agents install from that one
    folder by path."""
    from orbital_plugin.core import agents
    out: dict[str, str] = {}
    for a in adapters if adapters is not None else agents.pluggable():
        shape = a.install
        if shape is None or not shape.marketplace:
            continue
        doc = a.marketplace_manifest(name=MARKETPLACE_NAME, plugin=PLUGIN_NAME,
                                     source=f"./{shape.package}", version=VERSION,
                                     description=DESCRIPTION)
        if doc is not None:
            out[shape.marketplace] = json.dumps(doc, indent=2) + "\n"
    return out


def render_all(root: str) -> list[str]:
    """Write the package and marketplace file of every agent Orbit plugs
    into under ``root`` (the repository's ``plugin/``); the paths written."""
    from orbital_plugin.core import agents
    written = []
    for a in agents.pluggable():
        written += write(a, os.path.join(root, a.install.package))
    for rel, text in marketplace_files().items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        written.append(path)
    return written


def write(adapter, dest: str, program: str | None = None, env: dict | None = None) -> list[str]:
    """Write the package to ``dest`` (created); the paths written."""
    written = []
    for rel, text in files(adapter, program, env).items():
        path = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        written.append(path)
    return written
