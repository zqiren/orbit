# SPDX-License-Identifier: GPL-3.0-or-later
"""MiniMax Code (``mcode``): read, started, plugged into.

Sessions: ``~/.minimax/v2/sessions/YYYY/MM/DD/<time>-session_<id>/``
(``messages.jsonl``), read by the app's ``sources/minimax_code.py``; one
session converts to the app's rows. No token reader (no figure, never zero).

**Plugged in** (docs/architecture.md §24; seen on 0.6.8 with a stand-in model
and with real turns). MiniMax Code loads
a package in Claude Code's format (``.claude-plugin/plugin.json``,
``hooks/hooks.json``, ``.mcp.json``, ``skills/``) from
``<data>/plugins/<name>/``, where ``<data>`` is ``MINIMAX_DATA_DIR`` or
``~/.minimax``. ``mcode plugin add`` takes no folder, so installing is a copy
there (``install_commands``); it is then listed as ``orbit@local``, installed
and enabled, with nothing to approve. A running interactive screen picks up
the hooks and the tools at its next message.

* **Hooks**: Claude Code's protocol, three events. SessionStart runs at the
  session's first message, just before UserPromptSubmit; both texts reach the
  model inside ``<plugin-hook-context>`` ahead of the user's words. A hook
  whose timeout is over 10 seconds is dropped without a word, so every hook is
  registered with 10. The hook's environment is stripped to a fixed list
  (``PATH``, ``HOME``, …, ``MINIMAX_PROJECT_DIR``…): nothing of the person's
  own, so ``ORBITAL_PLUGIN_*`` never reaches it. ``transcript_path`` is a
  temporary copy of the session in Claude Code's format (empty at the first
  message, the whole session at the end of a round): read with Claude Code's
  own rules.
* **What a hook may add**, measured (markers through the whole text, counted
  in bytes and characters, at both events): 10,000 characters each, counted
  as JavaScript counts them (UTF-16 units), not bytes (10,000 CJK characters,
  28,000 bytes, arrive whole). Above it MiniMax keeps a head and a tail
  around "... hook output truncated ..." and the path of a file with the
  rest; far above it (100,000) nothing arrives. Each event has its own
  10,000: start and message texts of 10,000 each both arrive.
* **The hook events** it runs (its own list, 0.6.8 and 0.7.9): SessionStart,
  SessionEnd, UserPromptSubmit, PreToolUse, PermissionRequest, PostToolUse,
  SubagentStart, SubagentStop, Stop, PreCompact, PostCompact; no
  Notification. PostToolUse's ``additionalContext`` is added to the tool's
  result. Only Stop can make the agent take another step.
* **The end of a round**: ``{"decision": "block", "reason"}`` makes one more
  step with the reason as the next message, in the interactive screen and in
  ``mcode exec`` alike; the end hook then fires again with
  ``stop_hook_active`` (at most 8 extra steps per turn) and
  ``last_assistant_message``, the reply to the block. The person does not
  see the reason. MiniMax 0.6.8 runs the end hook after it has moved the
  turn to closing and never reopens it: every tool call of that step is
  refused ("Tool-result delivery seam is closed."), the file tools and the
  plugin's own tool server alike (the call never reaches the server). 0.7.9
  reopens the turn (``cancelClose``) and the tools work there (stand-in
  model only). So the record step is written in the reply
  (``record_via = RECORD_BY_REPLY``, ``core/record_reply.py``): the block
  asks for the record in a small form with no tool call; the second firing
  gives Orbit the reply, and Orbit writes it into the memory files under the
  app's rules, stamped with the agent and the session. A reply without the
  form is asked for once more in the same turn. Seen with the real model
  (MiniMax-M3, 0.6.8) in ``mcode exec`` and the interactive screen: it
  answered in the form at once, both times, with no tool call
  (docs/evidence/minimax-record/REPORT.md).
* **The tool server** is started in the home folder, before any session
  exists, with the agent's own environment; ``roots/list`` answers the home
  folder. ``tool_server_folder`` reads the session's folder from MiniMax's
  own record (``minimax_runtime.py``).
* **The Orbital app** drives ``mcode acp`` (the manifest). ``app_started``.

**Continued from the launcher** (docs/architecture.md §29): one of its own
sessions reopens with ``mcode --session <id>`` (``resume``), nothing typed.
Another agent's session is not continued in it from there: Orbit does not
land sessions in MiniMax Code, and the plugin picks a session up only from
a message the person types ("continue"), so with nothing typed it would be
a new, empty session (``receives_unsaid`` is off). The dashboard's start
box, where the person types, still continues one through the plugin.
"""

from __future__ import annotations

import os
import sys

from orbital_plugin.core.agents import hooks
from orbital_plugin.core.agents.base import AgentAdapter, InstallShape, Launch, StartShape

# The data folder's variable, as MiniMax reads it (and sets it for its own
# children).
DATA_ENV = "MINIMAX_DATA_DIR"
DATA_FOLDER = ".minimax"
# Where an installed plugin lives under the data folder.
PLUGINS_DIR = "plugins"
# MiniMax drops a hook whose timeout is over this (seen live, 0.6.8).
HOOK_TIMEOUT_S = 10
# Measured: 10,000 UTF-16 units per hook reach the model whole. Load and the
# recap keep under it with the margin Claude Code's limit has.
PLUGIN_CONTEXT_LIMIT = 9_500


def data_dir(home: str | None = None) -> str:
    """MiniMax Code's data folder: ``$MINIMAX_DATA_DIR`` when ``home`` is the
    person's own (None, or ``~`` spelled out, as most callers pass it), else
    ``<home>/.minimax`` (an invented home wins), as ``codex.codex_home`` and
    ``claude_code.config_dir`` decide theirs. The app's reader builds
    ``<home>/.minimax/v2`` from the home the scanner always passes, so the
    scan read ``~/.minimax`` while MiniMax wrote elsewhere."""
    from agent_os.onboarding.sources._native import is_default_home
    given = os.environ.get(DATA_ENV, "").strip()
    if given and (home is None or is_default_home(home)):
        return given
    return os.path.join(home or os.path.expanduser("~"), DATA_FOLDER)


def moved_reader(inner):
    """The app's reader (``sources/minimax_code.py``), listing its sessions
    under :func:`data_dir` of the home it is given: its ``root`` is the one
    place it builds the folder, so a subclass replaces only that."""
    class MovedData(type(inner)):
        def root(self, home: str) -> str:
            return os.path.join(data_dir(home), "v2")
    return MovedData()


class MiniMaxDialect(hooks.ClaudeShapedDialect):
    agent = "minimax-code"
    # ``decision: block`` is the form seen to force the step (both surfaces).
    block_as_context = False
    # The Stop input has ``last_assistant_message``: at the second firing,
    # the reply to the block (seen with a stand-in and the real model, 0.6.8).
    gives_last_reply = True

    def parse(self, stdin_text: str):
        event = super().parse(stdin_text)
        if event is None:
            return event
        from dataclasses import replace
        if not event.turn_id:
            # MiniMax names the turn ``prompt_id``.
            turn = event.raw.get("prompt_id")
            if isinstance(turn, str) and turn:
                event = replace(event, turn_id=turn)
        if event.kind == hooks.ROUND_END:
            reply = event.raw.get("last_assistant_message")
            if isinstance(reply, str):
                event = replace(event, last_reply=reply)
        return event


class MiniMaxCode(AgentAdapter):
    slug = "minimax-code"
    name = "MiniMax Code"
    manifest_file = "minimax-code.yaml"
    reader_module = "agent_os.onboarding.sources.minimax_code"
    converts = True

    dialect = MiniMaxDialect()
    # Delivered (at the first message, with it).
    load_event = hooks.SESSION_START
    # The end hook's extra step happens, but MiniMax 0.6.8 has already moved
    # the turn to closing: every tool call in it is refused ("Tool-result
    # delivery seam is closed.", file tools and the plugin's own tool server
    # alike). So the agent writes the record in its reply and Orbit writes
    # it into the files at the end hook's second firing (core/record_reply.py).
    record_via = hooks.RECORD_BY_REPLY
    install = InstallShape(
        package="minimax-code",
        manifest=".claude-plugin/plugin.json",
        hooks="hooks/hooks.json",
        tool_server=".mcp.json",
        skills="skills",
        hook_command="orbit hook minimax-code",
        tool_command="orbit mcp minimax-code",
        installed_glob=os.path.join(PLUGINS_DIR, "orbit"),
        hook_timeout=HOOK_TIMEOUT_S,
        # Nothing to approve or reload: an interactive screen already
        # running loads the hooks and the tools at its next message (seen
        # with a stand-in model).
        next_step=None,
    )
    # ``mcode -- "<prompt>"``: the interactive screen with a first message,
    # after ``--`` so one that starts with "-" is never read as an option
    # (its ``[prompt]`` argument, read by commander, which takes ``--``).
    start = StartShape(interactive=("--", "{prompt}"), headless=None)
    # ``mcode --session <id>``: one of its own sessions reopened in the
    # interactive screen, nothing typed (0.6.8: "--session [id]  open a
    # Session by id, or browse Sessions when id is omitted"; with a message
    # it is the screen's ``[prompt]``). The id is the reader's: the
    # ``mvs_…`` ``sessionId`` of the session's ``manifest.json``, the one
    # its Session Center shows and ACP's ``session/load`` takes. MiniMax
    # runs a session in its own workspace, so it is opened in the session's
    # folder (``dashboard/start.py``).
    resume = ("--session", "{session}", "--", "{prompt}")
    instruction_file = "AGENTS.md"
    own_folders = (".minimax",)

    context_limit = PLUGIN_CONTEXT_LIMIT
    # Its skills are listed as ``<plugin>:<skill>`` and typed with a slash;
    # the prompt hook receives ``/orbit:continue`` as typed (seen live).
    continue_commands = ("/orbit:continue",)
    view_commands = ("/orbit:view",)
    init_commands = ("/orbit:init",)

    def context_size(self, text: str) -> int:
        # JavaScript string length: UTF-16 code units.
        return len(text.encode("utf-16-le")) // 2

    # ---- reading the round (the hook's Claude-format copy) ----------------

    def last_round_tool_rows(self, transcript_path: str) -> list[dict] | None:
        from orbital_plugin.core.agents.claude_code import last_round_tool_rows
        try:
            return last_round_tool_rows(transcript_path)
        except OSError:
            return None

    def actions_after_last_words(self, transcript_path: str) -> list[dict] | None:
        from orbital_plugin.core.agents.claude_code import actions_after_last_words
        try:
            return actions_after_last_words(transcript_path)
        except OSError:
            return None

    def has_earlier_user_message(self, transcript_path: str | None, prompt: str) -> bool | None:
        # At the message event the copy holds the session before this
        # message (empty for a new session; seen live).
        from orbital_plugin.core.agents.claude_code import has_earlier_user_message
        return has_earlier_user_message(transcript_path, prompt)

    def session_can_write(self, event) -> bool | None:
        mode = event.raw.get("permission_mode") if isinstance(event.raw, dict) else None
        if not isinstance(mode, str) or not mode:
            return None
        return False if mode == "plan" else None

    # ---- living inside the agent -------------------------------------------

    def agent_home(self, home: str | None = None) -> str | None:
        return data_dir(home)

    _reader = None

    def reader(self):
        """The app's reader, listing its sessions in :func:`data_dir`."""
        if MiniMaxCode._reader is None:
            MiniMaxCode._reader = moved_reader(super().reader())
        return MiniMaxCode._reader

    def package_manifest(self, *, name: str, version: str, description: str) -> dict:
        return {"name": name, "version": version, "description": description,
                "author": {"name": "Orbital"}, "license": "GPL-3.0-or-later"}

    def install_commands(self, marketplace: str) -> list[Launch] | None:
        """Copy the package into ``<data>/plugins/orbit`` (MiniMax installs a
        local plugin by its folder there; ``mcode plugin add`` takes no
        path), then MiniMax's own ``plugin enable`` in case the person had
        switched it off."""
        from orbital_plugin.core.agents.package import PLUGIN_NAME
        source = os.path.join(marketplace, self.install.package)
        dest = self.agent_home()
        if not dest or not os.path.isdir(source):
            return None
        out = [Launch((sys.executable, "-m", "orbital_plugin.core.agents.minimax_runtime", "copy", source,
                       os.path.join(dest, PLUGINS_DIR, PLUGIN_NAME)), True)]
        cmd = self.find_command() or self.command
        if cmd:
            out.append(Launch((cmd, "plugin", "enable", PLUGIN_NAME, "--marketplace", "local",
                               "--json"), True))
        return out

    def plugin_state(self, home: str | None = None) -> dict | None:
        """Installed: the package's manifest is in ``<data>/plugins/orbit``;
        enabled: MiniMax has not recorded that folder as switched off
        (``minimax_runtime.disabled_roots``)."""
        from orbital_plugin.core.agents import minimax_runtime
        root = self.agent_home(home)
        folder = os.path.join(root, PLUGINS_DIR, "orbit")
        installed = os.path.isfile(os.path.join(folder, self.install.manifest))
        if not installed:
            return {"installed": False, "enabled": False}
        off = minimax_runtime.disabled_roots(root)
        enabled = off is not None and os.path.realpath(folder) not in off
        return {"installed": True, "enabled": enabled}

    def tool_server_folder(self) -> str | None:
        from orbital_plugin.core.agents import minimax_runtime
        return minimax_runtime.session_folder(self.agent_home())

    def tool_server_session_id(self) -> str | None:
        from orbital_plugin.core.agents import minimax_runtime
        return minimax_runtime.session_id(self.agent_home())

    def app_started(self, env, event, under_app: bool) -> bool | None:
        """The app drives ``mcode acp`` with its daemon's environment. A hook
        is given a stripped environment, so the app's marks are read from
        the agent process's own; and only for a turn of the protocol mode
        (its ``prompt_id`` is a bare UUID, where the interactive screen and
        ``mcode exec`` name turns ``turn_…``; seen live). The tool server is
        given the agent's whole environment: ``under_app`` there."""
        if event is None:
            return under_app
        from orbital_plugin.core.agents import minimax_runtime
        if not minimax_runtime.protocol_turn(event.turn_id):
            return False
        from orbital_plugin.core import app_session
        agent_env = minimax_runtime.agent_environment()
        return agent_env is not None and app_session.under_app(agent_env)


ADAPTER = MiniMaxCode()

