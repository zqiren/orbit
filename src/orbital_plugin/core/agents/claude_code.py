# SPDX-License-Identifier: GPL-3.0-or-later
"""Claude Code.

Sessions: ``~/.claude/projects/<folder>/<session>.jsonl``, read by the app's
``sources/claude_code.py``.

**Tokens**, worked out from the files on a real machine (2026-11-17, Claude
Code 2.x), not from documentation. Every ``assistant`` line carries
``message.usage``. One reply is written as several lines (one per content
block), all with the same ``message.id`` and the same input figures, while
``output_tokens`` grows to its final value on the last of them. So a reply
counts once, per ``message.id``, with its largest figures:
``input_tokens + cache_creation_input_tokens + cache_read_input_tokens +
output_tokens``. A reply copied into a second file (a resumed or forked
session) counts once, in the file that has it first. Sub-agents (Task) write
``<session>/subagents/agent-*.jsonl`` beside the session's file, in the same
format; their replies count toward that session. Older versions wrote
sub-agent lines into the session's own file (``isSidechain``), which the
same rule already counts.

**The last round**: the tool calls after the user's last message (not a
tool result, not a meta or compact-summary row, not the interrupt marker),
read from the end of the file, plus those the session's sub-agents made
since that message. The tool calls are handed to the app's rule as they are
(``{"name", "arguments": input}``).

**Hooks**: the protocol Claude Code defined (``hooks.ClaudeShapedDialect``),
verified live (docs/evidence/plugin-probe/hooks/REPORT.md §7).
"""

from __future__ import annotations

import json
import os
import re

from orbital_plugin.core.agents import hooks
from orbital_plugin.core.agents.base import (
    AgentAdapter, InstallShape, Launch, StartShape, epoch_iso, json_lines_newest_first,
)

# ``claude -p``'s entry point; how far into a file it is looked for.
HEADLESS_ENTRYPOINTS = frozenset({"sdk-cli"})
_HEAD_RECORDS = 40
# Where a session was started (``session_place``), by its ``entrypoint``.
CLI_ENTRYPOINT = "cli"
DESKTOP_ENTRYPOINT = "claude-desktop"
# The Claude desktop app: its bundle id, its data folder's name (under the
# system's ``app_support_dir``), and there the index of the Code tab's
# sessions (``<uuid>/<uuid>/local_<id>.json``: ``sessionId`` is the app's
# own id, ``cliSessionId`` the transcript's; REPORT.md §2.4).
DESKTOP_BUNDLE_ID = "com.anthropic.claudefordesktop"
DESKTOP_DATA = "Claude"
DESKTOP_SESSIONS = "claude-code-sessions"
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_LOCAL_ID = re.compile(r"local_[A-Za-z0-9-]{1,64}")


def desktop_session_id(cli_session: str, home: str | None = None) -> str | None:
    """The desktop app's own id (``local_…``) of the Code-tab session whose
    transcript is ``cli_session``, from the app's index (read only); None
    when the app does not list it."""
    import glob

    from orbital_plugin.core import hostos, paths
    try:
        root = os.path.join(hostos.current().app_support_dir(home or paths.home()), DESKTOP_DATA,
                            DESKTOP_SESSIONS)
    except hostos.NotBuiltForPlatform:
        return None
    needle = cli_session.encode()
    for path in glob.glob(os.path.join(root, "*", "*", "local_*.json")):
        try:
            with open(path, "rb") as fh:
                raw = fh.read(1 << 20)
            if needle not in raw:
                continue
            rec = json.loads(raw)
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict):
            continue
        prior = rec.get("priorCliSessionIds") if isinstance(rec.get("priorCliSessionIds"), list) else []
        if (rec.get("cliSessionId") == cli_session or cli_session in prior) \
                and not rec.get("isArchived") and isinstance(rec.get("sessionId"), str) \
                and _LOCAL_ID.fullmatch(rec["sessionId"]):
            return rec["sessionId"]
    return None

_TOKEN_FIELDS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                 "output_tokens")

# The reader's interrupt marker: a user row that ends a round, not one that
# starts it. The same string as sources/claude_code.py ``_INTERRUPT_PREFIX``
# (a test holds them equal); not imported, because that module imports yaml
# and this runs in a hook.
_INTERRUPT_PREFIX = "[Request interrupted by user"

# The launcher's feed (``live_state``, ``room``). A status file is
# ``<pid>.json``; nothing else in that folder is opened.
_STATUS_FILE = re.compile(r"([0-9]+)\.json")
_LIVE_STATUS = {"busy": "running", "waiting": "needs"}
# A background session's status file says ``kind: "bg"`` and its job's short
# id (``jobId``, the one ``claude --bg`` prints and ``claude attach`` takes).
BG_KIND = "bg"
_JOB_ID = re.compile(r"[0-9a-f]{8}")

# A task sent with no window (``send_unseen``, docs/architecture.md §39):
# ``claude --bg`` ("Start the session in the background and return
# immediately", 2.1.332's ``--help``). In a git repository Claude
# Code keeps a background session's edits out of the checkout until the
# session enters a worktree of its own (its prompt has it call
# ``EnterWorktree`` first; an edit in the checkout is refused), so the work
# would land on a branch in ``.claude/worktrees/<name>``, committed, and not
# where the person's project is (seen 2026-11-30, a trusted scratch repo).
# Its own setting ``worktree.bgIsolation: "none"`` ("lets background jobs
# edit the working copy directly", its settings schema), given for this run
# only (``--settings``, never saved), keeps the work in the folder, as a
# session in a terminal does (seen the same day: written in place,
# uncommitted).
BG_SETTINGS = '{"worktree":{"bgIsolation":"none"}}'
# ``claude --bg`` returns in about a second; the first one starts Claude
# Code's background service.
BG_TIMEOUT_S = 60.0


def _run_bg(argv, **kw):
    """``claude --bg`` (a test replaces this)."""
    import subprocess
    return subprocess.run(argv, **kw)


def _status_records(want: set, home: str | None):
    """``(pid, record)`` of each status file (``<claude dir>/sessions/
    <pid>.json``) of a session in ``want`` whose process is alive. Raises
    ``hostos.NotBuiltForPlatform`` where a process cannot be checked."""
    from orbital_plugin.core import hostos, paths
    folder = os.path.join(config_dir(home if home is not None else paths.home()), "sessions")
    try:
        names = os.listdir(folder) if want else []
    except OSError:
        return
    for name in names:
        m = _STATUS_FILE.fullmatch(name)
        if m is None:
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                rec = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict) or rec.get("sessionId") not in want:
            continue
        if hostos.current().process_alive(int(m.group(1))):
            yield int(m.group(1)), rec
# The windows as the Orbital app names them (daemon_v2/quota_store.py).
_WINDOW_KINDS = {"five_hour": "five_hour", "seven_day": "weekly",
                 "seven_day_opus": "weekly_opus", "seven_day_sonnet": "weekly_sonnet"}
_ROOM_FILES = 5


def _int(v) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


# The app's quick setup list (``import_scanner.scan_importable_projects``,
# shown while the history scan runs) reads the first lines of each project folder's newest transcript for its folder, and the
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
    app_probe = import_scanner._claude_session_cwd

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

    APP_QUICK_PROBE = ("_claude_session_cwd", app_probe)
    import_scanner._claude_session_cwd = probe


# --------------------------------------------------------------------------
# Where Claude Code keeps its sessions
# --------------------------------------------------------------------------


def config_dir(home: str | None = None) -> str:
    """Claude Code's folder: ``$CLAUDE_CONFIG_DIR`` when ``home`` is the
    person's own (None, or ``~`` spelled out, as most callers pass it), else
    ``<home>/.claude`` (an invented home wins). The app's ``claude_dir``
    ignores the variable for any explicit home, and its scanner always
    passes one, so the scan read ``~/.claude`` while the rest followed the
    variable."""
    from agent_os.onboarding.history_paths import claude_dir
    from agent_os.onboarding.sources._native import is_default_home
    return claude_dir(None if home is None or is_default_home(home) else home)


class MovedHome:
    """The app's reader, listing its files in :func:`config_dir` of the
    home it is given (the app's reader takes None as "the person's own,
    variable honoured")."""

    def __init__(self, inner):
        self._inner = inner
        self.agent = inner.agent

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def session_files(self, home: str) -> list[str]:
        from agent_os.onboarding.sources._native import is_default_home
        return self._inner.session_files(None if is_default_home(home) else home)


# --------------------------------------------------------------------------
# Tokens
# --------------------------------------------------------------------------


def claude_files(home: str) -> list[tuple[str, str | None]]:
    """``(path, parent session path)`` for every Claude Code transcript: the
    sessions (parent None) and their sub-agents' files."""
    root = os.path.join(config_dir(home), "projects")
    out: list[tuple[str, str | None]] = []
    try:
        dirs = list(os.scandir(root))
    except OSError:
        return out
    for d in dirs:
        try:
            if not d.is_dir():
                continue
            entries = list(os.scandir(d.path))
        except OSError:
            continue
        for e in entries:
            try:
                if e.name.endswith(".jsonl") and e.is_file():
                    out.append((e.path, None))
                elif e.is_dir():
                    sub = os.path.join(e.path, "subagents")
                    parent = e.path + ".jsonl"
                    for f in os.scandir(sub):
                        if f.name.endswith(".jsonl") and f.is_file():
                            out.append((f.path, parent))
            except OSError:
                continue
    return out


def _reply(line: str):
    """``(record, message, usage)`` of a line that is a reply with usage, else None."""
    if '"usage"' not in line or '"assistant"' not in line:
        return None
    try:
        rec = json.loads(line)
    except ValueError:
        return None
    if not isinstance(rec, dict) or rec.get("type") != "assistant":
        return None
    msg = rec.get("message")
    usage = msg.get("usage") if isinstance(msg, dict) else None
    if not isinstance(usage, dict):
        return None
    return rec, msg, usage


def claude_first_at(path: str) -> str | None:
    """The ``first_at`` that ``read_claude`` gives the file, read from its head
    only (the first reply with usage and a time)."""
    from agent_os.onboarding.sources._common import open_text
    try:
        with open_text(path) as fh:
            for line in fh:
                got = _reply(line)
                if got and isinstance(got[0].get("timestamp"), str):
                    return got[0]["timestamp"]
    except OSError:
        return None
    return None


def read_claude(path: str) -> dict:
    """One Claude Code file: ``{"ids": {message id: tokens}, "first_at"}``."""
    from agent_os.onboarding.sources._common import open_text
    ids: dict[str, int] = {}
    first_at = None
    n = 0
    with open_text(path) as fh:
        for line in fh:
            n += 1
            got = _reply(line)
            if got is None:
                continue
            rec, msg, usage = got
            tokens = sum(_int(usage.get(k)) for k in _TOKEN_FIELDS)
            key = msg.get("id") or rec.get("requestId") or f"line:{n}"
            if not isinstance(key, str):
                key = f"line:{n}"
            if tokens > ids.get(key, -1):
                ids[key] = tokens
            if first_at is None and isinstance(rec.get("timestamp"), str):
                first_at = rec["timestamp"]
    return {"ids": ids, "first_at": first_at}


def rollup_claude(files: dict[str, dict]) -> dict[str, int | None]:
    """Session path -> tokens: each reply once, in the file that has it
    first; sub-agents' files added to their session."""
    claude, own = _own(files)
    return _sessions(claude, own, {p for _at, p, e in claude if not e.get("parent")})


def _key(path: str, first_at: str | None) -> tuple[str, str]:
    """The order "the file that has it first" is decided in."""
    return (first_at or "~", path)


def _own(files: dict[str, dict]):
    """Each file's own tokens: its replies that no file earlier in that order has."""
    claude = [(e.get("first_at") or "~", p, e) for p, e in files.items()]
    claude.sort(key=lambda x: (x[0], x[1]))
    seen: set[str] = set()
    own: dict[str, int | None] = {}
    for _at, path, e in claude:
        ids = e.get("ids") or {}
        n = 0
        for key, tokens in ids.items():
            if key in seen:
                continue
            seen.add(key)
            n += tokens
        own[path] = n if ids else None
    return claude, own


def _sessions(claude, own, sessions: set[str], counted=None) -> dict[str, int | None]:
    """Session path -> its own tokens plus its sub-agents' (of the files in
    ``counted``, default all), for the sessions in ``sessions``."""
    out: dict[str, int | None] = {}
    for _at, path, e in claude:
        if not e.get("parent") and (counted is None or path in counted):
            out[path] = own[path]
    for _at, path, e in claude:
        parent = e.get("parent")
        if parent and parent in sessions and (counted is None or path in counted) \
                and own[path] is not None:
            out[parent] = (out.get(parent) or 0) + own[path]
    return out


def partial_claude(read: dict[str, dict], pending: dict[str, dict]) -> dict[str, int | None]:
    """What ``rollup_claude`` will give, as far as it is already certain while
    the files in ``pending`` (``{path: {"key": first_at, "parent"}}``) are
    still unread: a figure that only ever grows toward the final one.

    A reply counts in the file that has it first, so a file's own figure is
    final once every file before it is read. Copies of a reply are found only
    among the files of one folder (resumed and forked sessions; on one real
    machine all 131 copied replies were), so a file counts here once no
    unread file of its folder comes before it. Its session's figure is the
    sum of such files: it only grows, and ends as ``rollup_claude``'s."""
    def folder(path: str, parent: str | None) -> str:
        return os.path.dirname(parent or path)

    first: dict[str, tuple[str, str]] = {}
    for p, e in pending.items():
        g, k = folder(p, e.get("parent")), _key(p, e.get("key"))
        if g not in first or k < first[g]:
            first[g] = k
    counted = set()
    for p, e in read.items():
        g = folder(p, e.get("parent"))
        if g not in first or _key(p, e.get("first_at")) < first[g]:
            counted.add(p)
    claude, own = _own(read)
    sessions = {p for p, e in read.items() if not e.get("parent")}
    sessions |= {p for p, e in pending.items() if not e.get("parent")}
    return _sessions(claude, own, sessions, counted)


class ClaudeTokens:
    def files(self, home: str) -> list[tuple[str, str | None]]:
        return claude_files(home)

    def read(self, path: str) -> dict:
        return read_claude(path)

    def file_fields(self, parent: str | None) -> dict:
        return {"parent": parent}

    def rollup(self, files: dict[str, dict]) -> dict[str, int | None]:
        return rollup_claude(files)

    # A first read reads files in many processes at once and shows the
    # figures as they come (core/firstread.py): the order files are best
    # read in, the folder a reply's copies stay in, the figures so far.

    def order_key(self, path: str) -> str | None:
        return claude_first_at(path)

    def group(self, path: str, parent: str | None) -> str:
        return os.path.dirname(parent or path)

    def partial(self, read: dict[str, dict], pending: dict[str, dict]) -> dict[str, int | None]:
        return partial_claude(read, pending)


# --------------------------------------------------------------------------
# The last round
# --------------------------------------------------------------------------


def _is_round_start(rec: dict) -> bool:
    """A user row that is the user's message (a new round), as opposed to a
    tool result, a meta or compact-summary row, a sidechain row or the
    interrupt marker."""
    if rec.get("type") != "user" or rec.get("isSidechain") or rec.get("isMeta") \
            or rec.get("isCompactSummary"):
        return False
    msg = rec.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, str):
        text = content.strip()
    elif isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return False
        text = " ".join(b.get("text") or "" for b in content
                        if isinstance(b, dict) and b.get("type") == "text").strip()
        if not text and any(isinstance(b, dict) and b.get("type") == "image" for b in content):
            return True
    else:
        return False
    return bool(text) and not text.startswith(_INTERRUPT_PREFIX)


def _tool_rows(rec: dict) -> list[dict]:
    if rec.get("type") != "assistant":
        return []
    msg = rec.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if not isinstance(content, list):
        return []
    return [{"name": b.get("name") or "", "arguments": b.get("input")}
            for b in content if isinstance(b, dict) and b.get("type") == "tool_use"]


def _wanted(line: bytes) -> bool:
    return b'"tool_use"' in line or b'"user"' in line


def last_round_tool_rows(path: str) -> list[dict]:
    rows: list[dict] = []
    since: str | None = None
    for rec in json_lines_newest_first(path, _wanted):
        # Sidechain rows (older versions' in-file sub-agents) never start a
        # round, and their tool calls count toward it.
        if _is_round_start(rec):
            since = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
            break
        rows[:0] = _tool_rows(rec)
    return rows + _sub_agent_rows(path, since)


def actions_after_last_words(path: str) -> list[dict]:
    """The main session's tool calls after its last text block, back to the
    round's start at most, oldest first. API error rows and synthetic rows
    are not words; sidechain rows are not the session's own."""
    rows: list[dict] = []
    for rec in json_lines_newest_first(path, lambda line: b'"assistant"' in line
                                       or b'"user"' in line):
        if rec.get("isSidechain") is True:
            continue
        if rec.get("type") == "user":
            if _is_round_start(rec):
                break
            continue
        if rec.get("type") != "assistant" or rec.get("isApiErrorMessage"):
            continue
        msg = rec.get("message")
        if not isinstance(msg, dict) or msg.get("model") == "<synthetic>":
            continue
        content = msg.get("content")
        blocks = (content if isinstance(content, list)
                  else [{"type": "text", "text": content}] if isinstance(content, str) else [])
        for block in reversed(blocks):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                rows.insert(0, {"name": block.get("name") or "", "arguments": block.get("input")})
            elif block.get("type") == "text" and (block.get("text") or "").strip():
                return rows
    return rows


def turns_newest_first(path: str):
    """The session's own turns from the file's end, each its text blocks and
    tool calls in order (``base.final_in``'s events): sidechain rows and
    synthetic replies are not the session's words, as the app's conversion
    has it; a user's message (``_is_round_start``) begins a turn."""
    from orbital_plugin.core.agents.base import CALLED, SAID
    events: list[tuple[str, str | None]] = []       # the turn being read, latest first
    for rec in json_lines_newest_first(path, lambda line: b'"assistant"' in line
                                       or b'"user"' in line):
        if rec.get("isSidechain") is True:
            continue
        if rec.get("type") == "user":
            if _is_round_start(rec):
                if events:
                    yield events[::-1]
                events = []
            continue
        if rec.get("type") != "assistant":
            continue
        msg = rec.get("message")
        if not isinstance(msg, dict) or msg.get("model") == "<synthetic>":
            continue
        content = msg.get("content")
        blocks = (content if isinstance(content, list)
                  else [{"type": "text", "text": content}] if isinstance(content, str) else [])
        for block in reversed(blocks):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                events.append((CALLED, None))
            elif block.get("type") == "text" and (block.get("text") or "").strip():
                events.append((SAID, block["text"]))
    if events:
        yield events[::-1]


def _sub_agent_rows(path: str, since: str | None) -> list[dict]:
    """Tool calls the session's sub-agents made since the round began (their
    own files, ``<session>/subagents/*.jsonl``). Nothing when the round's
    start time is unknown."""
    if not since or not path.endswith(".jsonl"):
        return []
    sub = os.path.join(path[:-len(".jsonl")], "subagents")
    try:
        names = sorted(os.listdir(sub))
    except OSError:
        return []
    from datetime import datetime
    try:
        floor = datetime.fromisoformat(since.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return []
    rows: list[dict] = []
    for name in names:
        fpath = os.path.join(sub, name)
        try:
            if not name.endswith(".jsonl") or os.stat(fpath).st_mtime < floor:
                continue
            with open(fpath, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if '"tool_use"' not in line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(rec, dict) and isinstance(rec.get("timestamp"), str) \
                            and rec["timestamp"] >= since:
                        rows.extend(_tool_rows(rec))
        except OSError:
            continue
    return rows


# --------------------------------------------------------------------------
# The adapter
# --------------------------------------------------------------------------


# Measured live (docs/build/agent-side-report.md, Claude Code 2.1.326): a
# hook's additionalContext of up to 10,000 characters reaches the model as it
# is; above that Claude Code saves it to a file and passes only the path and
# a 2,000-character preview (its hooks reference says the same). Load keeps
# under it, with a margin for how Claude Code counts characters.
PLUGIN_CONTEXT_LIMIT: int | None = 9_500

# How a session tells the Orbital app drove it: the CLI's entry point, the
# app's own rule for its worker runs (session_import ``_CLAUDE_SKIP_
# ENTRYPOINTS``, which a test holds equal; not imported, a hook runs this).
ENTRYPOINT_ENV = "CLAUDE_CODE_ENTRYPOINT"
APP_ENTRYPOINTS = frozenset({"sdk-py", "sdk-ts"})
# What Claude Code gives the commands a session runs (seen live, 2.1.332, in
# a session's shell and a sub-agent's): a program started from there that
# keeps them is taken for a child of that session. A Claude Code that
# inherits ``CLAUDE_CODE_CHILD_SESSION`` saves no transcript ("Transcript
# saving is off — inherited CLAUDE_CODE_CHILD_SESSION marker"), one with the
# messaging socket and token talks to the parent's. Its shell tool also sets
# ``GIT_EDITOR=true`` (git never opens the person's editor) and
# ``AI_AGENT=claude-code_<version>_agent``, and Claude Code sets
# ``NoDefaultCurrentDirectoryInExePath=1`` and ``COREPACK_ENABLE_AUTO_PIN=0``
# on itself (read in the binary). The forms are ``core/session_env.py``'s:
# the family (``CLAUDE_CODE_*``) is dropped only where the person's shell
# sets its own again after, since some of it is the person's own settings
# (``CLAUDE_CODE_USE_BEDROCK`` and the like).
SESSION_ENV = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID",
               "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR",
               "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_SESSION_KIND",
               "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN",
               "CLAUDE_CODE_EXECPATH", "CLAUDE_CODE_SSE_PORT", "CLAUDE_PID", "CLAUDE_EFFORT",
               "CLAUDE_AGENT_SDK_VERSION", "GIT_EDITOR=true", "AI_AGENT=claude-code*",
               "NoDefaultCurrentDirectoryInExePath=1", "COREPACK_ENABLE_AUTO_PIN=0",
               "CLAUDE_CODE_*")


# Other agents run the hooks of the plugins installed in Claude Code, with a
# Claude-shaped payload, so ``orbit hook claude-code`` would load, record and
# file a Claude Code session that does not exist. Cursor's command line
# imports them (its 2026.07.09 bundle reads ``~/.claude/plugins/
# installed_plugins.json`` and ``~/.claude/settings.json`` ``enabledPlugins``
# and discovers each plugin's ``hooks/hooks.json``, behind its
# ``enable_cc_plugin_import``; on that version no Claude Code hook ran,
# docs/evidence/agent-live-probe/REPORT.md §2.3) and puts ``cursor_version``
# in every hook's input (seen live in its own hooks); Devin's docs say it
# picks Claude's hooks up, and it sets ``DEVIN_PROJECT_DIR`` for them (read
# in another product's source). Neither was seen firing Orbit's hook.
FOREIGN_PAYLOAD_KEYS = ("cursor_version",)
FOREIGN_ENV = ("DEVIN_PROJECT_DIR",)


def fired_by_another_agent(data: dict, env=None) -> bool:
    """Whether a Claude-shaped hook call came from another agent (above)."""
    env = os.environ if env is None else env
    return any(data.get(k) for k in FOREIGN_PAYLOAD_KEYS) or any(env.get(k) for k in FOREIGN_ENV)


class ClaudeCodeDialect(hooks.ClaudeShapedDialect):
    agent = "claude-code"
    block_as_context = True

    def parse(self, stdin_text: str):
        # A call another agent made is no event of Claude Code's: the hook
        # then answers "do nothing" and writes nothing, as for a session the
        # Orbital app started (core/app_session.py).
        event = super().parse(stdin_text)
        if event is not None and fired_by_another_agent(event.raw):
            return None
        return event


class ClaudeCode(AgentAdapter):
    slug = "claude-code"
    name = "Claude Code"
    manifest_file = "claude_code.yaml"
    reader_module = "agent_os.onboarding.sources.claude_code"
    converts = True

    dialect = ClaudeCodeDialect()
    load_event = hooks.SESSION_START
    install = InstallShape(
        package="claude-code",
        manifest=".claude-plugin/plugin.json",
        hooks="hooks/hooks.json",
        tool_server=".mcp.json",
        skills="skills",
        hook_command="orbit hook claude-code",
        tool_command="orbit mcp claude-code",
        # /plugin install copies the package to
        # ~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/.
        installed_glob="plugins/cache/*/orbit/*",
        # ``claude plugin marketplace add <root>`` reads this file.
        marketplace=".claude-plugin/marketplace.json",
        # A running session loads a plugin installed from a shell only after
        # /reload-plugins or in a new session (its plugins reference; seen
        # live, docs/evidence/one-paste-install/REPORT.md §1).
        next_step="In the Claude Code session that is open, type /reload-plugins, or open a "
                  "new session.",
    )
    # ``claude "<prompt>"``; headless ``claude -p "<prompt>"`` (the
    # manifest's prompt flag).
    start = StartShape(interactive=("{prompt}",), headless=("{prompt_flag}", "{prompt}"))
    # ``claude --resume <session id>``: its own session reopened, nothing
    # typed (``open_command`` builds it, with a level's flags before it).
    resume = ("--resume", "{session}", "--", "{prompt}")
    instruction_file = "CLAUDE.md"
    own_folders = (".claude",)
    session_store = ".claude/projects"

    _tokens = ClaudeTokens()

    def setup_folders(self, home: str) -> list[str]:
        from agent_os.onboarding import import_scanner
        remember_quick_probe()
        return [c.path for c in import_scanner._safe(import_scanner._scan_claude_code,
                                                     os.path.join(config_dir(home), "projects"))]

    @property
    def tokens(self) -> ClaudeTokens:
        return self._tokens

    _reader = None

    def reader(self):
        """The app's reader, with each session's sub-agents' files counted as
        the session's (``claude_subagents.py``)."""
        if ClaudeCode._reader is None:
            from orbital_plugin.core.agents.claude_subagents import WithSubagents
            ClaudeCode._reader = WithSubagents(MovedHome(super().reader()))
        return ClaudeCode._reader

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
        """The text blocks after the turn's last ``tool_use``, read from the
        file's end."""
        from orbital_plugin.core.agents.base import final_in
        try:
            return final_in(reply, turns_newest_first(transcript_path))
        except OSError:
            return None

    # ---- reading side: the dashboard's centre page (view only) -------------

    def connectors(self, home: str) -> list[dict] | None:
        """User-level tool servers: ``mcpServers`` at the top of
        ``<home>/.claude.json``. Per-project servers (``projects.<folder>.
        mcpServers``) and plugin-provided ones are not user level."""
        from orbital_plugin.core.agents.base import safe_target
        path = os.path.join(home or os.path.expanduser("~"), ".claude.json")
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return []
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if not isinstance(servers, dict):
            return []
        out = []
        for name, spec in servers.items():
            kind, target = safe_target(spec)
            out.append({"name": str(name), "kind": kind, "target": target})
        return out

    def global_instructions(self, home: str) -> str | None:
        """``<claude dir>/CLAUDE.md``."""
        return os.path.join(config_dir(home), "CLAUDE.md")

    # ---- plug-in side: living inside the agent ----------------------------

    def package_manifest(self, *, name: str, version: str, description: str) -> dict:
        # .claude-plugin/plugin.json: only ``name`` is required.
        return {"name": name, "version": version, "description": description,
                "author": {"name": "Orbital"}, "license": "GPL-3.0-or-later"}

    def marketplace_manifest(self, *, name: str, plugin: str, source: str, version: str,
                             description: str) -> dict | None:
        # .claude-plugin/marketplace.json: ``name``, ``owner.name`` and
        # ``plugins`` are required; a relative source starts with ./ and
        # resolves from the marketplace root.
        return {"name": name, "owner": {"name": "Orbital"},
                "description": "Orbit, installed from this folder.",
                "plugins": [{"name": plugin, "source": source, "description": description}]}

    context_limit = PLUGIN_CONTEXT_LIMIT
    # The plugin's ``continue`` skill is ``/orbit:continue``. The bare
    # ``/continue`` is Claude Code's own: its menu lists "/resume (continue)",
    # and ``claude -p "/continue"`` answers "/continue isn't available in this
    # environment" before any hook runs (seen live, 2.1.328). The prompt hook
    # receives ``/orbit:continue`` as typed (its hooks reference; seen live).
    continue_commands = ("/orbit:continue",)
    # The ``view`` skill, under the plugin's name the same way: the skill was
    # once named ``orbital``, which made it ``/orbital:orbital`` (seen on a
    # real install); bare ``/orbital`` never existed.
    view_commands = ("/orbit:view",)
    # The ``init`` skill: make this folder a project.
    init_commands = ("/orbit:init",)

    def agent_home(self, home: str | None = None) -> str | None:
        return config_dir(home)

    def has_earlier_user_message(self, transcript_path: str | None, prompt: str) -> bool | None:
        return has_earlier_user_message(transcript_path, prompt)

    def app_started(self, env, event, under_app: bool) -> bool | None:
        # The app drives Claude Code through its Python Agent SDK, which
        # starts the CLI with CLAUDE_CODE_ENTRYPOINT=sdk-py; the CLI passes
        # its environment to hooks and tool servers (seen live). Any other
        # SDK host sets the same entry point, so the app's own process marks
        # must be there too.
        return under_app and env.get(ENTRYPOINT_ENV) in APP_ENTRYPOINTS

    session_env = SESSION_ENV

    def write_times(self, session_path: str) -> list[tuple[str, str]]:
        # The session's own tool calls and its sub-agents' (their files are
        # the session's: claude_subagents.py), each at its record's time.
        from agent_os.onboarding.history_types import HistorySession
        from agent_os.onboarding.sources._common import iter_json_lines
        from agent_os.onboarding.sources.claude_code import _note_tool

        from orbital_plugin.core.agents.claude_subagents import subagent_files
        out: list[tuple[str, str]] = []
        for path in [session_path, *subagent_files(session_path)]:
            try:
                for rec in iter_json_lines(path):
                    if rec.get("type") != "assistant" or not isinstance(rec.get("timestamp"), str):
                        continue
                    msg = rec.get("message")
                    content = msg.get("content") if isinstance(msg, dict) else None
                    for block in content if isinstance(content, list) else ():
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            got = HistorySession(agent=self.slug, native_id="", path=path)
                            _note_tool(got, block.get("name"), block.get("input"))
                            out += [(f, rec["timestamp"]) for f in (*got.creates, *got.edits)]
            except Exception:
                continue
        return out

    def transcript_chunks(self, session_path: str):
        # The session's file and its sub-agents' (claude_subagents.py), as
        # written: every tool call, its output and every reply.
        from orbital_plugin.core.agents.base import file_chunks
        from orbital_plugin.core.agents.claude_subagents import subagent_files
        return file_chunks([session_path, *subagent_files(session_path)])

    def headless_run(self, session_path: str) -> bool:
        # Every record carries ``entrypoint``: ``sdk-cli`` is ``claude -p``
        # (``cli`` the terminal, ``sdk-py`` the Orbital app, ``claude-desktop``
        # the desktop app; seen on a real machine, 2026-11-23).
        from agent_os.onboarding.sources._common import iter_json_lines
        try:
            for n, rec in enumerate(iter_json_lines(session_path)):
                if n >= _HEAD_RECORDS:
                    break
                ep = rec.get("entrypoint")
                if isinstance(ep, str) and ep:
                    return ep in HEADLESS_ENTRYPOINTS
        except Exception:
            return False
        return False

    # ---- where the person works with it: the command line, or the Claude
    # desktop app's Code tab (docs/evidence/desktop-harnesses/REPORT.md §2.4)

    def desktop_apps(self) -> list:
        # The app's manifest names none for Claude Code: the Claude desktop
        # app (6.28899.6 on a real Mac), found by its bundle id.
        from agent_os.agents.desktop_apps import DesktopApp, DesktopAppPlatform
        return [DesktopApp(label="Claude", platforms={"macos": DesktopAppPlatform(
            executable="Contents/MacOS/Claude", bundle_ids=[DESKTOP_BUNDLE_ID],
            app_names=["Claude.app"])})]

    def session_place(self, path: str) -> str | None:
        # ``entrypoint`` (``headless_run``): ``cli`` the terminal,
        # ``claude-desktop`` the desktop app; ``sdk-*`` are programs.
        from orbital_plugin.core import hostos
        from agent_os.onboarding.sources._common import iter_json_lines
        try:
            for n, rec in enumerate(iter_json_lines(path)):
                if n >= _HEAD_RECORDS:
                    break
                ep = rec.get("entrypoint")
                if isinstance(ep, str) and ep:
                    return {CLI_ENTRYPOINT: hostos.CLI, DESKTOP_ENTRYPOINT: hostos.APP}.get(ep)
        except Exception:
            return None
        return None

    # Its app's link opens a session too (``app_link`` with ``session``).
    app_sessions = True

    def app_link(self, folder: str | None, *, session: str | None = None) -> str | None:
        """The desktop app's own links (read in its ``app.asar``, 6.28899.6;
        the new-session one is also on its support page,
        support.claude.com 14729294): ``claude://code/new?folder=<folder>``
        (the app asks the person to confirm the folder), a session it lists
        ``claude://code/continue?session=<its local id>``, any other
        session of this machine ``claude://resume?session=<id>`` (the app
        adopts the command line's session, as ``/desktop`` in Claude Code
        does)."""
        from urllib.parse import quote
        if session is None:
            # no folder (a new session with no project): its plain link, the
            # app's own default
            return f"claude://code/new?folder={quote(folder, safe='')}" if folder else "claude://code/new"
        # No text goes with a session link (nothing is put in an agent's
        # input box, the owner's rule): the app's ``code/continue`` and
        # ``resume`` routes read only
        # ``session`` (and ``source``); ``q`` is read on ``code/new`` only
        # (app.asar, 2026-11-26). The command line has a hidden
        # ``--prefill <text>`` ("Pre-fill the prompt input with text without
        # submitting it", 2.1.332's binary, ``hideHelp``, read not run): not
        # used, since it is undocumented and a Claude Code without it would
        # refuse to start at all.
        if not _UUID.fullmatch(session):
            return None
        local = desktop_session_id(session)
        if local:
            return f"claude://code/continue?session={local}"
        return f"claude://resume?session={session}"

    def live_state(self, sessions, home: str | None = None) -> dict[str, str] | None:
        # ``<claude dir>/sessions/<pid>.json``, rewritten by Claude Code each
        # time its status changes: ``busy`` while it works, ``waiting`` while
        # a dialog, a question or a sandbox request is open, ``idle``
        # otherwise. Trusted only while that pid is alive (a crash leaves
        # the file). Only ``sessionId`` and ``status`` are used; the
        # ``*.key`` files beside them are never opened. A session sent with
        # no window (``claude --bg``) writes one too (``kind: "bg"``), so its
        # running and waiting are read the same way (seen 2026-11-30:
        # ``waiting`` with ``waitingFor: "permission prompt"``).
        from orbital_plugin.core import hostos
        want = {nid for nid, _path in sessions}
        out: dict[str, str] = {}
        try:
            for _pid, rec in _status_records(want, home):
                sid, state = rec.get("sessionId"), _LIVE_STATUS.get(rec.get("status"))
                if state is not None and out.get(sid) != "needs":
                    out[sid] = state
        except hostos.NotBuiltForPlatform:
            return None
        return out

    def send_unseen(self, folder: str, words: str, *, program: str, env: dict,
                    dry: bool = False) -> dict:
        import subprocess
        from orbital_plugin.core.agents.base import NotSent
        # The words after ``--``: one that starts with "-" is never a flag.
        # The session's id is the background service's own (``--session-id``
        # is not honoured with ``--bg``: seen 2026-11-30), so it is not known
        # here; the new session is found as a terminal's is, the first one
        # to start in the folder (``core/seen.py``).
        argv = [program, "--bg", "--settings", BG_SETTINGS, "--", words]
        if dry:
            return {"native_id": None, "argv": argv}
        try:
            done = _run_bg(argv, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                           encoding="utf-8", errors="replace", timeout=BG_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError) as exc:
            raise NotSent(str(exc) or type(exc).__name__)
        if done.returncode != 0:
            # Its own words: "Workspace not trusted. Run `claude` in <folder>
            # once and accept the trust prompt" in a git folder never trusted.
            said = [ln.strip() for ln in f"{done.stderr or ''}\n{done.stdout or ''}".splitlines()
                    if ln.strip()]
            raise NotSent(said[0][:300] if said else f"exit status {done.returncode}")
        return {"native_id": None}

    def held_command(self, native_id: str, path: str | None, *, live: bool = False) -> Launch | None:
        # A background session whose process is alive (running, waiting, or
        # done and kept by Claude Code's background service) is opened by
        # ``claude attach <job>`` (its ``--help``: "Open a background
        # session in this terminal"); a second ``--resume`` of it would be a
        # second process on the same session. Seen 2026-11-30: attached to
        # one waiting on a permission, the question was there and answering
        # it finished the turn. Once its process is gone, ``--resume`` opens
        # it as any other session.
        from orbital_plugin.core import hostos
        cmd = self.command
        if not cmd or not isinstance(native_id, str) or not _UUID.fullmatch(native_id):
            return None
        try:
            for _pid, rec in _status_records({native_id}, None):
                job = rec.get("jobId")
                if rec.get("kind") == BG_KIND and isinstance(job, str) and _JOB_ID.fullmatch(job):
                    return Launch((cmd, "attach", job))
        except hostos.NotBuiltForPlatform:
            return None
        return None

    def room(self, sessions) -> dict | None:
        # A figure exists only where a usage limit stopped a session: its
        # API-error record names the window and when it resets
        # (``apiErrorParams.rate_limit_info``, ``quotaLimits``), no share.
        # docs/evidence/agent-quota/REPORT.md §2.1. ``~/.claude.json`` is
        # never read (it can hold sign-in data). The newest few stopped
        # sessions are read, from their end.
        stopped = [s for s in sessions
                   if s.stop is not None and s.stop.cause == "usage_limit" and s.path]
        for s in stopped[:_ROOM_FILES]:
            for rec in json_lines_newest_first(s.path, lambda line: b'"rateLimitType"' in line):
                if not rec.get("isApiErrorMessage"):
                    continue
                params = rec.get("apiErrorParams")
                info = params.get("rate_limit_info") if isinstance(params, dict) else None
                if not isinstance(info, dict):
                    info = rec.get("quotaLimits")
                if not isinstance(info, dict) or info.get("status") != "rejected":
                    continue
                kind = _WINDOW_KINDS.get(info.get("rateLimitType"))
                resets = epoch_iso(info.get("resetsAt"))
                at = rec.get("timestamp")
                if kind is None or not isinstance(at, str):
                    continue
                return {"observed_at": at,
                        "windows": [{"kind": kind, "used_pct": 100.0, "resets_at": resets}]}
        return None

    def session_can_write(self, event) -> bool | None:
        # The hook input's ``permission_mode``: "plan" is read-only.
        mode = event.raw.get("permission_mode") if isinstance(event.raw, dict) else None
        if not isinstance(mode, str) or not mode:
            return None
        return mode != "plan"

    def install_commands(self, marketplace: str) -> list[Launch] | None:
        # One command adds the marketplace and installs, asking nothing
        # (Claude Code 2.1.292 and later; seen live).
        from orbital_plugin.core.agents.package import PLUGIN_NAME
        cmd = self.find_command() or self.command
        if not cmd:
            return None
        return [Launch((cmd, "plugin", "install", PLUGIN_NAME, "--marketplace", marketplace),
                       True)]

    def plugin_state(self, home: str | None = None) -> dict | None:
        """Installed: ``plugins/installed_plugins.json`` lists
        ``orbit@<marketplace>``; enabled: ``settings.json``
        ``enabledPlugins`` says true for it."""
        from orbital_plugin.core.agents.package import MARKETPLACE_NAME, PLUGIN_NAME
        root = self.agent_home(home)
        key = f"{PLUGIN_NAME}@{MARKETPLACE_NAME}"
        installed = enabled = False
        try:
            with open(os.path.join(root, "plugins", "installed_plugins.json"),
                      encoding="utf-8") as fh:
                data = json.load(fh)
            plugins = data.get("plugins") if isinstance(data, dict) else None
            installed = isinstance(plugins, dict) and bool(plugins.get(key))
        except (OSError, ValueError):
            pass
        try:
            with open(os.path.join(root, "settings.json"), encoding="utf-8") as fh:
                data = json.load(fh)
            on = data.get("enabledPlugins") if isinstance(data, dict) else None
            enabled = isinstance(on, dict) and on.get(key) is True
        except (OSError, ValueError):
            pass
        return {"installed": installed, "enabled": installed and enabled}

    def current_session_id(self, env=None) -> str | None:
        # Its shell tool's commands get the session's id (seen live).
        env = os.environ if env is None else env
        return env.get("CLAUDE_CODE_SESSION_ID") or None

    def tool_server_session_id(self) -> str | None:
        # Claude Code starts its tool servers with the session's id in
        # CLAUDE_CODE_SESSION_ID (seen live: the same id the hooks get).
        return os.environ.get("CLAUDE_CODE_SESSION_ID") or None

    def dispatch_command(self, task: str, *, resume: str | None = None) -> Launch | None:
        base = self.headless_command("x")
        if base is None:
            return None
        # ``claude -p`` with the answer as one JSON object (``result``,
        # ``session_id``), edits allowed in the folder, the task after ``--``
        # so a task that starts with "-" is never read as an option.
        argv = [*base.argv[:-1], "--output-format", "json", "--permission-mode", "acceptEdits"]
        if resume:
            argv += ["--resume", resume]
        return Launch((*argv, "--", task), True)

    def read_headless_output(self, stdout: str) -> tuple[str, str | None, bool]:
        return read_print_json(stdout)

    def headless_session_file(self, native_id: str, folder: str) -> str | None:
        # The project folder by Claude Code's own rule (``project_dir_name``),
        # not the app's: they differ for emoji and for names over 200.
        from orbital_plugin.core.agents.claude_short import project_dir_name
        root = self.agent_home()
        if not root or not native_id or "/" in native_id:
            return None
        path = os.path.join(root, "projects", project_dir_name(folder),
                            native_id + ".jsonl")
        return path if os.path.isfile(path) else None

    # ---- the short session (``core/agents/claude_short.py``) ---------------

    def session_items(self, path: str, folder: str | None = None) -> list | None:
        from orbital_plugin.core.agents import claude_short
        return claude_short.session_items(path, folder)

    # Written as a native session file (listed, opened and continued in the
    # native-session test).
    lands_short_sessions = True

    def land_short_session(self, short, folder: str, *, place: str | None = None) -> str | None:
        # A file both the app and the command line read: the place changes nothing.
        from orbital_plugin.core import paths
        from orbital_plugin.core.agents import claude_short
        # The home whose stores Orbit reads (the scan override, else the
        # person's own, ``CLAUDE_CONFIG_DIR`` honoured): a scratch run never
        # writes the real ``~/.claude``.
        root = self.agent_home(paths.scan_home())
        if not root:
            return None
        sid, _path = claude_short.write_session(short, folder, os.path.join(root, "projects"))
        return sid

    def carried(self, path: str):
        from orbital_plugin.core.agents import claude_short
        return claude_short.carried(path)

    # Its list (``claude --resume``) shows every session file of the folder,
    # newest file first; a ``tag`` row shows as "· #<tag>" on the row's
    # second line (docs/evidence/native-list/REPORT.md Q1).
    lists_others = True

    def list_short_session(self, short, folder: str, *, home: str | None, at: float,
                           replace: tuple | None = None) -> tuple[str, str] | None:
        from datetime import datetime, timezone

        from orbital_plugin.core.agents import claude_short
        root = self.agent_home(home)
        if not root:
            return None
        sid = claude_short.listed_id(f"{short.agent}:{short.native_id}", folder)
        # The rows are dated from the original's last activity, as the file.
        return claude_short.write_session(
            short, folder, os.path.join(root, "projects"), session_id=sid, tag=short.agent,
            now=datetime.fromtimestamp(at, timezone.utc), mtime=at, replace=replace)

    def listed_fingerprint(self, path: str) -> tuple | None:
        from orbital_plugin.core.agents import claude_short
        got = claude_short.fingerprint(path)
        return list(got) if got is not None else None

    def unlist(self, path: str) -> None:
        os.remove(path)

    # Its permission modes (``claude --help``, 2.1.330): "ask" is Claude
    # Code's own default mode, which asks before edits and commands.
    _PERMISSION_ARGS = {
        "ask": (),
        "edits": ("--permission-mode", "acceptEdits"),
        "full": ("--dangerously-skip-permissions",),
    }
    permission_levels = tuple(_PERMISSION_ARGS)

    def permission_args(self, level: str) -> tuple[str, ...] | None:
        return self._PERMISSION_ARGS.get(level)

    def open_command(self, message: str | None, *, permission: str | None = None,
                     session: str | None = None) -> Launch | None:
        # ``claude [flags] [--resume <id>] -- <message>``: the message after
        # ``--`` so one that starts with "-" is never read as a flag.
        cmd = self.command
        if not cmd:
            return None
        argv = [cmd, *(self.permission_args(permission) or () if permission else ())]
        if session is not None:
            argv += ["--resume", session]
        if message:
            argv += ["--", message]
        return Launch(tuple(argv))


# --------------------------------------------------------------------------
# Plug-in side helpers
# --------------------------------------------------------------------------

def _round_start_text(rec: dict) -> str | None:
    """The user's words of a row that starts a round, else None."""
    if not _is_round_start(rec):
        return None
    content = rec["message"].get("content")
    if isinstance(content, str):
        return content.strip()
    return " ".join(b.get("text") or "" for b in content
                    if isinstance(b, dict) and b.get("type") == "text").strip()


def has_earlier_user_message(path: str | None, prompt: str) -> bool | None:
    """Whether the transcript holds a message from the user other than
    ``prompt`` (the one being submitted, which may already be written). A
    transcript that does not exist yet has none."""
    if not path:
        return None
    if not os.path.exists(path):
        return False
    want = " ".join((prompt or "").split())
    skipped = False
    try:
        for rec in json_lines_newest_first(path, lambda line: b'"user"' in line):
            text = _round_start_text(rec)
            if text is None:
                continue
            if not skipped and " ".join(text.split()) == want:
                skipped = True
                continue
            return True
    except OSError:
        return None
    return False


def read_print_json(stdout: str) -> tuple[str, str | None, bool]:
    """``claude -p --output-format json``: one object with ``result``,
    ``session_id`` and ``is_error``."""
    obj = None
    for line in reversed((stdout or "").strip().splitlines()):
        try:
            cand = json.loads(line)
        except ValueError:
            continue
        if isinstance(cand, dict) and ("result" in cand or cand.get("type") == "result"):
            obj = cand
            break
    if obj is None:
        try:
            cand = json.loads(stdout)
            obj = cand if isinstance(cand, dict) else None
        except ValueError:
            obj = None
    if obj is None:
        return (stdout or "").strip(), None, False
    result = obj.get("result") if isinstance(obj.get("result"), str) else ""
    sid = obj.get("session_id") if isinstance(obj.get("session_id"), str) else None
    return result.strip(), sid, not obj.get("is_error")


ADAPTER = ClaudeCode()
