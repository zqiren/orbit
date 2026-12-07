# SPDX-License-Identifier: GPL-3.0-or-later
"""Files a session's commands made (core/artifacts.py ``made_by_commands``):
a PDF, a deck, a sheet, a document is never written by an agent's write
tools, so a session made one when the session names it and the file was
written while the session ran. The rule on folders and invented text, then
the whole path: the index stores them, every page lists the same set, the
launcher's list says what kind each is, the file pages open them, the
search finds them. Invented sessions and files only."""

from __future__ import annotations

import json
import os
import time
from urllib.parse import quote

import pytest

from orbital_plugin import app as plugin_app
from orbital_plugin.core import agents, artifacts, events, paths, search
from orbital_plugin.core.agents.base import file_chunks
from orbital_plugin.setup.store import FileRoute
from test_dash_pages import PDF, cc, cc_path
from test_feed import epoch
from test_front import _write, cx_meta, cx_user
from test_server import Client

START = "2026-11-16T09:00:00Z"
END = "2026-11-16T09:10:00Z"
INSIDE = epoch("2026-11-16T09:05:00Z")
BIRTH = hasattr(os.stat("."), "st_birthtime")      # macOS keeps a file's birth time


def _file(path: str, data: bytes = b"x", at: float | None = INSIDE) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    if at is not None:
        os.utime(path, (at, at))        # on macOS an earlier time moves the birth time too
    return path


def _made(roots, text: str, *, written=(), start=START, end=END, disk=None):
    got = artifacts.made_by_commands(
        roots=roots, start=epoch(start), end=epoch(end), written=written,
        chunks=lambda: iter([text.encode("utf-8")]), disk=disk or artifacts.Disk())
    return {os.path.relpath(m.path, roots[0]): m for m in got}


# --------------------------------------------------------------------------
# The rule
# --------------------------------------------------------------------------


def test_a_document_named_and_written_while_the_session_ran_is_made_by_it(tmp_path):
    w = str(tmp_path / "proj")
    _file(f"{w}/out/Orbital-BP.pdf", PDF)
    _file(f"{w}/out/old.pdf", PDF, at=epoch("2026-11-01T09:00:00Z"))    # written long before
    _file(f"{w}/out/quiet.pdf", PDF)                                    # written then, never named
    text = ('{"type":"tool_result","content":"saved out/Orbital-BP.pdf\\nold.pdf"}'
            '{"command":"open old.pdf"}')
    got = _made([w], text)
    assert set(got) == {"out/Orbital-BP.pdf"}
    m = got["out/Orbital-BP.pdf"]
    assert m.at == INSIDE and m.created is BIRTH
    # outside the window by more than the slack: nothing
    assert _made([w], text, start="2026-11-16T09:06:30Z", end="2026-11-16T10:00:00Z") == {}
    # the slack: a script starts writing a moment before its record, ends after the last one
    assert set(_made([w], text, start="2026-11-16T09:05:03Z", end="2026-11-16T09:05:04Z")) \
        == {"out/Orbital-BP.pdf"}
    assert set(_made([w], text, start="2026-11-16T09:00:00Z", end="2026-11-16T09:04:10Z")) \
        == {"out/Orbital-BP.pdf"}


def test_a_name_is_found_whole_never_inside_a_longer_one(tmp_path):
    w = str(tmp_path / "proj")
    _file(f"{w}/BP.pdf", PDF)
    for text in ("made Orbital-BP.pdf", "made BP.pdfx", "made BP.pdf-old", "made my_BP.pdf",
                 "made BP.pdf.bak"):
        assert _made([w], text) == {}, text
    for text in ("made BP.pdf", '"BP.pdf"', "made ./BP.pdf.", "saved\\nBP.pdf\\n", "(BP.pdf)",
                 "已生成BP.pdf", "`BP.pdf`"):
        assert set(_made([w], text)) == {"BP.pdf"}, text


def test_a_name_in_chinese_with_spaces_or_json_escapes_is_found(tmp_path):
    w = str(tmp_path / "proj")
    _file(f"{w}/路演 终版.pptx")
    _file(f"{w}/预算.xlsx")
    _file(f"{w}/新路演.pdf")
    _file(f"{w}/路演.pdf")
    assert set(_made([w], 'cp deck.pptx 路演\\\\ 终版.pptx')) == {"路演 终版.pptx"}
    assert set(_made([w], json.dumps("wrote 预算.xlsx"))) == {"预算.xlsx"}
    assert set(_made([w], json.dumps("wrote 预算.xlsx", ensure_ascii=True))) == {"预算.xlsx"}
    # a name that starts with a Chinese character is not found inside a longer one
    assert set(_made([w], "saved 新路演.pdf")) == {"新路演.pdf"}


def test_every_document_kind_counts_and_data_never_does(tmp_path):
    w = str(tmp_path / "proj")
    names = ["deck.pptx", "old.ppt", "talk.key", "budget.xlsx", "sheet.xls", "plan.numbers",
             "memo.docx", "letter.doc", "essay.pages", "report.pdf"]
    for n in names + ["data.csv", "chart.png", "notes.txt"]:
        _file(f"{w}/{n}")
    text = " ".join(names + ["data.csv", "chart.png", "notes.txt"])
    assert set(_made([w], text)) == set(names)
    assert {artifacts.kind(n) for n in names} == {"slides", "sheet", "document", "pdf"}
    assert artifacts.kind("a.md") == "markdown" and artifacts.kind("a.HTM") == "html"
    assert artifacts.is_artifact(f"{w}/deck.pptx") and not artifacts.is_artifact(f"{w}/data.csv")


def test_uploads_agents_folders_orbital_and_build_output_are_never_walked(tmp_path):
    w = str(tmp_path / "proj")
    for rel in ("uploads/brief.pdf", ".claude/x.pdf", ".agents/y.pdf", "orbital/z.pdf",
                "node_modules/p/r.pdf", "dist/s.pdf", "build/t.pdf", ".git/u.pdf",
                "env/lib/v.pdf", "AGENTS.md"):
        _file(f"{w}/{rel}")
    _file(f"{w}/env/pyvenv.cfg")
    _file(f"{w}/docs/uploads/kept.pdf")                 # only the top-level uploads/ is the person's
    text = "brief.pdf x.pdf y.pdf z.pdf r.pdf s.pdf t.pdf u.pdf v.pdf kept.pdf"
    assert set(_made([w], text)) == {"docs/uploads/kept.pdf"}


def test_links_are_not_followed_and_container_folders_are_never_walked(tmp_path):
    from agent_os.onboarding.history_paths import HistoryEnv
    w = str(tmp_path / "home" / "proj")
    outside = _file(str(tmp_path / "elsewhere" / "secret.pdf"))
    os.makedirs(w)
    os.symlink(outside, f"{w}/secret.pdf")
    os.symlink(os.path.dirname(outside), f"{w}/linked")
    assert _made([w], "secret.pdf") == {}
    env = HistoryEnv.for_home(str(tmp_path / "home"))
    home, desktop = str(tmp_path / "home"), str(tmp_path / "home" / "Desktop")
    assert artifacts.folders(home, desktop, env) == ()
    assert artifacts.folders(w, f"{w}/sub", env) == (w,)
    assert artifacts.folders(w, home, env) == (w,)
    assert artifacts.folders(f"{w}/sub", w, env) == (w,)
    assert artifacts.folders(w, str(tmp_path / "home" / "wt"), env) == (w, str(tmp_path / "home" / "wt"))


def test_a_page_a_command_wrote_is_named_by_its_folder_and_name_never_the_name_alone(tmp_path):
    w = str(tmp_path / "proj")
    _file(f"{w}/agent_output/deck/index.html", b"<h1>Deck</h1>")
    _file(f"{w}/notes/README.md", b"# Notes")
    _file(f"{w}/top.md", b"# Top")
    assert _made([w], "open index.html; cat README.md; cat top.md") == {}
    assert set(_made([w], "python3 build.py -> wrote deck/index.html")) == {"agent_output/deck/index.html"}
    assert set(_made([w], f"cat {w}/notes/README.md")) == {"notes/README.md"}
    assert set(_made([w], "see proj/top.md")) == {"top.md"}         # its parent: the project folder
    assert _made([w], "wrote olddeck/index.html") == {}             # another folder's name


def test_a_page_named_where_other_files_share_its_folder_and_name_needs_more_of_its_path(tmp_path):
    w = str(tmp_path / "proj")
    for d in ("a/site", "b/site"):
        _file(f"{w}/{d}/index.html", b"<h1>" + d.encode() + b"</h1>", at=epoch("2026-10-01T09:00:00Z"))
    _file(f"{w}/c/site/index.html", b"<h1>c</h1>")
    assert _made([w], "edited site/index.html") == {}
    assert set(_made([w], "edited c/site/index.html")) == {"c/site/index.html"}


def test_an_apps_page_a_copy_vendored_files_and_a_staged_home_are_not_pages_made(tmp_path):
    w = str(tmp_path / "proj")
    old = epoch("2026-10-01T09:00:00Z")
    # an app's entry page and its build: their scripts run only on a server
    _file(f"{w}/web/index.html", b'<script type="module" src="/src/main.tsx"></script>')
    _file(f"{w}/src/app/static/launcher.html", b'<script type="module" src="/assets/index-x.js"></script>')
    # a build copying public/ (from a vendored folder), a fixture copied in
    _file(f"{w}/vendor/web/public/agents/README.md", b"# Agents", at=old)
    _file(f"{w}/src/app/static/agents/README.md", b"# Agents")
    _file(f"{w}/content/pitch.md", b"# Pitch", at=old)
    _file(f"{w}/share/pitch.md", b"# Pitch")
    # a demo's rig: a home of its own beside the site it stages
    os.makedirs(f"{w}/film/rig/home/.claude/projects")
    _file(f"{w}/film/rig/pristine/site/privacy.html", b"<h1>Privacy</h1>")
    # a page made: its scripts run from its file
    _file(f"{w}/deck/index.html", b'<script src="slides.js"></script><h1>Deck</h1>')
    text = ("web/index.html static/launcher.html agents/README.md public/agents/README.md"
            " share/pitch.md content/pitch.md site/privacy.html deck/index.html")
    assert set(_made([w], text)) == {"deck/index.html"}


def test_with_pages_off_only_documents_are_looked_for(tmp_path, monkeypatch):
    w = str(tmp_path / "proj")
    _file(f"{w}/deck/index.html", b"<h1>Deck</h1>")
    _file(f"{w}/deck/deck.pdf", PDF)
    monkeypatch.setattr(artifacts, "PAGES_BY_COMMAND", False)
    assert set(_made([w], "deck/index.html deck.pdf")) == {"deck/deck.pdf"}
    assert search.made_rule() == "1"
    monkeypatch.setattr(artifacts, "PAGES_BY_COMMAND", True)
    assert set(_made([w], "deck/index.html deck.pdf")) == {"deck/deck.pdf", "deck/index.html"}
    assert search.made_rule() == "1+pages"


def test_a_file_its_write_tools_wrote_is_not_found_again(tmp_path):
    w = str(tmp_path / "proj")
    pdf = _file(f"{w}/report.pdf")
    assert _made([w], "report.pdf", written=[pdf]) == {}


def test_an_agent_whose_files_cannot_be_read_so_finds_nothing(tmp_path):
    w = str(tmp_path / "proj")
    _file(f"{w}/report.pdf")
    got = artifacts.made_by_commands(roots=[w], start=epoch(START), end=epoch(END), written=(),
                                     chunks=lambda: None, disk=artifacts.Disk())
    assert got == []
    assert agents.get("pi").transcript_chunks("/nowhere.jsonl") is None


def test_the_walk_is_bounded_and_each_folder_is_walked_once(tmp_path, monkeypatch):
    w = str(tmp_path / "proj")
    for i in range(30):
        _file(f"{w}/a/{i:02}.txt")
    _file(f"{w}/z/late.pdf")
    monkeypatch.setattr(artifacts, "WALK_MAX", 10)
    assert _made([w], "late.pdf") == {}
    monkeypatch.setattr(artifacts, "WALK_MAX", 50_000)
    disk = artifacts.Disk()
    calls = []
    real = artifacts._walk
    monkeypatch.setattr(artifacts, "_walk", lambda root: calls.append(root) or real(root))
    for _ in range(3):
        assert set(_made([w], "late.pdf", disk=disk)) == {"z/late.pdf"}
    assert calls == [w]


def test_a_name_split_across_two_pieces_is_found_and_its_context_kept():
    needles = {"a": artifacts._forms("Orbital-BP.pdf"), "b": artifacts._forms("BP.pdf")}
    text = b"x" * 100 + b" made Orbital-BP.pdf\n"
    for cut in range(95, 122):
        pieces = [text[:cut], text[cut:]]
        assert artifacts.named(needles, iter(pieces)) == {"a"}, cut
    one = [b"saved BP.p", b"df and more"]
    assert artifacts.named(needles, iter(one)) == {"b"}


def test_claude_codes_files_include_its_sub_agents_and_codex_reads_compressed_rollouts(tmp_path):
    import zstandard
    s = tmp_path / "s1.jsonl"
    s.write_text('{"a": "main.pdf"}\n')
    sub = tmp_path / "s1" / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-1.jsonl").write_text('{"a": "from-sub.pdf"}\n')
    got = b"".join(agents.get("claude-code").transcript_chunks(str(s)))
    assert b"main.pdf" in got and b"from-sub.pdf" in got
    z = tmp_path / "rollout.jsonl.zst"
    z.write_bytes(zstandard.ZstdCompressor().compress(b'{"cmd": "python3 build.py > deck.pptx"}\n'))
    assert b"deck.pptx" in b"".join(agents.get("codex").transcript_chunks(str(z)))
    assert list(file_chunks([str(tmp_path / "missing.jsonl")])) == []


# --------------------------------------------------------------------------
# The whole path: the index, the pages, the launcher, the viewer, the search
# --------------------------------------------------------------------------

CC_ID = "55555555-0000-4000-8000-000000000001"
CX_ID = "019a0000-0000-7000-8000-0000000000e1"


def cx_path(home, tid):
    return os.path.join(home, ".codex", "sessions", "2026/11/16",
                        f"rollout-2026-11-16T09-00-00-{tid}.jsonl.zst")


def cx_call(at, cmd, output):
    return [{"timestamp": at, "type": "response_item",
             "payload": {"type": "function_call", "name": "shell", "call_id": "c1",
                         "arguments": json.dumps({"command": ["bash", "-lc", cmd]})}},
            {"timestamp": at, "type": "response_item",
             "payload": {"type": "function_call_output", "call_id": "c1", "output": output}}]


@pytest.fixture
def made_world(tmp_path, monkeypatch):
    """``(client, home, project id, project folder, state, files)``: one
    project; a Claude Code session that ran a script making the business
    plan's PDF and wrote its notes with Write; a Codex session (its rollout
    compressed) that built a deck and a sheet; files of the same kinds that
    no session made (uploaded, written long before, never named)."""
    import zstandard
    home = str(tmp_path / "home")
    proj = os.path.join(home, "work", "proj")
    f = {
        "bp": _file(f"{proj}/agent_output/orbital-bp/Orbital-BP-2026-11.pdf", PDF),
        "notes": _file(f"{proj}/agent_output/orbital-bp/notes.pdf", PDF),
        "deck": _file(f"{proj}/outputs/Grant-Deck.pptx", b"PK\x03\x04deck",
                      at=epoch("2026-11-16T10:05:00Z")),
        "sheet": _file(f"{proj}/outputs/budget.xlsx", b"PK\x03\x04sheet",
                       at=epoch("2026-11-16T10:06:00Z")),
        "memo": _file(f"{proj}/outputs/memo.docx", b"PK\x03\x04memo",
                      at=epoch("2026-11-16T10:07:00Z")),
        "upload": _file(f"{proj}/uploads/brief.pdf", PDF),
        "old": _file(f"{proj}/outputs/old.pdf", PDF, at=epoch("2026-10-01T09:00:00Z")),
        "quiet": _file(f"{proj}/outputs/quiet.pdf", PDF),
        # the deck itself, an HTML page its build script wrote
        "page": _file(f"{proj}/agent_output/orbital-bp/ppt/index.html", b"<h1>Orbital BP</h1>"),
        # written then too, named only as "index.html"
        "bare": _file(f"{proj}/outputs/index.html", b"<h1>Other</h1>"),
    }
    _write(cc_path(home, proj, CC_ID), [
        cc(CC_ID, proj, START, "user", text="Make the business plan PDF"),
        cc(CC_ID, proj, "2026-11-16T09:01:00Z", "assistant",
           tools=[("Bash", {"command": "python3 make_bp.py"}),
                  ("Write", {"file_path": f["notes"], "content": "x"})]),
        {"type": "user", "sessionId": CC_ID, "cwd": proj, "timestamp": "2026-11-16T09:05:30Z",
         "message": {"role": "user", "content": [
             {"type": "tool_result", "tool_use_id": "t0",
              "content": "saved agent_output/orbital-bp/Orbital-BP-2026-11.pdf (notes.pdf, brief.pdf,"
                         " old.pdf) and the deck ppt/index.html; open index.html"}]}},
        cc(CC_ID, proj, END, "assistant", text="The business plan is in Orbital-BP-2026-11.pdf."),
    ])
    rollout = "\n".join(json.dumps(r) for r in [
        cx_meta(CX_ID, proj, "2026-11-16T10:00:00Z"),
        cx_user("2026-11-16T10:00:00Z", "Build the grant deck and the budget"),
        *cx_call("2026-11-16T10:05:00Z", "python3 build.py",
                 "wrote outputs/Grant-Deck.pptx, outputs/budget.xlsx, memo.docx"),
        {"timestamp": "2026-11-16T10:08:00Z", "type": "response_item",
         "payload": {"type": "message", "role": "assistant",
                     "content": [{"type": "output_text", "text": "Done."}]}},
    ]) + "\n"
    os.makedirs(os.path.dirname(cx_path(home, CX_ID)))
    with open(cx_path(home, CX_ID), "wb") as fh:
        fh.write(zstandard.ZstdCompressor().compress(rollout.encode("utf-8")))
    monkeypatch.setenv(paths.SCAN_HOME_ENV, home)
    monkeypatch.setenv(events.NOW_ENV, "2026-11-17T06:00:00Z")
    route = FileRoute(paths.app_data_dir())
    pid = route.import_folders([proj])["created"][0]["project_id"]
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html>")
    srv, live = plugin_app.build_server(static_dir=str(static))
    srv.start()
    state = paths.state_dir()
    try:
        assert live.wait(30) and live.wait_tokens(30)
        end = time.monotonic() + 30
        while time.monotonic() < end:
            st = search.status(state)
            if st["complete"] and st["sessions"] == 2:
                break
            time.sleep(0.05)
        assert search.status(state)["sessions"] == 2
        yield Client(srv), home, pid, proj, state, f
    finally:
        srv.shutdown()


MADE = {"Orbital-BP-2026-11.pdf", "index.html", "Grant-Deck.pptx", "budget.xlsx", "memo.docx"}


def test_the_index_holds_what_the_commands_made_and_every_page_lists_the_same(made_world):
    c, _home, pid, proj, state, f = made_world
    found = search.made(state)
    assert {os.path.basename(p) for rows in found.values() for p in rows} == MADE
    assert set(found[f"claude-code:{CC_ID}"]) == {f["bp"], f["page"]}
    at, created = found[f"claude-code:{CC_ID}"][f["bp"]]
    assert at == "2026-11-16T09:05:00+00:00" and created is BIRTH
    listed = {a["name"] for a in c.get("/api/plugin/launcher/artifacts")["artifacts"]}
    assert listed == MADE | {"notes.pdf"}                   # notes.pdf: written by Write, once
    paths = {a["path"] for a in c.get("/api/plugin/launcher/artifacts")["artifacts"]}
    assert f["page"] in paths and f["bare"] not in paths and f["upload"] not in paths
    page = c.get(f"/api/plugin/projects/{pid}")
    assert {a["name"] for a in page["artifacts"]} == listed
    front = c.get("/api/plugin/front")
    assert {os.path.basename(a["path"]) for a in front["artifacts"]} == listed
    cc_row = next(s for s in page["sessions"] if s["id"] == f"claude-code:{CC_ID}")
    assert cc_row["artifacts"] == 3
    notes = next(a for a in page["artifacts"] if a["name"] == "notes.pdf")
    assert notes["sessions"] == 1 and len(notes["lineage"]) == 1
    # the file page's lineage: the session, its agent, the file's time, one edit
    lin = c.get(f"/api/plugin/projects/{pid}/artifact?path="
                + quote("agent_output/orbital-bp/Orbital-BP-2026-11.pdf"))
    assert lin["is_artifact"] and len(lin["lineage"]) == 1
    row = lin["lineage"][0]
    assert (row["session"], row["agent"], row["at"], row["edits"], row["created"]) == (
        f"claude-code:{CC_ID}", "claude-code", "2026-11-16T09:05:00+00:00", 1, BIRTH)
    # the session page counts it among the session's artifacts
    sp = c.get(f"/api/plugin/projects/{pid}/sessions/{quote(f'claude-code:{CC_ID}', safe='')}")
    assert {a["name"] for a in sp["artifacts"]} == {"Orbital-BP-2026-11.pdf", "notes.pdf", "index.html"}


def test_the_launcher_says_what_kind_each_is(made_world):
    c, *_rest = made_world
    kinds = {a["name"]: a["kind"] for a in c.get("/api/plugin/launcher/artifacts")["artifacts"]}
    assert kinds == {"Orbital-BP-2026-11.pdf": "pdf", "notes.pdf": "pdf", "index.html": "html",
                     "Grant-Deck.pptx": "slides", "budget.xlsx": "sheet", "memo.docx": "document"}


def test_bp_finds_the_business_plan_in_the_launcher_and_the_dashboards_search(made_world):
    c, _home, _pid, _proj, state, f = made_world
    for q in ("bp", "orbital%20bp", "BP"):
        got = c.get(f"/api/plugin/launcher/artifacts?q={q}")["artifacts"]
        assert {a["name"] for a in got} >= {"Orbital-BP-2026-11.pdf"}, q
        assert f["page"] in {a["path"] for a in got}, q          # the deck: its folder says bp
    for q in ("bp", "orbital bp"):
        names = {os.path.basename(a["path"]) for a in search.search(q, state=state)["artifacts"]}
        assert "Orbital-BP-2026-11.pdf" in names, q


def test_a_document_opens_in_both_file_pages_never_as_an_error(made_world):
    c, _home, pid, _proj, _state, f = made_world
    q = lambda p: quote(p, safe="")                                    # noqa: E731
    body = c.get(f"/api/plugin/artifact/content?path={q(f['bp'])}")
    assert body["type"] == "document" and body["format"] == "pdf" and body["content"] == ""
    assert body["preview_url"].startswith("/api/plugin/artifact/preview?path=")
    status, raw, headers = c.call("GET", body["preview_url"])
    assert status == 200 and raw == PDF
    deck = c.get(f"/api/plugin/artifact/content?path={q(f['deck'])}")
    assert deck["type"] == "binary" and deck["content"] and deck["size"] == len(b"PK\x03\x04deck")
    sheet = c.get(f"/api/plugin/artifact/content?path={q(f['sheet'])}")
    assert sheet["type"] == "document" and sheet["format"] == "xlsx"
    # in the project, as the app's viewer reads it
    rel = "agent_output/orbital-bp/Orbital-BP-2026-11.pdf"
    env = c.get(f"/api/v2/projects/{pid}/files/content?path={quote(rel)}&document_preview=1")
    assert env["type"] == "document" and env["format"] == "pdf"
    # a deck has no previewer: the file's card, even when its bytes would decode
    env = c.get(f"/api/v2/projects/{pid}/files/content?path=outputs/Grant-Deck.pptx&document_preview=1")
    assert env["type"] == "binary" and env["content"] and "download_url" in env
    # nothing no session made: an upload, an old file, one never named
    for p in (f["upload"], f["old"], f["quiet"]):
        assert c.call("GET", f"/api/plugin/artifact/content?path={q(p)}")[0] == 404
        assert c.call("GET", f"/api/plugin/artifact/preview?path={q(p)}")[0] == 404


def test_an_index_found_by_an_older_rule_finds_them_again_without_reading_the_words(
        made_world, monkeypatch):
    _c, _home, _pid, _proj, state, f = made_world
    import sqlite3
    con = sqlite3.connect(search.index_path(state))
    con.execute("DELETE FROM artifacts WHERE made = 1")
    con.execute("UPDATE sessions SET made = NULL")
    con.commit()
    con.close()
    assert search.made(state) == {}
    read = []
    real = search.conversation_turns
    monkeypatch.setattr(search, "conversation_turns", lambda *a, **k: read.append(a) or real(*a, **k))
    r = search.refresh(state=state)
    assert r["remade"] == 2 and r["indexed"] == 0 and read == []
    assert {os.path.basename(p) for rows in search.made(state).values() for p in rows} == MADE
    assert search.refresh(state=state)["remade"] == 0
