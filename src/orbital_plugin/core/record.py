# SPDX-License-Identifier: GPL-3.0-or-later
"""Record: the end-of-round step and who added each entry (architecture §4
"Record").

**Asking.** At the end of a round (the end hook's first firing), when the
round wrote or edited a file outside ``orbital/`` (the agent adapter's
``round_changes``, the app's rule), the project's record switch is on, the
session can write, and the round did not already write a memory file (the
app's own skip, ``_maybe_schedule_worker_memory_record``, unless the
project has no goals yet): a pending note is written under the state folder
(the agent, the session, and the three memory files as they are), and the
stop is blocked with the app's own text
(``app_texts.build_worker_memory_record_text``). The second firing always
releases.

**In the reply.** An agent whose end hook's extra step cannot use tools
(``record_via = RECORD_BY_REPLY``) is asked with ``record_reply.text``
instead: the same step, with the record given in the reply in a small form.
The note says ``via: reply``; at the second firing ``take_reply`` writes the
reply's form into the memory files (``record_reply.apply``) before
``finish_pending``, so the entries go through the same rules and get the
same author marks. A reply with no form that does not say "nothing to
record" is asked for once more (``REPLY_ASKS_AGAIN``); the firing after
that releases.

**Who added it.** ``finish_pending(workspace)`` compares the memory files
with the note's snapshot and, for each file that changed, brings the
agent's plain Markdown under the app's rules with the SNAPSHOT as the
previous text (``bring_under_rules``: the app's ``process_on_write`` step
for step, which itself would diff against the disk that already holds the
new text and re-mint every id), keeping the format header and letting the
app's code write the archives; then every new entry's hidden line gets
``by:<agent slug>`` and ``session:<agent slug>:<native id>`` (keys with no
meaning in the app's mem comment; checked in its source at the commit).
It runs the next time any part of the plugin works in the project: the end
hook's second firing, the next end of a round, the next session start, and
the dashboard may call it. It never depends on the second firing. The note
is claimed by an atomic rename, so two processes never finish it twice.

Files a dispatched session changed (``note_dispatched_changes``, written by
the tool server) count as the dispatcher's round: the dispatched session
itself does not record.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import date

from orbital_plugin.core import events, hidden_lines, paths, settings
from orbital_plugin.core.agents.hooks import RECORD_BY_REPLY

PENDING_DIR = "pending"
DISPATCHED_DIR = "dispatched"
# The memory files the record step writes, by the app's keys.
KEYS = ("state", "decisions", "lessons")
FILENAMES = {"state": "PROJECT_STATE.md", "decisions": "DECISIONS.md", "lessons": "LESSONS.md"}
NOTHING_TO_RECORD = "nothing to record"
# An agent that records in its reply is asked once more, in the same turn,
# when its reply has no record and does not say there is none.
REPLY_ASKS_AGAIN = 1


def _key_name(workspace: str) -> str:
    return hashlib.sha1(settings.folder_key(workspace).encode("utf-8")).hexdigest()[:16]


def pending_path(workspace: str, state: str | None = None) -> str:
    return os.path.join(state or paths.state_dir(), PENDING_DIR, _key_name(workspace) + ".json")


def _dispatched_path(workspace: str, state: str | None = None) -> str:
    return os.path.join(state or paths.state_dir(), DISPATCHED_DIR, _key_name(workspace) + ".jsonl")


def _memory_path(workspace: str, key: str) -> str:
    return os.path.join(workspace, "orbital", FILENAMES[key])


def _read(path: str) -> str | None:
    from agent_os.utils.text_io import read_text_lenient
    return read_text_lenient(path)


def _atomic_write(path: str, text: str) -> None:
    tmp = f"{path}.{os.getpid()}.orbital-plugin.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _write_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, path)


def snapshot(workspace: str) -> dict[str, str | None]:
    """The three memory files as they are now (None: the file is missing)."""
    return {k: _read(_memory_path(workspace, k)) for k in KEYS}


# --------------------------------------------------------------------------
# The app's rules, with the snapshot as the previous text
# --------------------------------------------------------------------------


def bring_under_rules(workspace: str, key: str, content: str, prev: str | None, *,
                      today: str | None = None) -> str:
    """The app's ``memory_entries.process_on_write`` for one of the three
    entry files, step for step, with ``prev`` (the snapshot) as the previous
    text instead of the disk. Archives are written by the app's own code
    (pointer folding, supersedes). Returns the live text to write.

    One step before the app's: in DECISIONS and LESSONS, a hidden line an
    agent left below a detail line is put back under its bullet, in both
    texts (``hidden_lines.reattach_hidden_lines``), so the entry keeps its
    id, dates and marks instead of being copied. The app's own path has no
    such step."""
    from agent_os.agent import memory_entries as me
    today = today or date.today().isoformat()
    if key in hidden_lines.KEYS:
        content = hidden_lines.reattach_hidden_lines(content)
        prev = hidden_lines.reattach_hidden_lines(prev)
    content = me.ensure_format_header(content, key)
    orbital_dir = os.path.join(workspace, "orbital")
    archive_path = os.path.join(orbital_dir, me.ARCHIVE_FILENAME[me.ARCHIVE_OF[key]])
    ids_in_archive = me.archive_ids(me._read(archive_path))
    if key == "state":
        from agent_os.agent import asks
        content, _w = asks.convert_legacy_on_write(orbital_dir, content, today=today)
    res = me.normalise(content, key)
    if res.pointers:
        folded = me.fold_pointers_into_archive(orbital_dir, key, res.pointers, ids_in_archive,
                                               today=today)
        if folded:
            ids_in_archive = me.archive_ids(me._read(archive_path))
    content = res.text
    if key == "state":
        from agent_os.agent import asks, flag_chokepoint
        merged, _w = flag_chokepoint.reconcile_flags(
            prev, content, today, asks.dropped_texts(orbital_dir, recent=False))
    else:
        merged, _w = me.stamp(content, prev, key, today=today, archive_ids=ids_in_archive)
    merged, _restored = me.conserve_ids(prev, merged, ids_in_archive, key=key, seen=None)
    if key in me.DURABLE_KEYS:
        merged, replaced, _notes = me.resolve_supersedes(merged, key, ids_in_archive)
        if replaced:
            me.archive_replacements(orbital_dir, key, replaced, today=today)
    return merged


def stamp_authors(text: str, prev: str | None, key: str, *, by: str,
                  session: str) -> tuple[str, int]:
    """``(text, how many entries were stamped)``: every entry of ``text``
    that is new against ``prev`` (an id the snapshot did not have, and a
    bullet line it did not have) gets ``by`` and ``session`` in its hidden
    line. An entry that already names an author keeps it."""
    from agent_os.agent import memory_entries as me
    from agent_os.agent import state_blocks
    old_ids: set[str] = set()
    old_keys: set[str] = set()
    if key in hidden_lines.KEYS:
        prev = hidden_lines.reattach_hidden_lines(prev)     # as bring_under_rules read it
    if prev:
        _l, old = state_blocks.parse(me.normalise(prev, key).text)
        old_ids = {b.id for b in old if b.id}
        old_keys = {me._bullet_key(b) for b in old}
    lines, blocks = state_blocks.parse(text)
    by_start = {b.start: b for b in blocks}
    out: list[str] = []
    added = 0
    i = 0
    while i < len(lines):
        b = by_start.get(i)
        if b is None:
            out.append(lines[i])
            i += 1
            continue
        if b.id and b.id not in old_ids and me._bullet_key(b) not in old_keys \
                and "by" not in b.fields:
            out.extend(state_blocks.render(b, {**b.fields, "by": by, "session": session}))
            added += 1
        else:
            out.extend(lines[b.start:b.end + 1])
        i = b.end + 1
    return "\n".join(out), added


# --------------------------------------------------------------------------
# The pending note
# --------------------------------------------------------------------------


def note_pending(workspace: str, agent: str, session: str | None, *,
                 state: str | None = None, via: str | None = None) -> dict:
    note = {"version": 1, "workspace": workspace, "agent": agent, "session": session,
            "at": events.now().isoformat(), "snapshot": snapshot(workspace)}
    if via:
        note["via"] = via       # the record comes in the agent's reply (record_reply.py)
    _write_json(pending_path(workspace, state), note)
    return note


def _pending_note(workspace: str, state: str | None = None) -> dict | None:
    try:
        with open(pending_path(workspace, state), encoding="utf-8") as fh:
            note = json.load(fh)
    except (OSError, ValueError):
        return None
    return note if isinstance(note, dict) else None


def take_reply(adapter, event, workspace: str, *, state: str | None = None) -> dict | None:
    """At the end hook's second firing, for an agent that records in its
    reply: write the reply's record into the memory files, when this
    session's pending note asked for one. The note stays for
    ``finish_pending``. None when there was nothing to take."""
    note = _pending_note(workspace, state)
    if not note or note.get("via") != RECORD_BY_REPLY or note.get("agent") != adapter.slug \
            or note.get("session") != event.session_id:
        return None
    from orbital_plugin.core import record_reply
    if not settings.record_on(workspace, state):
        return None
    got = record_reply.apply(workspace, event.last_reply)
    got["asked_again"] = False
    if not got["blocks"] and not record_reply.says_nothing(event.last_reply) \
            and note.get("asked_again", 0) < REPLY_ASKS_AGAIN:
        # The reply has no record and does not say there is none (the agent
        # tried a tool, which the closed step refused, or wrote prose): ask
        # once more, still in this turn. The note stays pending.
        note["asked_again"] = note.get("asked_again", 0) + 1
        _write_json(pending_path(workspace, state), note)
        got["asked_again"] = True
    events.log("record_reply", state, agent=adapter.slug,
               session=f"{adapter.slug}:{event.session_id or ''}", workspace=workspace,
               reply=event.last_reply is not None, blocks=got["blocks"], added=got["added"],
               removed=got["removed"], ignored=got["ignored"], files=len(got["files"]),
               asked_again=got["asked_again"])
    return got


def has_pending(workspace: str, state: str | None = None) -> bool:
    return os.path.isfile(pending_path(workspace, state))


def clear_pending(workspace: str, state: str | None = None) -> None:
    try:
        os.remove(pending_path(workspace, state))
    except OSError:
        pass


def finish_pending(workspace: str, *, state: str | None = None,
                   today: str | None = None) -> dict | None:
    """Finish the project's pending record, if there is one: bring what the
    agent wrote under the app's rules against the snapshot, stamp the new
    entries with their author, log a ``record`` event, remove the note.
    ``{"agent", "session", "added", "by_file"}``, or None when nothing was
    pending (or another process is finishing it)."""
    path = pending_path(workspace, state)
    claim = f"{path}.{os.getpid()}.claim"
    try:
        os.rename(path, claim)
    except OSError:
        return None
    try:
        try:
            with open(claim, encoding="utf-8") as fh:
                note = json.load(fh)
        except (OSError, ValueError):
            return None
        if not isinstance(note, dict) or not isinstance(note.get("snapshot"), dict):
            return None
        agent = note.get("agent") or ""
        native = note.get("session") or ""
        ref = f"{agent}:{native}" if native else agent
        by_file = {}
        if settings.record_on(workspace, state):
            for key in KEYS:
                before = note["snapshot"].get(key)
                fpath = _memory_path(workspace, key)
                now = _read(fpath)
                if now is None or now == before:
                    continue
                text = bring_under_rules(workspace, key, now, before, today=today)
                text, n = stamp_authors(text, before, key, by=agent, session=ref)
                if text != now:
                    _atomic_write(fpath, text)
                if n:
                    by_file[key] = n
        added = sum(by_file.values())
        events.log("record", state, agent=agent, session=ref, workspace=workspace,
                   added=added, by_file=by_file)
        return {"agent": agent, "session": ref, "added": added, "by_file": by_file}
    finally:
        try:
            os.remove(claim)
        except OSError:
            pass


# --------------------------------------------------------------------------
# Files a dispatched session changed
# --------------------------------------------------------------------------


def note_dispatched_changes(workspace: str, agent: str, files: list[str], *,
                            state: str | None = None) -> None:
    """The tool server notes the files a dispatched session changed; the next
    end of a round in this project counts them as its own."""
    if not files:
        return
    path = _dispatched_path(workspace, state)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    line = json.dumps({"agent": agent, "files": list(files)}, ensure_ascii=False) + "\n"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(line)


def take_dispatched_changes(workspace: str, state: str | None = None) -> list[str]:
    path = _dispatched_path(workspace, state)
    claim = f"{path}.{os.getpid()}.claim"
    try:
        os.rename(path, claim)
    except OSError:
        return []
    out: list[str] = []
    try:
        with open(claim, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                files = rec.get("files") if isinstance(rec, dict) else None
                for f in files if isinstance(files, list) else []:
                    if isinstance(f, str) and f not in out:
                        out.append(f)
    except OSError:
        pass
    finally:
        try:
            os.remove(claim)
        except OSError:
            pass
    return out


# --------------------------------------------------------------------------
# The end of a round
# --------------------------------------------------------------------------


def round_end(adapter, event, workspace: str, *, dispatched: bool = False,
              state: str | None = None):
    """The answer at the end of a round: ``("block", text)``, ``("released",
    result of finish_pending or None)``, or ``("nothing", None)``."""
    by_reply = getattr(adapter, "record_via", None) == RECORD_BY_REPLY
    if event.second_firing:
        if by_reply:
            got = take_reply(adapter, event, workspace, state=state)
            if got is not None and got["asked_again"]:
                from orbital_plugin.core import record_reply
                return "block", record_reply.AGAIN
        return "released", finish_pending(workspace, state=state)
    if dispatched:
        return "nothing", None
    finish_pending(workspace, state=state)          # an earlier round's, never finished
    if getattr(adapter, "record_off", None) is not None:
        return "nothing", None                      # the agent cannot take the step
    data = settings.read(state)
    if not settings.record_on(workspace, data=data):
        take_dispatched_changes(workspace, state)
        return "nothing", None
    if adapter.session_can_write(event) is False:
        return "nothing", None
    if not event.transcript_path:
        return "nothing", None
    gate = adapter.round_changes(event.transcript_path, workspace)
    if gate is None:
        return "nothing", None
    changed, wrote_memory = gate
    changed = list(changed)
    for f in take_dispatched_changes(workspace, state):
        from orbital_plugin.core.app_texts import worker_turn_changed_files
        extra, _m = worker_turn_changed_files([{"name": "write", "arguments": {"path": f}}],
                                              workspace)
        changed += [x for x in extra if x not in changed]
    if not changed:
        return "nothing", None
    from orbital_plugin.core import app_texts
    goals_missing = app_texts.project_goals_missing(workspace)
    if wrote_memory and not goals_missing:
        return "nothing", None
    if by_reply:
        from orbital_plugin.core import record_reply
        note_pending(workspace, adapter.slug, event.session_id, state=state, via=RECORD_BY_REPLY)
        events.log("record_ask", state, agent=adapter.slug,
                   session=f"{adapter.slug}:{event.session_id or ''}", workspace=workspace,
                   files=len(changed), via=RECORD_BY_REPLY)
        return "block", record_reply.text(changed, goals_missing=goals_missing)
    note_pending(workspace, adapter.slug, event.session_id, state=state)
    events.log("record_ask", state, agent=adapter.slug,
               session=f"{adapter.slug}:{event.session_id or ''}", workspace=workspace,
               files=len(changed))
    return "block", app_texts.build_worker_memory_record_text(changed, goals_missing=goals_missing)
