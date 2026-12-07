# SPDX-License-Identifier: GPL-3.0-or-later
""""Continue": pick a session of this project folder, from any agent, and
build the recap a new session in another agent starts from.

It is a new session seeded with a recap, never the vendor's own resume.

* **Which sessions.** The folder's sessions from the agents Orbit reads,
  metadata only (``core/agents/native.py``: the app's ``session_import``
  listing, per agent; no machine-wide scan, so a hook can afford it). When
  the asking session runs in a folder below the project's (``repo/web`` of
  the project ``repo``), the sessions of every folder on the way up from it
  to the project's are offered too (from ``repo/web/src``: its own,
  ``repo/web``'s and ``repo``'s), newest first: one more listing per folder.
  A git worktree outside the project's folder that is routed to it through
  git is treated the same way, its root standing for ``repo``'s subfolder:
  from ``proj-wt/web`` its own, ``proj-wt``'s and the project's
  (``own_folders``; git's answer is the one the route already had).
  Agents hidden in setup (the app's ``sub_agents_hidden``) are never listed.
  Sessions the Orbital app started are listed too (``native.py`` says why);
  automation-only runs and Codex's own sub-agent threads are not.
* **Which one.** The newest, unless a ref names another; never the session
  that is asking.
* **The recap.** The app's lines of the app's conversion of the session
  (``adapter.conversation(path).rows``; ``recap_scope`` and
  ``_visible_line`` with ``fresh=True``: the rows are attributed to the
  source agent, without it everything reads as already seen), inside the
  app's markers (``Conversation so far (…):`` … ``--- end of conversation
  so far ---``), followed by the path of the whole session file in the
  app's ``format_source_logs`` block. The app's ``clean_user_text`` strips
  both, so a later scan never takes the recap for the user's words. When
  every line fits it is what the app's ``build_recap`` gives; when not, the
  plugin chooses what to keep (``compose``: the user's messages before long
  replies, a reply that does not fit cut rather than ending the recap), and
  says what the session left behind (``work_note``: the files it created or
  edited, and what it did after its last words) last inside the markers.
  The budget is about 3,000 tokens (``BUDGET_BYTES``), what the probe found
  enough (docs/evidence/plugin-probe/continue/REPORT.md), against the app's
  60,000 bytes.

Import cost: the standard library and the registry. The app's listing,
conversion and recap code load inside the functions that use them.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone

from orbital_plugin.core import agents, paths

# The recap's budget in UTF-8 bytes, the whole block (header, note, lines,
# footer). The probe's recaps that were enough ran to about 2,900 tokens at
# characters / 4, so about 12,000 characters of English; a byte is about a
# token's quarter in English, and a Chinese character (3 bytes) about one
# token, so this is about 3,000 tokens of English and 4,000 characters of
# Chinese.
BUDGET_BYTES = 12_000

# The label of the path block's one line: the app's own wording for a
# native session file (recap.source_log_entries).
SOURCE_LABEL = "Original agent session log ({agent})"

# The one line said to the receiving agent above the recap. It sits before
# the recap's header, so the app's clean_user_text drops it with the recap.
LEAD = ("You are continuing a {name} session from this folder (\"{title}\", last active "
        "{when}). Say briefly where the work stands, then carry on.\n\n")
# The same for a session of another project (picked from ``/continue``'s list).
LEAD_OTHER = ("You are continuing a {name} session from the project {project}, folder "
              "{folder} (\"{title}\", last active {when}). Its files are in that folder. "
              "Say briefly where the work stands, then carry on here.\n\n")

NOTICE_TITLE_MAX = 60


@dataclass(frozen=True)
class SessionRef:
    agent: str                  # adapter slug
    native_id: str
    path: str                   # the native transcript file
    title: str
    last_activity: str | None   # ISO UTC
    # Set when the session belongs to another project than the one asking
    # (``/continue``'s list): that project's name and folder.
    project: str | None = None
    workspace: str | None = None
    stopped: str | None = None  # why it did not finish (the index's ``stopped``), else None
    # Set when the session ran in the asking session's folder below this
    # project's folder (it was listed from there): that folder.
    folder: str | None = None

    @property
    def ref(self) -> str:
        """``<agent slug>:<native id>``, the id used everywhere in the plugin."""
        return f"{self.agent}:{self.native_id}"


def parse_ref(ref: str) -> tuple[str, str] | None:
    """``(agent slug, native id)`` of a ref, or None."""
    agent, sep, native_id = (ref or "").strip().partition(":")
    return (agent, native_id) if sep and agent and native_id else None


# --------------------------------------------------------------------------
# The setup: hidden agents
# --------------------------------------------------------------------------


def setup_hidden() -> set[str]:
    """The agents hidden in the setup the plugin shares with the app
    (``sub_agents_hidden`` in the app's ``settings.json``), read straight
    from the file: no call to the running app, so a hook can afford it. The
    app writes the file on every change. An unreadable file hides nothing."""
    try:
        with open(os.path.join(paths.app_data_dir(), "settings.json"), encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return set()
    hidden = raw.get("sub_agents_hidden") if isinstance(raw, dict) else None
    return {h for h in hidden if isinstance(h, str) and h} if isinstance(hidden, list) else set()


def _shown(hidden) -> list[str]:
    off = set(hidden or ()) | setup_hidden()
    return [a.slug for a in agents.readable() if a.slug not in off and a.converts]


# --------------------------------------------------------------------------
# Listing and picking
# --------------------------------------------------------------------------


def _ref_of(native, folder: str | None = None) -> SessionRef:
    return SessionRef(agent=native.agent, native_id=native.native_id, path=native.path,
                      title=" ".join((native.title or "").split()),
                      last_activity=native.last_activity, folder=folder)


def below(workspace: str, folder: str | None) -> str | None:
    """``folder`` when it is inside ``workspace`` and not ``workspace``
    itself (by the app's identity of a folder), else None."""
    if not folder or not workspace or not os.path.isabs(folder):
        return None
    from orbital_plugin.core.settings import folder_key
    ws, f = folder_key(workspace).rstrip(os.sep), folder_key(folder)
    return folder if f.startswith(ws + os.sep) else None


def up_to(workspace: str, folder: str | None) -> list[str]:
    """The folders from ``folder`` up to ``workspace``, ``workspace`` left
    out, deepest first: ``[repo/web/src, repo/web]`` for ``repo/web/src`` in
    ``repo``. Empty when ``folder`` is not below ``workspace``."""
    out = []
    sub = below(workspace, folder)
    while sub is not None:
        out.append(sub)
        sub = below(workspace, os.path.dirname(sub.rstrip(os.sep)))
    return out


def own_folders(workspace: str, folder: str | None) -> list[str]:
    """The asking folder's own folders, deepest first, whose sessions join
    the project's: ``up_to`` when ``folder`` is below ``workspace``; when
    it sits in a git worktree outside it that is routed to this project
    through git (``route.Project.checkout``), every folder from it up to
    the worktree's root, that root included (``[wt/web/src, wt/web, wt]``).
    Never the project's other worktrees. Empty otherwise, a folder in no
    project included."""
    inside = up_to(workspace, folder)
    if inside or not folder or not os.path.isabs(folder):
        return inside
    from orbital_plugin.core import route
    from orbital_plugin.core.settings import folder_key
    if folder_key(folder) == folder_key(workspace):
        return []
    p = route.route(folder)
    if p is None or p.via != "git" or not p.checkout \
            or folder_key(p.workspace) != folder_key(workspace):
        return []
    return up_to(os.path.dirname(p.checkout.rstrip(os.sep)), folder)


def project_sessions(workspace: str, *, hidden=(), folder: str | None = None) -> list[SessionRef]:
    """Every session of this project folder from the agents Orbit reads and
    not hidden (``hidden`` adds to the setup's), newest first. ``folder``:
    the asking session's own folder; when it is below ``workspace``, or in
    a worktree of this project outside it, the sessions of its own folders
    (``own_folders``) are listed too (``SessionRef.folder`` set), merged
    newest first. Metadata only: no machine-wide scan."""
    from orbital_plugin.core.agents import native
    shown = _shown(hidden)
    if not shown:
        return []
    home = paths.scan_home()
    out = [_ref_of(x.native) for x in native.list_sessions(workspace, shown, home=home)]
    folders = own_folders(workspace, folder)
    if not folders:
        return out
    # The deepest folder's first, so on a tie the stable sort keeps the
    # asking folder's own session ahead, then the next folder up's.
    mine: list[SessionRef] = []
    seen: set = set()
    for sub in folders:
        for x in native.list_sessions(sub, shown, home=home):
            ref = _ref_of(x.native, sub)
            if (ref.agent, ref.native_id) not in seen:
                seen.add((ref.agent, ref.native_id))
                mine.append(ref)
    out = mine + [s for s in out if (s.agent, s.native_id) not in seen]
    out.sort(key=lambda s: s.last_activity or "", reverse=True)
    return out


def _same_session(s: SessionRef, asking: str) -> bool:
    parsed = parse_ref(asking)
    if parsed is not None and agents.get(parsed[0]) is not None:
        return (s.agent, s.native_id) == parsed
    return s.native_id == asking


def dispatched_refs(state: str | None = None) -> set[str]:
    """Refs of the sessions the plugin's own ``dispatch`` started, from the
    event log (``core/events.py``, ``dispatch`` lines, ``to.session``). The
    app has no flag for them: a headless run looks like the user's own. Only
    the lines naming the event are parsed."""
    from orbital_plugin.core import events
    out: set[str] = set()
    try:
        with open(events.events_path(state), encoding="utf-8") as fh:
            for line in fh:
                if '"dispatch"' not in line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                to = ev.get("to") if isinstance(ev, dict) and ev.get("event") == "dispatch" else None
                if isinstance(to, dict) and isinstance(to.get("session"), str):
                    out.add(to["session"])
    except OSError:
        pass
    return out


def _candidates(workspace: str, not_session: str | None, hidden,
                folder: str | None = None) -> list[SessionRef]:
    """What the default pick chooses from, newest first: not the asking
    session, and not a run the plugin dispatched (it is part of the session
    that dispatched it, which is the one to continue)."""
    sessions = project_sessions(workspace, hidden=hidden, folder=folder)
    if not sessions:
        return []
    skip = dispatched_refs()
    return [s for s in sessions
            if not (not_session and _same_session(s, not_session)) and s.ref not in skip]


def pick(workspace: str, *, ref: str | None = None, not_session: str | None = None,
         hidden=(), folder: str | None = None) -> SessionRef | None:
    """The session named by ``ref`` (``<agent>:<native id>``); else the newest
    one that is not ``not_session`` (the native id, or the ref, of the
    session that is asking, which already exists in the store) and not a run
    the plugin dispatched. None when there is none. A ref of a hidden agent,
    or one not in this folder, is None. ``folder``: the asking session's
    folder (``project_sessions``)."""
    if not ref:
        found = _candidates(workspace, not_session, hidden, folder)
        return found[0] if found else None
    parsed = parse_ref(ref)
    if parsed is None:
        return None
    return next((s for s in project_sessions(workspace, hidden=hidden, folder=folder)
                 if (s.agent, s.native_id) == parsed), None)


# --------------------------------------------------------------------------
# The recap
# --------------------------------------------------------------------------


def _date(value: str | None) -> str:
    if not value:
        return "unknown"
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value[:16]
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return at.astimezone().strftime("%Y-%m-%d %H:%M")


# The first user message's share of the budget when it has to be clipped
# (the app keeps it only when it is under a quarter), and the mark that says
# it was cut.
FIRST_SHARE = 0.22
CUT_MARK = " […cut here; the whole message is in the session file]"

# How many continues back the source-log block follows.
CHAIN_MAX = 3


def _clip_bytes(text: str, limit: int) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    return raw[:max(0, limit)].decode("utf-8", "ignore").rstrip()


def _b(text: str) -> int:
    return len(text.encode("utf-8"))


def _clip_tail(text: str, limit: int) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    return raw[len(raw) - max(0, limit):].decode("utf-8", "ignore").lstrip()


# --------------------------------------------------------------------------
# What to keep when the conversation is over the budget
# --------------------------------------------------------------------------
#
# The lines are the app's own (``recap_scope`` + ``_visible_line``: the
# user's messages and the agent's replies, tool output and Orbital's
# injected turns already left out by the conversion), inside the app's
# header and footer. When they all fit they are all there, as the app's
# ``build_recap`` would give them. When they do not, the app keeps the first
# message and then whole lines newest first, so one long reply that does not
# fit ends the recap and everything older goes with it (case C of the
# plain-repository measurement: 7 KB of 12 KB used, the user's decisions of
# the 2nd message lost). The plugin's order instead, within the same budget:
#
# 1. the first request (clipped to FIRST_SHARE when it alone is over a
#    quarter of the budget), the last message, and the user's last message;
# 2. the user's other messages, newest first, each clipped at USER_MAX, up
#    to USER_SHARE of the budget: decisions live there, and they are short;
# 3. the replies, newest first: whole when they fit, else cut to half the
#    room that is left (the start of a reply usually says what it is), until
#    the room is gone;
# 4. any user messages left, newest first, whole, in what room remains.
#
# A message from another session (Claude Code's "Another Claude session
# sent a message:") is capped at INJECTED_MAX characters first, as the probe
# found necessary (docs/evidence/plugin-probe/continue). Kept lines stay in
# their order; every run of lines left out is said where it was.

USER_MAX = 1_500            # bytes, a user message other than the first and the last
USER_SHARE = 0.4            # of the budget, for the user's other messages (step 2)
MIN_PIECE = 300             # bytes: a cut shorter than this is not worth keeping
INJECTED_MAX = 700          # characters of a message from another session
INJECTED_PREFIX = "user: Another Claude session sent a message:"


def _gap_note(n: int) -> str:
    return ("(1 message left out here; it is in the session file named below.)" if n == 1
            else f"({n} messages left out here; they are in the session file named below.)")


def _lines(rows: list[dict], handle: str) -> list[tuple[str, bool]]:
    """``(line, is the user's own)``, as the app's ``build_recap`` makes
    them, a message from another session capped."""
    from agent_os.daemon_v2.recap import _visible_line, recap_scope
    out: list[tuple[str, bool]] = []
    for row in recap_scope(rows, handle, fresh=True):
        line = _visible_line(row, handle, fresh=True)
        if line is None:
            continue
        if line.startswith(INJECTED_PREFIX) and len(line) > len("user: ") + INJECTED_MAX:
            line = line[:len("user: ") + INJECTED_MAX].rstrip() + CUT_MARK
        out.append((line, row.get("role") == "user"))
    return out


def _cut(line: str, room: int, *, keep_end: bool = False) -> str:
    """``line`` in at most ``room`` bytes with ``CUT_MARK`` at the cut: its
    start, or its start and its end (``keep_end``, for the last message,
    which often ends on a question)."""
    room -= _b(CUT_MARK)
    if not keep_end:
        return _clip_bytes(line, room) + CUT_MARK
    tail = room // 3
    return _clip_bytes(line, room - tail - 1) + CUT_MARK + " " + _clip_tail(line, tail)


def _size(n: int, kept: dict[int, int], extra: int) -> int:
    """Bytes of the block with lines ``kept`` (index -> bytes) of ``n``,
    the notes for the gaps, and ``extra`` bytes at the end."""
    from agent_os.daemon_v2.recap import _FOOTER, _HEADER
    total, parts, prev = _b(_HEADER) + _b(_FOOTER), 0, -1
    for i in sorted(kept):
        if i - prev > 1:
            total, parts = total + _b(_gap_note(i - prev - 1)), parts + 1
        total, parts, prev = total + kept[i], parts + 1, i
    if n - 1 - prev > 0:
        total, parts = total + _b(_gap_note(n - 1 - prev)), parts + 1
    if extra:
        total, parts = total + extra, parts + 1
    return total + 2 * max(0, parts - 1)


def _render(lines: list[tuple[str, bool]], kept: dict[int, str], extra: str) -> str:
    from agent_os.daemon_v2.recap import _FOOTER, _HEADER
    parts: list[str] = []
    gap = 0
    for i, _ in enumerate(lines):
        if i not in kept:
            gap += 1
            continue
        if gap:
            parts.append(_gap_note(gap))
            gap = 0
        parts.append(kept[i])
    if gap:
        parts.append(_gap_note(gap))
    if extra:
        parts.append(extra)
    return _HEADER + "\n\n".join(parts) + _FOOTER


def compose(lines: list[tuple[str, bool]], budget: int, extra: str = "") -> str:
    """The block for ``lines`` within ``budget`` UTF-8 bytes (the order
    above), ``extra`` (what the session left behind) last inside it. ""
    when there are no lines."""
    if not lines:
        return ""
    n = len(lines)
    if extra and _size(0, {}, _b(extra)) > budget // 4:
        extra = ""                       # a very small budget: the conversation first
    xb = _b(extra)
    if _size(n, {i: _b(t) for i, (t, _) in enumerate(lines)}, xb) <= budget:
        return _render(lines, {i: t for i, (t, _) in enumerate(lines)}, extra)

    kept: dict[int, str] = {}
    sizes: dict[int, int] = {}

    def room_for(i: int) -> int:
        return budget - _size(n, {**sizes, i: 0}, xb)

    def add(i: int, text: str) -> bool:
        if i in kept or _size(n, {**sizes, i: _b(text)}, xb) > budget:
            return False
        kept[i], sizes[i] = text, _b(text)
        return True

    def add_or_cut(i: int, *, share: float | None = None, keep_end: bool = False) -> bool:
        text = lines[i][0]
        if add(i, text):
            return True
        room = room_for(i)
        if share is not None:
            room = int(room * share)
        if room < MIN_PIECE:
            return False
        return add(i, _cut(text, room, keep_end=keep_end))

    users = [i for i, (_, own) in enumerate(lines) if own]
    first = users[0] if users else None
    last = n - 1
    last_user = users[-1] if users else None

    # 1. The first request, the last message, the user's last message.
    if first is not None:
        text = lines[first][0]
        if _b(text) + 2 > budget / 4:
            text = _cut(text, int(budget * FIRST_SHARE))
        add(first, text)
    add_or_cut(last, keep_end=True)
    if last_user is not None and last_user not in kept:
        text = lines[last_user][0]
        if _b(text) + 2 > budget / 4:
            text = _cut(text, int(budget * FIRST_SHARE))
        if not add(last_user, text):
            add_or_cut(last_user)
    # 2. The user's other messages, newest first, up to their share.
    spent = 0
    for i in reversed(users):
        if i in kept:
            continue
        text = lines[i][0]
        if _b(text) > USER_MAX:
            text = _cut(text, USER_MAX)
        if spent + _b(text) > budget * USER_SHARE:
            break
        if add(i, text):
            spent += _b(text)
    # 3. The replies, newest first: whole, or cut to half the room left.
    for i in range(n - 1, -1, -1):
        if lines[i][1] or i in kept:
            continue
        if room_for(i) < MIN_PIECE:
            break
        add_or_cut(i, share=0.5)
    # 4. Any user messages left, whole, in what room remains.
    for i in reversed(users):
        if i not in kept:
            add(i, lines[i][0])
    return _render(lines, kept, extra)


# --------------------------------------------------------------------------
# What the session left behind
# --------------------------------------------------------------------------

FILES_MAX = 20              # file names in the line, then "and N more"
ACTIONS_MAX = 6             # tool calls after the last words, the newest
ACTION_BYTES = 200          # of each, one line
_ACTION_KEYS = ("command", "cmd", "file_path", "notebook_path", "path", "pattern", "url",
                "query", "description", "prompt")


def _shown_path(path: str, cwd: str | None) -> str:
    if cwd:
        base = cwd.rstrip(os.sep) + os.sep
        if path.startswith(base):
            return path[len(base):]
    return path


def _action_line(row: dict, cwd: str | None) -> str:
    """``- <tool>: <what it was given>``, one line of at most ACTION_BYTES."""
    name = str(row.get("name") or "tool")
    args = row.get("arguments")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            pass
    what = ""
    if isinstance(args, str):
        from agent_os.onboarding.sources._common import PATCH_RE
        heads = PATCH_RE.findall(args)
        what = (", ".join(f"{kind} File: {rel.strip()}" for kind, rel in heads) if heads
                else args)
    elif isinstance(args, dict):
        for key in _ACTION_KEYS:
            value = args.get(key)
            if isinstance(value, list):
                value = " ".join(str(v) for v in value)
            if isinstance(value, str) and value.strip():
                what = _shown_path(value, cwd) if key.endswith("path") else value
                break
        else:
            what = json.dumps(args, ensure_ascii=False)
    what = " ".join(what.split())
    line = f"- {name}: {what}" if what else f"- {name}"
    return line if _b(line) <= ACTION_BYTES else _clip_bytes(line, ACTION_BYTES - 3) + "…"


def work_note(session: SessionRef) -> str:
    """What the session left behind, for the end of its recap: the files it
    created or edited by its own tools (the app's session reader, every
    round, after its last words too; Orbital's memory files left out), and,
    when it went on working after its last words and stopped there, what it
    did after them (``actions_after_last_words``: shell commands too, which
    no file list catches). "" when there is neither."""
    adapter = agents.get(session.agent)
    if adapter is None:
        return ""
    cwd = session.workspace
    files: list[str] = []
    source = adapter.reader()
    if source is not None:
        try:
            read = source.read(session.path)
        except Exception:             # the app's readers never raise; be sure
            read = None
        if read is not None:
            cwd = read.cwd or cwd
            orbital = os.path.join(cwd, "orbital") + os.sep if cwd else None
            files = sorted({_shown_path(p, cwd) for p in [*read.creates, *read.edits]
                            if not (orbital and p.startswith(orbital))})
    actions = adapter.actions_after_last_words(session.path) or []
    parts: list[str] = []
    if files:
        more = len(files) - FILES_MAX
        names = ", ".join(files[:FILES_MAX]) + (f", and {more} more" if more > 0 else "")
        parts.append(f"(Files this session created or edited: {names}.)")
    if actions:
        lead = ("(The session went on working after its last words above and ended there, "
                "with no reply. What it did after them, oldest first:")
        earlier = len(actions) - ACTIONS_MAX
        lines = [lead] + ([f"- ({earlier} more before these)"] if earlier > 0 else [])
        lines += [_action_line(r, cwd) for r in actions[-ACTIONS_MAX:]]
        parts.append("\n".join(lines) + ")")
    return "\n\n".join(parts)


def recap_block(session: SessionRef, *, for_agent: str, budget_bytes: int | None = None) -> str:
    """The recap block alone (the app's markers included), "" when nothing
    in the session is carried: the app's lines of the conversation, kept
    within the budget by ``compose``, and what the session left behind
    (``work_note``) last inside the block, so the app's ``clean_user_text``
    strips it with the rest."""
    adapter = agents.get(session.agent)
    if adapter is None or not adapter.converts:
        return ""
    try:
        conv = adapter.conversation(session.path, native_id=session.native_id)
    except (OSError, ValueError):
        return ""
    if conv is None:
        return ""
    budget = BUDGET_BYTES if budget_bytes is None else min(BUDGET_BYTES, max(0, budget_bytes))
    lines = _lines(conv.rows, for_agent or session.agent)
    if not lines:
        return ""
    try:
        extra = work_note(session)
    except Exception:                 # never lose the recap over the note
        extra = ""
    return compose(lines, budget, extra)


def earlier_sessions(session: SessionRef, *, state: str | None = None,
                     limit: int = CHAIN_MAX) -> list[SessionRef]:
    """The sessions ``session`` was continued from, newest first, at most
    ``limit`` back: the event log's ``continue`` lines (``to.session`` ->
    ``from.session``, written by the hook and the tool server). Each is
    resolved to its file through its folder's listing (the line's
    ``workspace``); one that cannot be resolved ends the chain. No log, or
    lines without these fields, give nothing."""
    from orbital_plugin.core import events
    back: dict[str, tuple[str, str | None]] = {}     # to ref -> (from ref, workspace)
    try:
        with open(events.events_path(state), encoding="utf-8") as fh:
            for line in fh:
                if '"continue"' not in line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict) or ev.get("event") != "continue":
                    continue
                src, dst = ev.get("from"), ev.get("to")
                if not (isinstance(src, dict) and isinstance(dst, dict)):
                    continue
                a, b = src.get("session"), dst.get("session")
                if isinstance(a, str) and isinstance(b, str) and a and b and a != b:
                    # A pick from another project names its own folder.
                    ws = src.get("workspace") or ev.get("workspace")
                    back[b] = (a, ws if isinstance(ws, str) else None)   # the latest wins
    except OSError:
        return []
    out: list[SessionRef] = []
    seen = {session.ref}
    listed: dict[str, dict[str, SessionRef]] = {}
    ref = session.ref
    while len(out) < limit and ref in back:
        prev, ws = back[ref]
        if prev in seen or not ws:
            break
        if ws not in listed:
            listed[ws] = {s.ref: s for s in project_sessions(ws)}
        found = listed[ws].get(prev)
        if found is None:
            break
        out.append(found)
        seen.add(prev)
        ref = prev
    return out


def build(session: SessionRef, *, for_agent: str, budget_bytes: int | None = None) -> str:
    """The recap text for ``for_agent`` (a slug), or "" when there is nothing
    to carry: one lead line, the app's recap block, then the app's
    source-log block: the session's file, then the files of the sessions it
    was itself continued from (``earlier_sessions``), oldest last. Paths
    only. ``budget_bytes`` can only shrink the recap block below
    ``BUDGET_BYTES``."""
    block = recap_block(session, for_agent=for_agent, budget_bytes=budget_bytes)
    if not block:
        return ""
    from agent_os.daemon_v2.recap import format_source_logs
    fields = dict(name=agents.name_of(session.agent),
                  title=(session.title or "untitled").replace('"', "'"),
                  when=_date(session.last_activity))
    lead = (LEAD_OTHER.format(project=session.project or os.path.basename(session.workspace),
                              folder=session.workspace, **fields)
            if session.workspace else LEAD.format(**fields))
    entries = [(SOURCE_LABEL.format(agent=s.agent), s.path)
               for s in [session, *earlier_sessions(session)]]
    return lead + block + format_source_logs(entries)


def pick_and_build(workspace: str, *, for_agent: str, ref: str | None = None,
                   not_session: str | None = None, hidden=(), folder: str | None = None,
                   tries: int = 3) -> tuple[SessionRef | None, str]:
    """``pick`` then ``build``; with no ``ref``, a session that has nothing to
    carry (an Orbital bookkeeping run, a session of only tool calls) is
    passed over for the next newest, up to ``tries`` sessions."""
    if ref:
        s = pick(workspace, ref=ref, hidden=hidden, folder=folder)
        return (s, build(s, for_agent=for_agent)) if s else (None, "")
    tried = 0
    for s in _candidates(workspace, not_session, hidden, folder):
        text = build(s, for_agent=for_agent)
        if text:
            return s, text
        tried += 1
        if tried >= tries:
            break
    return None, ""


# --------------------------------------------------------------------------
# ``/continue``: a list of every local session to pick from
# --------------------------------------------------------------------------
#
# This project's sessions come from the folder's own listing (as above, so a
# session that has not reached the search index yet is there); every other
# set-up project's come from the search index (``search.recent``), which the
# tool server refreshes at its start and the dashboard after its scan: no
# session file is read to list them. Each page holds this project's next
# ``PAGE`` and the other projects' next ``PAGE``, numbered on from the page
# before. The numbers are kept per agent and project folder
# (``<state>/lists/``) for the answer, a number or a ref, which the hook or
# the ``continue`` tool resolves.

PAGE = 10
LISTS_DIR = "lists"
# A list is answered within this long, else it is forgotten.
LIST_TTL_S = 30 * 60

_LIST_WORDS = {
    "en": {"here": "This project", "folder": "This folder", "others": "Other projects", "none": "No sessions to continue.",
           "stopped": "did not finish", "more": "More: {cmd} more",
           "words": "Words: {cmd} <words>", "pick": "Answer: a number or <agent>:<id>",
           "still": "Other projects: still being read"},
    "zh": {"here": "本项目", "folder": "本文件夹", "others": "其他项目", "none": "没有可继续的会话。",
           "stopped": "未完成", "more": "更多：{cmd} more", "words": "按词：{cmd} <词>",
           "pick": "回复：编号或 <agent>:<id>", "still": "其他项目：仍在读取"},
}


@dataclass(frozen=True)
class Listing:
    items: tuple            # ((number, SessionRef), …), this project's first
    here: int               # how many of them are this project's
    page: int
    words: str | None
    index_ready: bool       # the search index exists (else other projects are missing)


def _from_row(row: dict, here_key: str) -> SessionRef:
    from agent_os.onboarding.import_scanner import path_key
    other = row.get("workspace") and path_key(row["workspace"]) != here_key
    return SessionRef(agent=row["agent"], native_id=row["native_id"], path=row["path"],
                      title=" ".join((row.get("title") or "").split()),
                      last_activity=row.get("at"),
                      project=(row.get("project_name") or None) if other else None,
                      workspace=row["workspace"] if other else None,
                      stopped=row.get("stopped"))


def _hidden_all(hidden) -> tuple[str, ...]:
    on = set(agents.readable_slugs())
    return tuple(sorted((set(hidden or ()) | setup_hidden()) | {a.slug for a in agents.ALL
                                                                 if a.slug not in on}))


def session_list(workspace: str, *, not_session: str | None = None, hidden=(), page: int = 1,
                 words: str | None = None, first: int = 1, state: str | None = None,
                 folder: str | None = None) -> Listing:
    """One page of the list: this project's sessions then every other set-up
    project's, newest first, ``PAGE`` of each, numbered from ``first``.
    ``words`` narrows both to the sessions the search index finds for them.
    ``folder``: the asking session's folder; below the project's, its
    sessions are this project's too (``project_sessions``)."""
    from agent_os.onboarding.import_scanner import path_key

    from orbital_plugin.core import search
    page = max(1, int(page or 1))
    here_key = path_key(workspace)
    off = set(_hidden_all(hidden))
    skip = dispatched_refs(state)
    start = (page - 1) * PAGE
    index_ready = os.path.isfile(search.index_path(state))
    if words and words.strip():
        found = search.search(words, limit=200, state=state).get("sessions") or []
        rows = search.recent(refs=[s["ref"] for s in found], limit=len(found) or 1,
                             hidden=tuple(off), state=state)
        rows = [r for r in rows if r["ref"] not in skip
                and not (not_session and _same_session(_from_row(r, here_key), not_session))]
        mine = [r for r in rows if path_key(r["workspace"] or "") == here_key]
        theirs = [r for r in rows if path_key(r["workspace"] or "") != here_key]
        here = [_from_row(r, here_key) for r in mine[start:start + PAGE]]
        others = [_from_row(r, here_key) for r in theirs[start:start + PAGE]]
    else:
        listed = [s for s in project_sessions(workspace, hidden=hidden, folder=folder)
                  if s.ref not in skip and not (not_session and _same_session(s, not_session))]
        here = listed[start:start + PAGE]
        marks = {r["ref"]: r.get("stopped") for r in
                 search.recent(refs=[s.ref for s in here], limit=PAGE, state=state)}
        here = [SessionRef(**{**s.__dict__, "stopped": marks.get(s.ref)}) for s in here]
        rows = search.recent(not_workspace=workspace, limit=PAGE + len(skip), offset=start,
                             hidden=tuple(off), state=state)
        mine = {s.ref for s in listed}
        others = [_from_row(r, here_key) for r in rows
                  if r["ref"] not in skip and r["ref"] not in mine][:PAGE]
    items = tuple(enumerate([*here, *others], max(1, first)))
    return Listing(items=items, here=len(here), page=page, words=(words or "").strip() or None,
                   index_ready=index_ready)


def render_list(listing: Listing, *, project: str, command: str, lang: str = "en",
                now: datetime | None = None, here_is_project: bool = True) -> str:
    """The list as the user sees it: one short line per session.
    ``here_is_project``: False in a folder in no project (its heading says
    "This folder")."""
    w = _LIST_WORDS.get(lang, _LIST_WORDS["en"])
    now = now or datetime.now(timezone.utc)
    ago = _WORDS.get(lang, _WORDS["en"])
    if not listing.items:
        lines = [w["none"]]
    else:
        lines = []
        for i, (n, s) in enumerate(listing.items):
            if i == 0 and listing.here:
                lines.append(f"{w['here' if here_is_project else 'folder']} · {project}")
            if i == listing.here:
                lines.append(w["others"])
            title = s.title or ago["untitled"]
            if len(title) > NOTICE_TITLE_MAX:
                title = title[:NOTICE_TITLE_MAX - 1].rstrip() + "…"
            parts = [f"{n}. {agents.name_of(s.agent)}", title]
            if s.workspace:
                parts.append(s.project or os.path.basename(s.workspace))
            parts.append(_ago(s.last_activity, now, ago))
            if s.stopped:
                parts.append(w["stopped"])
            lines.append(" · ".join(p for p in parts if p))
    if not listing.index_ready:
        lines.append(w["still"])
    lines.append(" · ".join([w["more"].format(cmd=command), w["words"].format(cmd=command),
                             w["pick"]]))
    return "\n".join(lines)


def _list_path(agent: str, workspace: str, state: str | None) -> str:
    import hashlib
    from agent_os.onboarding.import_scanner import path_key
    key = hashlib.sha1(path_key(workspace).encode("utf-8")).hexdigest()[:16]
    return os.path.join(state or paths.state_dir(), LISTS_DIR, f"{agent}-{key}.json")


def _read_list(agent: str, workspace: str, state: str | None) -> dict | None:
    import time
    try:
        with open(_list_path(agent, workspace, state), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or time.time() - float(data.get("at") or 0) > LIST_TTL_S:
        return None
    return data


def remember_list(listing: Listing, *, agent: str, workspace: str, session: str | None,
                  state: str | None = None) -> None:
    """Keep the list's numbers for the answer (page 1 starts over)."""
    import time
    old = _read_list(agent, workspace, state) if listing.page > 1 else None
    items = dict(old.get("items") or {}) if old else {}
    for n, s in listing.items:
        items[str(n)] = {"agent": s.agent, "native_id": s.native_id, "path": s.path,
                         "title": s.title, "at": s.last_activity, "project": s.project,
                         "workspace": s.workspace, "folder": s.folder}
    path = _list_path(agent, workspace, state)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"at": time.time(), "session": session, "page": listing.page,
                   "words": listing.words, "items": items}, fh)
    os.replace(tmp, path)


def list_page_after(agent: str, workspace: str, state: str | None = None) -> tuple[int, str | None, int]:
    """``(next page, its words, items numbered so far)`` for "more"."""
    data = _read_list(agent, workspace, state)
    if not data:
        return 1, None, 0
    return int(data.get("page") or 1) + 1, data.get("words"), len(data.get("items") or {})


def pending_list(agent: str, workspace: str, state: str | None = None) -> dict | None:
    """The list last shown to this agent in this folder, if still open."""
    return _read_list(agent, workspace, state)


def forget_list(agent: str, workspace: str, state: str | None = None) -> None:
    try:
        os.remove(_list_path(agent, workspace, state))
    except OSError:
        pass


def find_session(ref: str, workspace: str, *, hidden=(), state: str | None = None,
                 folder: str | None = None) -> SessionRef | None:
    """A session by ref from any set-up project: this folder's listing
    first (with ``folder``'s, as ``project_sessions``), then the search
    index. A hidden agent's session is None."""
    parsed = parse_ref(ref)
    if parsed is None or parsed[0] in _hidden_all(hidden):
        return None
    s = pick(workspace, ref=ref, hidden=hidden, folder=folder)
    if s is not None:
        return s
    from agent_os.onboarding.import_scanner import path_key

    from orbital_plugin.core import search
    rows = search.recent(refs=[f"{parsed[0]}:{parsed[1]}"], limit=1, state=state)
    return _from_row(rows[0], path_key(workspace)) if rows else None


def resolve_pick(answer: str, workspace: str, *, agent: str, hidden=(),
                 state: str | None = None, folder: str | None = None) -> SessionRef | None:
    """The session an answer to the list names: a number of the list last
    shown to ``agent`` in this folder, or a ref of any set-up project."""
    answer = (answer or "").strip().rstrip(".。")
    if answer.isdigit():
        data = _read_list(agent, workspace, state)
        item = (data.get("items") or {}).get(str(int(answer))) if data else None
        if not isinstance(item, dict):
            return None
        return SessionRef(agent=item["agent"], native_id=item["native_id"], path=item["path"],
                          title=item.get("title") or "", last_activity=item.get("at"),
                          project=item.get("project"), workspace=item.get("workspace"),
                          folder=item.get("folder"))
    return find_session(answer, workspace, hidden=hidden, state=state, folder=folder)


def list_text(workspace: str, *, project: str, agent: str, command: str,
              session: str | None = None, hidden=(), more: bool = False,
              words: str | None = None, page: int | None = None, lang: str = "en",
              state: str | None = None, folder: str | None = None,
              here_is_project: bool = True) -> tuple[Listing, str]:
    """Build, remember and render one page: what the hook and the tool
    show. ``more`` asks for the page after the last one shown (with its
    words). ``folder``: the asking session's folder (``session_list``).
    ``here_is_project``: False in a folder in no project."""
    count = 0
    if more:
        page, last_words, count = list_page_after(agent, workspace, state)
        words = words or last_words
    page = page or 1
    listing = session_list(workspace, not_session=session, hidden=hidden, page=page,
                           words=words, first=1 + (count if page > 1 else 0), state=state,
                           folder=folder)
    remember_list(listing, agent=agent, workspace=workspace, session=session, state=state)
    return listing, render_list(listing, project=project, command=command, lang=lang,
                                here_is_project=here_is_project)


# --------------------------------------------------------------------------
# The one line the user sees
# --------------------------------------------------------------------------

_WORDS = {
    "en": {"head": "Continuing", "now": "just now", "m": "{n} min ago", "h": "{n} h ago",
           "d": "{n} d ago", "untitled": "untitled"},
    "zh": {"head": "继续", "now": "刚刚", "m": "{n} 分钟前", "h": "{n} 小时前",
           "d": "{n} 天前", "untitled": "无标题"},
}


def _ago(value: str | None, now: datetime, words: dict) -> str:
    if not value:
        return ""
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    s = (now - at).total_seconds()
    if s < 60:
        return words["now"]
    if s < 3600:
        return words["m"].format(n=int(s // 60))
    if s < 86400:
        return words["h"].format(n=int(s // 3600))
    if s < 7 * 86400:
        return words["d"].format(n=int(s // 86400))
    return at.astimezone().strftime("%Y-%m-%d")


def notice(session: SessionRef, *, lang: str = "en", now: datetime | None = None) -> str:
    """One line naming what was picked, for the hook to show the user:
    ``Continuing · Codex · <title> · 2 h ago`` (``lang="zh"``:
    ``继续 · Codex · <title> · 2 小时前``)."""
    words = _WORDS.get(lang, _WORDS["en"])
    now = now or datetime.now(timezone.utc)
    title = session.title or words["untitled"]
    if len(title) > NOTICE_TITLE_MAX:
        title = title[:NOTICE_TITLE_MAX - 1].rstrip() + "…"
    parts = [words["head"], agents.name_of(session.agent), title,
             _ago(session.last_activity, now, words)]
    if session.workspace:       # another project: name it and its folder
        parts += [session.project or os.path.basename(session.workspace),
                  short_folder(session.workspace)]
    return " · ".join(p for p in parts if p)


def short_folder(folder: str) -> str:
    """``folder`` with the home folder written ``~``."""
    home = os.path.expanduser("~")
    return "~" + folder[len(home):] if folder == home or folder.startswith(home + os.sep) \
        else folder


# --------------------------------------------------------------------------
# ``orbit recap``: for checking by hand
# --------------------------------------------------------------------------


def settings_key(folder: str) -> str:
    from orbital_plugin.core.settings import folder_key
    return folder_key(folder)


def run_cli(*, folder: str | None = None, session: str | None = None,
            for_agent: str | None = None, list_only: bool = False, lang: str = "en",
            out=None) -> int:
    """``orbit recap [--folder] [--session <ref>] [--for <agent>] [--list]``:
    the notice and the recap of what "continue" would pick, or the list."""
    import sys
    out = out or sys.stdout
    workspace = os.path.abspath(folder or os.getcwd())
    if list_only:
        now = datetime.now(timezone.utc)
        sessions = project_sessions(workspace)
        if not sessions:
            print("No sessions in this folder.", file=out)
            return 0
        for s in sessions:
            print(f"{s.ref}  {notice(s, lang=lang, now=now)}", file=out)
        return 0
    s = pick(workspace, ref=session)
    if s is None:
        print("No such session in this folder." if session else "No sessions in this folder.",
              file=out)
        return 1 if session else 0
    if folder and settings_key(workspace) != settings_key(os.getcwd()):
        # Continued from another folder than the one asking: the recap names
        # that folder, where its files are.
        from dataclasses import replace
        s = replace(s, workspace=workspace, project=os.path.basename(workspace.rstrip(os.sep)))
    # No --for: the first agent Orbit is installed in that is not the
    # session's own (a continue lands through the hooks).
    target = for_agent or next((a for a in agents.pluggable_slugs() if a != s.agent), s.agent)
    if agents.get(target) is None:
        print(f"Unknown agent: {target}", file=out)
        return 2
    text = build(s, for_agent=target)
    print(notice(s, lang=lang), file=out)
    print("", file=out)
    print(text if text else "(nothing to carry from this session)", file=out)
    return 0
