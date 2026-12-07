# SPDX-License-Identifier: GPL-3.0-or-later
"""Codex: other agents' sessions in its own list (``core/listed.py``), and
a session continued into Codex on demand (``land``: "Continue in", the
launcher's continue), both by Codex's own import of Claude Code chats
(docs/evidence/native-list/REPORT-2.md, Part 1). Nothing is written into
Codex's store by Orbit, and no model turn is run.

**The route.** Each copy is written as a Claude Code session file with
Orbit's own writer (``claude_short.write_session``) into a staging home of
Orbit's (``<state>/codex-import/.claude/projects/…``). Codex's app server is
started with ``HOME`` set to that staging home and ``CODEX_HOME`` set to the
person's Codex store (detection reads ``$HOME/.claude/projects`` only),
then: ``externalAgentConfig/detect``, ``externalAgentConfig/import`` of the
chosen files, ``thread/name/set`` (the original's title and its agent),
``thread/memoryMode/set`` ``disabled`` (an imported thread has memory on,
and a signed-in Codex might later summarise it with model calls),
``thread/read`` for the rollout's path. The completion message gives each
staged file's new thread; the original's ref goes into Orbit's event log as
a ``land`` line (``codex_short.note_landed``).

**The one touch outside Codex's own calls**: an imported thread sorts at
the moment of import, above the person's own work, and no supported call
changes that. So the rollout file Codex has just written for an imported
copy gets its modified time set to the original's last activity
(``date_rollout``). Only that file, only right after Codex wrote it, only
its time. The app server's ``thread/list`` sorted by ``updated_at`` follows
it; the ``codex resume`` screen does not (it reads ``updated_at`` from
Codex's database, which the import sets to the import moment, and Orbit
never writes that database), so there the copies still sit on top
(docs/evidence/native-list/REPORT-3.md, question 2).

**Updates are append-only in Codex**: a staged file that grew by appending
is imported into the same thread (only the new turns); one whose earlier
part changed is silently kept as it was. So the staged file only grows
while it is a copy: when the original's short session is the staged one
with more messages after it (its opening line aside), those are appended
and imported; otherwise (the short session's rule collapsed older turns,
or the last reply grew) the Codex copy is left as it is (``kept``) until it
leaves the bound.

**Removing**: ``thread/delete`` (the rollout goes), then the staged file.
Codex keeps its own record of every imported path
(``$CODEX_HOME/external_agent_session_imports.json``, never written here)
and will not import a recorded path again, even after the thread is
deleted; so a copy written again later is staged under the next
generation's name (``staged_path``). That record is also how a copy whose
state was lost is found again, never imported twice.

**Only when there is something to do**: the app server connects to
chatgpt.com and github.com at every start (its own behaviour), so it is
started only for a pass with something to import, update or remove; a copy
left as it is starts nothing.

**Landing on demand** (``land``): the same staging, writer and calls, one
copy at a time, under names of its own (``landed_path``), dated now (it is
what the person opens), in the Codex project whose root is the folder when
there is one. The carried conversation arrives as Codex's own turns, the
opening line first (it names the file the person continued from), and the
thread is ready with no model call: nothing to wait for, nothing refused
by a model or a usage limit. A second landing of the same short session
opens the copy already there while nobody continued it, whether it was
landed or listed; once the person spoke in it, or the session changed, a
new copy is made under the next name. Verified in scratch homes on Codex
0.157.1 and 0.171 (signed in): the imported thread is listed and read with
its turns, resumes, and a real turn answered from the carried
conversation (docs/architecture.md §34).
"""

from __future__ import annotations

import errno
import glob
import hashlib
import json
import os
from datetime import datetime, timezone

STAGING = "codex-import"
IMPORTS_FILE = "external_agent_session_imports.json"
# A copy removed and written again is staged under a new name, at most this
# many times per original and folder.
GENERATIONS = 64
IMPORT_TIMEOUT_S = 120.0
# Detection's own bounds are the file's age and a count; the pass asks for
# what it staged, so both are wide.
DETECT_MAX_SESSIONS = 5000
DETECT_MAX_DAYS = 3650
# What a landed copy's staged name is made from, after the original's ref.
LANDED = "#landed"
# Codex's projects asked for, at most, when finding the folder's.
PROJECT_PAGES = 20


def staging_home(state: str | None = None) -> str:
    from orbital_plugin.core import paths
    return os.path.join(state or paths.state_dir(), STAGING)


def staged_path(staging: str, ref: str, folder: str, n: int = 0) -> str:
    """The staged file of the copy of ``ref`` in ``folder``, generation
    ``n``: the same every time, so a lost state file never makes a second
    copy. Its folder is the one the writer puts it in
    (``claude_short.project_dir_name``)."""
    from orbital_plugin.core.agents import claude_short
    sid = claude_short.listed_id(ref if n == 0 else f"{ref}#{n}", folder)
    return os.path.join(staging, ".claude", "projects", claude_short.project_dir_name(folder),
                        sid + ".jsonl")


def landed_path(staging: str, ref: str, folder: str, n: int = 0) -> str:
    """The staged file of a copy landed on demand (``land``): its own
    names, apart from the list's copies of the same session."""
    return staged_path(staging, f"{ref}{LANDED}", folder, n)


def _real(path: str) -> str:
    return os.path.realpath(path)


def import_records(codex_home: str | None) -> list[dict]:
    """Codex's own record of what its import took (read only)."""
    if not codex_home:
        return []
    try:
        with open(os.path.join(codex_home, IMPORTS_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    recs = data.get("records") if isinstance(data, dict) else None
    return [r for r in recs or [] if isinstance(r, dict) and isinstance(r.get("source_path"), str)]


def rollout_of(codex_home: str | None, thread: str | None) -> str | None:
    """The rollout of ``thread`` in the person's store, or None (deleted,
    archived or never there)."""
    if not codex_home or not thread or "/" in thread:
        return None
    hits = glob.glob(os.path.join(codex_home, "sessions", "*", "*", "*",
                                  f"rollout-*{thread}.jsonl"))
    return hits[0] if hits else None


def thread_of(rollout: str) -> str | None:
    """The thread id a rollout's file name ends with."""
    name = os.path.basename(rollout or "")
    if not name.endswith(".jsonl") or len(name) < 42:
        return None
    return name[:-len(".jsonl")][-36:]


def fingerprint(path: str) -> list | None:
    """``[size, hash of the last 4 KiB]`` of a rollout: what changes when
    Codex adds anything to it. Not its time (``date_rollout`` sets that)."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 4096))
            tail = fh.read()
    except OSError:
        return None
    return [size, hashlib.sha1(tail).hexdigest()]


def date_rollout(path: str, at: float) -> None:
    """THE ONE CHANGE ORBIT MAKES TO A FILE CODEX WROTE: the modified time of
    the rollout Codex has just written for an imported copy, set to the
    original's last activity, so the app server's ``thread/list`` (sort
    ``updated_at``) sorts and dates the row there instead of at the moment
    of import (REPORT-2.md Part 1 §2); the ``codex resume`` screen reads
    Codex's database instead and is not moved by it (REPORT-3.md Q2).
    Nothing in the file changes."""
    os.utime(path, (at, at))


def _appendable(old: list, new: list) -> list | None:
    """The messages to append so the staged copy ``old`` becomes ``new``;
    None when ``new`` is not ``old`` with more after it. The opening line is
    left out of the comparison (its date and title follow the original; the
    staged one stays as it was imported)."""
    if not old or len(new) <= len(old) or new[1:len(old)] != old[1:]:
        return None
    return new[len(old):]


def run_pass(adapter, writes: list, removals: list[str], *, home: str | None,
             state: str | None) -> tuple[list, list]:
    """``AgentAdapter.relist`` for Codex (the module's docstring)."""
    from orbital_plugin.core.agents import claude_short, codex_short
    codex_home = adapter.agent_home(home)
    cmd = adapter.find_command() or adapter.command
    if not codex_home or not os.path.isdir(codex_home) or not cmd:
        # No Codex store here (its app server does not start without one)
        # or no Codex: nothing can be written, nothing is started.
        gone = OSError("Codex is not set up on this machine")
        return [None] * len(writes), [gone] * len(removals)
    staging = staging_home(state)
    records = import_records(codex_home)
    by_path = {_real(r["source_path"]): r for r in records}
    staged_of = {r.get("imported_thread_id"): r["source_path"] for r in records}
    results: list = [None] * len(writes)
    pending: list = []          # (job index, staged path, size before an append or None)

    for i, job in enumerate(writes):
        ref = f"{job.short.agent}:{job.short.native_id}"
        try:
            if job.replace is None:
                for n in range(GENERATIONS):
                    sp = staged_path(staging, ref, job.folder, n)
                    rec = by_path.get(_real(sp))
                    if rec is None:
                        if os.path.exists(sp):
                            os.remove(sp)       # staged by a pass that did not finish
                        claude_short.write_session(
                            job.short, job.folder, os.path.dirname(os.path.dirname(sp)),
                            session_id=os.path.basename(sp)[:-len(".jsonl")],
                            now=datetime.fromtimestamp(job.at, timezone.utc),
                            title=job.short.listed_title())
                        pending.append((i, sp, None))
                        break
                    there = rollout_of(codex_home, rec.get("imported_thread_id"))
                    if there is not None:   # imported before, its state lost: never twice
                        results[i] = FileExistsError(errno.EEXIST, "a copy is there", there)
                        break
                    # deleted: Codex will not take that name again
                continue
            if fingerprint(job.path) != list(job.replace):
                results[i] = FileExistsError(errno.EEXIST, "the copy changed", job.path)
                continue
            thread = thread_of(job.path)
            sp = staged_of.get(thread)
            add = None
            if sp and os.path.isfile(sp):
                add = _appendable(claude_short.written_messages(sp), job.short.messages())
            if not add:
                results[i] = (thread, job.path, False)
                continue
            size = os.path.getsize(sp)
            claude_short.append_messages(sp, add, datetime.fromtimestamp(job.at, timezone.utc))
            pending.append((i, sp, size))
        except (OSError, ValueError) as err:
            results[i] = err

    removed: list = [None] * len(removals)
    if not pending and not removals:
        return results, removed             # nothing to import or remove: no app server

    rpc = _server(cmd, staging, {**os.environ}, codex_home)
    dated: list = []            # (rollout, at): after the app server has ended
    try:
        rpc.call("initialize", _hello())
        rpc.notify("initialized")
        try:
            done = _import(rpc, [sp for _i, sp, _s in pending])[0] if pending else {}
        except codex_short.AppServerError:
            done = {}               # nothing known taken: every staged change is undone
        for i, sp, size in pending:
            job = writes[i]
            thread = done.get(_real(sp))
            if thread is None:
                # Not taken: the staged file goes back to what Codex has.
                try:
                    if size is None:
                        os.remove(sp)
                    else:
                        os.truncate(sp, size)
                except OSError:
                    pass
                results[i] = OSError("Codex's import did not take it")
                continue
            try:
                rpc.call("thread/name/set", {"threadId": thread,
                                             "name": job.short.listed_title()})
            except codex_short.AppServerError:
                pass                # its custom-title row named it already
            if size is None:        # a grown copy keeps the mode it was given (seen)
                try:
                    rpc.call("thread/memoryMode/set", {"threadId": thread, "mode": "disabled"})
                except codex_short.AppServerError as err:
                    # Never left with memory on: the copy goes again.
                    try:
                        rpc.call("thread/delete", {"threadId": thread})
                    except codex_short.AppServerError:
                        pass
                    results[i] = OSError(f"memory not switched off: {err}")
                    continue
            path = None
            try:
                got = rpc.call("thread/read", {"threadId": thread})
                path = (got.get("thread") or {}).get("path")
            except codex_short.AppServerError:
                pass
            path = path if isinstance(path, str) and os.path.isfile(path) \
                else rollout_of(codex_home, thread)
            if path is None:
                results[i] = OSError("the imported thread's file was not found")
                continue
            if size is None:
                codex_short.note_landed(job.short, thread, job.folder, state)
            dated.append((path, job.at))
            results[i] = (thread, path)
        for j, path in enumerate(removals):
            thread = thread_of(path)
            try:
                rpc.call("thread/delete", {"threadId": thread})
            except codex_short.AppServerError as err:
                removed[j] = OSError(str(err))
                continue
            sp = staged_of.get(thread)
            if sp and _real(sp).startswith(_real(staging) + os.sep):
                try:
                    os.remove(sp)
                except OSError:
                    pass
    finally:
        rpc.close()
    for path, at in dated:
        try:
            date_rollout(path, at)
        except OSError:
            pass
    return results, removed


def _hello() -> dict:
    from orbital_plugin import __version__
    from orbital_plugin.core.agents import codex_short
    return {"clientInfo": {"name": codex_short.CLIENT_NAME, "title": "Orbit",
                           "version": __version__},
            "capabilities": {"experimentalApi": True}}


def _server(cmd: str, staging: str, env: dict, codex_home: str):
    """Codex's app server for an import: ``HOME`` the staging home (its
    detection reads ``$HOME/.claude/projects`` only), ``CODEX_HOME`` the
    person's store, run in the staging home. Not yet initialised."""
    from orbital_plugin.core.agents import codex_short
    os.makedirs(staging, exist_ok=True)
    return codex_short._Rpc([cmd, "app-server"], staging,
                            {**env, "HOME": staging, "CODEX_HOME": codex_home})


def _import(rpc, paths: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """Detect, then import the staged ``paths`` Codex offers: ``({real
    staged path: thread id}, {real staged path: Codex's words of its
    failure})`` from the completion message."""
    from orbital_plugin.core.agents import codex_short
    want = {_real(p) for p in paths}
    got = rpc.call("externalAgentConfig/detect", {"includeHome": True,
                                                  "maxSessions": DETECT_MAX_SESSIONS,
                                                  "maxSessionAgeDays": DETECT_MAX_DAYS})
    chosen = []
    for item in got.get("items") or []:
        if not isinstance(item, dict) or item.get("itemType") != "SESSIONS":
            continue
        for s in (item.get("details") or {}).get("sessions") or []:
            if isinstance(s, dict) and isinstance(s.get("path"), str) \
                    and _real(s["path"]) in want:
                chosen.append(s)
    if not chosen:
        return {}, {}
    started = rpc.call("externalAgentConfig/import", {"migrationItems": [{
        "itemType": "SESSIONS", "description": "Orbit: other agents' sessions", "cwd": None,
        "details": {"sessions": chosen}}]})
    iid = started.get("importId")
    note = rpc.wait_note("externalAgentConfig/import/completed",
                         lambda p: p.get("importId") == iid, IMPORT_TIMEOUT_S)
    out: dict[str, str] = {}
    failed: dict[str, str] = {}
    for result in ((note or {}).get("params") or {}).get("itemTypeResults") or []:
        for ok in (result or {}).get("successes") or []:
            if isinstance(ok, dict) and isinstance(ok.get("source"), str) \
                    and isinstance(ok.get("target"), str):
                out[_real(ok["source"])] = ok["target"]
        for bad in (result or {}).get("failures") or []:
            if isinstance(bad, dict) and isinstance(bad.get("source"), str):
                failed[_real(bad["source"])] = str(bad.get("message") or "failed")
    if note is None:
        raise codex_short.AppServerError("the import did not complete")
    return out, failed


# --------------------------------------------------------------------------
# Landing one copy on demand ("Continue in", the launcher's continue)
# --------------------------------------------------------------------------


def _reusable(staging: str, codex_home: str, by_path: dict, ref: str, folder: str,
              messages: list) -> str | None:
    """A thread already made of exactly this short session that nobody
    continued: a copy landed before, else one the list made (``run_pass``).
    Its staged file holds the same messages (Orbit's opening included, so
    the file it was continued from too), its rollout is still in the store
    (not deleted, not archived) and the person has said nothing in it
    (``core/carried.py``). None when there is none."""
    from orbital_plugin.core import carried
    from orbital_plugin.core.agents import claude_short
    for name in (landed_path, staged_path):
        for n in range(GENERATIONS):
            sp = name(staging, ref, folder, n)
            rec = by_path.get(_real(sp))
            if rec is None:
                break                   # generations are taken in order
            thread = rec.get("imported_thread_id")
            rollout = rollout_of(codex_home, thread)
            try:
                same = rollout is not None and os.path.isfile(sp) \
                    and claude_short.written_messages(sp) == messages
            except (OSError, ValueError):
                same = False
            if same and carried.skipped("codex", rollout):
                return thread
    return None


def _project_of(rpc, folder: str) -> str | None:
    """The id of the person's Codex project one of whose roots is
    ``folder`` (real paths compared), else None. A Codex that does not know
    ``project/list`` has none."""
    from orbital_plugin.core.agents import codex_short
    want = _real(folder)
    cursor = None
    for _ in range(PROJECT_PAGES):
        try:
            got = rpc.call("project/list", {"cursor": cursor} if cursor else {})
        except codex_short.AppServerError:
            return None
        for p in got.get("data") or []:
            if not isinstance(p, dict) or not isinstance(p.get("id"), str):
                continue
            for root in p.get("roots") or []:
                path = root.get("path") if isinstance(root, dict) else None
                if isinstance(path, str) and path and _real(path) == want:
                    return p["id"]
        cursor = got.get("nextCursor")
        if not isinstance(cursor, str) or not cursor:
            return None
    return None


def land(short, folder: str, *, cmd: str, env: dict, codex_home: str,
         state: str | None = None) -> str:
    """``Codex.land_short_session``: ``short`` made a thread of the person's
    Codex store by Codex's own import, with no model turn; its thread id.

    The same short session landed again while its copy is untouched opens
    that copy (``_reusable``), with no app server started. Otherwise it is
    staged under the next free landed name (``landed_path``) with Orbit's
    writer, dated now, titled as the original; the app server (``cmd``,
    ``env`` the person's own) detects and imports it, names it, and puts it
    in the Codex project whose root is ``folder`` when there is one
    (``thread/metadata/update``; never a project made). Memory is left at
    Codex's own setting, as for any thread the person works in. The
    original's ref goes into Orbit's event log (``codex_short.note_landed``).
    Raises ``codex_short.AppServerError`` with Codex's own words when the
    import fails or the thread is not there after it; nothing stays staged
    then."""
    from orbital_plugin.core.agents import claude_short, codex_short
    ref = f"{short.agent}:{short.native_id}"
    staging = staging_home(state)
    by_path = {_real(r["source_path"]): r for r in import_records(codex_home)}
    messages = short.messages()
    thread = _reusable(staging, codex_home, by_path, ref, folder, messages)
    if thread:
        return thread
    for n in range(GENERATIONS):
        sp = landed_path(staging, ref, folder, n)
        if _real(sp) not in by_path:
            break
    else:
        raise codex_short.AppServerError("this session was landed in Codex too many times")
    if os.path.exists(sp):
        os.remove(sp)                   # staged by a landing that did not finish
    claude_short.write_session(short, folder, os.path.dirname(os.path.dirname(sp)),
                               session_id=os.path.basename(sp)[:-len(".jsonl")],
                               title=short.title)
    rpc = None
    try:
        try:
            os.makedirs(codex_home, exist_ok=True)      # what Codex makes on its first start
            rpc = _server(cmd, staging, env, codex_home)
            rpc.call("initialize", _hello())
            rpc.notify("initialized")
            done, failed = _import(rpc, [sp])
            thread = done.get(_real(sp))
            if thread is None:
                raise codex_short.AppServerError(
                    f"its import failed: {failed[_real(sp)]}" if _real(sp) in failed
                    else "its import did not take the session")
            path = None
            try:
                got = rpc.call("thread/read", {"threadId": thread})
                path = (got.get("thread") or {}).get("path")
            except codex_short.AppServerError:
                pass
            if not (isinstance(path, str) and os.path.isfile(path)) \
                    and rollout_of(codex_home, thread) is None:
                raise codex_short.AppServerError("the imported thread was not found")
        except BaseException:
            if _real(sp) not in {_real(r["source_path"]) for r in import_records(codex_home)}:
                try:
                    os.remove(sp)       # never taken: nothing stays staged
                except OSError:
                    pass
            raise
        if short.title:
            try:
                rpc.call("thread/name/set", {"threadId": thread, "name": short.title})
            except codex_short.AppServerError:
                pass                    # its custom-title row named it already
        project = _project_of(rpc, folder)
        if project:
            try:
                rpc.call("thread/metadata/update", {"threadId": thread, "projectId": project})
            except codex_short.AppServerError:
                pass                    # usable as it is, outside the project
    finally:
        if rpc is not None:
            rpc.close()
    codex_short.note_landed(short, thread, folder, state)
    return thread
