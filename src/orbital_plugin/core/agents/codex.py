# SPDX-License-Identifier: GPL-3.0-or-later
"""Codex.

Sessions: ``~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl[.zst]``, read by the
app's ``sources/codex.py``.

**Tokens**, worked out from the files on a real machine (2026-11-17, Codex
0.x rollouts), not from documentation. Newer rollouts write one
``token_usage_record`` per model response: ``usage.total_tokens`` (input,
cached input included, plus output) counts once per ``response_id``, for
records of the rollout's own thread. Older rollouts write only ``event_msg``
``token_count`` lines: each carries the last response (``last_token_usage``)
and a running total (``total_token_usage``); Codex repeats the line when
nothing new was used, so a line counts only when the running total moved.
Once a rollout has a ``token_usage_record`` its ``token_count`` lines are the
same responses again and are not counted. Sub-agent and reviewer threads are
rollouts of their own whose ``session_meta`` names a ``parent_thread_id``;
their tokens count toward the root session. A sub-agent rollout starts with a
copy of its parent's history (lines before
``subagent_history_start_ordinal``), which is not counted. A forked thread's
running total starts with its parent's total; counting responses, not the
running total, keeps that out.

**The last round**: the records of the rollout's last turn (by ``turn_id``;
in older rollouts with no turn ids, everything after the user's last
message), read from the end of the file. A file is written by ``apply_patch``
(the patch text names it: ``*** Add|Update|Delete File: <path>``, the
reader's ``PATCH_RE``, inside any tool call's arguments) or reported as a
``FileChange`` item, as the app's reader counts edits (``_note_patch``,
``_note_file_change``). Relative paths are taken from the turn's folder.

**Hooks**: Claude Code's protocol, which Codex follows
(``hooks.ClaudeShapedDialect``), verified live for SessionStart and Stop
(docs/evidence/plugin-probe/hooks/REPORT.md §1-§5). "Do nothing" is ``{}``:
plain text on exit 0 is invalid for Codex's Stop hook.
"""

from __future__ import annotations

import json
import os
import re

from orbital_plugin.core.agents import hooks
from orbital_plugin.core.agents.base import (
    AgentAdapter, InstallShape, Launch, StartShape, epoch_iso, json_lines_newest_first,
)


def _int(v) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


# --------------------------------------------------------------------------
# Tokens
# --------------------------------------------------------------------------


def codex_files(home: str) -> list[str]:
    """Every rollout, sub-agent threads included (the app's listing)."""
    from agent_os.onboarding.sources import codex as codex_source
    return codex_source.SOURCE.session_files(home)


def _parent_of(meta: dict) -> str | None:
    parent = meta.get("parent_thread_id")
    if isinstance(parent, str) and parent:
        return parent
    source = meta.get("source")
    sub = source.get("subagent") if isinstance(source, dict) else None
    if isinstance(sub, dict):
        for value in sub.values():
            if isinstance(value, dict) and isinstance(value.get("parent_thread_id"), str):
                return value["parent_thread_id"]
    return None


def read_codex(path: str) -> dict:
    """One rollout: ``{"tokens", "has_usage", "thread", "parent", "first_at"}``."""
    from agent_os.onboarding.sources._common import open_text
    thread = parent = first_at = None
    start = None            # subagent_history_start_ordinal
    responses: dict[str, int] = {}
    counted = 0             # token_count lines, before any token_usage_record
    has_usage = False
    seen_record = False
    prev_total = None
    with open_text(path) as fh:
        for line in fh:
            if not ('"session_meta"' in line or '"token_usage_record"' in line
                    or '"token_count"' in line):
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            rtype = rec.get("type")
            payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
            if rtype == "session_meta":
                if thread is None:
                    thread = payload.get("id") if isinstance(payload.get("id"), str) else ""
                    parent = _parent_of(payload)
                    s = payload.get("subagent_history_start_ordinal")
                    start = s if isinstance(s, int) else None
                continue
            ordinal = rec.get("ordinal")
            if start is not None and isinstance(ordinal, int) and ordinal < start:
                continue    # the parent's history, copied
            if rtype == "token_usage_record":
                if thread and payload.get("thread_id") not in (None, thread):
                    continue
                usage = payload.get("usage")
                if not isinstance(usage, dict):
                    continue
                seen_record = has_usage = True
                rid = payload.get("response_id")
                key = rid if isinstance(rid, str) and rid else f"ord:{ordinal}"
                responses[key] = max(responses.get(key, 0), _int(usage.get("total_tokens")))
                if first_at is None and isinstance(rec.get("timestamp"), str):
                    first_at = rec["timestamp"]
            elif rtype == "event_msg" and payload.get("type") == "token_count" and not seen_record:
                info = payload.get("info")
                if not isinstance(info, dict):
                    continue
                total = (info.get("total_token_usage") or {}).get("total_tokens")
                last = (info.get("last_token_usage") or {}).get("total_tokens")
                has_usage = True
                if total != prev_total:
                    counted += _int(last)
                prev_total = total
                if first_at is None and isinstance(rec.get("timestamp"), str):
                    first_at = rec["timestamp"]
    return {"tokens": counted + sum(responses.values()), "has_usage": has_usage,
            "thread": thread or None, "parent": parent, "first_at": first_at}


def rollup_codex(files: dict[str, dict]) -> dict[str, int | None]:
    """Session path -> tokens: each rollout's own responses; a sub-agent's go
    to its root thread."""
    out: dict[str, int | None] = {}
    by_thread: dict[str, str] = {}
    parents: dict[str, str] = {}
    for path, e in files.items():
        if e.get("thread"):
            by_thread[e["thread"]] = path
        if e.get("parent"):
            parents[path] = e["parent"]
        else:
            out[path] = e["tokens"] if e.get("has_usage") else None
    for path, parent in parents.items():
        e = files[path]
        if not e.get("has_usage"):
            continue
        target, hops = by_thread.get(parent), 0
        while target in parents and hops < 16:
            target, hops = by_thread.get(parents[target]), hops + 1
        if target in out:
            out[target] = (out[target] or 0) + e["tokens"]
    return out


class CodexTokens:
    def files(self, home: str) -> list[tuple[str, str | None]]:
        return [(path, None) for path in codex_files(home)]

    def read(self, path: str) -> dict:
        return read_codex(path)

    def file_fields(self, parent: str | None) -> dict:
        return {}

    def rollup(self, files: dict[str, dict]) -> dict[str, int | None]:
        return rollup_codex(files)


# --------------------------------------------------------------------------
# The last round
# --------------------------------------------------------------------------


def _is_user_message(payload: dict) -> bool:
    """A user message with the user's own words (the reader's rule: tagged
    context blocks and the AGENTS.md preamble are not)."""
    if payload.get("type") != "message" or payload.get("role") != "user":
        return False
    from agent_os.onboarding.sources.codex import _user_text
    return bool(_user_text(payload))


# A rollout line starts ``{"timestamp":…,"ordinal":…,"type":<record type>,
# "payload":{"type":<payload type>,…`` (newer rollouts). One turn can hold
# tens of MB of tool output, reasoning and images, so lines that cannot
# matter are skipped by that head, before they are parsed.
_HEAD_RE = re.compile(rb'"type":\s*"(\w+)",\s*"payload":\s*\{\s*(?:"type":\s*"(\w+)")?')
_HEAD_BYTES = 400
_SKIP_RECORDS = frozenset({b"world_state"})
_SKIP_ITEMS = frozenset({b"reasoning", b"function_call_output", b"custom_tool_call_output",
                         b"local_shell_call_output"})


def _wanted(line: bytes) -> bool:
    m = _HEAD_RE.search(line, 0, _HEAD_BYTES)
    if m is None:
        return True                     # another shape: parse it
    rtype, ptype = m.group(1), m.group(2) or b""
    if rtype in _SKIP_RECORDS:
        return False
    if rtype == b"response_item":
        return ptype not in _SKIP_ITEMS
    if rtype == b"event_msg" and ptype == b"item_completed":
        return b'"FileChange"' in line  # the turn is known from smaller lines
    if rtype == b"event_msg":
        return ptype == b"task_started"
    return True


def last_round_tool_rows(path: str) -> list[dict]:
    from agent_os.onboarding.sources._common import PATCH_RE
    found: list[tuple[str, list[str]]] = []   # (tool name, paths as written), newest first
    turn: str | None = None
    cwd: str | None = None
    for rec in json_lines_newest_first(path, _wanted):
        rtype = rec.get("type")
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        ptype = payload.get("type")
        tid = payload.get("turn_id") if isinstance(payload.get("turn_id"), str) else None
        if tid:
            if turn is None:
                turn = tid
            elif tid != turn:
                break                       # the turn before the last
        if rtype == "turn_context" and cwd is None and isinstance(payload.get("cwd"), str):
            cwd = payload["cwd"]
        if rtype == "event_msg" and ptype == "task_started":
            break                           # the last turn's start
        if rtype == "response_item":
            if isinstance(ptype, str) and ptype.endswith("_call"):
                blob = payload.get("arguments") or payload.get("input") or ""
                if isinstance(blob, str):
                    rels = [rel for _kind, rel in PATCH_RE.findall(blob)]
                    if rels:
                        found.append((payload.get("name") or "apply_patch", rels))
            elif turn is None and _is_user_message(payload):
                break                       # older rollouts: the user's last message
        elif rtype == "event_msg" and ptype == "item_completed":
            item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
            changes = item.get("changes")
            if item.get("type") == "FileChange" and isinstance(changes, dict):
                rels = [rel for rel in changes if isinstance(rel, str)]
                if rels:
                    found.append(("fileChange", rels))
    if cwd is None and any(not os.path.isabs(r.strip()) for _n, rels in found for r in rels):
        cwd = _session_cwd(path)
    rows = []
    for name, rels in reversed(found):
        paths = [_abs(cwd, rel) for rel in rels]
        # The app's row shape; a name with "patch" in it, so its rule reads it.
        rows.append({"name": name if "patch" in name.lower() else "apply_patch",
                     "arguments": {"changes": [{"path": p} for p in paths]}})
    return rows


def actions_after_last_words(path: str) -> list[dict]:
    """The tool calls (``*_call`` items) after the rollout's last assistant
    message with text, back to the last turn's start or the user's last
    message at most, oldest first."""
    from agent_os.onboarding.sources.codex import _assistant_has_text
    rows: list[dict] = []
    for rec in json_lines_newest_first(path, _wanted):
        rtype = rec.get("type")
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        ptype = payload.get("type")
        if rtype == "event_msg" and ptype == "task_started":
            break
        if rtype != "response_item":
            continue
        if ptype == "message":
            if payload.get("role") == "assistant" and _assistant_has_text(payload):
                break
            if _is_user_message(payload):
                break
        elif isinstance(ptype, str) and ptype.endswith("_call"):
            args = payload.get("arguments") or payload.get("input") or payload.get("action")
            rows.insert(0, {"name": payload.get("name") or ptype[:-len("_call")],
                            "arguments": args})
    return rows


def _said(payload: dict) -> str:
    """An assistant message's words, as the app's conversion joins them."""
    parts = [b["text"].strip() for b in payload.get("content") or []
             if isinstance(b, dict) and b.get("type") in ("output_text", "text")
             and isinstance(b.get("text"), str) and b["text"].strip()]
    return "\n\n".join(parts)


def turns_newest_first(path: str):
    """The rollout's turns from its end (``base.final_in``'s events), by the
    app's conversion's boundaries: a user message (the person's words or
    injected context alike) begins a turn. An assistant message Codex marks
    ``phase: final_answer`` is the turn's final message (``FINAL``); its
    other messages (``commentary``, or none in older rollouts) are text
    blocks, and every ``*_call`` item a tool call."""
    from orbital_plugin.core.agents.base import CALLED, FINAL, SAID
    events: list[tuple[str, str | None]] = []
    for rec in json_lines_newest_first(path, _wanted):
        if rec.get("type") != "response_item":
            continue
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        ptype = payload.get("type")
        if ptype == "message":
            if payload.get("role") == "user":
                if events:
                    yield events[::-1]
                events = []
            elif payload.get("role") == "assistant":
                text = _said(payload)
                if text:
                    events.append((FINAL if payload.get("phase") == "final_answer" else SAID, text))
        elif isinstance(ptype, str) and ptype.endswith("_call"):
            events.append((CALLED, None))
    if events:
        yield events[::-1]


def _abs(cwd: str | None, rel: str) -> str:
    rel = rel.strip()
    return rel if os.path.isabs(rel) or not cwd else os.path.normpath(os.path.join(cwd, rel))


def _session_cwd(path: str) -> str | None:
    """The rollout's folder, from its first line (``session_meta``)."""
    from agent_os.onboarding.sources._common import open_text
    try:
        with open_text(path) as fh:
            first = fh.readline()
        rec = json.loads(first)
    except (OSError, ValueError):
        return None
    payload = rec.get("payload") if isinstance(rec, dict) else None
    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    return cwd if isinstance(cwd, str) and cwd else None


# --------------------------------------------------------------------------
# The adapter
# --------------------------------------------------------------------------


# Measured live (docs/build/continue-codex-limit-and-subfolder-report.md,
# Codex 0.157.1, 2026-11-22, marker text of known sizes): Codex cuts what one
# hook handler adds at 10,000 UTF-8 bytes, on SessionStart and
# UserPromptSubmit alike. 10,000 bytes reached the model whole; 10,001 lost
# their middle ("Warning: truncated output …", "…N tokens truncated…", about
# 4,900 bytes kept at each end, the whole text saved to a temporary file the
# model is only given the path of). It counts bytes, not characters: a
# Chinese block of 4,260 characters (10,500 bytes) was cut. The earlier
# finding of "no cap" (docs/build/agent-side-report.md) checked that the
# text's end marker arrived, and a cut in the middle keeps the end. The
# plugin keeps each hook's text under it, with a margin, so the plugin and
# not Codex chooses what is left out: load shrinks, a recap is rebuilt
# smaller.
PLUGIN_CONTEXT_LIMIT: int | None = 9_500
# How a session tells the Orbital app drove it. The app starts Codex as
# ``codex app-server`` with ORBITAL_PROJECT_ID and ORBITAL_SESSION_ID in its
# environment (sub_agent_manager ``_prepare_worker_jobs``, every app-server
# worker with a folder) and ``clientInfo.name = "orbital"``, which Codex
# writes as the rollout's ``originator`` (the app's reader's
# ``_ORBITAL_ORIGINATORS``, which a test holds equal).
APP_SIGNAL_ENV = ("ORBITAL_PROJECT_ID", "ORBITAL_SESSION_ID")
APP_ORIGINATORS = frozenset({"orbital"})
# What Codex gives the commands a thread runs, and what its package's
# launcher sets for Codex itself (read in the 0.157 binary and
# ``bin/codex.js``; ``CODEX_THREAD_ID`` seen live): the thread's id, its
# sandbox, the originator a host asked for. Never ``CODEX_HOME``, which is
# the person's own setting.
SESSION_ENV = ("CODEX_THREAD_ID", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "CODEX_CI",
               "CODEX_INTERNAL_ORIGINATOR_OVERRIDE", "CODEX_MANAGED_PACKAGE_ROOT",
               "CODEX_MANAGED_BY_*", "CODEX_SHELL_SNAPSHOT_*", "CODEX_NETWORK_PROXY_SNAPSHOT_*")
# Passed through to the tool server (Codex filters its environment).
TOOL_SERVER_ENV_VARS = ("ORBITAL_PLUGIN_DISPATCHED", "ORBITAL_PLUGIN_DOCTOR", "ORBITAL_PLUGIN_HOME",
                        "ORBITAL_PLUGIN_APP_DATA", "ORBITAL_PLUGIN_APP_PID_DIR",
                        "ORBITAL_PLUGIN_SCAN_HOME", "CODEX_HOME", *APP_SIGNAL_ENV)
# The first line of a rollout (``session_meta``) is read up to this many bytes
# for its originator.
_META_BYTES = 1 << 20
_ORIGINATOR_RE = re.compile(rb'"originator"\s*:\s*"([^"\\]*)"')
# What the package asks for in ``additionalContextLimit`` (None: Codex's own
# default, the 10,000 bytes above). The field works: a handler with 20,000
# passed 15,000 bytes whole (same measurement). It stays unset, because
# changing the registered handler makes Codex ask the user to trust the
# plugin's hooks again (it trusts a hook by its hash).
PLUGIN_CONTEXT_LIMIT_SETTING: int | None = None


def codex_home(home: str | None = None) -> str:
    """Codex's folder: ``$ORBITAL_CODEX_HOME``, else ``$CODEX_HOME`` when
    ``home`` is the person's own (None, or ``~`` spelled out, as most callers
    pass it), else ``<home>/.codex`` (an invented home wins). The app's
    ``codex_dir`` ignores ``CODEX_HOME`` for any explicit home, and its
    scanner always passes one, so the scan read ``~/.codex`` while the rest
    followed the variable."""
    from agent_os.onboarding.history_paths import codex_dir
    from agent_os.onboarding.sources._native import is_default_home
    return codex_dir(None if home is None or is_default_home(home) else home)


class MovedHome:
    """The app's reader, listing its files in :func:`codex_home` of the home
    it is given (the app's reader takes None as "the person's own, variable
    honoured")."""

    def __init__(self, inner):
        self._inner = inner
        self.agent = inner.agent

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def session_files(self, home: str) -> list[str]:
        from agent_os.onboarding.sources._native import is_default_home
        return self._inner.session_files(None if is_default_home(home) else home)


# The app's quick setup list (``import_scanner.scan_importable_projects``,
# shown while the history scan runs) reads the first line of every rollout (when Codex's own index is missing) for its folder, and the
# setup page asks for that list every 1.5 s, the git head start
# (``setup/routes.py``) once more each time. The app's probe of a file is
# kept here by the file's path, size and modification time, so a poll opens
# only a file that changed; its answer is the app's for that file.
APP_QUICK_PROBE: tuple = ()
_probed: dict = {}


def remember_quick_probe() -> None:
    """Put the remembering probe in place of the app's (once)."""
    global APP_QUICK_PROBE
    from agent_os.onboarding import import_scanner
    if APP_QUICK_PROBE:
        return
    app_probe = import_scanner._codex_session_cwd

    def probe(path: str):
        try:
            st = os.stat(path)
        except OSError:
            return app_probe(path)
        key = (st.st_mtime_ns, st.st_size)
        got = _probed.get(path)
        if got is not None and got[0] == key:
            return got[1]
        answer = app_probe(path)
        _probed[path] = (key, answer)
        return answer

    APP_QUICK_PROBE = ("_codex_session_cwd", app_probe)
    import_scanner._codex_session_cwd = probe


class CodexDialect(hooks.ClaudeShapedDialect):
    agent = "codex"
    nothing_stdout = "{}"


class Codex(AgentAdapter):
    slug = "codex"
    name = "Codex"
    manifest_file = "codex.yaml"
    reader_module = "agent_os.onboarding.sources.codex"
    converts = True

    dialect = CodexDialect()
    load_event = hooks.SESSION_START
    install = InstallShape(
        package="codex",
        # The layout an installed Codex plugin on this machine uses (the
        # portable root ``plugin.json`` is the documented alternative).
        manifest=".codex-plugin/plugin.json",
        hooks="hooks/hooks.json",
        tool_server=".mcp.json",
        skills="skills",
        approval='The next time Codex opens it shows "Hooks need review": pick "Trust all and '
                 'continue"',
        # A plugin added from a shell reaches the next Codex that opens (or
        # ``codex resume``), not the one running; its hooks wait for the
        # user's trust (seen live, docs/evidence/one-paste-install/REPORT.md §2).
        next_step='Open Codex again (a new session, or codex resume). It first shows "Hooks '
                  'need review": pick "Trust all and continue". Until then Orbit\'s hooks '
                  'do not run in Codex.',
        hook_command="orbit hook codex",
        tool_command="orbit mcp codex",
        # codex plugin add copies the package to
        # ~/.codex/plugins/cache/<marketplace>/<plugin>/<version>/.
        installed_glob="plugins/cache/*/orbit/*",
        # ``codex plugin marketplace add <root>`` reads this file (the
        # repository form of the documented marketplace).
        marketplace=".agents/plugins/marketplace.json",
    )
    # ``codex "<prompt>"``; headless ``codex exec "<prompt>" </dev/null``.
    # ``exec`` is not in the app's manifest (its transport is the app server,
    # and its ``prompt_flag`` is not Codex's headless form).
    start = StartShape(interactive=("{prompt}",), headless=("exec", "{prompt}"),
                       headless_stdin_devnull=True)
    # ``codex resume -- <thread id>``: its own session reopened, nothing
    # typed (``open_command`` builds it, with a level's flags after
    # ``resume``).
    resume = ("resume", "--", "{session}", "{prompt}")
    instruction_file = "AGENTS.md"
    own_folders = (".codex",)
    session_store = ".codex/sessions"

    _tokens = CodexTokens()

    def setup_folders(self, home: str) -> list[str]:
        from agent_os.onboarding import import_scanner
        remember_quick_probe()
        return [c.path for c in import_scanner._safe(import_scanner._scan_codex, codex_home(home))]

    @property
    def tokens(self) -> CodexTokens:
        return self._tokens

    def last_round_tool_rows(self, transcript_path: str) -> list[dict] | None:
        try:
            return last_round_tool_rows(transcript_path)
        except OSError:
            return None

    def actions_after_last_words(self, transcript_path: str) -> list[dict] | None:
        try:
            return actions_after_last_words(transcript_path)
        except OSError:
            return None

    def final_message(self, transcript_path: str, reply: str) -> tuple[int, int | None] | None:
        """The turn's ``phase: final_answer`` message (else its words after
        its last tool call), read from the rollout's end."""
        from orbital_plugin.core.agents.base import final_in
        try:
            return final_in(reply, turns_newest_first(transcript_path))
        except OSError:
            return None

    # ---- reading side: the dashboard's centre page (view only) -------------

    def connectors(self, home: str) -> list[dict] | None:
        """User-level tool servers: the ``[mcp_servers.<name>]`` tables of
        ``<codex home>/config.toml``."""
        import tomllib

        from orbital_plugin.core.agents.base import safe_target
        try:
            with open(os.path.join(codex_home(home), "config.toml"), "rb") as fh:
                data = tomllib.load(fh)
        except (OSError, ValueError):
            return []
        servers = data.get("mcp_servers")
        if not isinstance(servers, dict):
            return []
        out = []
        for name, spec in servers.items():
            kind, target = safe_target(spec)
            out.append({"name": str(name), "kind": kind, "target": target})
        return out

    def global_instructions(self, home: str) -> str | None:
        """``<codex home>/AGENTS.md``."""
        return os.path.join(codex_home(home), "AGENTS.md")


    # ---- plug-in side: living inside the agent ----------------------------

    def package_manifest(self, *, name: str, version: str, description: str) -> dict:
        # .codex-plugin/plugin.json, as an installed Codex plugin on this
        # machine has it; hooks are found at hooks/hooks.json by default.
        return {"name": name, "version": version, "description": description,
                "author": {"name": "Orbital"}, "license": "GPL-3.0-or-later",
                "mcpServers": "./.mcp.json", "skills": "./skills/",
                "interface": {"displayName": "Orbit",
                              "shortDescription": "Carry a project's context between agents",
                              "category": "Productivity"}}

    def marketplace_manifest(self, *, name: str, plugin: str, source: str, version: str,
                             description: str) -> dict | None:
        # .agents/plugins/marketplace.json, the documented shape; the path
        # resolves from the marketplace root.
        return {"name": name, "interface": {"displayName": "Orbit (local)"},
                "plugins": [{"name": plugin, "source": {"source": "local", "path": source},
                             "policy": {"installation": "AVAILABLE",
                                        "authentication": "ON_INSTALL"},
                             "category": "Productivity"}]}

    def tool_server_extra(self) -> dict:
        # Codex starts a tool server with a filtered environment: the
        # plugin's own variables (the dispatched marker above all, which
        # keeps a dispatched session from dispatching again) must be passed
        # through by name.
        # Codex gives a tool call 300 s by default (seen live: "timed out
        # awaiting tools/call after 300s"); a dispatch may run as long as
        # its own timeout.
        from orbital_plugin.core.dispatch import DEFAULT_TIMEOUT_S
        return {"env_vars": list(TOOL_SERVER_ENV_VARS), "tool_timeout_sec": int(DEFAULT_TIMEOUT_S)}

    def hook_handler_extra(self, kind: str) -> dict:
        # Codex cuts what a hook adds at ``additionalContextLimit`` (its
        # default when unset: 10,000 bytes).
        if kind in (hooks.SESSION_START, hooks.PROMPT) and PLUGIN_CONTEXT_LIMIT_SETTING:
            return {"additionalContextLimit": PLUGIN_CONTEXT_LIMIT_SETTING}
        return {}

    # The same limit on the start hook and the prompt hook (measured both).
    context_limit = PLUGIN_CONTEXT_LIMIT

    def context_size(self, text: str) -> int:
        # Codex counts what a hook adds in UTF-8 bytes (its tokens are
        # bytes / 4).
        return len(text.encode("utf-8"))
    # Codex offers no plugin slash command ("/con" gives "no matches"); a
    # skill is mentioned with ``$`` (its skills docs). Its ``$`` menu lists
    # "continue (orbit) [Skill]" and inserts ``$orbit:continue``, which
    # the prompt hook receives as typed (seen live, 0.157.1). ``$continue``
    # is accepted too.
    continue_commands = ("$orbit:continue", "$continue")
    # The ``view`` skill is mentioned the same way: ``$orbit:view``.
    view_commands = ("$orbit:view",)
    # The ``init`` skill: make this folder a project.
    init_commands = ("$orbit:init",)

    def agent_home(self, home: str | None = None) -> str | None:
        return codex_home(home)

    _reader = None

    def reader(self):
        """The app's reader, listing its rollouts in :func:`codex_home`."""
        if Codex._reader is None:
            Codex._reader = MovedHome(super().reader())
        return Codex._reader

    # ---- plug-in side: installing into Codex ------------------------------

    def install_commands(self, marketplace: str) -> list[Launch] | None:
        # Two commands, each asking nothing (seen live): the marketplace
        # folder, then the plugin from it.
        from orbital_plugin.core.agents.package import MARKETPLACE_NAME, PLUGIN_NAME
        cmd = self.find_command() or self.command
        if not cmd:
            return None
        return [Launch((cmd, "plugin", "marketplace", "add", marketplace), True),
                Launch((cmd, "plugin", "add", f"{PLUGIN_NAME}@{MARKETPLACE_NAME}"), True)]

    def _config(self, home: str | None = None) -> dict:
        import tomllib
        try:
            with open(os.path.join(self.agent_home(home), "config.toml"), "rb") as fh:
                return tomllib.load(fh)
        except (OSError, ValueError):
            return {}

    def plugin_state(self, home: str | None = None) -> dict | None:
        """``config.toml``'s ``[plugins."orbit@<marketplace>"]`` and the
        installed copy in Codex's plugin cache."""
        from orbital_plugin.core.agents.package import MARKETPLACE_NAME, PLUGIN_NAME
        entry = (self._config(home).get("plugins") or {}).get(f"{PLUGIN_NAME}@{MARKETPLACE_NAME}")
        installed = isinstance(entry, dict) and self.installed_package(home) is not None
        return {"installed": installed,
                "enabled": installed and entry.get("enabled", True) is not False}

    def hook_trust(self, home: str | None = None) -> dict | None:
        """Each hook of the installed copy (``hooks/hooks.json``) against the
        ``trusted_hash`` Codex keeps for it in ``config.toml``
        (``[hooks.state."<plugin>:hooks/hooks.json:<event>:<group>:<handler>"]``),
        by Codex's own hash (``hook_trust_hash``)."""
        from orbital_plugin.core.agents.package import MARKETPLACE_NAME, PLUGIN_NAME
        pkg = self.installed_package(home)
        if pkg is None:
            return {"hooks": 0, "trusted": 0, "matches": False}
        try:
            with open(os.path.join(pkg, "hooks", "hooks.json"), encoding="utf-8") as fh:
                declared = json.load(fh).get("hooks") or {}
        except (OSError, ValueError, AttributeError):
            return {"hooks": 0, "trusted": 0, "matches": False}
        state = (self._config(home).get("hooks") or {}).get("state") or {}
        total = trusted = 0
        for event, groups in declared.items():
            label = _event_key_label(event)
            for gi, group in enumerate(groups if isinstance(groups, list) else []):
                handlers = group.get("hooks") if isinstance(group, dict) else None
                for hi, handler in enumerate(handlers if isinstance(handlers, list) else []):
                    total += 1
                    key = f"{PLUGIN_NAME}@{MARKETPLACE_NAME}:hooks/hooks.json:{label}:{gi}:{hi}"
                    got = (state.get(key) or {}).get("trusted_hash")
                    want = hook_trust_hash(label, group, handler)
                    # A newer Codex appends "/<hash of the plugin's files>".
                    if isinstance(got, str) and (got == want or got.startswith(want + "/")):
                        trusted += 1
        return {"hooks": total, "trusted": trusted, "matches": total > 0 and trusted == total}

    def current_session_id(self, env=None) -> str | None:
        # Codex gives the commands its shell tool runs the thread's id.
        env = os.environ if env is None else env
        return env.get("CODEX_THREAD_ID") or None

    def has_earlier_user_message(self, transcript_path: str | None, prompt: str) -> bool | None:
        return has_earlier_user_message(transcript_path, prompt)

    def session_can_write(self, event) -> bool | None:
        return session_can_write(event)

    def app_started(self, env, event, under_app: bool) -> bool | None:
        if all(env.get(name) for name in APP_SIGNAL_ENV):
            return True
        path = getattr(event, "transcript_path", None) if event is not None else None
        return rollout_originator(path) in APP_ORIGINATORS if path else False

    session_env = SESSION_ENV

    def write_times(self, session_path: str) -> list[tuple[str, str]]:
        # The reader's own rules (apply_patch headers in a tool call, the
        # app-server's FileChange items), each at its record's time.
        from agent_os.onboarding.history_types import HistorySession
        from agent_os.onboarding.sources import codex as reader
        from agent_os.onboarding.sources._common import iter_json_lines
        out: list[tuple[str, str]] = []
        cwd = None
        try:
            for rec in iter_json_lines(session_path):
                payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
                if rec.get("type") in ("session_meta", "turn_context") and cwd is None:
                    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
                    continue
                ts = rec.get("timestamp")
                if not isinstance(ts, str):
                    continue
                got = HistorySession(agent=self.slug, native_id="", path=session_path, cwd=cwd)
                ptype = payload.get("type")
                if rec.get("type") == "response_item" and isinstance(ptype, str) \
                        and ptype.endswith("_call"):
                    reader._note_patch(got, payload.get("arguments") or payload.get("input") or "")
                elif rec.get("type") == "event_msg" and ptype == "item_completed":
                    item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
                    if item.get("type") == "FileChange":
                        reader._note_file_change(got, item.get("changes"))
                out += [(f, ts) for f in (*got.creates, *got.edits)]
        except Exception:
            pass
        return out

    def transcript_chunks(self, session_path: str):
        # The rollout as written (every command, its output and every reply),
        # decompressed when Codex has compressed it (``.jsonl.zst``).
        from orbital_plugin.core.agents.base import file_chunks
        return file_chunks([session_path])

    def headless_run(self, session_path: str) -> bool:
        # The rollout's first record: ``codex exec`` writes originator
        # ``codex_exec`` and source ``exec`` (the terminal ``codex_cli_rs`` /
        # ``cli``, the Orbital app ``orbital``; seen on a real machine,
        # 2026-11-23). Compressed rollouts are read through the app's reader.
        from agent_os.onboarding.sources._common import iter_json_lines
        try:
            for rec in iter_json_lines(session_path):
                if rec.get("type") != "session_meta":
                    return False
                p = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
                src = p.get("source")
                return p.get("originator") in HEADLESS_ORIGINATORS \
                    or (isinstance(src, str) and src in HEADLESS_SOURCES)
        except Exception:
            return False
        return False

    # ---- where the person works with it: the command line, or the Codex
    # desktop app (now named ChatGPT; the manifest's ``desktop_apps``, bundle
    # id com.openai.codex; REPORT.md §2.5)

    def session_place(self, path: str) -> str | None:
        # The rollout's first record (``session_meta``): the desktop app
        # writes originator ``codex_work_desktop`` (``Codex Desktop`` in
        # older builds) and source ``vscode``; the terminal source ``cli``
        # (originator ``codex_cli_rs``); the Orbital app, Orbit and ``codex
        # exec`` their own (seen on a real machine, 2026-11-26).
        from orbital_plugin.core import hostos
        from agent_os.onboarding.sources._common import iter_json_lines
        try:
            for rec in iter_json_lines(path):
                if rec.get("type") != "session_meta":
                    return None
                p = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
                if p.get("originator") in DESKTOP_ORIGINATORS:
                    return hostos.APP
                if p.get("source") == CLI_SOURCE or p.get("originator") in CLI_ORIGINATORS:
                    return hostos.CLI
                return None
        except Exception:
            return None
        return None

    # Its app's link opens a session too (``app_link`` with ``session``).
    app_sessions = True

    def app_link(self, folder: str | None, *, session: str | None = None) -> str | None:
        """The desktop app's own links (its documentation,
        learn.chatgpt.com/docs/app/commands, and its ``app.asar``,
        26.1120): ``codex://new?path=<folder>`` (a new thread there, nothing
        typed), ``codex://threads/<thread id>`` (any thread of the store
        the app shares with the command line). Never with ``prompt=``,
        which the app reads into the composer: nothing is put in an agent's
        input box (the owner's rule, 2026-11-28)."""
        from urllib.parse import quote
        if session is None:
            # no folder (a new session with no project): its plain link, the
            # app's own default
            return f"codex://new?path={quote(folder, safe='')}" if folder else "codex://new"
        return f"codex://threads/{session}" if _THREAD_ID.fullmatch(session) else None

    def live_state(self, sessions, home: str | None = None) -> dict[str, str] | None:
        # A turn is running from its ``task_started`` until its
        # ``task_complete`` or ``turn_aborted``. A crash leaves it open, so a
        # rollout not written for ``LIVE_SECONDS`` is not running. Approvals
        # are not in the rollout: never "needs".
        import time
        out: dict[str, str] = {}
        now = time.time()
        for nid, path in sessions:
            if not path or not path.endswith(".jsonl"):
                continue
            try:
                if now - os.path.getmtime(path) > LIVE_SECONDS:
                    continue
            except OSError:
                continue
            for rec in json_lines_newest_first(path, _turn_event):
                payload = rec.get("payload")
                ptype = payload.get("type") if isinstance(payload, dict) else None
                if ptype in _TURN_END:
                    break
                if ptype == "task_started":
                    out[nid] = "running"
                    break
        return out

    def room(self, sessions) -> dict | None:
        # Every ``token_count`` event carries ``rate_limits``: ``primary``
        # and ``secondary``, each ``{used_percent, window_minutes,
        # resets_at}``. A window is known by its minutes, not its slot; the
        # ``premium`` limit is written with no windows and skipped.
        # docs/evidence/agent-quota/REPORT.md §2.2.
        files = [s.path for s in sessions if s.path and s.path.endswith(".jsonl")]
        for path in files[:ROOM_FILES]:
            for rec in json_lines_newest_first(path, lambda line: b'"rate_limits"' in line):
                p = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
                limits = p.get("rate_limits")
                at = rec.get("timestamp")
                if not isinstance(limits, dict) or not isinstance(at, str) \
                        or limits.get("limit_id") not in (None, "codex"):
                    continue
                windows = []
                for slot in ("primary", "secondary"):
                    w = limits.get(slot)
                    kind = WINDOW_KINDS.get(w.get("window_minutes")) if isinstance(w, dict) else None
                    used = w.get("used_percent") if kind else None
                    if kind is None or isinstance(used, bool) or not isinstance(used, (int, float)) \
                            or any(x["kind"] == kind for x in windows):
                        continue
                    resets = epoch_iso(w.get("resets_at"))
                    if resets is None and isinstance(w.get("resets_in_seconds"), (int, float)):
                        from datetime import datetime, timedelta
                        try:
                            resets = (datetime.fromisoformat(at.replace("Z", "+00:00"))
                                      + timedelta(seconds=w["resets_in_seconds"])).isoformat()
                        except ValueError:
                            resets = None
                    windows.append({"kind": kind, "used_pct": round(min(max(float(used), 0.0), 100.0), 1),
                                    "resets_at": resets})
                if windows:
                    return {"observed_at": at, "windows": windows}
        return None

    def dispatch_command(self, task: str, *, resume: str | None = None) -> Launch | None:
        base = self.headless_command("x")
        if base is None:
            return None
        # ``codex exec`` with its events as JSON lines (the thread id and the
        # last agent message), outside a git repository too, and allowed to
        # edit the folder (exec's own default sandbox is read-only); the
        # task after ``--``. ``exec resume <id>`` takes no ``--sandbox``, so
        # the sandbox is set as a config override in both forms.
        cmd, sub = base.argv[0], base.argv[1:-1]          # ("exec",)
        opts = ["--json", "--skip-git-repo-check", "-c", 'sandbox_mode="workspace-write"']
        if resume:
            argv = [cmd, *sub, "resume", *opts, "--", resume, task]
        else:
            argv = [cmd, *sub, *opts, "--", task]
        return Launch(tuple(argv), True)

    def read_headless_output(self, stdout: str) -> tuple[str, str | None, bool]:
        return read_exec_json(stdout)

    def headless_session_file(self, native_id: str, folder: str) -> str | None:
        import glob
        root = self.agent_home()
        if not root or not native_id or not re.fullmatch(r"[0-9A-Za-z-]+", native_id):
            return None
        hits = glob.glob(os.path.join(root, "sessions", "*", "*", "*",
                                      f"rollout-*{native_id}.jsonl*"))
        hits.sort(key=lambda p: os.stat(p).st_mtime, reverse=True)
        return hits[0] if hits else None

    # ---- the short session (``core/agents/codex_short.py``) ----------------

    def session_items(self, path: str, folder: str | None = None) -> list | None:
        from orbital_plugin.core.agents import codex_short
        return codex_short.session_items(path, folder)

    # By Codex's own import of a Claude Code-shaped copy (``codex_list.land``),
    # never written into its store, with no model turn.
    lands_short_sessions = True

    def land_short_session(self, short, folder: str, *, place: str | None = None) -> str | None:
        from orbital_plugin.core import paths
        from orbital_plugin.core.agents import codex_list
        cmd = self.landing_program(place)
        if not cmd:
            return None
        env = self.landing_env()
        # The store Orbit reads (the scan's, else the person's own; Codex's
        # rule for its home).
        codex_home = env.get("CODEX_HOME") or self.agent_home(paths.scan_home())
        return codex_list.land(short, folder, cmd=cmd, env=env, codex_home=codex_home)

    # The command line the ChatGPT app ships inside its bundle (seen in
    # 26.1120 on macOS, 0.171: a script that runs the bundle's own Codex).
    APP_CODEX = ("Contents", "Resources", "codex-cli", "bin", "codex")

    def landing_program(self, place: str | None = None) -> str | None:
        """The Codex that makes a landed thread: the one that will open it.
        For the desktop app (``place`` ``hostos.APP``), the app's own bundled
        command line when it is there (the app found by ``places.app_path``);
        for the terminal, the command line the terminal will run
        (``places.program``: what the person's login shell finds). Else
        wherever Codex is found."""
        from orbital_plugin.core import hostos, places
        if place == hostos.APP:
            app = places.app_path(self)
            inner = os.path.join(app, *self.APP_CODEX) if app else None
            if inner and os.path.isfile(inner) and os.access(inner, os.X_OK):
                return inner
        return places.program(self) or self.find_command() or self.command

    def landing_env(self) -> dict:
        """The app server's environment when Orbit lands a thread: the
        person's own (their login shell's, never the host's:
        ``core/session_env.py``). Codex writes under ``CODEX_HOME`` (else
        ``~/.codex`` of the real home), so while the scan reads another home
        (``ORBITAL_PLUGIN_SCAN_HOME``) it is pointed at that home's Codex
        folder, which ``ORBITAL_CODEX_HOME`` may name, and a scratch run
        never writes the person's. ``codex_list`` sets ``HOME`` to its
        staging home on top (Codex's import reads Claude Code chats from
        there)."""
        from orbital_plugin.core import paths, session_env
        env = session_env.for_program()
        home = paths.scan_home()
        if home:
            env["CODEX_HOME"] = self.agent_home(home)
        return env

    def carried(self, path: str):
        from orbital_plugin.core.agents import codex_short
        return codex_short.carried(path)

    # Other agents' sessions in its own list (``codex resume``'s picker), by
    # Codex's own import of Claude Code chats from a staging home of Orbit's
    # (``codex_list.py``, docs/evidence/native-list/REPORT-2.md Part 1).
    lists_others = True

    def relist(self, writes: list, removals: list[str], *, home: str | None,
               state: str | None = None) -> tuple[list, list]:
        from orbital_plugin.core.agents import codex_list
        return codex_list.run_pass(self, writes, removals, home=home, state=state)

    def listed_fingerprint(self, path: str) -> list | None:
        from orbital_plugin.core.agents import codex_list
        return codex_list.fingerprint(path)

    # Its sandbox and approval settings (``codex --help``, 0.157.1): the
    # sandbox says what a command may touch, the approval policy when it
    # asks; "edits" is the TUI's own preset for a trusted folder.
    _PERMISSION_ARGS = {
        "ask": ("--sandbox", "read-only", "--ask-for-approval", "on-request"),
        "edits": ("--sandbox", "workspace-write", "--ask-for-approval", "on-request"),
        "full": ("--dangerously-bypass-approvals-and-sandbox",),
    }
    permission_levels = tuple(_PERMISSION_ARGS)

    def permission_args(self, level: str) -> tuple[str, ...] | None:
        return self._PERMISSION_ARGS.get(level)

    def open_command(self, message: str | None, *, permission: str | None = None,
                     session: str | None = None) -> Launch | None:
        # ``codex [flags] -- <message>``; ``codex resume [flags] -- <id>
        # <message>`` (its usage: ``resume [OPTIONS] [SESSION_ID] [PROMPT]``).
        cmd = self.command
        if not cmd:
            return None
        flags = list(self.permission_args(permission) or () if permission else ())
        if session is not None:
            argv = [cmd, "resume", *flags, "--", session, *([message] if message else [])]
        else:
            argv = [cmd, *flags, *(["--", message] if message else [])]
        return Launch(tuple(argv))

    # ---- a task sent with no window (docs/architecture.md §39) -------------

    def control_socket(self) -> str:
        """Where Codex's shared app server listens (the server the command
        line and ``codex agents`` use; ``codex app-server daemon version``
        names it as ``socketPath``): ``<codex home>/app-server-control/
        app-server-control.sock``, of the home Orbit reads. A scratch run
        names another with ``ORBITAL_CODEX_SOCKET``, which never reaches an
        agent (``session_env.ORBIT_ENV``)."""
        from orbital_plugin.core import paths
        return os.environ.get(SOCKET_ENV) or os.path.join(
            self.agent_home(paths.scan_home()), *CONTROL_SOCKET)

    def send_unseen(self, folder: str, words: str, *, program: str, env: dict,
                    dry: bool = False) -> dict:
        # One request to the shared server: ``thread/start {cwd}``, then
        # ``turn/start``, then Orbit disconnects and the turn goes on there
        # (docs/evidence/send-probe/REPORT.md §1). No approval or sandbox
        # setting is passed: the person's own config decides, and an
        # approval waits in the server for them. The ChatGPT app keeps the
        # thread like its own (source ``vscode``). No server running (the
        # command line not used since the computer started): not sent here.
        from orbital_plugin.core.agents import codex_list, codex_short
        from orbital_plugin.core.agents.base import NotSent
        sock = self.control_socket()
        if not os.path.exists(sock):
            raise NotSent("no Codex server is running")
        if dry:
            return {"native_id": None, "server": sock}
        try:
            rpc = codex_short._Rpc.shared(sock)
        except OSError as exc:
            raise NotSent(f"the Codex server did not answer: {exc}")
        try:
            rpc.call("initialize", codex_list._hello(), timeout=SEND_TIMEOUT_S)
            rpc.notify("initialized")
            got = rpc.call("thread/start", {"cwd": folder}, timeout=SEND_TIMEOUT_S)
            thread = (got.get("thread") or {}).get("id")
            if not isinstance(thread, str) or not thread:
                raise NotSent("the Codex server made no thread")
            try:
                rpc.call("turn/start", {"threadId": thread,
                                        "input": [{"type": "text", "text": words}]},
                         timeout=SEND_TIMEOUT_S)
            except codex_short.AppServerError as exc:
                # A thread with no task in it: the task goes the other way.
                raise NotSent(str(exc))
        except codex_short.AppServerError as exc:
            raise NotSent(str(exc))
        finally:
            rpc.close()
        return {"native_id": thread}

    def sent_state(self, native_ids: list[str]) -> dict[str, str] | None:
        # The server's own answer (``thread/read``): ``active`` with a
        # ``waitingOn…`` flag (``waitingOnApproval`` seen 2026-11-30) waits on
        # the person; ``active`` otherwise is running; ``idle``, and a thread
        # the server no longer holds (``notLoaded``, or "thread not loaded"),
        # is done. An approval is in no file Codex writes, so this is the
        # one place it can be learned.
        from orbital_plugin.core.agents import codex_list, codex_short
        sock = self.control_socket()
        ids = [i for i in native_ids if isinstance(i, str) and _THREAD_ID.fullmatch(i)]
        if not ids or not os.path.exists(sock):
            return None
        try:
            rpc = codex_short._Rpc.shared(sock)
        except OSError:
            return None
        out: dict[str, str] = {}
        try:
            rpc.call("initialize", codex_list._hello(), timeout=SEND_TIMEOUT_S)
            rpc.notify("initialized")
            for tid in ids:
                try:
                    got = rpc.call("thread/read", {"threadId": tid}, timeout=SEND_TIMEOUT_S)
                except codex_short.AppServerError as exc:
                    if "not loaded" in str(exc) or "not found" in str(exc):
                        out[tid] = "done"
                    continue
                st = (got.get("thread") or {}).get("status") or {}
                kind = st.get("type") if isinstance(st, dict) else None
                flags = st.get("activeFlags") if isinstance(st, dict) else None
                if kind == "active":
                    waiting = any(isinstance(f, str) and f.startswith("waitingOn")
                                  for f in flags or ())
                    out[tid] = "needs" if waiting else "running"
                elif isinstance(kind, str):
                    out[tid] = "done"
        except codex_short.AppServerError:
            pass
        finally:
            rpc.close()
        return out

    def held_command(self, native_id: str, path: str | None, *, live: bool = False) -> Launch | None:
        # A thread the shared server holds (Orbit's last answer says it runs
        # or waits) is opened by the command line attached to that server
        # (``codex resume --remote unix://<socket> <id>``), where a waiting
        # approval shows and is answered (seen 2026-11-30). The ChatGPT app
        # runs a server of its own (it uses the shared one only when
        # ``CODEX_APP_SERVER_USE_LOCAL_DAEMON=1``, read in its app.asar), so
        # it would not show that approval. Once done, the thread opens by
        # the ordinary rule, the app included.
        cmd = self.command
        if not live or not cmd or not isinstance(native_id, str) \
                or not _THREAD_ID.fullmatch(native_id):
            return None
        sock = self.control_socket()
        if not os.path.exists(sock):
            return None
        return Launch((cmd, "resume", "--remote", f"unix://{sock}", "--", native_id))


# --------------------------------------------------------------------------
# Plug-in side helpers
# --------------------------------------------------------------------------


def has_earlier_user_message(path: str | None, prompt: str) -> bool | None:
    """Whether the rollout holds a message from the user (their own words,
    by the reader's rule) other than ``prompt``. A rollout that does not
    exist yet has none."""
    if not path:
        return None
    if not os.path.exists(path):
        return False
    from agent_os.onboarding.sources.codex import _user_text
    want = " ".join((prompt or "").split())
    skipped = False
    try:
        for rec in json_lines_newest_first(path, lambda line: b'"user"' in line):
            if rec.get("type") != "response_item":
                continue
            payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
            if payload.get("type") != "message" or payload.get("role") != "user":
                continue
            text = _user_text(payload)
            if not text:
                continue
            if not skipped and " ".join(text.split()) == want:
                skipped = True
                continue
            return True
    except OSError:
        return None
    return False


def _event_key_label(event: str) -> str:
    """``SessionStart`` -> ``session_start`` (Codex's ``hook_event_key_label``)."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", event).lower()


# What Codex gives a command hook with no timeout (its hooks reference).
_DEFAULT_HOOK_TIMEOUT_S = 600


def hook_trust_hash(event_label: str, group: dict, handler: dict) -> str:
    """The hash Codex keeps as a hook's ``trusted_hash``: SHA-256 of the
    canonical JSON (sorted keys, no spaces) of the hook's normalized
    identity, ``{"event_name", "matcher"?, "hooks": [handler]}``, with the
    handler as Codex reads it back (``type``, ``command``, ``timeout``,
    ``async``, and ``commandWindows``, ``statusMessage``,
    ``additionalContextLimit`` when set). Read from Codex 0.157.1's source
    (``hooks/src/engine/discovery.rs`` ``hook_hash``, ``config/src/
    fingerprint.rs`` ``version_for_toml``) and checked against the hashes it
    wrote when a person trusted the hooks."""
    import hashlib
    h = {"type": "command", "command": handler.get("command"),
         "timeout": handler.get("timeout") or _DEFAULT_HOOK_TIMEOUT_S,
         "async": bool(handler.get("async", False))}
    for key in ("commandWindows", "statusMessage", "additionalContextLimit"):
        if handler.get(key) is not None:
            h[key] = handler[key]
    identity = {"event_name": event_label, "hooks": [h]}
    if isinstance(group, dict) and group.get("matcher") is not None:
        identity["matcher"] = group["matcher"]
    text = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


HEADLESS_ORIGINATORS = frozenset({"codex_exec"})
HEADLESS_SOURCES = frozenset({"exec"})
# Where a session was started (``session_place``).
DESKTOP_ORIGINATORS = frozenset({"codex_work_desktop", "Codex Desktop"})
CLI_SOURCE = "cli"
CLI_ORIGINATORS = frozenset({"codex_cli_rs"})
# The desktop app's thread link takes a thread id (a UUID).
_THREAD_ID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

# The launcher's feed (``live_state``, ``room``).
# A rollout whose last turn has started and not ended counts as running only
# while it was written in the last 10 minutes: Codex writes a record at every
# model reply and tool call (its exec tool yields within seconds), so a live
# turn writes well within that; a Codex that crashed mid-turn stops showing
# as running after it.
LIVE_SECONDS = 600.0
# The shared app server's control socket under Codex's home (``Codex.
# control_socket``), and the variable a scratch run names another one with.
CONTROL_SOCKET = ("app-server-control", "app-server-control.sock")
SOCKET_ENV = "ORBITAL_CODEX_SOCKET"
# Each request of a send or a question to that server: it answers within a
# second or two (thread/start loads the thread's tools).
SEND_TIMEOUT_S = 20.0
_TURN_END = frozenset({"task_complete", "turn_aborted"})
_TURN_EVENTS = (b'"task_started"', b'"task_complete"', b'"turn_aborted"')
# How many of the newest rollouts are read for the usage windows.
ROOM_FILES = 5
# ``window_minutes`` -> the window as the Orbital app names it
# (daemon_v2/quota_store.py; the 30-day window of a free plan added here).
WINDOW_KINDS = {300: "five_hour", 10080: "weekly", 43200: "monthly"}


def _turn_event(line: bytes) -> bool:
    head = line[:_HEAD_BYTES]
    return any(t in head for t in _TURN_EVENTS)


def rollout_originator(path: str | None) -> str | None:
    """The ``originator`` of a rollout's first record (``session_meta``),
    from its first line only; None when there is no such file yet or it
    does not say."""
    if not path or path.endswith(".zst"):
        return None
    try:
        with open(path, "rb") as fh:
            first = fh.readline(_META_BYTES)
    except OSError:
        return None
    if b'"session_meta"' not in first[:400]:
        return None
    m = _ORIGINATOR_RE.search(first)
    return m.group(1).decode("utf-8", "replace") if m else None


def _sandbox_type(value) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        t = value.get("type") or value.get("mode")
        return t if isinstance(t, str) else None
    return None


def session_can_write(event) -> bool | None:
    """False in a read-only sandbox: from the hook input when it says
    (``sandbox_mode``/``sandbox_policy``/``sandbox``), else from the rollout's
    latest ``turn_context`` (its ``sandbox_policy``)."""
    raw = event.raw if isinstance(event.raw, dict) else {}
    for key in ("sandbox_mode", "sandbox_policy", "sandbox"):
        t = _sandbox_type(raw.get(key))
        if t:
            return t.replace("_", "-") != "read-only"
    path = event.transcript_path
    if not path or not os.path.exists(path):
        return None
    try:
        for rec in json_lines_newest_first(path, lambda line: b'"turn_context"' in line[:400]):
            if rec.get("type") != "turn_context":
                continue
            payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
            t = _sandbox_type(payload.get("sandbox_policy"))
            if t:
                return t.replace("_", "-") != "read-only"
            return None
    except OSError:
        return None
    return None


def read_exec_json(stdout: str) -> tuple[str, str | None, bool]:
    """``codex exec --json``: one event per line; the thread id from
    ``thread.started``, the answer from the last completed
    ``agent_message``, failure from ``turn.failed`` or ``error``."""
    answer, thread, ok, error = "", None, True, ""
    for line in (stdout or "").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        kind = ev.get("type")
        if kind == "thread.started" and isinstance(ev.get("thread_id"), str):
            thread = ev["thread_id"]
        elif kind == "item.completed":
            item = ev.get("item") if isinstance(ev.get("item"), dict) else {}
            if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                answer = item["text"]
        elif kind in ("turn.failed", "error"):
            ok = False
            err = ev.get("error") if isinstance(ev.get("error"), dict) else ev
            msg = err.get("message")
            if isinstance(msg, str):
                error = msg
    if not answer and error:
        answer = error
    return answer.strip(), thread, ok

ADAPTER = Codex()
