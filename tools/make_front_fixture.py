# SPDX-License-Identifier: GPL-3.0-or-later
"""An invented home for the front page's screenshots in docs/build/: fifteen
project folders (long and Chinese names among them, one with no sessions)
and Claude Code and Codex session files in the formats the token reader
handles, with usage on every reply, sub-agents, repeated lines, files the
sessions wrote and memory files with entries. No real session text.

    python3 tools/make_front_fixture.py DEST [--until 2026-11-12T00:00:00+08:00] [--pages] [--pi]

writes DEST/home/... (replacing it). With ``--until`` only the sessions that
started before that time are written, so a visit taken then has something
to be compared with later. With ``--pages``, what the pages below the front
page show as well (``tools/fixture_pages.py``: three projects with real
conversations, a tree of files of every type the viewer previews, all four
memory files marked by both agents and the user, and the user level:
preferences, skills, connectors, global instructions). With ``--pi``, a third
agent's sessions too: pi (read, never started, no token figures) in six
projects, the three rich ones among them, writing some of their files. The clock to run it
with is ``NOW`` (``--now`` prints it). Deterministic: the same files every
run.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import sys
import uuid
from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 11, 17, 14, 12, tzinfo=timezone(timedelta(hours=8)))

# name, Claude Code share, sessions, first day (days before NOW), last day, weight, memory entries (decisions, lessons)
PROJECTS = [
    ("atlas-api", 0.55, 44, 260, 0.01, 2.6, (17, 13)),
    ("marketing-site", 0.7, 22, 200, 0.1, 1.2, (9, 6)),
    ("data-pipeline-migration-2026-warehouse-to-lakehouse", 0.3, 18, 120, 2, 1.0, (4, 3)),
    ("订单对账脚本与月度财务报表自动生成工具", 0.6, 14, 90, 0.8, 0.8, (5, 2)),
    ("鲸鱼笔记", 0.2, 9, 70, 5, 0.5, (0, 0)),
    ("ios-app", 0.5, 16, 300, 18, 1.1, (6, 4)),
    ("research-notes", 1.0, 11, 150, 9, 0.6, (3, 5)),
    ("dotfiles", 0.0, 7, 330, 40, 0.35, (0, 0)),
    ("portfolio-site", 0.8, 6, 240, 60, 0.4, (0, 2)),
    ("q4-board-deck", 0.9, 5, 30, 3, 0.45, (2, 1)),
    ("infra-terraform", 0.4, 6, 180, 25, 0.5, (2, 0)),
    ("home-assistant-config", 0.5, 4, 210, 70, 0.25, (0, 0)),
    ("rust-raytracer", 0.6, 3, 400, 120, 0.3, (0, 0)),
    ("家庭账本", 0.3, 3, 100, 33, 0.2, (1, 0)),
    ("new-idea", 0.5, 0, 0, 0, 0, (0, 0)),     # added by hand, no sessions yet
]

TITLES = [
    "Add retry with backoff to the webhook sender", "Move rate limiting into the gateway",
    "Why does the nightly export time out on large tenants?", "Write the migration for the invoices table split",
    "Fix the failing CI step on main", "Add a README section for local setup", "Bump dependencies and fix what breaks",
    "Find the memory leak in the worker", "Add pagination to the list endpoint", "Draft the release notes",
    "Set up the staging deploy", "Make the import tolerate empty rows", "Split the large module into three files",
    "Add an index for the slow query", "整理目录结构，把工具函数单独放出来", "对账结果里退款单被算了两次，找出原因并修复",
    "把每日对账报告导出成 Excel，按渠道分表", "Tighten the narrative on the pricing slide", "Turn the numbers into three charts",
    "Port the job from SQL to Spark", "Compare row counts between old and new tables", "Review the open pull request",
]
FILES = ["src/app.py", "src/routes/billing.py", "src/jobs/export.py", "tests/test_billing.py", "docs/webhooks.md",
         "README.md", "migrations/0042_split.sql", "src/components/Header.tsx", "notes/2026-11.md", "deck/q4.key",
         "scripts/reconcile.py", "报表/月度汇总.xlsx", "config/settings.yaml", "infra/main.tf"]


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _claude(dest_home: str, folder: str, sid: str, start: datetime, title: str, rng: random.Random,
            files: list[str], unfinished: bool) -> None:
    enc = "-" + folder.strip("/").replace("/", "-")
    d = os.path.join(dest_home, ".claude", "projects", enc)
    os.makedirs(d, exist_ok=True)
    lines = [{"type": "ai-title", "aiTitle": title, "sessionId": sid}]
    t = start
    base = {"sessionId": sid, "cwd": folder, "entrypoint": "cli", "gitBranch": "main"}
    lines.append({**base, "type": "user", "timestamp": _iso(t), "message": {"role": "user", "content": title}})
    ctx = rng.randint(18000, 40000)
    for i in range(rng.randint(3, 9)):
        t += timedelta(seconds=rng.randint(20, 240))
        ctx += rng.randint(2000, 9000)
        usage = {"input_tokens": rng.randint(2, 40), "cache_creation_input_tokens": rng.randint(500, 6000),
                 "cache_read_input_tokens": ctx, "output_tokens": rng.randint(150, 2500)}
        mid = f"msg_{uuid.UUID(int=rng.getrandbits(128)).hex[:24]}"
        blocks = [{"type": "text", "text": "Working on it."}]
        if files and i < len(files):
            name = "Write" if i % 2 == 0 else "Edit"
            blocks.append({"type": "tool_use", "id": f"toolu_{i}", "name": name,
                           "input": {"file_path": os.path.join(folder, files[i]), "content": "x"}})
        # One reply, written as one line per block: the same id and input figures,
        # the output growing to its final value on the last line.
        for j, b in enumerate(blocks):
            u = dict(usage, output_tokens=usage["output_tokens"] if j == len(blocks) - 1 else 8)
            lines.append({**base, "type": "assistant", "timestamp": _iso(t),
                          "message": {"id": mid, "role": "assistant", "model": "claude-fixture", "content": [b], "usage": u}})
        if b["type"] == "tool_use":
            lines.append({**base, "type": "user", "timestamp": _iso(t),
                          "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": b["id"], "content": "ok"}]}})
    t += timedelta(seconds=30)
    if unfinished:
        lines.append({**base, "type": "user", "timestamp": _iso(t), "message": {"role": "user", "content": "Now run the whole suite and fix what fails"}})
        lines.append({**base, "type": "assistant", "timestamp": _iso(t + timedelta(seconds=5)), "isApiErrorMessage": True, "error": "rate_limit",
                      "message": {"role": "assistant", "model": "<synthetic>", "content": [{"type": "text", "text": "You've hit your session limit · resets 10pm (Asia/Shanghai)"}]}})
    else:
        mid = f"msg_{uuid.UUID(int=rng.getrandbits(128)).hex[:24]}"
        lines.append({**base, "type": "assistant", "timestamp": _iso(t),
                      "message": {"id": mid, "role": "assistant", "model": "claude-fixture", "content": [{"type": "text", "text": "Done."}],
                                  "usage": {"input_tokens": 3, "cache_creation_input_tokens": 800, "cache_read_input_tokens": ctx, "output_tokens": 320}}})
    with open(os.path.join(d, sid + ".jsonl"), "w", encoding="utf-8") as fh:
        for rec in lines:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if rng.random() < 0.35:   # a sub-agent's own transcript beside the session
        sub = os.path.join(d, sid, "subagents")
        os.makedirs(sub, exist_ok=True)
        with open(os.path.join(sub, f"agent-{rng.getrandbits(32):08x}.jsonl"), "w", encoding="utf-8") as fh:
            for k in range(rng.randint(2, 6)):
                fh.write(json.dumps({"type": "assistant", "sessionId": sid, "isSidechain": True, "timestamp": _iso(start),
                                     "message": {"id": f"msg_sub{rng.getrandbits(40):x}", "role": "assistant", "model": "claude-fixture",
                                                 "content": [{"type": "text", "text": "Read the files."}],
                                                 "usage": {"input_tokens": 5, "cache_creation_input_tokens": 1200,
                                                           "cache_read_input_tokens": 9000 + 3000 * k, "output_tokens": 400}}}) + "\n")


def _codex(dest_home: str, folder: str, tid: str, start: datetime, title: str, rng: random.Random, files: list[str]) -> None:
    u = start.astimezone(timezone.utc)
    d = os.path.join(dest_home, ".codex", "sessions", f"{u:%Y}", f"{u:%m}", f"{u:%d}")
    os.makedirs(d, exist_ok=True)
    t = start
    lines = [{"timestamp": _iso(t), "type": "session_meta", "payload": {"id": tid, "timestamp": _iso(t), "cwd": folder,
                                                                         "originator": "codex_cli_rs", "source": "cli"}}]
    lines.append({"timestamp": _iso(t), "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": title}]}})
    thread = 0
    ctx = rng.randint(15000, 30000)
    for i in range(rng.randint(3, 8)):
        t += timedelta(seconds=rng.randint(20, 200))
        ctx += rng.randint(3000, 8000)
        out = rng.randint(100, 1800)
        total = ctx + out
        thread += total
        if files and i < len(files):
            lines.append({"timestamp": _iso(t), "type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch",
                          "input": f"*** Begin Patch\n*** Add File: {files[i]}\n+x\n*** End Patch"}})
        usage = {"input_tokens": ctx, "cached_input_tokens": ctx - 2000, "cache_write_input_tokens": 0, "output_tokens": out,
                 "reasoning_output_tokens": out // 3, "total_tokens": total}
        lines.append({"timestamp": _iso(t), "type": "token_usage_record", "payload": {"thread_id": tid, "response_id": f"resp_{rng.getrandbits(64):x}",
                      "usage": usage, "thread_token_usage": dict(usage, total_tokens=thread)}})
        info = {"total_token_usage": {"total_tokens": thread}, "last_token_usage": {"total_tokens": total}}
        lines.append({"timestamp": _iso(t), "type": "event_msg", "payload": {"type": "token_count", "info": info}})
        lines.append({"timestamp": _iso(t), "type": "event_msg", "payload": {"type": "token_count", "info": info}})   # repeated
    lines.append({"timestamp": _iso(t), "type": "response_item", "payload": {"type": "message", "role": "assistant",
                  "content": [{"type": "output_text", "text": "Done."}]}})
    lines.append({"timestamp": _iso(t), "type": "event_msg", "payload": {"type": "task_complete"}})
    with open(os.path.join(d, f"rollout-{u:%Y-%m-%dT%H-%M-%S}-{tid}.jsonl"), "w", encoding="utf-8") as fh:
        for rec in lines:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _memory(folder: str, decisions: int, lessons: int, rng: random.Random) -> None:
    if not decisions and not lessons:
        return
    o = os.path.join(folder, "orbital")
    os.makedirs(o, exist_ok=True)
    for name, n in (("DECISIONS.md", decisions), ("LESSONS.md", lessons)):
        with open(os.path.join(o, name), "w", encoding="utf-8") as fh:
            fh.write(f"# {name[:-3]}\n\n")
            for i in range(n):
                fh.write(f"- Entry {i + 1}: an invented {name[:-4].lower()} line, kept short.\n")


# --pi: a third agent Orbit reads (and cannot start): pi's own store, spread over several projects.
# project, sessions, first day, last day (days before NOW), files it writes (from the project's own tree when it has one)
PI_PROJECTS = [
    ("atlas-api", 7, 40, 0.2, ["docs/webhooks.md", "src/app/webhooks/retry.py", "src/app/webhooks/sender.py", "README.md",
                               "tests/unit/webhooks/test_retry.py", "notes/2026-11.txt"]),
    ("data-pipeline-migration-2026-warehouse-to-lakehouse", 4, 30, 1.5, ["docs/migration-plan.md", "checks/row_counts.py",
                                                                         "jobs/sql/orders_daily.sql"]),
    ("订单对账脚本与月度财务报表自动生成工具", 3, 25, 2, ["文档/使用说明.md", "脚本/对账.py", "备忘.txt"]),
    ("marketing-site", 3, 60, 4, ["src/components/Header.tsx", "README.md"]),
    ("ios-app", 2, 90, 20, ["README.md"]),
    ("research-notes", 2, 45, 12, ["notes/2026-11.md"]),
]
PI_TITLES = [
    "Retry the webhook sender when the endpoint answers 429", "Document how webhook retries back off",
    "Write a changelog entry for the webhook retry change", "Check the retry tests against the new backoff",
    "Compare row counts after the backfill", "List what the cutover still needs",
    "把对账说明补全，加上退款单的处理", "检查导出脚本的金额精度",
    "Tighten the hero copy on the landing page", "Summarise this month's notes",
]


# each project's own titles: (first, how many) in PI_TITLES
PI_OWN = {"atlas-api": (0, 4), "data-pipeline-migration-2026-warehouse-to-lakehouse": (4, 2),
          "订单对账脚本与月度财务报表自动生成工具": (6, 2), "marketing-site": (8, 1)}


def _pi(dest_home: str, folder: str, sid: str, start: datetime, title: str, rng: random.Random, files: list[str]) -> None:
    """One pi session (pi's own layout, as tests/test_levels.py invents one): no token figures."""
    d = os.path.join(dest_home, ".pi", "agent", "sessions", "--" + folder.strip("/").replace("/", "-") + "--")
    os.makedirs(d, exist_ok=True)
    t = start
    recs = [{"type": "session", "version": 3, "id": sid, "timestamp": _iso(t), "cwd": folder}]
    asks = [title, "Now check it against the tests", "Good. Keep it short."]
    for k, ask in enumerate(asks[:rng.randint(2, 3)]):
        recs.append({"type": "message", "timestamp": _iso(t), "message": {"role": "user", "content": [{"type": "text", "text": ask}]}})
        t += timedelta(seconds=rng.randint(20, 160))
        content = [{"type": "text", "text": "Done: the change is in place." if k else "Looked at it; writing the change now."}]
        if k < len(files):
            content.append({"type": "toolCall", "id": f"call_{k}", "name": "write" if k == 0 and rng.random() < 0.4 else "edit",
                            "arguments": {"path": os.path.join(folder, files[k]), "content": "x"}})
        recs.append({"type": "message", "timestamp": _iso(t), "message": {"role": "assistant", "stopReason": "stop", "content": content}})
        t += timedelta(seconds=rng.randint(30, 300))
    path = os.path.join(d, f"{_iso(start).replace(':', '-')}_{sid}.jsonl")
    with open(path, "w", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def _pi_sessions(home: str, until: datetime | None) -> None:
    for name, n, first, last, files in PI_PROJECTS:
        folder = os.path.join(home, "work", name)
        for i in range(n):
            rng = random.Random(f"{name}:pi:{i}")
            x = (i / max(1, n - 1)) ** 0.6
            start = NOW - timedelta(days=first + (last - first) * x, minutes=rng.randint(0, 600))
            if until is not None and start >= until:
                continue
            own = PI_OWN.get(name, (9, 1))
            title = PI_TITLES[own[0] + i % own[1]]
            picked = rng.sample(files, min(len(files), rng.randint(1, 2)))
            _pi(home, folder, str(uuid.UUID(int=rng.getrandbits(128))), start, title, rng, picked)


def make(dest: str, until: datetime | None, pages: bool = False, pi: bool = False) -> str:
    home = os.path.join(dest, "home")
    shutil.rmtree(home, ignore_errors=True)
    rich = None
    if pages:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import fixture_pages as rich
    for name, cc, n, first, last, _w, (dec, les) in PROJECTS:
        folder = os.path.join(home, "work", name)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "AGENTS.md"), "w", encoding="utf-8") as fh:
            fh.write(f"# {name}\n\nInvented project for screenshots.\n")
        if rich:
            # Each project its own repository, as real ones are: the app places a session by its
            # folder's git root, so a home made inside another repository (.scratch/) would fold
            # every session onto that repository's root.
            rich.git_init(folder)
        if rich and name in rich.RICH:
            rich.write_tree(folder, name, rich.TREES[name])
            written: set[str] = set()
            refs: list[tuple[str, str, str]] = []
            for i in range(n):
                rng = random.Random(f"{name}:pages:{i}")
                x = (i / max(1, n - 1)) ** 0.6
                start = NOW - timedelta(days=first + (last - first) * x, minutes=rng.randint(0, 600))
                if i == n - 1:
                    start = NOW - timedelta(days=last)
                if until is not None and start >= until:
                    continue
                rich.session(home, name, folder, i, n, start, rng, cc, written, refs)
            rich.write_memory(folder, name, refs, NOW, random.Random(name))
            continue
        # Before --until, the busiest projects had one decision fewer: learned since.
        _memory(folder, dec - (1 if until is not None and dec >= 5 else 0), les, random.Random(name))
        for i in range(n):
            # Each session from its own seed, so --until leaves the earlier ones unchanged.
            rng = random.Random(f"{name}:{i}")
            # Spread from `first` days ago to `last` days ago, denser toward the end.
            x = (i / max(1, n - 1)) ** 0.6
            start = NOW - timedelta(days=first + (last - first) * x, minutes=rng.randint(0, 600))
            if i == n - 1:
                start = NOW - timedelta(days=last)
            if until is not None and start >= until:
                continue
            title = rng.choice(TITLES)
            files = rng.sample(FILES, rng.randint(0, 3))
            sid = str(uuid.UUID(int=rng.getrandbits(128)))
            if rng.random() < cc:
                _claude(home, folder, sid, start, title, rng, files, unfinished=(name == "atlas-api" and i == n - 2))
            else:
                _codex(home, folder, sid, start, title, rng, files)
    if rich:
        rich.user_level(home)
    if pi:
        _pi_sessions(home, until)
    return home


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dest")
    ap.add_argument("--until", help="only sessions that started before this ISO time")
    ap.add_argument("--pages", action="store_true", help="also what the pages below the front page show")
    ap.add_argument("--pi", action="store_true", help="also pi sessions (an agent Orbit reads, not starts) in six projects")
    args = ap.parse_args()
    until = datetime.fromisoformat(args.until) if args.until else None
    print(make(os.path.abspath(args.dest), until, pages=args.pages, pi=args.pi))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
