# SPDX-License-Identifier: GPL-3.0-or-later
"""DeepSeek Harness (dsh): read and plugged into; started only by opening
its app (``app_only``: no folder, nothing typed).

What it is on this machine: the desktop app ``/Applications/DeepSeek
Harness.app`` (Electron over the dsh runtime) with the command line inside
it (``Contents/Resources/runtime/cli/bin/dsh``, run by the app's own
Electron as Node; no ``dsh`` on the PATH unless the person adds it). The
command line ships the ``headless`` profile (one task, the answer printed),
``web``, ``acp`` (the Orbital app drives that one), ``sdk``; the desktop app
boots its own ``desktop`` profile. There is no terminal screen. The app's
``open-url`` takes only ``dsh://open`` and focuses its window, its second
instance ignores its arguments, and it has no ``open-file`` (0.2.2-rc.5's
``app.asar/lib/main.js``, read 2026-11-26): no way to a folder, so a new
session opens the app itself (``open -a``) and the launcher's line says so.

**Reading** (``dsh_reader.py``): ``$DSH_HOME/sessions/--<folder>--/<id>/
session.v4.jsonl.zstd``, the command line's and the desktop app's alike.

**Plugging in**, by the harness's own plugin system, which both the command
line and the desktop app load (``dsh_package.py`` is the package): a
profile's ``package.json`` lists bundles; a bundle is a package whose
``dsh.bundle.patch`` inserts plugin rows; a Host plugin runs in the
harness's own process, outside the workspace sandbox, and listens to the
agent's events. Orbit's plugin turns three of them into the neutral hook
events (``DshDialect``) and runs ``orbit hook dsh`` for each:

* ``agent/created`` -> SESSION_START (load, ``agent.inject``);
* ``agent/pre-step`` with the person's message -> PROMPT ("continue",
  ``/orbit:continue``);
* ``agent/turn-stopping`` -> ROUND_END (the record step, ``agent.steer``:
  the harness takes one more step; it fires again in the same turn, marked
  ``stop_hook_active``, and is never steered twice).

The harness's own Claude Code hook bridge (``dsh-hooks-claude-code``) is not
used: it is not shipped with the app (a development dependency only), and
it is not needed.

**Installed** with the harness's own command (``install_commands``): ``dsh
plugin --profile <profile> add link:<plugin/dsh>``, for the command line's
``headless`` profile and, where the desktop app has made it, its
``desktop`` profile. Never into ``acp`` (the Orbital app's) and never into
the home-level patch (``$DSH_HOME/cordis.patch.yml`` applies to every
profile, ``acp`` too).

Hook path: standard library only.
"""

from __future__ import annotations

import json
import os

from orbital_plugin.core.agents import dsh_log, hooks
from orbital_plugin.core.agents.base import AgentAdapter, InstallShape, Launch

READER = "orbital_plugin.core.agents.dsh_reader"
# The profiles Orbit installs into: the command line's one-task profile, and
# the desktop app's own (only once the app has made it: the command line
# refuses to create it).
PROFILES = ("headless", "desktop")
APP_OWNED_PROFILE = "desktop"
# The profile the Orbital app drives dsh with (vendor manifest dsh.yaml).
APP_PROFILE = "acp"
# Where the Orbital app keeps its dsh workers' sessions (its composition
# renderer: ``<workspace>/orbital/sub_agents/<handle>/dsh-sessions``).
APP_SESSIONS_MARK = os.sep + os.path.join("orbital", "sub_agents") + os.sep

# The last event the dialect parsed in this process (one hook call, one
# event): what the plugin counted in the live session, which the adapter's
# file-based answers prefer.
_PARSED: dict = {}


# --------------------------------------------------------------------------
# The hook dialect
# --------------------------------------------------------------------------


class DshDialect(hooks.ClaudeShapedDialect):
    """Orbit's own plugin's protocol (``dsh_package.INDEX_JS``). Input: the
    Claude-shaped fields (``hook_event_name`` SessionStart /
    UserPromptSubmit / Stop, ``session_id``, ``cwd``, ``transcript_path``,
    ``source``, ``prompt``, ``stop_hook_active``) plus ``profile``,
    ``turn`` and, at the prompt, ``earlier_user_messages`` (the person's
    messages already in the session). Output: one JSON object,
    ``{"context", "notice"}`` (added to what the model sees, the notice as
    its one-line summary), ``{"steer"}`` (one more step with that text) or
    ``{"notice"}``; nothing for "do nothing"."""
    agent = "dsh"

    def parse(self, stdin_text: str):
        event = super().parse(stdin_text)
        if event is None:
            return None
        _PARSED.clear()
        _PARSED.update({"transcript_path": event.transcript_path,
                        "earlier": event.raw.get("earlier_user_messages")})
        if not event.transcript_path and event.session_id:
            found = dsh_log.find_log(event.session_id)
            if found:
                from dataclasses import replace
                event = replace(event, transcript_path=found)
                _PARSED["transcript_path"] = found
        return event

    def render(self, event, answer) -> hooks.HookOutput:
        if isinstance(answer, hooks.DoNothing) or answer is None:
            return hooks.HookOutput("")
        if isinstance(answer, hooks.AddContext):
            if event.kind not in self.adds_context:
                raise ValueError(f"{self.agent}: no context can be added at {event.kind}")
            out = {}
            if answer.text:
                out["context"] = answer.text
            if answer.notice:
                out["notice"] = answer.notice
            return hooks.HookOutput(json.dumps(out, ensure_ascii=False) if out else "")
        if isinstance(answer, hooks.BlockStop):
            if event.kind != hooks.ROUND_END:
                raise ValueError(f"{self.agent}: only the end of a round can be blocked")
            return hooks.HookOutput(json.dumps({"steer": answer.text}, ensure_ascii=False))
        if isinstance(answer, hooks.Notice):
            return hooks.HookOutput(json.dumps({"notice": answer.text}, ensure_ascii=False)
                                    if answer.text else "")
        raise TypeError(f"not a hook answer: {answer!r}")


# --------------------------------------------------------------------------
# The adapter
# --------------------------------------------------------------------------


class DeepSeekHarness(AgentAdapter):
    slug = "dsh"
    name = "DeepSeek Harness"
    manifest_file = "dsh.yaml"
    reader_module = READER
    converts = True

    dialect = DshDialect()
    load_event = hooks.SESSION_START
    install = InstallShape(
        package="dsh",
        manifest="package.json",
        hooks="cordis.patch.yml",
        tool_server=None,
        skills=None,
        hook_command="orbit hook dsh",
        tool_command="orbit mcp dsh",
        next_step="Start a new session in DeepSeek Harness. If the desktop app was open during "
                  "the install and Orbit does not load in its next session, quit and reopen "
                  "the app.",
    )
    # No start in a terminal: the command line has no screen to open. The
    # desktop app has no link that carries a prompt or a folder (``dsh://open``
    # only focuses it): a new session opens the app itself (``app_only``),
    # nothing handed to it, and the launcher's line says so.
    start = None
    app_only = True
    instruction_file = "AGENTS.md"
    own_folders = (".dsh",)
    # Measured with Orbit's own plugin (docs/architecture.md §22): the
    # harness passes a plugin's added message to the model whole; nothing cut
    # it up to 4,001,025 characters. No limit is set.
    context_limit = None
    # Typed as the message; the harness sends a word it does not know as
    # text (the command line always does).
    continue_commands = ("/orbit:continue",)

    def _steps(self, path: str):
        return self.reader().steps(path)

    # ---- reading side ----------------------------------------------------

    def write_times(self, session_path: str) -> list[tuple[str, str]]:
        try:
            return self.reader().write_times(session_path)
        except OSError:
            return []

    def actions_after_last_words(self, transcript_path: str) -> list[dict] | None:
        from orbital_plugin.core.agents import own_reader
        try:
            return own_reader.actions_after_last_words(
                [s for s in self._steps(transcript_path) if s.kind != own_reader.END])
        except OSError:
            return None

    def session_items(self, path: str, folder: str | None = None) -> list | None:
        from orbital_plugin.core.agents import own_reader
        return own_reader.items(self._steps(path), folder or self.reader().folder(path))

    def last_round_tool_rows(self, transcript_path: str) -> list[dict] | None:
        try:
            return dsh_log.round_tool_rows(transcript_path)
        except OSError:
            return None

    def global_instructions(self, home: str) -> str | None:
        """``$DSH_HOME/AGENTS.md``: the harness's own home instruction file
        (``dsh-agent-instructions``), read in every session."""
        return os.path.join(self.agent_home(home), "AGENTS.md")

    # ---- plug-in side ----------------------------------------------------

    def agent_home(self, home: str | None = None) -> str | None:
        if home is not None and os.path.realpath(home) != os.path.realpath(os.path.expanduser("~")):
            return os.path.join(home, ".dsh")
        return dsh_log.home()

    def has_earlier_user_message(self, transcript_path: str | None, prompt: str) -> bool | None:
        # The plugin counts the person's messages in the live session; the
        # log on disk can lag behind it by one write batch.
        if _PARSED.get("transcript_path") == transcript_path \
                and isinstance(_PARSED.get("earlier"), int) \
                and not isinstance(_PARSED.get("earlier"), bool):
            return _PARSED["earlier"] > 0
        return dsh_log.earlier_person_message(transcript_path, prompt)

    def app_started(self, env, event, under_app: bool) -> bool | None:
        # The Orbital app runs ``dsh --profile acp --patch <file>`` with its
        # daemon's environment and a session root inside the project's
        # orbital/sub_agents/ folder (vendor manifest dsh.yaml; the app's
        # agents/composition.py). Orbit is never installed into ``acp``, so
        # this is the second guard.
        if not under_app:
            return False
        raw = getattr(event, "raw", None) or {}
        if raw.get("profile") == APP_PROFILE or env.get("DSH_PROFILE") == APP_PROFILE:
            return True
        path = getattr(event, "transcript_path", None) or ""
        return APP_SESSIONS_MARK in path

    def install_profiles(self, home: str | None = None) -> tuple[str, ...]:
        """The profiles Orbit installs into here: ``headless``, and
        ``desktop`` once the desktop app has made it."""
        root = self.agent_home(home)
        out = []
        for p in PROFILES:
            if p == APP_OWNED_PROFILE and not os.path.isfile(
                    os.path.join(root, "profiles", p, "package.json")):
                continue
            out.append(p)
        return tuple(out)

    def install_commands(self, marketplace: str) -> list[Launch] | None:
        cmd = self.find_command() or self.command
        if not cmd:
            return None
        target = "link:" + os.path.abspath(os.path.join(marketplace, self.install.package))
        return [Launch((cmd, "plugin", "--profile", p, "add", target), True)
                for p in self.install_profiles()]

    def uninstall_commands(self) -> list[Launch] | None:
        from orbital_plugin.core.agents.dsh_package import PACKAGE_NAME
        cmd = self.find_command() or self.command
        if not cmd:
            return None
        return [Launch((cmd, "plugin", "--profile", p, "remove", PACKAGE_NAME), True)
                for p in self.install_profiles() if self._profile_state(p)["installed"]]

    def _profile_state(self, profile: str, home: str | None = None) -> dict:
        from orbital_plugin.core.agents.dsh_package import PACKAGE_NAME, ROW_ID
        folder = os.path.join(self.agent_home(home), "profiles", profile)
        try:
            with open(os.path.join(folder, "package.json"), encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return {"installed": False, "enabled": False}
        deps = data.get("dependencies") if isinstance(data, dict) else None
        installed = isinstance(deps, dict) and PACKAGE_NAME in deps
        dsh = data.get("dsh") if isinstance(data.get("dsh"), dict) else {}
        prof = dsh.get("profile") if isinstance(dsh.get("profile"), dict) else {}
        bundles = prof.get("bundles") if isinstance(prof.get("bundles"), list) else []
        enabled = installed and PACKAGE_NAME in bundles and not _row_disabled(
            os.path.join(folder, "cordis.patch.yml"), ROW_ID)
        return {"installed": installed, "enabled": enabled}

    def plugin_state(self, home: str | None = None) -> dict | None:
        """Installed: a profile Orbit installs into lists ``orbit-dsh`` as a
        dependency; enabled: that profile's bundles list it and its patch
        does not switch the ``orbit`` row off. Per profile in
        ``profiles``."""
        states = {p: self._profile_state(p, home) for p in PROFILES}
        return {"installed": any(s["installed"] for s in states.values()),
                "enabled": any(s["enabled"] for s in states.values()),
                "profiles": states}

    def package_files(self, *, program: str | None = None, env: dict | None = None):
        from orbital_plugin.core.agents import dsh_package, package
        return dsh_package.files(
            hook_line=package._hook_line(self.install.hook_command, program),
            timeout_ms=package.HOOK_TIMEOUT_S * 1000, version=package.VERSION,
            description=package.DESCRIPTION, env=env)


def _row_disabled(patch_path: str, row_id: str) -> bool:
    """Whether the profile's own patch switches the row ``row_id`` off: a
    top-level entry ``- id: <row_id>`` followed by ``disabled: true`` (what
    the harness's plugin manager writes)."""
    try:
        with open(patch_path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return False
    off = False
    current = None
    for line in lines:
        s = line.strip()
        if line.startswith("- "):
            current = s[2:].strip()
            current = current[3:].strip().strip("'\"") if current.startswith("id:") else None
            continue
        if current == row_id and s.replace(" ", "") in ("disabled:true", "disabled:yes"):
            off = True
        elif current == row_id and s.replace(" ", "") in ("disabled:false", "disabled:no"):
            off = False
    return off


ADAPTER = DeepSeekHarness()
