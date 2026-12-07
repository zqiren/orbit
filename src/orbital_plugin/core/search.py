# SPDX-License-Identifier: GPL-3.0-or-later
"""Search over what the user and the agents said in every session of the
setup's projects, the files those sessions made, and the projects' names.

One SQLite file in the plugin's state folder (``search.sqlite``, owner-only:
it holds session text). It is a cache: deleting it loses nothing, the next
``refresh`` builds it again.

* **What is indexed.** The sessions the dashboard's analysis places in the
  projects of the shared setup (``LiveHistory.dashboard_analysis``, so the
  Orbital app's own sessions count), hidden agents left out; and every other
  session the dashboard's rule keeps (not noise), in no project
  (``elsewhere``, its own folder as ``workspace``), for the launcher
  (``dashboard/feed.py``). ``search`` and ``recent`` leave those out, so the
  dashboard's search and the `/continue` list are what they were. Per
  session: one row (title, project, time), one
  per artifact it created or edited (the readers' ``edits`` and
  ``creates``) and one per artifact its commands made (``made``,
  core/artifacts.py: looked for once when the session is read, and again
  only when its file, its placement or that rule changes), and its words as the app's conversion gives them
  (``adapter.conversation(path).rows``): the user's messages and the
  agents' replies, tool output and Orbital's injected turns already left out
  by the app; the reply's ``(tools: …)`` line is dropped here. A copy Orbit
  landed in an agent (``core/carried.py``) is indexed only once the person
  continued it, with only the words after its mark and its original as
  ``parent``. And where the agent's final message starts in the session's
  last reply (``final_of``, ``AgentAdapter.final_message``: the launcher's
  second line, docs/architecture.md §41), as offsets into that reply, the
  words not copied.
* **The app's caps.** The conversion keeps the newest 400 turns and 2 MB of
  replies per session (``session_import.MAX_TURNS``, ``MAX_REPLY_BYTES``);
  older words of a longer session are not in the index.
* **Chinese.** SQLite's ``unicode61`` tokenizer keeps a run of Chinese
  characters as one token, and ``trigram`` cannot match fewer than three
  characters. So every run of CJK characters is folded, before it reaches
  the tokenizer, into its overlapping pairs ("鲸鱼笔记" -> "鲸鱼 鱼笔 笔记"),
  for the text and the query alike; a Chinese word of two characters is one
  token and a longer phrase is a phrase of pairs. Latin text is left to
  ``unicode61`` (case and accents folded; ``.``, ``-``, ``_`` and ``/``
  split a file name into a phrase). Needs FTS5 and nothing newer: no
  trigram tokenizer, no contentless delete.
* **Refreshing.** Only files whose size or modification time changed are
  read again. One refresher at a time (an OS lock beside the file; a second
  one returns at once); each session is replaced in one transaction, so a
  reader (WAL) sees a session either whole or not at all, never half. A
  ``budget_seconds`` refresh does the newest sessions first and stops in
  time; the rest follow at the next refresh (``complete`` says whether the
  index has every session).
* **Who refreshes.** The open dashboard after its scan
  (``dashboard/search_routes.py``) and the tool server at start, in the
  background. Never a hook; a hook only reads it, for the `/continue` list
  (``recent``, ``core/recap.py``).
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
import time
from dataclasses import dataclass, field

from orbital_plugin.core import hostos, paths

INDEX_FILE = "search.sqlite"
LOCK_FILE = "search.lock"
# Bumped when the schema or the folding changes: an index of another
# version is deleted and built again.
SCHEMA = 2
# The copies rule (core/carried.py) an index's words were read by.
CARRIED = "2"
# The rule each session's final message was found by (``final_of``): an
# index of another has every session's looked for again, its words kept.
FINAL_RULE = "1"


def made_rule() -> str:
    """The rule a session's files made by its commands were found by
    (core/artifacts.py): a session found by another is looked at again at
    the next refresh, its words not re-read."""
    from orbital_plugin.core import artifacts
    return "1+pages" if artifacts.PAGES_BY_COMMAND else "1"

SNIPPET_CHARS = 60          # around the match, each side
CANDIDATES = 4000           # matching turns ranked before grouping by session
TITLE_MAX = 200

# --------------------------------------------------------------------------
# Folding CJK into pairs
# --------------------------------------------------------------------------

# Han (with extensions and compatibility forms), kana, Hangul syllables.
_CJK = ("぀-ヿ㐀-䶿一-鿿豈-﫿가-힯"
        "\U00020000-\U0002fa1f")
_CJK_RUN = re.compile(f"[{_CJK}]+")
_CJK_CHAR = re.compile(f"[{_CJK}]")


def _pairs(run: str) -> str:
    if len(run) == 1:
        return f" {run} "
    return " " + " ".join(run[i:i + 2] for i in range(len(run) - 1)) + " "


def fold(text: str) -> str:
    """The text as the index tokenizes it: every CJK run as its overlapping
    pairs, separated by spaces; everything else unchanged."""
    return _CJK_RUN.sub(lambda m: _pairs(m.group(0)), text or "")


# --------------------------------------------------------------------------
# The query
# --------------------------------------------------------------------------

_GROUP_RE = re.compile(r'"([^"]*)"|(\S+)')
# What unicode61 keeps as a token: letters, numbers, private use.
_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


@dataclass
class Query:
    """A parsed query: the FTS5 expression, the groups as typed (for
    snippets and file names), and whether anything is searchable."""
    expr: str = ""
    groups: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.expr)


def parse(query: str) -> Query:
    """Each word, or each ``"quoted phrase"``, is one group; every group must
    match. A group is a phrase of its tokens (so ``front-page-report.md``
    finds that file name and ``鲸鱼笔记`` that phrase). The last group, if it
    ends in a Latin letter or digit, also matches as a prefix (typing in the
    search box). A single CJK character matches the pairs it begins."""
    raw = [m.group(1) if m.group(1) is not None else m.group(2)
           for m in _GROUP_RE.finditer(query or "")]
    groups = [g.strip() for g in raw if g and g.strip()]
    parts: list[str] = []
    kept: list[str] = []
    for i, g in enumerate(groups):
        phrase = group_phrase(g, last=i == len(groups) - 1)
        if phrase is None:
            continue
        parts.append(phrase)
        kept.append(g)
    return Query(" AND ".join(parts), kept)


def group_phrase(group: str, *, last: bool) -> str | None:
    """One group's FTS5 expression, as ``parse`` writes it (``last``: the
    group typed last, which also matches as a prefix), or None when it has
    nothing searchable. The launcher's lists match each typed word through
    this (``dashboard/feed.py``)."""
    tokens = _TOKEN_RE.findall(fold(group))
    if not tokens:
        return None
    phrase = '"' + " ".join(tokens).replace('"', '""') + '"'
    if len(tokens) == 1 and len(tokens[0]) == 1 and _CJK_CHAR.match(tokens[0]):
        phrase += " *"
    elif last and not _CJK_CHAR.match(tokens[-1][-1]) and group[-1].isalnum():
        phrase += " *"
    return phrase


# --------------------------------------------------------------------------
# What is indexed
# --------------------------------------------------------------------------


@dataclass
class Placed:
    """One session to index, as the dashboard's analysis places it."""
    agent: str
    native_id: str
    path: str
    title: str
    project: str            # the setup's project id (what the front page uses)
    workspace: str
    at: str | None          # last activity, ISO UTC
    files: list[str] = field(default_factory=list)   # created or edited
    # Why the session stopped when it did not finish (the readers' ``stop``
    # cause: a usage limit, an error, an interrupt), else None.
    stopped: str | None = None
    # Started by an agent, not the person (core/origin.py), and the ref of
    # the session that started it when that is known.
    by_agent: bool = False
    parent: str | None = None
    # In no project of the setup (``placed(..., sessions=…)``): then
    # ``project`` is "" and ``workspace`` the session's own folder. The
    # readers before the launcher (``search``, ``recent``) leave these out.
    elsewhere: bool = False
    # The person's last message and the session's start (the launcher's
    # unread rule, core/seen.py).
    user_at: str | None = None
    started: str | None = None
    # A copy Orbit landed here that the person continued (core/carried.py):
    # only its words after the mark are indexed, and ``parent`` is the
    # original when its ref was recorded.
    copy: bool = False
    # Where the files its commands made are looked for (core/artifacts.py
    # ``folders``: its project folder and the folder it ran in).
    roots: tuple[str, ...] = ()

    @property
    def ref(self) -> str:
        return f"{self.agent}:{self.native_id}"


def placed(analysis, env, registry: list[dict], hidden=(), sessions=None) -> list[Placed]:
    """The sessions of the setup's non-scratch projects in the dashboard's
    ``analysis``, the ``hidden`` agents left out, each once. With
    ``sessions`` (every session read, as the history has them), also every
    one of those in no project that the dashboard's rule keeps (not noise),
    as ``elsewhere``, in its own folder: the launcher lists every session.
    Both refreshers pass it (``_setup`` and ``dashboard/search_routes.py``):
    a refresh removes what it is not given."""
    from agent_os.onboarding.import_scanner import path_key

    from orbital_plugin.core import origin
    if analysis is None:
        return []
    hidden = set(hidden or ())
    by_folder = {path_key(root): fp for root, fp in analysis.projects.items()}
    out: list[Placed] = []
    seen: set[tuple[str, str]] = set()
    for p in registry or []:
        if not isinstance(p, dict) or p.get("is_scratch") or not p.get("workspace"):
            continue
        workspace = p["workspace"]
        fp = by_folder.get(path_key(workspace))
        if fp is None:
            continue
        pid = p.get("project_id") or workspace
        started = origin.started_by([s for s in fp.sessions if s.agent not in hidden], workspace)
        for s in fp.sessions:
            if s.agent in hidden or (s.agent, s.native_id) in seen:
                continue
            seen.add((s.agent, s.native_id))
            out.append(_one(s, env, started, project=pid, workspace=workspace))
    if sessions is not None:
        out += _elsewhere(sessions, env, hidden, seen)
    return out


def _one(s, env, started: dict, *, project: str, workspace: str, elsewhere: bool = False) -> Placed:
    from orbital_plugin.core import artifacts as artifact_rule, carried
    title = " ".join((s.title or s.first_user_text or "").split())[:TITLE_MAX]
    files = sorted(artifact_rule.of_session(s, env))     # core/artifacts.py
    copy = carried.of(s.agent, s.path)
    return Placed(agent=s.agent, native_id=s.native_id, path=s.path, title=title,
                  project=project, workspace=workspace,
                  at=s.ended_at or s.last_user_at, files=files,
                  stopped=s.stop.cause if s.stop is not None else None,
                  by_agent=(s.agent, s.native_id) in started,
                  parent=started.get((s.agent, s.native_id))
                  or (copy.mark.source if copy is not None else None),
                  elsewhere=elsewhere, user_at=s.last_user_at, started=s.started_at,
                  copy=copy is not None,
                  roots=artifact_rule.folders(workspace, s.cwd, env))


def _elsewhere(sessions, env, hidden: set, seen: set) -> list[Placed]:
    """The sessions in no project: the dashboard's noise rule
    (``counted_on_dashboard``, ``is_noise``) still applies, grouped by their
    own folder for who started them (core/origin.py)."""
    from agent_os.onboarding.history import is_noise

    from orbital_plugin.core import origin
    from orbital_plugin.core.live import counted_on_dashboard
    by_folder: dict[str, list] = {}
    for s in counted_on_dashboard([s for s in sessions if s.agent not in hidden]):
        if (s.agent, s.native_id) in seen or is_noise(s, env):
            continue
        seen.add((s.agent, s.native_id))
        by_folder.setdefault(os.path.normpath(s.cwd) if s.cwd else "", []).append(s)
    out = []
    for folder, group in by_folder.items():
        started = origin.started_by(group, folder or None)
        out += [_one(s, env, started, project="", workspace=folder, elsewhere=True)
                for s in group]
    return out


def _inside(path: str, folder: str) -> bool:
    folder = folder.rstrip(os.sep)
    return path == folder or path.startswith(folder + os.sep)


def projects_of(registry: list[dict]) -> list[dict]:
    out = []
    for p in registry or []:
        if not isinstance(p, dict) or p.get("is_scratch") or not p.get("workspace"):
            continue
        ws = p["workspace"]
        out.append({"id": p.get("project_id") or ws,
                    "name": p.get("name") or os.path.basename(ws.rstrip(os.sep)) or ws,
                    "workspace": ws})
    return out


def _setup(state: str | None):
    """``(sessions to index, projects)`` worked out here: the app's history
    scan (with the plugin's scan cache), the dashboard's analysis of it, and
    the shared setup. What a process without the open window uses."""
    from agent_os.onboarding.history import HistoryScanner, analyze

    from orbital_plugin.core.live import counted_on_dashboard, warm_git_roots
    from orbital_plugin.core.scan import SOURCES
    from orbital_plugin.setup.store import StoreError, choose_route
    try:
        route = choose_route()
        registry = route.projects()
        hidden = set(route.hidden_agents())
    except StoreError:
        return [], []
    from orbital_plugin.core.scan import prepare_cache
    prepare_cache(state)
    scanner = HistoryScanner(state or paths.state_dir(), home=paths.scan_home(),
                             sources=list(SOURCES))
    sessions = counted_on_dashboard([s for s in scanner.collect() if s.agent not in hidden])
    env = scanner.env()
    warm_git_roots(sessions, env)
    return (placed(analyze(sessions, env), env, registry, hidden, sessions=sessions),
            projects_of(registry))


# --------------------------------------------------------------------------
# The file
# --------------------------------------------------------------------------


def index_path(state: str | None = None) -> str:
    return os.path.join(state or paths.state_dir(), INDEX_FILE)


_DDL = f"""
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS sessions(
  id INTEGER PRIMARY KEY, ref TEXT UNIQUE NOT NULL, agent TEXT NOT NULL,
  native_id TEXT NOT NULL, path TEXT NOT NULL, size INTEGER, mtime_ns INTEGER,
  title TEXT, project TEXT, workspace TEXT, wkey TEXT, at TEXT, turns INTEGER,
  truncated INTEGER);
CREATE TABLE IF NOT EXISTS turns(
  id INTEGER PRIMARY KEY, session INTEGER NOT NULL, n INTEGER, role TEXT, text TEXT,
  msg INTEGER, at TEXT, round INTEGER);
CREATE INDEX IF NOT EXISTS turns_session ON turns(session);
CREATE INDEX IF NOT EXISTS sessions_wkey ON sessions(wkey);
CREATE TABLE IF NOT EXISTS artifacts(session INTEGER NOT NULL, path TEXT, name TEXT,
  rounds TEXT);
CREATE INDEX IF NOT EXISTS artifacts_session ON artifacts(session);
CREATE INDEX IF NOT EXISTS artifacts_path ON artifacts(path);
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT, workspace TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
  body, content='', tokenize='unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE IF NOT EXISTS titles_fts USING fts5(
  body, content='', tokenize='unicode61 remove_diacritics 2');
"""


def _owner_only(path: str) -> None:
    for p in (path, path + "-wal", path + "-shm"):
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass


def _connect(path: str, *, write: bool) -> sqlite3.Connection:
    if write:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.exists(path):
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
        con = sqlite3.connect(path, timeout=10.0, isolation_level=None)
    else:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0,
                              isolation_level=None)
    con.execute("PRAGMA busy_timeout = 5000")
    return con


def _open_for_writing(path: str) -> sqlite3.Connection:
    con = _connect(path, write=True)
    try:
        version = con.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
    except sqlite3.DatabaseError:
        version = None
    if version is not None and version[0] != str(SCHEMA):
        con.close()
        for p in (path, path + "-wal", path + "-shm"):
            try:
                os.remove(p)
            except OSError:
                pass
        con = _connect(path, write=True)
    con.execute("PRAGMA journal_mode = WAL")
    con.execute("PRAGMA synchronous = NORMAL")
    con.executescript(_DDL)
    _add_columns(con)
    con.execute("INSERT OR REPLACE INTO meta VALUES('schema', ?)", (str(SCHEMA),))
    _owner_only(path)
    return con


# Columns added after schema 1 shipped: added in place, so an existing index
# is kept (its rows get the value at their next refresh, words not re-read).
_ADDED_COLUMNS = (("sessions", "stopped", "TEXT"),
                  # The session page's index of the message a turn is
                  # (dashboard/session.py: ``shape``), so a hit opens there.
                  # A session indexed before it existed is read again once.
                  ("turns", "msg", "INTEGER"),
                  # Started by an agent (core/origin.py), and by which session.
                  ("sessions", "by_agent", "INTEGER"),
                  ("sessions", "parent", "TEXT"),
                  # The launcher (dashboard/launcher.py): sessions in no
                  # project, the person's last message, the start, and when
                  # each file was last written.
                  ("sessions", "elsewhere", "INTEGER"),
                  ("sessions", "user_at", "TEXT"),
                  ("sessions", "started", "TEXT"),
                  ("artifacts", "wrote_at", "TEXT"),
                  # A file one of the session's commands made (core/artifacts.py
                  # ``made_by_commands``), not its write tools; whether it was
                  # born while the session ran; the rule the session's were
                  # found by (``made_rule``).
                  ("artifacts", "made", "INTEGER"),
                  ("artifacts", "created", "INTEGER"),
                  ("sessions", "made", "TEXT"),
                  # Where the agent's final message starts in the session's
                  # last reply (``turns``: its last assistant row), and the
                  # text block before it (``AgentAdapter.final_message``):
                  # the launcher's second line (dashboard/feed.py). NULL: not
                  # looked for yet (found at the next refresh, reading only
                  # the file's tail, words not re-read); -1: the agent's
                  # files cannot say, the whole reply stands.
                  ("sessions", "final_at", "INTEGER"),
                  ("sessions", "before_at", "INTEGER"))


def _columns(con: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


def _add_columns(con: sqlite3.Connection) -> None:
    for table, name, kind in _ADDED_COLUMNS:
        if name not in _columns(con, table):
            con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


class _Lock:
    """One refresher at a time, across processes: an OS lock the system
    releases when the process ends, however it ends."""

    def __init__(self, path: str):
        self.path = path
        self._fh = None

    def acquire(self) -> bool:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        fh = open(self.path, "a+")
        try:
            hostos.current().try_lock_exclusive(fh)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        return True

    def release(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None


# --------------------------------------------------------------------------
# Refresh
# --------------------------------------------------------------------------

_TOOLS_LINE = re.compile(r"(?:\A|\n\n)\(tools: [^\n]*\)\Z")


def conversation_turns(agent: str, path: str, native_id: str | None = None, *,
                       with_message: bool = False) -> tuple[list[tuple], bool]:
    """``([(role, text)], truncated)``: the session's words as the app's
    conversion gives them, user and assistant, in order. ``with_message``:
    ``(role, text, message, at)``, ``message`` being the index the session
    page gives that message (``dashboard/session.py``: ``shape`` counts every
    user row and every reply row, empty ones too) and ``at`` the row's time."""
    from orbital_plugin.core import agents
    adapter = agents.get(agent)
    if adapter is None:
        return [], False
    conv = adapter.conversation(path, native_id=native_id)
    if conv is None:
        return [], False
    from orbital_plugin.core import carried
    after = carried.after_mark(agent, path, conv.rows)    # a copy: its own words only
    keep = {id(r) for r in after} if after is not conv.rows else None
    out: list[tuple] = []
    message = -1
    for row in conv.rows:
        role = row.get("role")
        meta = row.get("_meta") if isinstance(row.get("_meta"), dict) else {}
        if role == "user" or meta.get("event") == "sub_agent_terminal":
            message += 1            # as the session page counts its messages
        if role == "user":
            text = row.get("content")
            who = "user"
        elif role == "system" and meta.get("event") == "sub_agent_terminal":
            text = meta.get("reply")
            who = "assistant"
        else:
            continue
        if not isinstance(text, str):
            continue
        text = _TOOLS_LINE.sub("", text).strip()
        if text and (keep is None or id(row) in keep):
            out.append((who, text, message, row.get("timestamp")) if with_message
                       else (who, text))
    return out, bool(conv.truncated)


def _delete_session(con: sqlite3.Connection, sid: int) -> None:
    for tid, text in con.execute("SELECT id, text FROM turns WHERE session=?", (sid,)).fetchall():
        con.execute("INSERT INTO turns_fts(turns_fts, rowid, body) VALUES('delete', ?, ?)",
                    (tid, fold(text)))
    row = con.execute("SELECT title FROM sessions WHERE id=?", (sid,)).fetchone()
    if row is not None:
        con.execute("INSERT INTO titles_fts(titles_fts, rowid, body) VALUES('delete', ?, ?)",
                    (sid, fold(row[0] or "")))
    con.execute("DELETE FROM turns WHERE session=?", (sid,))
    con.execute("DELETE FROM artifacts WHERE session=?", (sid,))
    con.execute("DELETE FROM sessions WHERE id=?", (sid,))


def _rounds_of(times: list[float], starts: list) -> str | None:
    """The rounds (``turns.round``: 1 from the first user turn) the writes at
    ``times`` fell in: each after the latest user turn that began at or
    before it. None when the writes' times are not known."""
    if not times:
        return None
    filled, last = [], float("-inf")
    for t in starts:            # a user turn with no time begins with the one before it
        last = t if t is not None else last
        filled.append(last)
    out = set()
    for t in times:
        out.add(sum(1 for s in filled if s <= t))
    return ",".join(str(r) for r in sorted(out))


def _put_artifacts(con, sid: int, p: Placed, starts: list, writes: dict) -> None:
    con.executemany("INSERT INTO artifacts(session, path, name, rounds, wrote_at)"
                    " VALUES(?,?,?,?,?)",
                    [(sid, f, os.path.basename(f), _rounds_of(writes.get(f, []), starts),
                      _iso(max(writes[f])) if writes.get(f) else None)
                     for f in p.files])


def _made(p: Placed, disk) -> list:
    """The files the session's commands made (core/artifacts.py
    ``made_by_commands``), [] when its agent's files cannot be read so."""
    from orbital_plugin.core import agents, artifacts as artifact_rule
    adapter = agents.get(p.agent)
    if adapter is None or not p.roots:
        return []
    try:
        return artifact_rule.made_by_commands(
            roots=p.roots, start=_ts(p.started), end=_ts(p.at), written=p.files,
            chunks=lambda: adapter.transcript_chunks(p.path), disk=disk)
    except Exception:
        return []


def _put_made(con, sid: int, made: list, starts: list) -> None:
    """The session's files made by its commands: one row each, its time the
    file's, so the words said when it was made find it too."""
    con.execute("DELETE FROM artifacts WHERE session=? AND made=1", (sid,))
    con.executemany("INSERT INTO artifacts(session, path, name, rounds, wrote_at, made, created)"
                    " VALUES(?,?,?,?,?,1,?)",
                    [(sid, m.path, os.path.basename(m.path), _rounds_of([m.at], starts),
                      _iso(m.at), int(m.created)) for m in made])
    con.execute("UPDATE sessions SET made=? WHERE id=?", (made_rule(), sid))


def _user_starts(con, sid: int) -> list:
    return [_ts(r[0]) if isinstance(r[0], str) else None for r in con.execute(
        "SELECT at FROM turns WHERE session=? AND role='user' ORDER BY n", (sid,))]


def _remake(con, sid: int, p: Placed, disk) -> None:
    """Only the files the session's commands made, found again."""
    made = _made(p, disk)
    con.execute("BEGIN IMMEDIATE")
    try:
        _put_made(con, sid, made, _user_starts(con, sid))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def final_of(agent: str, path: str, reply: str | None) -> tuple[int, int | None]:
    """``(final_at, before_at)`` of a session's last reply (the
    ``sessions`` columns): where its agent's final message starts in it and
    the text block before that (``AgentAdapter.final_message``);
    ``(-1, None)`` when there is no reply or the agent's files cannot say."""
    from orbital_plugin.core import agents
    adapter = agents.get(agent)
    if not reply or adapter is None:
        return -1, None
    try:
        got = adapter.final_message(path, reply)
    except Exception:
        got = None
    if got is None or not 0 <= got[0] <= len(reply):
        return -1, None
    start, before = got
    return start, before if before is not None and 0 <= before <= start else None


def _last_reply(turns) -> str | None:
    for role, text, *_rest in reversed(turns):
        if role == "assistant":
            return text
    return None


def _put_final(con, sid: int, final: tuple[int, int | None]) -> None:
    con.execute("UPDATE sessions SET final_at=?, before_at=? WHERE id=?", (*final, sid))


def _refind(con, sid: int, p: Placed) -> None:
    """Only where the final message starts, found again (its words are
    the index's; only the file's tail is read)."""
    row = con.execute("SELECT text FROM turns WHERE session=? AND role='assistant'"
                      " ORDER BY n DESC LIMIT 1", (sid,)).fetchone()
    final = final_of(p.agent, p.path, row[0] if row else None)
    con.execute("BEGIN IMMEDIATE")
    try:
        _put_final(con, sid, final)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def _iso(t: float) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, tz=timezone.utc).isoformat()


def _writes(p: Placed) -> dict[str, list[float]]:
    """``{file: [write times]}`` of the session (its adapter's ``write_times``)."""
    from orbital_plugin.core import agents
    adapter = agents.get(p.agent)
    out: dict[str, list[float]] = {}
    if adapter is None:
        return out
    try:
        for f, at in adapter.write_times(p.path):
            t = _ts(at)
            if t:
                out.setdefault(os.path.normpath(f), []).append(t)
    except Exception:
        return {}
    return out


def _write_session(con: sqlite3.Connection, p: Placed, st, turns, truncated: bool,
                   old_id: int | None, writes: dict | None = None, made=(),
                   final: tuple[int, int | None] = (-1, None)) -> None:
    writes = writes or {}
    con.execute("BEGIN IMMEDIATE")
    try:
        if old_id is not None:
            _delete_session(con, old_id)
        cur = con.execute(
            "INSERT INTO sessions(ref, agent, native_id, path, size, mtime_ns, title, project,"
            " workspace, wkey, at, turns, truncated, stopped, by_agent, parent, elsewhere,"
            " user_at, started)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (p.ref, p.agent, p.native_id, p.path, st.st_size if st else None,
             st.st_mtime_ns if st else None, p.title, p.project, p.workspace,
             _wkey(p.workspace), p.at, len(turns), int(truncated), p.stopped,
             int(p.by_agent), p.parent, int(p.elsewhere), p.user_at, p.started))
        sid = cur.lastrowid
        con.execute("INSERT INTO titles_fts(rowid, body) VALUES(?, ?)", (sid, fold(p.title)))
        rnd, starts = 0, []
        for n, (role, text, *rest) in enumerate(turns, 1):
            message = rest[0] if rest else None
            at = rest[1] if len(rest) > 1 else None
            if role == "user":
                rnd += 1
                starts.append(_ts(at) if isinstance(at, str) else None)
            tid = con.execute("INSERT INTO turns(session, n, role, text, msg, at, round)"
                              " VALUES(?,?,?,?,?,?,?)",
                              (sid, n, role, text, message, at, rnd)).lastrowid
            con.execute("INSERT INTO turns_fts(rowid, body) VALUES(?, ?)", (tid, fold(text)))
        _put_artifacts(con, sid, p, starts, writes)
        _put_made(con, sid, list(made), starts)
        _put_final(con, sid, final)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def _wkey(workspace: str) -> str:
    from agent_os.onboarding.import_scanner import path_key
    return path_key(workspace) if workspace else ""


def _update_placement(con: sqlite3.Connection, sid: int, p: Placed, old_title: str,
                      disk=None) -> None:
    """Same file, new title, project, origin or files: no re-read of the words
    (the files its commands made are found again: its folders may differ)."""
    from orbital_plugin.core import artifacts as artifact_rule
    made = _made(p, disk or artifact_rule.Disk())
    con.execute("BEGIN IMMEDIATE")
    try:
        if old_title != p.title:
            con.execute("INSERT INTO titles_fts(titles_fts, rowid, body) VALUES('delete', ?, ?)",
                        (sid, fold(old_title or "")))
            con.execute("INSERT INTO titles_fts(rowid, body) VALUES(?, ?)", (sid, fold(p.title)))
        con.execute("UPDATE sessions SET title=?, project=?, workspace=?, wkey=?, at=?, stopped=?,"
                    " by_agent=?, parent=?, elsewhere=?, user_at=?, started=? WHERE id=?",
                    (p.title, p.project, p.workspace, _wkey(p.workspace), p.at,
                     p.stopped, int(p.by_agent), p.parent, int(p.elsewhere), p.user_at,
                     p.started, sid))
        con.execute("DELETE FROM artifacts WHERE session=?", (sid,))
        starts = _user_starts(con, sid)
        _put_artifacts(con, sid, p, starts, _writes(p))
        _put_made(con, sid, made, starts)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def refresh(*, sessions=None, budget_seconds: float | None = None,
            state: str | None = None, projects: list[dict] | None = None) -> dict:
    """Bring the index up to date: only files whose size or modification time
    changed are read again. ``sessions``: the ``Placed`` sessions to index
    (``placed(...)``); None works them out here (``_setup``), with
    ``projects`` from the setup too. Sessions no longer placed are removed.
    The newest go first; with ``budget_seconds`` it stops in time and the
    rest wait for the next refresh. Safe to call from several processes: a
    second refresher returns ``{"busy": True}`` at once.

    A session whose files made by its commands were found by another rule
    (``made_rule``) has only those found again (``remade``), in the budget.

    A session whose final message was not looked for yet (an index from
    before ``FINAL_RULE``) has only that found (``refound``: the file's tail
    read, its words kept), in the budget too.

    Returns ``{"indexed", "updated", "unchanged", "remade", "refound",
    "removed", "failed", "pending", "complete", "sessions", "seconds"}``
    (counts and seconds), or ``{"busy": True, "seconds"}``."""
    started = time.monotonic()
    state = state or paths.state_dir()
    lock = _Lock(os.path.join(state, LOCK_FILE))
    if not lock.acquire():
        return {"busy": True, "seconds": round(time.monotonic() - started, 3)}
    try:
        if sessions is None:
            sessions, found_projects = _setup(state)
            if projects is None:
                projects = found_projects
        return _refresh(list(sessions), projects, budget_seconds, state, started)
    finally:
        lock.release()


def _refresh(sessions: list[Placed], projects, budget, state, started) -> dict:
    from orbital_plugin.core import artifacts as artifact_rule
    con = _open_for_writing(index_path(state))
    counts = {"indexed": 0, "updated": 0, "unchanged": 0, "removed": 0, "failed": 0,
              "pending": 0, "remade": 0, "refound": 0}
    disk = artifact_rule.Disk()         # each folder walked once in this refresh
    rule = made_rule()
    try:
        made_by = {r[0]: r[1] for r in con.execute("SELECT id, made FROM sessions")}
        # An index from before the rule that finds the final message (or of
        # another rule): every session's is looked for again, in the budget.
        if (con.execute("SELECT value FROM meta WHERE key='final'").fetchone() or [""])[0] \
                != FINAL_RULE:
            con.execute("UPDATE sessions SET final_at=NULL, before_at=NULL")
            con.execute("INSERT OR REPLACE INTO meta VALUES('final', ?)", (FINAL_RULE,))
        unfound = {r[0] for r in con.execute("SELECT id FROM sessions WHERE final_at IS NULL")}
        have = {r[0]: r[1:] for r in con.execute(
            "SELECT ref, id, path, size, mtime_ns, title, project, workspace, at, stopped,"
            " by_agent, parent, elsewhere, user_at, started FROM sessions")}
        files_of: dict[int, list[str]] = {}
        for sid, fpath in con.execute(
                "SELECT session, path FROM artifacts WHERE COALESCE(made, 0) = 0"):
            files_of.setdefault(sid, []).append(fpath)
        want = {p.ref: p for p in sessions}
        # Indexed before turns knew their message: read once more.
        unplaced = {r[0] for r in con.execute(
            "SELECT DISTINCT session FROM turns WHERE msg IS NULL")}
        # Copies Orbit landed, indexed whole before the rule: read once more.
        if (con.execute("SELECT value FROM meta WHERE key='carried'").fetchone() or [""])[0] \
                != CARRIED:
            unplaced |= {have[p.ref][0] for p in sessions if p.copy and p.ref in have}
        for ref, (sid, *_rest) in have.items():
            if ref not in want:
                con.execute("BEGIN IMMEDIATE")
                _delete_session(con, sid)
                con.execute("COMMIT")
                counts["removed"] += 1
        if projects is not None:
            con.execute("BEGIN IMMEDIATE")
            con.execute("DELETE FROM projects")
            con.executemany("INSERT OR REPLACE INTO projects VALUES(?,?,?)",
                            [(p["id"], p["name"], p["workspace"]) for p in projects])
            con.execute("COMMIT")
        con.execute("INSERT OR REPLACE INTO meta VALUES('complete', '0')")
        for p in sorted(sessions, key=lambda x: x.at or "", reverse=True):
            old = have.get(p.ref)
            try:
                st = os.stat(p.path)
            except OSError:
                st = None
            if old is not None and st is not None and old[1] == p.path \
                    and old[2] == st.st_size and old[3] == st.st_mtime_ns \
                    and old[0] not in unplaced:
                sid, _path, _size, _mt, title, project, workspace, at, stopped, by_agent, \
                    parent, elsewhere, user_at, began = old
                if (title, project, workspace, at, stopped, bool(by_agent), parent,
                        bool(elsewhere), user_at, began, sorted(files_of.get(sid, []))) != (
                        p.title, p.project, p.workspace, p.at, p.stopped, p.by_agent, p.parent,
                        p.elsewhere, p.user_at, p.started, sorted(p.files)):
                    _update_placement(con, sid, p, title or "", disk)
                    counts["updated"] += 1
                    if sid in unfound:
                        _refind(con, sid, p)
                        counts["refound"] += 1
                elif made_by.get(sid) != rule or sid in unfound:
                    # found by an older rule (or before there was one): its
                    # commands' files only, or where its final message
                    # starts (only the file's tail), in the budget like a read
                    if budget is not None and time.monotonic() - started > budget:
                        counts["pending"] += 1
                        continue
                    if made_by.get(sid) != rule:
                        _remake(con, sid, p, disk)
                        counts["remade"] += 1
                    if sid in unfound:
                        _refind(con, sid, p)
                        counts["refound"] += 1
                else:
                    counts["unchanged"] += 1
                continue
            if budget is not None and time.monotonic() - started > budget:
                counts["pending"] += 1
                continue
            try:
                turns, truncated = conversation_turns(p.agent, p.path, p.native_id,
                                                      with_message=True) \
                    if st is not None else ([], False)
            except Exception:
                turns, truncated = [], False
                counts["failed"] += 1
            _write_session(con, p, st, turns, truncated, old[0] if old else None,
                           _writes(p) if st is not None else {},
                           _made(p, disk) if st is not None else (),
                           final_of(p.agent, p.path, _last_reply(turns)) if st is not None
                           else (-1, None))
            counts["indexed"] += 1
        complete = counts["pending"] == 0
        con.execute("INSERT OR REPLACE INTO meta VALUES('complete', ?)", ("1" if complete else "0",))
        if complete:
            con.execute("INSERT OR REPLACE INTO meta VALUES('carried', ?)", (CARRIED,))
        con.execute("INSERT OR REPLACE INTO meta VALUES('refreshed_at', ?)", (str(time.time()),))
        total = con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    finally:
        con.close()
        _owner_only(index_path(state))
    counts.update(complete=complete, sessions=total,
                  seconds=round(time.monotonic() - started, 3))
    return counts


# --------------------------------------------------------------------------
# Search
# --------------------------------------------------------------------------


def _hidden() -> set[str]:
    from orbital_plugin.core.recap import setup_hidden
    return setup_hidden()


def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def snippet(text: str, groups: list[str]) -> str:
    """About ``SNIPPET_CHARS`` characters each side of the first place a
    group (or, failing that, one of its tokens) occurs; whitespace folded."""
    flat = " ".join(text.split())
    low = flat.lower()
    at = -1
    hit = ""
    for g in groups:
        at = low.find(g.lower())
        if at >= 0:
            hit = g
            break
    if at < 0:
        for g in groups:
            for tok in _TOKEN_RE.findall(g):
                at = low.find(tok.lower())
                if at >= 0:
                    hit = tok
                    break
            if at >= 0:
                break
    if at < 0:
        return flat[:2 * SNIPPET_CHARS] + ("…" if len(flat) > 2 * SNIPPET_CHARS else "")
    lo = max(0, at - SNIPPET_CHARS)
    hi = min(len(flat), at + len(hit) + SNIPPET_CHARS)
    return ("…" if lo > 0 else "") + flat[lo:hi] + ("…" if hi < len(flat) else "")


def _filters(workspace, agents_in, hidden, *, placed_only: bool = False) -> tuple[str, list]:
    where, args = [], []
    if placed_only:             # the sessions in no project are the launcher's only
        where.append("COALESCE(s.elsewhere, 0) = 0")
    if workspace:
        from agent_os.onboarding.import_scanner import path_key
        where.append("s.wkey = ?")      # the app's folder identity (path_key)
        args.append(path_key(workspace))
    if agents_in:
        where.append("s.agent IN (%s)" % ",".join("?" * len(agents_in)))
        args += list(agents_in)
    if hidden:
        where.append("s.agent NOT IN (%s)" % ",".join("?" * len(hidden)))
        args += sorted(hidden)
    return (" AND " + " AND ".join(where)) if where else "", args


def search(query: str, *, workspace: str | None = None, agents=None, limit: int = 20,
           state: str | None = None) -> dict:
    """``{"sessions": [{"ref", "agent", "title", "project", "at", "snippet",
    "where", "path", "hits", "message", "by_agent", "parent", "sub"}], "artifacts":
    [{"path", "project", "agents", "sessions", "at", "match", "snippet",
    "session", "message"}], "projects": [{"id", "name", "workspace"}],
    "complete": bool}``.

    Sessions: title matches first, then matches in the words (best first),
    each with a snippet around the match and ``where`` (``{"in": "title"}``
    or ``{"in": "user" | "assistant", "turn": n}``, the turn counted from the
    session's first in the index) and ``message``: the session page's index
    of the message that matched (``dashboard/session.py``), or None (a title
    match alone, or a turn indexed before the index kept it). The sessions
    an agent started (``by_agent``, core/origin.py) come after the person's:
    one whose starting session is in the list right under it (``sub``), the
    others at the end.

    Artifacts: files whose name matches (``match: "name"``), then whose
    path does (``"path"``), then the files of the sessions that matched in
    their words or title (``"words"``, each with the matched ``snippet``,
    its ``session`` and ``message``; those whose path holds more of the
    words first, then in the sessions' order). Projects: by name.
    ``workspace`` limits to one project folder; ``agents`` to those slugs.
    Hidden agents never show."""
    out = {"sessions": [], "artifacts": [], "projects": [], "complete": False,
           "sessions_total": 0, "artifacts_total": 0}
    q = parse(query)
    path = index_path(state)
    if not q or not os.path.isfile(path):
        return out
    limit = max(1, min(int(limit or 20), 200))
    agents_in = [a for a in (agents or []) if a]
    con = _connect(path, write=False)
    try:
        row = con.execute("SELECT value FROM meta WHERE key='complete'").fetchone()
        out["complete"] = bool(row and row[0] == "1")
        cols = _columns(con, "sessions")
        cond, args = _filters(workspace, agents_in, _hidden(), placed_only="elsewhere" in cols)
        msg_col = "msg" if "msg" in _columns(con, "turns") else "NULL"
        origin_cols = ("s.by_agent, s.parent" if {"by_agent", "parent"} <= cols
                       else "NULL, NULL")
        head = f"s.id, s.ref, s.agent, s.title, s.project, s.at, s.path, {origin_cols}"

        def card(r, where) -> dict:
            _sid, ref, agent, title, project, at, spath, by_agent, parent = r
            return {"ref": ref, "agent": agent, "title": title, "project": project, "at": at,
                    "snippet": "", "where": where, "path": spath, "hits": 0, "message": None,
                    "by_agent": bool(by_agent), "parent": parent}

        found: dict[int, dict] = {}
        order: list[int] = []
        for r in con.execute(
                f"SELECT {head} FROM titles_fts f JOIN sessions s ON s.id = f.rowid"
                f" WHERE titles_fts MATCH ?{cond} ORDER BY s.at DESC LIMIT ?",
                [q.expr, *args, CANDIDATE_SESSIONS]):
            found[r[0]] = card(r, {"in": "title"})
            order.append(r[0])

        best: dict[int, tuple] = {}
        hits: dict[int, int] = {}
        said: dict[int, list[int]] = {}    # every matching turn of a session (its files by words)
        for tid, sid, rank in con.execute(
                "SELECT t.id, t.session, f.rank FROM turns_fts f"
                " JOIN turns t ON t.id = f.rowid JOIN sessions s ON s.id = t.session"
                f" WHERE turns_fts MATCH ?{cond} ORDER BY f.rank LIMIT ?",
                [q.expr, *args, CANDIDATES]):
            hits[sid] = hits.get(sid, 0) + 1
            said.setdefault(sid, []).append(tid)
            if sid not in best:
                best[sid] = (rank, tid)
        for sid in sorted(best, key=lambda sid: best[sid][0]):
            if len(order) >= CANDIDATE_SESSIONS and sid not in found:
                continue
            tid = best[sid][1]
            n, role, text, message = con.execute(
                f"SELECT n, role, text, {msg_col} FROM turns WHERE id=?", (tid,)).fetchone()
            if sid not in found:
                r = con.execute(f"SELECT {head} FROM sessions s WHERE s.id=?", (sid,)).fetchone()
                found[sid] = card(r, {"in": role, "turn": n})
                order.append(sid)
            found[sid]["snippet"] = snippet(text, q.groups)
            found[sid]["hits"] = hits[sid]
            found[sid]["message"] = message
            if found[sid]["where"]["in"] == "title":
                found[sid]["where"] = {"in": "title", "turn": n, "role": role}
        ranked = _person_first([found[sid] for sid in order])
        out["sessions"] = ranked[:limit]
        out["sessions_total"] = len(ranked)

        out["artifacts"], out["artifacts_total"] = _artifacts(
            con, q.groups, cond, args, limit,
            [(sid, found[sid], said.get(sid, [])) for sid in _ids(found, ranked)])
        out["projects"] = _projects(con, q.groups, workspace)
    finally:
        con.close()
    return out


# Sessions matched before they are put in order and cut to the limit (their
# files are the "words" files).
CANDIDATE_SESSIONS = 200


def _person_first(rows: list[dict]) -> list[dict]:
    """``rows`` (best first) with the person's sessions first, each followed
    by the matched sessions it started (``sub``), then the other sessions an
    agent started, best first."""
    mine = [r for r in rows if not r["by_agent"]]
    refs = {r["ref"] for r in mine}
    children: dict[str, list] = {}
    rest = []
    for r in rows:
        if r["by_agent"]:
            (children.setdefault(r["parent"], []) if r.get("parent") in refs else rest).append(r)
    out = []
    for r in mine:
        out.append({**r, "sub": False})
        out += [{**c, "sub": True} for c in children.get(r["ref"], [])]
    return out + [{**r, "sub": False} for r in rest]


def _ids(found: dict[int, dict], ranked: list[dict]) -> list[int]:
    by_ref = {c["ref"]: sid for sid, c in found.items()}
    return [by_ref[r["ref"]] for r in ranked]


def _artifacts(con, groups: list[str], cond: str, args: list, limit: int,
               matched=()) -> tuple[list[dict], int]:
    """``(files, how many there are)``: by name, by path, then by the words
    said where a matched session wrote them (``WORDS_WINDOW``)."""
    if not groups:
        return [], 0
    likes = [_like(g.lower()) for g in groups]
    by_name = " AND ".join("lower(a.name) LIKE ? ESCAPE '\\'" for _ in likes)
    by_path = " AND ".join("lower(a.path) LIKE ? ESCAPE '\\'" for _ in likes)
    rows = con.execute(
        "SELECT a.path, s.project, s.agent, s.ref, s.at, "
        f" CASE WHEN {by_name} THEN 0 ELSE 1 END AS k"
        " FROM artifacts a JOIN sessions s ON s.id = a.session"
        f" WHERE ({by_path}){cond}", [*likes, *likes, *args]).fetchall()
    merged: dict[str, dict] = {}

    def add(apath, project, agent, ref, at, k) -> dict:
        a = merged.setdefault(apath, {"path": apath, "project": project, "agents": [],
                                      "sessions": [], "at": None, "_k": k,
                                      "match": ("name", "path", "words")[k],
                                      "snippet": "", "session": None, "message": None})
        if agent not in a["agents"]:
            a["agents"].append(agent)
        if ref not in a["sessions"]:
            a["sessions"].append(ref)
        if at and (a["at"] is None or at > a["at"]):
            a["at"] = at
        return a

    for r in rows:
        add(*r)
    # A file a matched session wrote, found by its words only when they were
    # said in the round that wrote it or in the WORDS_WINDOW rounds before.
    tokens = [t for g in groups for t in _TOKEN_RE.findall(g.lower())]
    words: dict[str, tuple] = {}
    turn_cols = _columns(con, "turns")
    round_col = "round" in turn_cols and "rounds" in _columns(con, "artifacts")
    msg_col = "msg" if "msg" in turn_cols else "NULL"
    for place, (sid, card, tids) in enumerate(matched if round_col else ()):
        if not tids:
            continue
        rounds: dict[int, tuple] = {}         # round -> (turn text, message), the best turn first
        for tid in tids:
            r = con.execute(f"SELECT round, text, {msg_col} FROM turns WHERE id=?", (tid,)).fetchone()
            if r and r[0] is not None and r[0] not in rounds:
                rounds[r[0]] = (r[1], r[2])
        for apath, wrote in con.execute(
                "SELECT path, rounds FROM artifacts WHERE session=? AND rounds IS NOT NULL", (sid,)):
            if apath in merged and merged[apath]["_k"] < 2:
                continue
            near = [(w - m, m) for w in map(int, wrote.split(",")) for m in rounds
                    if 0 <= w - m <= WORDS_WINDOW]
            if not near:
                continue
            gap, m = min(near)
            key = (place, gap, -sum(1 for t in tokens if t in apath.lower()))
            if apath in words and words[apath] <= key:
                continue
            a = add(apath, card["project"], card["agent"], card["ref"], card["at"], 2)
            words[apath] = key
            a["snippet"] = snippet(rounds[m][0], groups)
            a["session"] = card["ref"]
            a["message"] = rounds[m][1]
    items = sorted(merged.values(), key=lambda a: (
        a["_k"], words.get(a["path"], (0, 0, 0)) if a["_k"] == 2 else (0, 0, 0),
        -_ts(a["at"]), a["path"]))
    total = len(items)
    items = items[:limit]
    for a in items:
        if a["_k"] == 2:     # every session that wrote it, so its counts and time are whole
            for agent, ref, at in con.execute(
                    "SELECT s.agent, s.ref, s.at FROM artifacts a JOIN sessions s"
                    f" ON s.id = a.session WHERE a.path = ?{cond}", [a["path"], *args]):
                add(a["path"], a["project"], agent, ref, at, 2)
        del a["_k"]
    return items, total


# How many rounds (a user turn and the replies after it) before the one that
# wrote a file its words may have been said in: 0 is the writing round only.
WORDS_WINDOW = 1


def _ts(value: str | None) -> float:
    from datetime import datetime
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _projects(con, groups: list[str], workspace: str | None) -> list[dict]:
    if not groups:
        return []
    likes = [_like(g.lower()) for g in groups]
    cond = " AND ".join("lower(name) LIKE ? ESCAPE '\\'" for _ in likes)
    rows = con.execute(f"SELECT id, name, workspace FROM projects WHERE {cond} ORDER BY name",
                       likes).fetchall()
    out = [{"id": r[0], "name": r[1], "workspace": r[2]} for r in rows]
    if workspace:
        from agent_os.onboarding.import_scanner import path_key
        out = [p for p in out if path_key(p["workspace"]) == path_key(workspace)]
    return out


def status(state: str | None = None) -> dict:
    """``{"exists", "complete", "sessions", "turns", "bytes"}`` of the index."""
    path = index_path(state)
    if not os.path.isfile(path):
        return {"exists": False, "complete": False, "sessions": 0, "turns": 0, "bytes": 0}
    con = _connect(path, write=False)
    try:
        row = con.execute("SELECT value FROM meta WHERE key='complete'").fetchone()
        n_s = con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        n_t = con.execute("SELECT COUNT(*) FROM turns").fetchone()[0]
    finally:
        con.close()
    size = sum(os.path.getsize(p) for p in (path, path + "-wal") if os.path.exists(p))
    return {"exists": True, "complete": bool(row and row[0] == "1"), "sessions": n_s,
            "turns": n_t, "bytes": size}


# --------------------------------------------------------------------------
# The newest sessions, no words (``/continue``'s list, core/recap.py)
# --------------------------------------------------------------------------

_LISTED = ("ref", "agent", "native_id", "title", "project", "workspace", "at", "path",
           "stopped", "project_name")


_made_read: dict[str, tuple] = {}     # index file -> (its files' stamps, the answer)


def made(state: str | None = None) -> dict[str, dict[str, tuple[str | None, bool]]]:
    """``{session ref: {path: (at, created)}}``: the files each session's
    commands made, as the index found them (core/artifacts.py
    ``made_by_commands``), for the pages that list artifacts from the live
    history (the front page, the project page, a file's lineage): the same
    set as the index, never worked out on a page load. Read again only when
    the index's files changed; {} before there is an index."""
    path = index_path(state)
    try:
        stamp = tuple((st.st_mtime_ns, st.st_size) for st in
                      (os.stat(p) for p in (path, path + "-wal") if os.path.exists(p)))
    except OSError:
        return {}
    if not stamp:
        return {}
    got = _made_read.get(path)
    if got and got[0] == stamp:
        return got[1]
    out: dict[str, dict[str, tuple[str | None, bool]]] = {}
    try:
        con = _connect(path, write=False)
        try:
            if "made" in _columns(con, "artifacts"):
                for ref, apath, at, created in con.execute(
                        "SELECT s.ref, a.path, a.wrote_at, a.created FROM artifacts a"
                        " JOIN sessions s ON s.id = a.session WHERE a.made = 1"):
                    out.setdefault(ref, {})[apath] = (at, bool(created))
        finally:
            con.close()
    except sqlite3.DatabaseError:
        return {}
    _made_read[path] = (stamp, out)
    return out


def _listed_rows(con, where: str, args: list, tail: str = "") -> list[dict]:
    stopped = "s.stopped" if "stopped" in _columns(con, "sessions") else "NULL"
    rows = con.execute(
        "SELECT s.ref, s.agent, s.native_id, s.title, s.project, s.workspace, s.at, s.path,"
        f" {stopped}, p.name FROM sessions s LEFT JOIN projects p ON p.id = s.project"
        f" WHERE {where}{tail}", args).fetchall()
    return [dict(zip(_LISTED, r)) for r in rows]


def recent(*, not_workspace: str | None = None, workspace: str | None = None,
           refs=None, limit: int = 10, offset: int = 0, hidden=(),
           state: str | None = None) -> list[dict]:
    """The index's sessions, newest first (the person's own before those an
    agent started), without reading any session file:
    ``[{"ref", "agent", "native_id", "title", "project", "workspace", "at",
    "path", "stopped", "project_name"}]``. ``workspace`` keeps one project
    folder, ``not_workspace`` leaves one out, ``refs`` keeps those refs (in
    any order); hidden agents never show. No index: ``[]``."""
    path = index_path(state)
    if not os.path.isfile(path):
        return []
    where, args = ["1=1"], []
    if workspace:
        where.append("s.wkey = ?")
        args.append(_wkey(workspace))
    if not_workspace:
        where.append("s.wkey != ?")
        args.append(_wkey(not_workspace))
    if refs is not None:
        refs = list(refs)
        if not refs:
            return []
        where.append("s.ref IN (%s)" % ",".join("?" * len(refs)))
        args += refs
    if hidden:
        where.append("s.agent NOT IN (%s)" % ",".join("?" * len(hidden)))
        args += sorted(hidden)
    con = _connect(path, write=False)
    try:
        cols = _columns(con, "sessions")
        if "elsewhere" in cols:     # the sessions in no project are the launcher's only
            where.append("COALESCE(s.elsewhere, 0) = 0")
        # the person's own sessions before those an agent started (core/origin.py)
        first = "COALESCE(s.by_agent, 0), " if "by_agent" in cols else ""
        return _listed_rows(con, " AND ".join(where), args + [limit, offset],
                            f" ORDER BY {first}s.at DESC LIMIT ? OFFSET ?")
    except sqlite3.DatabaseError:
        return []
    finally:
        con.close()


def project_workspace(project_id: str, state: str | None = None) -> str | None:
    """The folder of a project id the index knows (the setup's, as of the
    last refresh), or None."""
    path = index_path(state)
    if not project_id or not os.path.isfile(path):
        return None
    con = _connect(path, write=False)
    try:
        row = con.execute("SELECT workspace FROM projects WHERE id=?", (project_id,)).fetchone()
    finally:
        con.close()
    return row[0] if row else None


# --------------------------------------------------------------------------
# ``orbit search``
# --------------------------------------------------------------------------


def run_cli(words: list[str], *, folder: str | None = None, agent_slugs=None,
            as_json: bool = False, refresh_first: bool = False, out=None, err=None) -> int:
    """``orbit search <words> [--folder] [--agent] [--json] [--refresh]``.
    Builds the index first when there is none (or with ``--refresh``)."""
    import json as _json
    from datetime import datetime, timezone

    from orbital_plugin.core import agents
    out = out or sys.stdout
    err = err or sys.stderr
    if refresh_first or not os.path.isfile(index_path()):
        print("Updating the search index…", file=err, flush=True)
        r = refresh()
        if r.get("busy"):
            print("Another process is updating the index; searching what it has.", file=err)
    workspace = os.path.abspath(folder) if folder else None
    result = search(" ".join(words), workspace=workspace, agents=agent_slugs or None)
    if as_json:
        _json.dump(result, out, ensure_ascii=False, indent=2)
        out.write("\n")
        return 0
    from orbital_plugin.cli import ago
    now = datetime.now(timezone.utc)
    lines: list[str] = []
    if result["sessions"]:
        lines.append("Sessions")
        for s in result["sessions"]:
            where = s["where"]
            place = "title" if where["in"] == "title" else f"{where['in']}, turn {where['turn']}"
            lines.append(f"  {agents.name_of(s['agent'])} · {s['title'] or s['ref']} · "
                         f"{ago(s['at'], now)}  [{s['ref']}]")
            if s["snippet"]:
                lines.append(f"      {s['snippet']}  ({place})")
    if result["artifacts"]:
        lines += ["", "Files"] if lines else ["Files"]
        for a in result["artifacts"]:
            names = ", ".join(agents.name_of(x) for x in a["agents"])
            lines.append(f"  {a['path']}  · {names} · {ago(a['at'], now)}")
    if result["projects"]:
        lines += ["", "Projects"] if lines else ["Projects"]
        for p in result["projects"]:
            lines.append(f"  {p['name']}  {p['workspace']}")
    if not lines:
        lines.append("Nothing found.")
    if not result["complete"]:
        lines.append("(The index is still being built; some sessions are not in it yet.)")
    print("\n".join(lines), file=out)
    return 0
