# SPDX-License-Identifier: GPL-3.0-or-later
"""What an agent adapter is (docs/architecture.md §12, §15).

One adapter per agent holds everything that differs between agents. It has
two halves:

* **The reading side**, everything the dashboard depends on: who the agent
  is and whether it is on this machine, the app's session reader for it, its
  token reader, one session as the app's conversation rows, and what the
  last round of a session wrote. An agent with only this half still shows
  fully in the dashboard.
* **The plug-in side**, how the plugin lives inside that agent: its hook
  dialect, which event carries load, how the plugin is installed into it,
  how it is started, and the instruction file it reads. Nothing in the
  dashboard depends on this half except ``capabilities()`` and the start
  commands.

``None`` (or empty) always means "this agent cannot". Features read the
adapter and degrade; they never branch on which agent it is.

Import cost: this module and ``hooks`` use only the standard library. The
app's readers, the manifests (yaml) and the token code are imported inside
the methods that need them, so a hook that only parses its input and prints
an answer pays none of it.
"""

from __future__ import annotations

import importlib
import os
from dataclasses import dataclass
from functools import cached_property
from typing import Callable, Iterator, Protocol

from orbital_plugin.core.agents.hooks import RECORD_BY_REPLY, RECORD_BY_TOOLS, HookDialect

# The vendored manifests (``tools/sync_from_app.py``), by file name.
MANIFEST_PACKAGE = "agent_os.agents"
MANIFEST_DIR = "manifests"

# How an agent's desktop app opens from here (``AgentAdapter.app_opens``):
# on a new session in the folder (its own link, or the folder handed to it),
# or only the app itself, brought forward with no folder (an app with no way
# to be opened at one; the launcher's line says so).
APP_AT_FOLDER = "folder"
APP_ONLY = "only"

# capabilities(): the keys, in the order the dashboard lists them.
CAPABILITIES = ("sessions", "tokens", "conversation", "load", "record", "tools",
                "dispatch_to", "start", "continue_into")


# --------------------------------------------------------------------------
# Reading side: tokens
# --------------------------------------------------------------------------


class TokenReader(Protocol):
    """How one agent's token figures are read (``core/tokens.py`` drives it,
    caches per file and rolls up). The cache entry of a file is
    ``{"mtime_ns", "size", "agent", **read(path), **file_fields(parent)}``,
    in that key order."""

    def files(self, home: str) -> list[tuple[str, str | None]]:
        """``(path, parent session path or None)`` for every file to read."""

    def read(self, path: str) -> dict:
        """One file's figures, JSON-ready (stored in the cache as they are)."""

    def file_fields(self, parent: str | None) -> dict:
        """Fields stored beside ``read()``'s, from the listing (may be empty)."""

    def rollup(self, files: dict[str, dict]) -> dict[str, int | None]:
        """Session path -> tokens (None: the session recorded none), from the
        cache entries of this agent's files only."""


# --------------------------------------------------------------------------
# Plug-in side: shapes
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class InstallShape:
    """How the plugin is packaged for and registered with one agent. Shape
    only: nothing installs or checks anything yet (the hooks builder adds
    that). Paths are relative to the agent's package folder in this
    repository, ``plugin/<package>/`` (architecture §11)."""
    package: str                     # folder under plugin/
    manifest: str                    # the package's own manifest file
    hooks: str                       # where the hooks are declared
    tool_server: str | None          # where the tool server is registered; None: no tools
    skills: str | None               # the skills folder (``view``, ``continue``); None: none
    # What the user must do once before the agent runs the hooks (Codex skips
    # unreviewed hooks silently, architecture §5). None: nothing.
    approval: str | None = None
    # What the user must do after an install from a shell before the plugin
    # works in the agent, in plain words (``orbit install`` and ``orbit
    # first-run`` print it for the agent to pass on). None: nothing.
    next_step: str | None = None
    # Every hook, for every event, is this one command: ``orbit hook <agent
    # slug>`` (the event is in the hook's input), registered in the form the
    # operating system's shell needs (``core/hostos`` ``hook_line``: on macOS
    # ``"$HOME/.local/bin/orbit" hook <slug> 2>/dev/null || true``). It never
    # changes between releases, so an approval tied to the hook's text
    # survives updates.
    hook_command: str = "orbit hook {event}"
    # The tool server's command line, the same rule.
    tool_command: str = "orbit mcp {agent}"
    # Where an installed copy of the package lives, relative to the agent's
    # own home (glob; newest first). None: not known.
    installed_glob: str | None = None
    # Where the agent looks for a marketplace's own file, relative to the
    # marketplace root (``plugin/`` in this repository, which lists this
    # agent's package). None: no marketplace for this agent.
    marketplace: str | None = None
    # The timeout every hook is registered with, in seconds. None: the
    # package's default (``package.HOOK_TIMEOUT_S``); an agent that drops a
    # hook with a longer one sets its own.
    hook_timeout: int | None = None


@dataclass(frozen=True)
class StartShape:
    """How to start the agent. Each argument list follows the command (the
    adapter's ``command``: its manifest's, or its module's own);
    ``{prompt}`` is replaced by the prompt (and dropped when there is none,
    with the flag just before it: ``--``, ``--prompt``),
    ``{prompt_flag}`` by the manifest's prompt flag. An interactive list with
    no ``{prompt}`` (``()``: the bare command) opens the agent's screen with
    nothing typed and takes no first message (``takes_message``). None: the
    agent cannot be started that way."""
    interactive: tuple[str, ...] | None = ("{prompt}",)
    headless: tuple[str, ...] | None = None
    # The headless run must have stdin closed (Codex waits on it otherwise).
    headless_stdin_devnull: bool = False


@dataclass(frozen=True)
class ListJob:
    """One copy to write into an agent's own list (``AgentAdapter.relist``):
    ``short`` (another agent's short session), its ``folder``, dated ``at``
    (epoch seconds: the original's last activity); for an update, the
    fingerprint Orbit left (``replace``) and the copy's ``path``."""
    short: object
    folder: str
    at: float
    replace: object | None = None
    path: str | None = None


class NotSent(Exception):
    """The agent's own way to take a task with no window refused it or is
    not there (``AgentAdapter.send_unseen``): its words, or what was not
    found. Nothing was handed over."""


@dataclass(frozen=True)
class Launch:
    """One command to run: ``argv``, and whether stdin must be /dev/null."""
    argv: tuple[str, ...]
    stdin_devnull: bool = False


# The permission levels a session started from a page can run at, the
# default first among equals (``open_command``): "ask" (the agent asks
# before it changes anything), "edits" (it edits files in the folder
# without asking and asks for more), "full" (nothing is asked). The default
# is "edits": it is the level dispatch already runs at, and an agent at its
# own default refuses a write nobody is there to approve while still
# reporting success (docs/evidence/native-session/REPORT.md §E).
PERMISSIONS = ("ask", "edits", "full")
DEFAULT_PERMISSION = "edits"


# --------------------------------------------------------------------------
# The adapter
# --------------------------------------------------------------------------


class AgentAdapter:
    """One agent. Subclasses set the class attributes and override the few
    methods that read the agent's own files; everything else is derived."""

    # ---- identity (reading side) ---------------------------------------
    slug: str = ""                   # the app's spelling: reader, manifest, sub_agents_hidden
    name: str = ""                   # product name, never translated
    manifest_file: str | None = None  # under agent_os/agents/manifests/

    # ---- reading side ----------------------------------------------------
    # The HistorySource module (exposes SOURCE): the app's, or the plugin's own
    # (``own_reader.py``), which registers itself with the app's conversion.
    reader_module: str | None = None
    converts: bool = False            # the app's convert_transcript reads this agent

    # ---- plug-in side ----------------------------------------------------
    dialect: HookDialect | None = None
    load_event: str | None = None     # hooks.SESSION_START or hooks.PROMPT
    install: InstallShape | None = None
    start: StartShape | None = None
    instruction_file: str | None = None
    # Folders of the agent's own (settings, agents, prompts) wherever they sit:
    # what it writes there is for itself, never an artifact (core/artifacts.py).
    own_folders: tuple[str, ...] = ()
    # Where under a home folder the agent keeps its sessions: a folder that
    # holds a home with one is a machine staged for a run (a test's or a
    # demo's), whose files are never artifacts (core/artifacts.py).
    session_store: str | None = None

    # ---- the three levels (docs/architecture.md §17) ----------------------
    # Each level follows from the pieces the adapter has (``reads``,
    # ``starts``, ``plugs``). An adapter that has the pieces but must not
    # use them switches the level off here, with the reason in a few words;
    # None: the pieces decide.
    read_off: str | None = None
    start_off: str | None = None
    plug_off: str | None = None
    # The record step at the end of a round (inside the plug-in level): a
    # reason it is off for an agent Orbit plugs into, else None.
    record_off: str | None = None
    # How the record step's extra step writes the memory. RECORD_BY_TOOLS:
    # the agent edits the memory files itself, on the app's own text.
    # RECORD_BY_REPLY, for an agent whose end hook forces one more step but
    # whose tools are already closed in it: the agent writes the record in
    # its reply, in ``core/record_reply.py``'s form, and Orbit writes it into
    # the files when the end hook fires again (the dialect must give that
    # firing the reply: ``HookDialect.gives_last_reply``).
    record_via: str = RECORD_BY_TOOLS

    # An agent with no command line that is started by opening its desktop
    # app on the folder (``app_link``; ``core/places.py`` finds the app): it
    # starts with no ``start`` shape, on the app only.
    opens_in_app: bool = False
    # An agent that is only its desktop app here, with no way to open that
    # app at a folder (no link takes one, no folder handed to it opens one):
    # it starts by opening the app itself, nothing typed and no folder, and
    # says so (``app_opens`` is ``APP_ONLY``). The owner's "just expose
    # everything": found, so it has a line, which never pretends the folder.
    app_only: bool = False
    # Whether the desktop app's link opens a session of this agent too
    # (``app_link(folder, session=<id>)``: one of its own, or one Orbit
    # landed in it), so a continue can open in the app.
    app_sessions: bool = False

    # The agent's own interactive command that reopens one of its own
    # sessions with nothing typed, from its own ``--help``: the arguments
    # after the command. ``{session}`` (an argument, or inside one) is
    # replaced by ``reopen_id``'s answer; ``{prompt}`` by a message when
    # there is one (a ``--`` just before it goes with it). None: the agent
    # cannot reopen a session of its own from a command line.
    resume: tuple[str, ...] | None = None

    def __repr__(self) -> str:
        return f"<agent {self.slug}>"

    @property
    def reads(self) -> bool:
        """Its past sessions are read: the scan, search, the dashboard, the
        recap and continue (a session reader)."""
        return self.read_off is None and self.reader_module is not None

    @property
    def starts(self) -> bool:
        """Orbit can start a session in it: its interactive start command in
        a terminal, or (``opens_in_app``) its desktop app opened on the
        folder; dispatch also needs ``headless_command``."""
        if self.start_off is not None:
            return False
        return self.starts_in_terminal or self.opens_in_app or self.app_only

    @property
    def starts_in_terminal(self) -> bool:
        """It has an interactive command to open in a terminal (the
        command line place, ``core/places.py``)."""
        return self.start_off is None and self.start is not None and self.start.interactive is not None

    @property
    def app_opens(self) -> str | None:
        """How its desktop app opens from here: ``APP_AT_FOLDER`` (its link,
        or the folder handed to it), ``APP_ONLY`` (the app itself, no
        folder), None (no desktop app place)."""
        if self.app_link("/") is not None:
            return APP_AT_FOLDER
        return APP_ONLY if self.app_only else None

    @property
    def takes_message(self) -> bool:
        """A new session from Orbit can carry a first message (the
        dashboard's start box): its interactive command has ``{prompt}``. An
        agent opened bare takes none, and a message is refused, never
        dropped (``dashboard/start.py``)."""
        return self.starts and self.start is not None and self.start.interactive is not None \
            and "{prompt}" in self.start.interactive

    @property
    def receives(self) -> bool:
        """A session can be continued in it ("Continue in", the launcher's
        picker): it starts, and Orbit either lands the session in it
        (``lands_short_sessions``) or is plugged into it, where "continue"
        picks the session up. An agent that only starts would open a new
        session with nothing of the other one's, so it is not offered; nor
        is an agent that is only its app with no folder (``app_only``)."""
        return self.starts and not self.app_only and (self.lands_short_sessions or self.plugs)

    @property
    def receives_unsaid(self) -> bool:
        """Another agent's session can be continued in it with nothing typed
        (the launcher, which sends nothing): Orbit lands the session there
        and the agent opens on it. An agent Orbit is only plugged into
        picks a session up from the person's first message, so with nothing
        typed it would open an empty session: not offered there."""
        return self.starts and not self.app_only and self.lands_short_sessions

    @property
    def reopens(self) -> bool:
        """It reopens sessions of its own with nothing typed (``resume``),
        the session's own ``reopen_id`` permitting."""
        return self.starts and self.resume is not None

    def reopen_id(self, native_id: str | None, path: str | None) -> str | None:
        """The id ``resume`` wants for the session Orbit's reader keeps as
        ``native_id``, its file at ``path`` (an agent whose resume wants
        something else, a path or nothing for a session it does not keep
        where its resume looks, says so here). None: this session cannot
        be reopened, and nothing must pretend it is. Never an id that would
        read as a flag."""
        if not self.reopens or not isinstance(native_id, str) or not _plain_id(native_id):
            return None
        return native_id

    @property
    def plugs(self) -> bool:
        """Orbit can be installed inside it: hooks, tool server, skills (an
        install shape and a hook dialect)."""
        return self.plug_off is None and self.install is not None and self.dialect is not None

    # ---- identity ----------------------------------------------------------

    @cached_property
    def manifest(self):
        """The app's manifest (``agent_os.agents.manifest.AgentManifest``), or
        None. Loading it imports yaml: never on the hook path."""
        if not self.manifest_file:
            return None
        from agent_os.agents.manifest import ManifestError, ManifestLoader
        pkg = importlib.import_module(MANIFEST_PACKAGE)
        path = os.path.join(os.path.dirname(pkg.__file__), MANIFEST_DIR, self.manifest_file)
        try:
            return ManifestLoader.load(path)
        except ManifestError:
            return None

    @property
    def command(self) -> str | None:
        """The agent's command, from its manifest."""
        m = self.manifest
        return m.runtime.command if m is not None else None

    def installed(self, home: str) -> bool:
        """On this machine: its session store has files, or its command is
        found (``find_command``). The store is looked at first."""
        reader = self.reader()
        if reader is not None:
            try:
                if reader.session_files(home):
                    return True
            except Exception:
                pass
        return self.find_command() is not None

    def find_command(self) -> str | None:
        """Where the agent's CLI is, in the app's order (``SetupEngine``): a
        desktop app that is the vendor's main distribution, the PATH, the
        manifest's ``auto_detect`` paths for this platform, then a desktop app
        behind a standalone CLI. None when none is found."""
        m = self.manifest
        if m is None or not m.runtime.command:
            return None
        hit = _desktop_app(m, "before_cli")
        if hit:
            return hit
        import shutil
        found = shutil.which(m.runtime.command)
        if found:
            return found
        for raw in (m.setup.auto_detect or {}).get(_os_name(), []) or []:
            for candidate in _auto_detect_candidates(raw):
                if os.path.isfile(candidate):
                    return candidate
        return _desktop_app(m, "after_cli")

    # ---- reading side ----------------------------------------------------

    def reader(self):
        """The app's ``HistorySource`` for this agent, unchanged; None when
        the app has no reader for it."""
        if not self.reader_module:
            return None
        return importlib.import_module(self.reader_module).SOURCE

    def setup_folders(self, home: str) -> list[str]:
        """The folders the app's quick setup list finds for this agent
        (``import_scanner.scan_importable_projects``), so their git roots can
        be looked up before it asks (``setup/routes.py``). May be empty."""
        return []

    @property
    def tokens(self) -> TokenReader | None:
        """The token reader; None: no figure for this agent (never zero)."""
        return None

    def conversation(self, path: str, *, handle: str | None = None, now: str | None = None,
                     native_id: str | None = None, rollout_path: str | None = None):
        """One native session file as the app's rows
        (``session_import.convert_transcript``: ``ConvertedTranscript`` with
        ``rows``, ``thread_record``, ``truncated``, ``last_activity``). Reads
        the file only; nothing is copied into a project. None when the app
        cannot convert this agent."""
        if not self.converts:
            return None
        # A reader of the plugin's own puts itself in the app's conversion
        # table when it loads (``own_reader.register``).
        self.reader()
        from agent_os.onboarding.session_import import convert_transcript
        return convert_transcript(self.slug, path, handle=handle, now=now,
                                  native_id=native_id, rollout_path=rollout_path)

    def last_round_tool_rows(self, transcript_path: str) -> list[dict] | None:
        """The file-writing tool calls of the session's most recent round, as
        the app's tool rows (``{"name", "arguments"}``, the shape
        ``worker_turn_changed_files`` reads), oldest first. ``[]``: the round
        wrote nothing; None: this agent's transcripts cannot tell."""
        return None

    def actions_after_last_words(self, transcript_path: str) -> list[dict] | None:
        """The tool calls the session made after the last text it wrote, in
        its last round, as ``{"name", "arguments"}`` rows, oldest first:
        what a session stopped in mid-work did that no reply describes.
        ``[]``: it ended on its words; None: this agent cannot tell."""
        return None

    def final_message(self, transcript_path: str, reply: str) -> tuple[int, int | None] | None:
        """Where the agent's final message starts in ``reply``, the text the
        search index keeps for the session's last turn (the app's conversion:
        the turn's text blocks joined with a blank line): ``(start, before)``,
        ``reply[start:]`` being the text after the turn's last tool call and
        ``reply[before:start]`` the last text block before that call (None:
        there was none). The launcher's second line is the final message
        (``dashboard/feed.py``). None: this agent's files cannot say, and the
        whole reply stands. Only the file's tail is read where it can be
        (``final_in``)."""
        return None

    def last_round_files(self, transcript_path: str) -> list[str] | None:
        """The paths the most recent round created or edited, as its tool
        calls name them (absolute where the transcript says so), each once.
        None: this agent cannot tell."""
        rows = self.last_round_tool_rows(transcript_path)
        if rows is None:
            return None
        from orbital_plugin.core.app_texts import _worker_tool_paths
        out: list[str] = []
        for row in rows:
            for path in _worker_tool_paths(row.get("name") or "", row.get("arguments")):
                if path not in out:
                    out.append(path)
        return out

    def round_changes(self, transcript_path: str, workspace: str) -> tuple[list[str], bool] | None:
        """The record step's gate, by the app's rule
        (``worker_turn_changed_files``): ``(files outside orbital/ the last
        round changed, relative to the workspace; whether it wrote one of the
        four memory files)``. A round that only talked gives ``([], False)``.
        None: this agent cannot tell."""
        rows = self.last_round_tool_rows(transcript_path)
        if rows is None:
            return None
        from orbital_plugin.core.app_texts import worker_turn_changed_files
        return worker_turn_changed_files(rows, workspace)

    # ---- plug-in side: start commands -------------------------------------

    def interactive_command(self, prompt: str | None = None) -> Launch | None:
        """The agent in its own interactive screen, with a first prompt."""
        if self.start is None or self.start.interactive is None:
            return None
        return self._launch(self.start.interactive, prompt, False)

    def headless_command(self, prompt: str) -> Launch | None:
        """One headless run that prints the answer and exits."""
        if self.start is None or self.start.headless is None:
            return None
        return self._launch(self.start.headless, prompt, self.start.headless_stdin_devnull)

    def acp_command(self) -> Launch | None:
        """The ACP server launch, where the app's manifest drives the agent
        over ACP (``transport: acp-sdk``): its command and arguments."""
        m = self.manifest
        if m is None or m.runtime.transport != "acp-sdk" or not m.runtime.command:
            return None
        return Launch((m.runtime.command, *m.runtime.args))

    # ---- plug-in side: living inside the agent (hooks, tools, dispatch) ----
    # Defaults say "cannot tell" or "not supported"; each agent's module
    # overrides what it can do.

    # How much context one hook may add before the agent cuts it, in the
    # agent's own measure (``context_size``), for every event unless
    # ``context_limit_for`` says otherwise (measured; None: not known,
    # nothing is trimmed).
    context_limit: int | None = None

    def context_limit_for(self, kind: str) -> int | None:
        """What a hook of event ``kind`` (``SESSION_START``, ``PROMPT``) may
        add before the agent cuts it, in ``context_size``'s measure. None: no
        cut known, nothing is trimmed."""
        return self.context_limit

    def context_size(self, text: str) -> int:
        """``text``'s size as the agent counts it against its limit:
        characters, unless the agent counts otherwise."""
        return len(text)

    def context_fits(self, kind: str, text: str) -> bool:
        """Whether ``text`` reaches the model whole from a hook of ``kind``."""
        limit = self.context_limit_for(kind)
        return limit is None or self.context_size(text) <= limit
    # What the user types for ``/continue``'s list in this agent, as the
    # prompt hook receives it (the first is the one shown in the list's
    # footer). Empty: the hook never sees it.
    continue_commands: tuple[str, ...] = ()
    # What the user types to open the dashboard in this agent (the plugin's
    # ``view`` skill; the first is the one the skill's own text names).
    # Empty: no such command.
    view_commands: tuple[str, ...] = ()
    # What the user types to make the session's folder a project (the
    # plugin's ``init`` skill). Empty: no such command.
    init_commands: tuple[str, ...] = ()

    def has_earlier_user_message(self, transcript_path: str | None, prompt: str) -> bool | None:
        """At the prompt event: whether the session already had a message
        from the user before this one (``prompt``, which may or may not be
        in the transcript yet). None: cannot tell, so the hook must not
        treat the message as the first."""
        return None

    def app_started(self, env, event, under_app: bool) -> bool | None:
        """Whether the Orbital app started this session (then the plugin
        does nothing in it, ``core/app_session.py``). ``env``: the process
        environment of the hook or tool server; ``event``: the hook's event,
        None in the tool server; ``under_app``: the process descends from
        the app's daemon. None: this agent cannot tell (never silenced)."""
        return None

    # The variables this agent sets for what runs inside one of its sessions
    # (its shell tool's commands, its hooks, its tool servers): a process
    # that has them was started from such a session. An entry ending in
    # ``*`` is a prefix. Never handed on to an agent Orbit opens for the
    # person, and dropped by the host and the launcher when they start
    # (``core/session_env.py``). Only the session's marks: a setting the
    # person may put in their own shell is not one.
    session_env: tuple[str, ...] = ()

    def write_times(self, session_path: str) -> list[tuple[str, str]]:
        """``[(file, when)]``: each write the session made to a file, with
        the record's time (ISO), by the same rule the reader counts edits
        and creates. The search finds a file by the words said around the
        write (``core/search.py``). Empty when this agent does not say."""
        return []

    def transcript_chunks(self, session_path: str) -> Iterator[bytes] | None:
        """The session's own files as they are on disk (the session's and,
        where the agent keeps them apart, its sub-agents'), as bytes in
        pieces: where ``core/artifacts.py`` looks for the names of the files
        a command made. None when this agent's files cannot be read so
        cheaply (it then has only the files its write tools wrote)."""
        return None

    def headless_run(self, session_path: str) -> bool:
        """Whether the session's own file says it was a headless run (a
        one-shot command nobody typed into: ``core/origin.py`` ranks it after
        the person's sessions). False when this agent does not say."""
        return False

    def session_can_write(self, event) -> bool | None:
        """Whether the session can write files (False in a read-only
        sandbox or a planning mode), from the hook's input and, where the
        input does not say, the transcript. None: cannot tell."""
        return None

    def dispatch_command(self, task: str, *, resume: str | None = None) -> Launch | None:
        """The headless run a dispatch starts: ``headless_command`` plus what
        reading its answer needs; ``resume`` continues that session (its
        native id). None: this agent cannot be dispatched to."""
        return None

    def read_headless_output(self, stdout: str) -> tuple[str, str | None, bool]:
        """``(answer, native session id or None, ok)`` from a
        ``dispatch_command`` run's stdout."""
        return stdout.strip(), None, True

    def headless_session_file(self, native_id: str, folder: str) -> str | None:
        """The session file of a headless run started in ``folder``, by its
        native id. None: not found or not known."""
        return None

    # ---- the launcher's feed (``dashboard/launcher.py``) --------------------
    # Only what the agent's own files say; never a guess.

    def live_state(self, sessions, home: str | None = None) -> dict[str, str] | None:
        """``{native id: "running" | "needs"}`` for those of ``sessions``
        (``(native id, session file)`` pairs) the agent's own files say are
        working now (``running``) or waiting on the person, for an approval
        or a question (``needs``); a session not in the answer is neither.
        None: this agent cannot say."""
        return None

    # ---- a task sent with no window (``core/sent.py``, docs/architecture.md
    # §39). One route: the launcher's send hands the task to the agent's own
    # background way here; when that way refuses it or is not there, the
    # caller opens the terminal behind the person as before. The agent owns
    # the process: Orbit only hands the task over, asks nothing on the
    # person's behalf and answers nothing.

    def send_unseen(self, folder: str, words: str, *, program: str, env: dict,
                    dry: bool = False) -> dict:
        """Hand ``words`` to the agent's own background way as a new session
        in ``folder``, no window made, with no permission flag (the agent's
        own settings decide whether it asks). ``program``: the agent's
        command line as the terminal would run it; ``env``: the person's own
        environment (``session_env.for_program``). The answer:
        ``{"native_id"}`` (the new session's id, None when not known) and,
        for a dry run, what would be done (``argv``, or the ``server``
        reached), nothing done. Raises :class:`NotSent` (the agent's words)
        when its way refuses the task or is not there; the default has no
        such way (``sends_unseen``)."""
        raise NotSent("it has no way to take a task with no window")

    @property
    def sends_unseen(self) -> bool:
        """It takes a task with no window (``send_unseen``)."""
        return _overrides(self, "send_unseen")

    def sent_state(self, native_ids: list[str]) -> dict[str, str] | None:
        """For sessions this agent took with no window whose state its own
        files cannot say (an approval held in its server's memory): asked of
        the agent now, ``{native id: "needs" | "running" | "done"}`` (a
        session not in the answer: not known). Asked only at the moments
        the lists look again (``LiveHistory.look_soon``), only about sessions
        not yet known done. None: nothing to ask (its files say it, through
        ``live_state``), or it cannot be asked now."""
        return None

    def held_command(self, native_id: str, path: str | None, *, live: bool = False) -> Launch | None:
        """The agent's own command that opens one of its sessions that its
        background holds now (running, waiting on the person, or done and
        kept), so the person can answer it or keep talking; it opens on the
        command line. ``live``: Orbit's last answer from the agent
        (``sent_state``) says it is running or waiting. None: not held; it
        opens by ``open_command`` where ``core/places.py`` says."""
        return None

    def room(self, sessions) -> dict | None:
        """What the agent's own session files last recorded about its usage
        windows: ``{"observed_at": ISO, "windows": [{"kind", "used_pct",
        "resets_at"}]}`` (``kind`` as the Orbital app names it:
        ``five_hour``, ``weekly``, …; ``used_pct`` 0-100 or None when the
        record names the window and no share), from ``sessions`` (this
        agent's ``HistorySession``s, newest first). None: no figure."""
        return None

    # ---- where the person works with it (``core/places.py``) ---------------
    # Two places: the command line in a terminal (``hostos.CLI``) and the
    # agent's desktop app (``hostos.APP``). Only what the agent's own files
    # and the installed app say.

    def desktop_apps(self) -> list:
        """The agent's desktop apps, as the app's ``DesktopApp``
        (``agent_os.agents.desktop_apps``): the manifest's, unless the
        module names its own."""
        m = self.manifest
        return list(m.setup.desktop_apps or []) if m is not None else []

    def desktop_app(self) -> str | None:
        """The path of the agent's desktop app on this computer, the first
        installed of ``desktop_apps``; None: none. May take a few seconds
        (Spotlight is asked): ``core/places.py`` keeps the answer."""
        from agent_os.agents.desktop_apps import find_desktop_app
        for app in self.desktop_apps():
            hit = find_desktop_app(app, _os_name())
            if hit is not None:
                return hit.app_path
        return None

    def session_place(self, path: str) -> str | None:
        """Where the session in ``path`` was started, as its own file says:
        ``hostos.APP`` (the desktop app), ``hostos.CLI`` (the command line
        in a terminal), or None (anything else: a headless run, another
        program driving the agent, or the file does not say). Reads the
        file's head only."""
        return None

    def app_link(self, folder: str | None, *, session: str | None = None) -> str | None:
        """The desktop app's own link that opens it on a new session in
        ``folder``, or on ``session`` (a native id of this agent) when it
        can open one; or ``folder`` itself, for an app that opens a folder
        handed to it (``open -a <app> <folder>``). ``folder`` None: a new
        session with no project, the app's plain new-session link (None: it
        has none, and the app itself is opened). Sends nothing: the person
        types. None: no such link (an app that can only be brought forward,
        with no folder, is a place to start in only when its module says
        so, ``app_only``)."""
        return None

    # ---- the short session (``core/short_session.py``) ---------------------
    # Reading: one session file as items. Landing: another agent's short
    # session made into a session of this agent. Opening: this agent's
    # interactive screen on a new session or one of its own, at a
    # permission level.

    def session_items(self, path: str, folder: str | None = None) -> list | None:
        """The session's messages and tool calls in order, as
        ``short_session.Item``s (the user's words cleaned by the app's rule,
        thinking and tool output never read). ``folder``: the session's
        folder, for relative paths (read from the file when None). None:
        this agent cannot; the short session is then made from
        ``conversation()``."""
        return None

    # Whether ``land_short_session`` makes sessions here (known without
    # making one).
    lands_short_sessions: bool = False

    def land_short_session(self, short, folder: str, *, place: str | None = None) -> str | None:
        """Make ``short`` (a ``ShortSession`` of another agent) a session of
        this agent in ``folder``, listed by the agent and opened by
        ``open_command(session=…)``: its native id. ``place``: where it is
        about to open (``hostos.APP`` or ``hostos.CLI``; None: not known), for
        an agent whose landing runs a program of its own, so the program
        that makes the session is the one that will open it. None: this
        agent cannot. Raises ``OSError`` or the agent's own error when it
        fails; never answers an id it could not make whole."""
        return None

    def carried(self, path: str):
        """When the session file at ``path`` is a short session Orbit landed
        here (``land_short_session``): its ``core.carried.Mark`` (where the
        person's own part begins, the original's ref when recorded). None
        for any other session. Cheap for those: it reads the file's head.
        ``core/carried.py`` holds the rule every reader applies to it."""
        return None

    @property
    def has_copies(self) -> bool:
        """Orbit puts copies of other agents' sessions here (landed on
        demand, or written ahead of time into its list), so its sessions
        are read by ``core/carried.py``'s rule."""
        return self.lands_short_sessions or self.lists_others

    # ---- other agents' sessions in this agent's own list (``core/listed.py``)
    # Written ahead of time, behind the person's switch. Whether this agent
    # can have them (known without writing one).
    lists_others: bool = False

    def relist(self, writes: list, removals: list[str], *, home: str | None,
               state: str | None = None) -> tuple[list, list]:
        """One pass's changes to this agent's list, at once (an agent whose
        route starts a program does so once per pass): ``writes``, each a
        :class:`ListJob`, and ``removals``, the paths of copies to remove.
        ``(results, removed)``: per write, ``(native id, path)`` (written),
        ``(native id, path, False)`` (left as it was: the route cannot
        update it), None (this agent cannot) or the exception
        (``FileExistsError`` with the path: a copy is there that Orbit does
        not know to be untouched); per removal, None (removed) or the
        exception. The default does one write or removal at a time."""
        results: list = []
        for job in writes:
            try:
                results.append(self.list_short_session(job.short, job.folder, home=home,
                                                       at=job.at, replace=job.replace))
            except (OSError, ValueError) as err:
                results.append(err)
        removed: list = []
        for path in removals:
            try:
                self.unlist(path)
                removed.append(None)
            except OSError as err:
                removed.append(err)
        return results, removed

    def list_short_session(self, short, folder: str, *, home: str | None, at: float,
                           replace: tuple | None = None) -> tuple[str, str] | None:
        """Write ``short`` (another agent's) into this agent's own session
        list for ``folder``, carrying the mark ``carried`` reads, titled as
        the original with its agent named where the list shows it, dated
        ``at`` (epoch seconds: the original's last activity) so the list
        sorts it there. The same original and folder always give the same
        session. ``replace``: rewrite the copy in place, only while its
        ``listed_fingerprint`` is still that (else ``FileExistsError``).
        ``(native id, path)``; None: this agent cannot."""
        return None

    def listed_fingerprint(self, path: str) -> tuple | None:
        """What a copy's file is now, compared with what Orbit wrote to know
        the person has not touched it (JSON-ready). None: it is gone."""
        return None

    def unlist(self, path: str) -> None:
        """Remove a copy written by ``list_short_session``. Raises
        ``OSError``."""
        raise OSError("this agent has no copies to remove")

    # The permission levels this agent maps to its own flags (``PERMISSIONS``).
    permission_levels: tuple[str, ...] = ()

    def permission_args(self, level: str) -> tuple[str, ...] | None:
        """The agent's own flags for a permission level; None when it has
        none for it."""
        return None

    def open_command(self, message: str | None, *, permission: str | None = None,
                     session: str | None = None) -> Launch | None:
        """The agent's interactive screen: a new session whose first message
        is ``message``, or (``session``: a native id of this agent's own)
        that session opened again with ``message`` sent in it; at the
        permission level's flags (None: the agent's own settings). None:
        this agent cannot open its own sessions (``resume``), or not with a
        message. The default reopens by ``resume`` and maps no level."""
        if session is not None:
            if not self.reopens or not _plain_id(session):
                return None
            return self._launch(tuple(p.replace("{session}", session) for p in self.resume),
                                message, False)
        return self.interactive_command(message)

    def installed_package(self, home: str | None = None) -> str | None:
        """Where the agent keeps an installed copy of the plugin's package
        (read only; ``install.installed_glob`` under the agent's home), or
        None when it is not installed or the place is not known."""
        if self.install is None or not self.install.installed_glob:
            return None
        import glob
        root = self.agent_home(home)
        if not root:
            return None
        # An uninstalled copy can stay in the cache for a while, marked
        # ``.orphaned_at`` (Claude Code, seen in scratch): not installed.
        hits = [h for h in glob.glob(os.path.join(root, self.install.installed_glob))
                if not os.path.exists(os.path.join(h, ".orphaned_at"))]
        hits.sort(key=lambda p: os.stat(p).st_mtime if os.path.exists(p) else 0, reverse=True)
        return hits[0] if hits else None

    def agent_home(self, home: str | None = None) -> str | None:
        """The agent's own configuration folder (honouring its variable)."""
        return None

    # ---- plug-in side: installing into the agent (``orbit install``,
    # ``orbit status``; core/install.py) -------------------------------

    def install_commands(self, marketplace: str) -> list[Launch] | None:
        """The agent's own commands that install the plugin from the
        marketplace folder ``marketplace`` (the plugin's ``plugin/``), in
        order, each run with stdin closed. None: not installable from a
        shell."""
        return None

    def uninstall_commands(self) -> list[Launch] | None:
        """The agent's own commands that take the plugin out again, in
        order, each run with stdin closed. None: not known."""
        return None

    def plugin_state(self, home: str | None = None) -> dict | None:
        """``{"installed": bool, "enabled": bool}`` from the agent's own
        files (read only). None: this agent's files are not read."""
        return None

    def hook_trust(self, home: str | None = None) -> dict | None:
        """Whether the agent trusts the installed plugin's hooks as they are
        now: ``{"hooks": n, "trusted": n trusted, "matches": bool}``. None:
        the agent asks no trust (or it is not known)."""
        return None

    def plugged_in(self, home: str | None = None) -> bool | None:
        """Orbit is installed and enabled in this agent (its own files, read
        only). None: it cannot be plugged into."""
        if not self.plugs:
            return None
        state = self.plugin_state(home) or {}
        return bool(state.get("installed")) and bool(state.get("enabled"))

    def user_step(self, home: str | None = None) -> str | None:
        """What the user must still do themselves before Orbit works inside
        this agent, in plain words; None when nothing (or when Orbit is not
        installed in it: installing is Orbit's step, not the user's)."""
        if not self.plugs:
            return None
        state = self.plugin_state(home) or {}
        if not state.get("installed"):
            return None
        if not state.get("enabled"):
            return f"Orbit is installed in {self.name} but switched off there: turn it on in " \
                   f"{self.name}'s plugin settings."
        trust = self.hook_trust(home)
        if trust is not None and not trust.get("matches"):
            return self.install.next_step or self.install.approval
        return None

    def current_session_id(self, env=None) -> str | None:
        """The native id of the session a command runs in, when the agent
        puts it in the environment of the commands it runs (its shell
        tool). None: not said."""
        return None

    def tool_server_session_id(self) -> str | None:
        """Inside the tool server: the native id of the session that started
        it, when the agent says (its environment). None: not said."""
        return None

    def tool_server_folder(self) -> str | None:
        """Inside the tool server: the folder of the session it serves, for
        an agent that starts its tool servers somewhere else (the home
        folder) and says the folder another way. Asked when the server
        starts and again at each tool call (the session may begin after the
        server). Never raises. None: the server's own working folder."""
        return None

    def package_manifest(self, *, name: str, version: str, description: str) -> dict:
        """The package's own manifest (``install.manifest``)."""
        return {"name": name, "version": version, "description": description}

    def marketplace_manifest(self, *, name: str, plugin: str, source: str, version: str,
                             description: str) -> dict | None:
        """The marketplace file (``install.marketplace``) listing the package
        at ``source`` (``./<package>``, relative to the marketplace root).
        None: this agent has no marketplace."""
        return None

    def hook_handler_extra(self, kind: str) -> dict:
        """Fields added to the hook handler for one event kind."""
        return {}

    def tool_server_extra(self) -> dict:
        """Fields added to the tool server's registration."""
        return {}

    def package_files(self, *, program: str | None = None,
                      env: dict | None = None) -> dict[str, str] | None:
        """The whole package as ``{path: text}``, for an agent whose package
        is not hooks, tool server and skills in the Claude Code and Codex
        form (``package.files`` gives this when it is not None). None: that
        form."""
        return None

    def _launch(self, template: tuple[str, ...], prompt: str | None, devnull: bool) -> Launch | None:
        cmd = self.command
        if not cmd:
            return None
        if prompt and "{prompt}" not in template:
            return None             # it takes no first message: never dropped unsaid
        argv = [cmd]
        for i, part in enumerate(template):
            if part.startswith("-") and not prompt and template[i + 1:i + 2] == ("{prompt}",):
                # The end of the flags (``--``), or the flag that takes the
                # message (``--prompt``), before a message there is none of.
                continue
            if part == "{prompt}":
                if prompt:
                    argv.append(prompt)
            elif part == "{prompt_flag}":
                m = self.manifest
                if m is None:
                    return None
                argv.append(m.runtime.prompt_flag)
            else:
                argv.append(part)
        return Launch(tuple(argv), devnull)

    # ---- reading side: what the user set up in the agent (the dashboard's
    # centre page; view only) ------------------------------------------------

    def connectors(self, home: str) -> list[dict] | None:
        """The tool servers (MCP) the user set up for this agent at user
        level, from the agent's own settings: ``[{"name", "kind": "command"
        | "url", "target"}]`` where ``target`` is only the bare command name
        or the URL's scheme and host (``safe_target``), never arguments,
        environment, headers, query strings or anything else that can hold a
        key. None: this agent's settings are not read."""
        return None

    def global_instructions(self, home: str) -> str | None:
        """The path of the agent's own global instruction file (whether or
        not it exists). None: the agent has none or it is not known."""
        return None

    # ---- what the agent can do ----------------------------------------------

    def capabilities(self) -> dict[str, bool]:
        """Which features this agent gets, derived from which pieces the
        adapter has (no file is read and no manifest loaded)."""
        d = self.dialect
        return {
            "sessions": self.reads,
            "tokens": self.reads and self.tokens is not None,
            "conversation": self.reads and self.converts,
            "load": self.plugs and self.load_event is not None
                    and self.load_event in d.adds_context,
            "record": self.plugs and self.record_off is None and d.can_block_stop
                      and _overrides(self, "last_round_tool_rows")
                      and (self.record_via != RECORD_BY_REPLY or d.gives_last_reply),
            "tools": self.plugs and self.install.tool_server is not None,
            "dispatch_to": self.start_off is None and self.start is not None
                           and self.start.headless is not None,
            "start": self.starts,
            "continue_into": self.receives,
        }

    def info(self) -> dict:
        """``{slug, name, capabilities}``, JSON-ready."""
        return {"slug": self.slug, "name": self.name, "capabilities": self.capabilities()}


# --------------------------------------------------------------------------
# Helpers for the adapters
# --------------------------------------------------------------------------


def _overrides(adapter: AgentAdapter, method: str) -> bool:
    return getattr(type(adapter), method) is not getattr(AgentAdapter, method)


def _plain_id(value: str) -> bool:
    """A session id or path that is one plain argument: not empty, not read
    as a flag, no line break, nothing a template would read as its own."""
    return bool(value) and not value.startswith("-") and not any(c in value for c in "\n\r\x00{}")


def _os_name() -> str:
    """The app's platform names (``daemon_v2.models.detect_os``)."""
    from orbital_plugin.core import hostos
    return hostos.current().name


# Where an agent with no app manifest has its command line when this
# process's own path lacks it (a login item's path is short): Homebrew's, the
# usual local folder, the home's ``.local/bin``. And where desktop apps sit,
# by bundle name. Plain ``stat`` calls: cheap enough for ``found``.
COMMAND_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "~/.local/bin")
APP_DIRS = ("/Applications", "~/Applications")


def find_program(*names: str) -> str | None:
    """The first of ``names`` on this process's path, else in
    ``COMMAND_DIRS``, as an executable file; None when none is there."""
    import shutil
    for name in names:
        hit = shutil.which(name)
        if hit:
            return hit
    for folder in COMMAND_DIRS:
        for name in names:
            path = os.path.join(os.path.expanduser(folder), name)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
    return None


def find_app(*bundles: str) -> str | None:
    """The first of ``bundles`` (``"Name.app"``) in ``APP_DIRS``; None."""
    for folder in APP_DIRS:
        for bundle in bundles:
            path = os.path.join(os.path.expanduser(folder), bundle)
            if os.path.isdir(path):
                return path
    return None


def mac_app(label: str, bundle_id: str, bundle: str, executable: str):
    """One desktop app as the app's ``DesktopApp`` (macOS), for an adapter's
    ``desktop_apps``."""
    from agent_os.agents.desktop_apps import DesktopApp, DesktopAppPlatform
    return DesktopApp(label=label, platforms={"macos": DesktopAppPlatform(
        executable=executable, bundle_ids=[bundle_id], app_names=[bundle])})


class CommandLine(AgentAdapter):
    """An agent the plugin knows by its command line alone (no app manifest):
    ``command`` and any other names it is installed under (``aliases``);
    found when one of them is (``find_program``). Opened bare: its own
    interactive screen with nothing typed (``StartShape(interactive=())``),
    unless the module says otherwise."""
    aliases: tuple[str, ...] = ()
    start = StartShape(interactive=())

    def find_command(self) -> str | None:
        return find_program(self.command, *self.aliases)


class DesktopOnly(AgentAdapter):
    """An agent that is only a desktop app here: found when the app is
    (``find_app``; ``find_command`` answers the app's path, as Antigravity's
    does for its app), with no command line and so no terminal place."""
    bundle: str = ""                 # "Name.app"
    bundle_id: str = ""
    executable: str = ""             # inside the bundle

    def find_command(self) -> str | None:
        return find_app(self.bundle)

    def desktop_apps(self) -> list:
        return [mac_app(self.name, self.bundle_id, self.bundle, self.executable)]


def _auto_detect_candidates(raw: str) -> list[str]:
    """One manifest ``auto_detect`` entry, expanded as the app does
    (``SetupEngine``: ``~`` and environment variables, then ``*`` as a glob,
    newest first)."""
    expanded = os.path.expandvars(os.path.expanduser(raw))
    if "*" not in expanded:
        return [expanded]
    import glob

    def mtime(p: str) -> float:
        try:
            return os.stat(p).st_mtime
        except OSError:
            return 0.0
    return sorted(glob.glob(expanded), key=mtime, reverse=True)


def _desktop_app(manifest, order: str) -> str | None:
    apps = [a for a in (manifest.setup.desktop_apps or []) if a.order == order]
    if not apps:
        return None
    from agent_os.agents.desktop_apps import find_desktop_app
    for app in apps:
        hit = find_desktop_app(app, _os_name())
        if hit is not None:
            return hit.executable
    return None


def file_chunks(paths: list[str], *, chunk: int = 1 << 22) -> Iterator[bytes]:
    """The bytes of each file in turn, in pieces of ``chunk``; a compressed
    one (``.zst``) decompressed. A file that cannot be read is skipped."""
    for path in paths:
        try:
            if path.endswith(".zst"):
                import zstandard
                with open(path, "rb") as raw, \
                        zstandard.ZstdDecompressor().stream_reader(raw, read_across_frames=True) as fh:
                    while piece := fh.read(chunk):
                        yield piece
            else:
                with open(path, "rb") as fh:
                    while piece := fh.read(chunk):
                        yield piece
        except Exception:
            continue
        yield b"\n"


def raw_lines_newest_first(path: str, *, chunk: int = 1 << 16) -> Iterator[bytes]:
    """The non-empty lines of a file as bytes, last line first, read from the
    end so a hook pays for the last round, not the whole session. A line of
    many MB (tool output, an image) is gathered in pieces, never copied over
    and over. A compressed file (``.zst``) is read whole through the app's
    ``open_text``."""
    if path.endswith(".zst"):
        from agent_os.onboarding.sources._common import open_text
        with open_text(path) as fh:
            lines = fh.read().splitlines()
        for line in reversed(lines):
            if line.strip():
                yield line.encode("utf-8")
        return
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        pos = fh.tell()
        pending: list[bytes] = []       # pieces of the line being gathered, latest first
        while pos > 0:
            step = min(chunk, pos)
            pos -= step
            fh.seek(pos)
            parts = fh.read(step).split(b"\n")
            if len(parts) == 1:
                pending.append(parts[0])
                continue
            tail = parts[-1] + b"".join(reversed(pending))
            if tail.strip():
                yield tail
            for raw in reversed(parts[1:-1]):
                if raw.strip():
                    yield raw
            pending = [parts[0]]
        first = b"".join(reversed(pending))
        if first.strip():
            yield first


def lines_newest_first(path: str, *, chunk: int = 1 << 16) -> Iterator[str]:
    """``raw_lines_newest_first``, decoded (UTF-8, damaged bytes replaced)."""
    for raw in raw_lines_newest_first(path, chunk=chunk):
        yield raw.decode("utf-8", "replace")


def json_lines_newest_first(path: str, want: Callable[[bytes], bool] | None = None) -> Iterator[dict]:
    """The file's JSON objects, last first. ``want`` sees each raw line before
    it is decoded or parsed and can skip it; a line that is not a JSON object
    (a half-written last line) is skipped."""
    import json
    for raw in raw_lines_newest_first(path):
        if want is not None and not want(raw):
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            try:
                rec = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
        if isinstance(rec, dict):
            yield rec


# --------------------------------------------------------------------------
# The final message of a turn (``AgentAdapter.final_message``)
# --------------------------------------------------------------------------

SAID = "say"            # one text block (or one message) of the agent's
CALLED = "tool"         # one tool call
FINAL = "final"         # a text the agent's own file marks as its final answer
# How many turns back from the file's end a turn is looked for whose text is
# the index's reply (Orbit's own record turns after it are dropped by the
# app's conversion, so the reply's turn need not be the file's last).
FINAL_TURNS = 12


def _flat(text: str) -> str:
    return " ".join(text.split())


def final_in(reply: str, turns) -> tuple[int, int | None] | None:
    """``AgentAdapter.final_message`` from an agent's own turns: ``turns``,
    newest first, each its events in order as ``(kind, text)`` (``SAID`` and
    ``FINAL`` with the text, ``CALLED`` with None). The reply's turn is the
    first, at most ``FINAL_TURNS`` back, whose text blocks joined are the
    reply's end, or end with the reply (the agent's own turn boundaries need
    not be the conversion's exactly). Its final message: from its last
    ``FINAL`` text when the file marks one, else the blocks after its last
    tool call; found in the reply by its words, so the joining's whitespace
    does not matter. None: no such turn, or the final message is not in the
    reply."""
    want = _flat(reply)
    if not want:
        return None
    for n, events in enumerate(turns):
        if n >= FINAL_TURNS:
            return None
        texts = [t.strip() for k, t in events if k in (SAID, FINAL) and t and t.strip()]
        if not texts:
            continue
        joined = _flat("\n\n".join(texts))
        if not (want.endswith(joined) or joined.endswith(want)):
            continue
        last_tool = max((i for i, (k, _t) in enumerate(events) if k == CALLED), default=-1)
        finals = [i for i, (k, _t) in enumerate(events) if k == FINAL]
        cut = finals[-1] if finals else last_tool + 1
        final = [t.strip() for k, t in events[cut:] if k in (SAID, FINAL) and t and t.strip()]
        before = [t.strip() for k, t in events[:cut] if k in (SAID, FINAL) and t and t.strip()]
        return _place(reply, final, before[-1] if before else None)
    return None


def _place(reply: str, final: list[str], before: str | None) -> tuple[int, int | None] | None:
    """``(start, before)`` of the final message's blocks (and of the block
    before them) in ``reply``: the final message is the reply's end."""
    if not final:
        start = len(reply.rstrip())             # the turn ended on a tool call
    else:
        start = _tail_at(reply, final[0], "\n\n".join(final))
        if start is None:
            return None
    at = None
    if before:
        head = reply[:start]
        i = head.rstrip().rfind(before)
        if i >= 0 and not head[i + len(before):].strip():
            at = i
    return start, at


def _tail_at(reply: str, first: str, whole: str) -> int | None:
    """Where ``whole`` (beginning with ``first``) starts as the end of
    ``reply``, compared word for word; the reply's own start of it. The whole
    reply when ``whole`` is longer (the reply's turn began inside it)."""
    flat_reply, flat_whole = _flat(reply), _flat(whole)
    if not flat_reply.endswith(flat_whole):
        return 0 if flat_whole.endswith(flat_reply) else None
    i = reply.rfind(first)
    while i >= 0:
        if _flat(reply[i:]) == flat_whole:
            return i
        i = reply.rfind(first, 0, i)
    return None


def epoch_iso(value) -> str | None:
    """Unix seconds as ISO-8601 UTC; None when absent or not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    from datetime import datetime, timezone
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def safe_target(spec) -> tuple[str, str | None]:
    """``(kind, target)`` of one tool-server entry of an agent's settings,
    keeping only what cannot hold a key: for a command, its bare name (the
    file name of the first word, no arguments); for a URL, its scheme and
    host (and port), no user, path, query or fragment. Everything else in the
    entry (args, env, headers, tokens) is never looked at. ``target`` is None
    when the entry has neither."""
    if not isinstance(spec, dict):
        return "command", None
    url = spec.get("url") or spec.get("serverUrl")
    if isinstance(url, str) and url.strip():
        from urllib.parse import urlsplit
        try:
            parts = urlsplit(url.strip())
            host = parts.hostname
            port = parts.port
        except ValueError:
            return "url", None
        if not parts.scheme or not host:
            return "url", None
        if ":" in host:
            host = f"[{host}]"
        return "url", f"{parts.scheme.lower()}://{host}" + (f":{port}" if port else "")
    command = spec.get("command")
    if isinstance(command, str) and command.strip():
        first = command.strip().split()[0]
        name = os.path.basename(first.replace("\\", "/").rstrip("/"))
        return "command", name or None
    return "command", None
