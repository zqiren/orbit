# SPDX-License-Identifier: GPL-3.0-or-later
"""What ``make_front_fixture.py --pages`` adds to the invented home, so every
dashboard page has something to show (docs/build/pages-dev.md):

* Three rich projects (``atlas-api``, the long English name, the Chinese one):
  sessions of both agents that are real conversations of several turns, the
  files they write spread over a tree of folders (both agents writing some of
  the same files across sessions), every file on disk in the types the viewer
  previews (Markdown, code, JSON, YAML, CSV, SQL, text, SVG, PNG, HTML, PDF,
  Word, Excel), and all four memory files with entries added by Claude Code,
  by Codex and by the user (``by``, ``session`` and ``edited`` in the hidden
  line, as the plugin's record step and the dashboard write them).
* One unfinished session that hit a usage limit (Claude Code, atlas-api).
* The user level: the preferences file, skills in the three user folders,
  connectors for both agents (a command and a URL each), and both agents'
  global instruction files.

All invented, deterministic (seeded), no real session text.
"""

from __future__ import annotations

import io
import json
import os
import random
import struct
import uuid
import zipfile
import zlib
from datetime import datetime, timedelta, timezone

RICH = ("atlas-api", "data-pipeline-migration-2026-warehouse-to-lakehouse", "订单对账脚本与月度财务报表自动生成工具")

CODE_TREE = [
    "README.md", "docs/webhooks.md", "docs/architecture.md", "docs/img/webhook-flow.svg", "docs/img/dashboard.png",
    "docs/report.pdf", "docs/spec.docx",
    "src/app/__init__.py", "src/app/main.py", "src/app/billing/cycles.py", "src/app/billing/invoices.py",
    "src/app/billing/tax.py", "src/app/gateway/routing.py", "src/app/gateway/limits.py",
    "src/app/webhooks/sender.py", "src/app/webhooks/retry.py", "src/app/webhooks/dlq.py",
    "src/app/db/models.py", "src/app/db/tenant_scope.py",
    "web/src/App.tsx", "web/src/components/Header.tsx", "web/src/components/InvoiceTable.tsx", "web/package.json",
    "tests/unit/billing/test_cycles.py", "tests/unit/webhooks/test_retry.py", "tests/unit/gateway/test_limits.py",
    "tests/fixtures/tenants.json", "migrations/0042_split_invoices.sql", "migrations/0043_webhook_attempts.sql",
    "config/settings.yaml", "reports/usage-2026-10.csv", "reports/usage-2026-10.xlsx", "reports/preview.html",
    "notes/2026-11.txt",
]
PIPE_TREE = [
    "README.md", "docs/migration-plan.md", "docs/lineage.svg", "docs/cutover-checklist.pdf",
    "jobs/spark/ingest_orders.py", "jobs/spark/ingest_events.py", "jobs/spark/compact.py", "jobs/sql/orders_daily.sql",
    "jobs/sql/events_hourly.sql", "jobs/airflow/dags/nightly.py", "jobs/airflow/dags/backfill.py",
    "schemas/orders.json", "schemas/events.json", "checks/row_counts.py", "checks/report.csv", "checks/report.xlsx",
    "infra/terraform/main.tf", "infra/terraform/variables.tf", "notes/decisions.txt", "dashboards/overview.html",
]
ZH_TREE = [
    "README.md", "文档/使用说明.md", "文档/对账流程.svg", "文档/月度报告.pdf", "文档/需求说明.docx",
    "脚本/对账.py", "脚本/导出报表.py", "脚本/渠道/支付宝.py", "脚本/渠道/微信支付.py", "脚本/渠道/银行卡.py",
    "报表/月度汇总.xlsx", "报表/2026-10-明细.csv", "报表/预览.html", "配置/settings.yaml", "测试/test_对账.py",
    "数据/样例.json", "备忘.txt",
]
TREES = {RICH[0]: CODE_TREE, RICH[1]: PIPE_TREE, RICH[2]: ZH_TREE}

# The words of the conversations: (user, agent reply), by kind of project.
TALK_EN = [
    ("Add retry with backoff to the webhook sender. Receivers go down for minutes at a time and we drop the event today.",
     "The sender posts once and logs the failure. I will add a retry schedule and keep the event until it is delivered or gives up.\n\nProposed schedule: 6 attempts over 24 hours (1m, 5m, 30m, 2h, 6h, 15h), then the dead-letter queue."),
    ("Good. Use the existing jobs table, do not add a new queue.",
     "Backoff is in and tested: a failed delivery reschedules itself through the jobs table with the attempt number. The dead-letter queue is not wired yet; exhausted events are only logged."),
    ("Wire the dead-letter queue next, and add an admin endpoint to replay from it.",
     "Done. Exhausted events land in the dead-letter table with the last response; `POST /admin/webhooks/replay` takes an id or a time range. Tests cover both."),
    ("Why does the nightly export time out on large tenants?",
     "It loads every invoice of the tenant into memory before writing the CSV. For the three largest tenants that is over 2 GB. Streaming the query in pages of 5,000 rows keeps it under 200 MB."),
    ("Stream it then, and keep the file name the same.",
     "The export now streams in pages and writes as it goes; the file name and columns are unchanged. The largest tenant finishes in 4 minutes instead of timing out at 30."),
    ("Move rate limiting into the gateway so every service gets it.",
     "Rate limits now live in the gateway's routing layer, per tenant and per route, read from config/settings.yaml. The two services that had their own limiter no longer need it; I removed both."),
    ("Write the migration for the invoices table split.",
     "Migration 0042 splits invoices into invoices and invoice_lines, copies the data in batches and keeps a view with the old name so reads keep working during the deploy."),
    ("Run the whole suite and fix what fails.",
     "Two failures: a test that assumed the old invoice columns, and a flaky timing test in the gateway. Both fixed; the suite is green (412 passed)."),
    ("Port the job from SQL to Spark and compare the row counts between old and new tables.",
     "The Spark job writes the same partitions. Row counts match for every day of October except the 14th, where the old table has 12 duplicate rows from a retried load."),
    ("Draft the release notes for this week.",
     "Draft is in notes/2026-11.txt: webhook retries with a dead-letter queue, the streaming export, gateway rate limits, and the invoice table split (with the read-compatible view)."),
]
TALK_ZH = [
    ("对账结果里退款单被算了两次，找出原因并修复。",
     "原因是退款单在支付渠道和银行流水里各出现一次，合并时没有按交易号去重。我在合并前按渠道交易号去重，并补了一个测试。"),
    ("好。再把每日对账报告导出成 Excel，按渠道分表。",
     "已完成：报表/月度汇总.xlsx 每个渠道一个工作表（支付宝、微信支付、银行卡），最后一页是差异汇总。"),
    ("整理目录结构，把工具函数单独放出来。",
     "工具函数移到了 脚本/工具.py，三个渠道脚本都改为引用它。目录说明写在 文档/使用说明.md 里。"),
    ("月底的数据量很大，导出太慢了，能不能快一点？",
     "慢在逐行写单元格。改成按批写入后，10 月的明细（约 18 万行）从 6 分钟降到 40 秒。"),
    ("把十月份的差异明细单独列出来，金额大于 1000 的标红。",
     "差异明细在 报表/2026-10-明细.csv，Excel 版本里金额大于 1000 的行已标红，一共 23 行。"),
    ("微信支付的手续费算错了，按 0.6% 重新算。",
     "手续费改为按 0.6% 计算并四舍五入到分；重新跑了 10 月的对账，差异从 312 笔降到 41 笔。"),
]
STEPS = (3, 4, 5, 7, 9, 12, 21)


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------- files of every type the viewer previews

def _png(w: int = 120, h: int = 72) -> bytes:
    rows = []
    for y in range(h):
        row = bytearray(b"\x00")
        for x in range(w):
            row += bytes((int(80 + 120 * x / w), int(120 + 60 * y / h), 200))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _pdf(title: str) -> bytes:
    text = title.encode("latin-1", "replace")
    stream = b"BT /F1 18 Tf 72 720 Td (" + text + b") Tj ET"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + o + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for o in offs:
        out.write(f"{o:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def _zip(files: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            z.writestr(name, body)
    return out.getvalue()


def _docx(title: str, paras: list[str]) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in [title, *paras])
    return _zip({
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>",
    })


def _xlsx(rows: list[list[str | int | float]]) -> bytes:
    def cell(v, ref):
        if isinstance(v, (int, float)):
            return f'<c r="{ref}"><v>{v}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{v}</t></is></c>'
    cols = "ABCDEFGHIJ"
    sheet = "".join(f'<row r="{i + 1}">' + "".join(cell(v, f"{cols[j]}{i + 1}") for j, v in enumerate(r)) + "</row>"
                    for i, r in enumerate(rows))
    return _zip({
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{sheet}</sheetData></worksheet>",
    })


def file_bytes(rel: str, project: str) -> bytes:
    name = os.path.basename(rel)
    ext = os.path.splitext(name)[1].lower()
    stem = os.path.splitext(name)[0]
    if ext == ".png":
        return _png()
    if ext == ".pdf":
        return _pdf(f"{project}: {stem}")
    if ext == ".docx":
        return _docx(stem, ["An invented document for the dashboard's screenshots.", "Two short paragraphs, no real text."])
    if ext == ".xlsx":
        return _xlsx([["day", "orders", "amount"], *[[f"2026-10-{d:02d}", 100 + d * 7, round(1000 + d * 83.5, 2)] for d in range(1, 15)]])
    if ext == ".svg":
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="120" viewBox="0 0 320 120">'
                f'<rect x="10" y="30" width="80" height="50" rx="8" fill="#D97757"/><rect x="120" y="30" width="80" height="50" rx="8" fill="#1a1a2e"/>'
                f'<rect x="230" y="30" width="80" height="50" rx="8" fill="#9AA0A8"/><path d="M90 55h30M200 55h30" stroke="#555" stroke-width="2"/>'
                f'<text x="160" y="110" font-size="12" text-anchor="middle" font-family="sans-serif">{stem}</text></svg>').encode()
    if ext == ".html":
        return (f"<!doctype html><html><head><meta charset='utf-8'><title>{stem}</title></head><body style='font-family:sans-serif'>"
                f"<h1>{stem}</h1><p>An invented preview page.</p><table border='1' cellpadding='4'><tr><th>day</th><th>orders</th></tr>"
                + "".join(f"<tr><td>2026-10-{d:02d}</td><td>{100 + d * 7}</td></tr>" for d in range(1, 8)) + "</table></body></html>").encode()
    if ext == ".csv":
        return ("day,channel,orders,amount\n" + "".join(f"2026-10-{d:02d},{c},{100 + d * 3},{1000 + d * 41.5:.2f}\n"
                                                         for d in range(1, 21) for c in ("web", "app"))).encode()
    if ext == ".json":
        return json.dumps({"name": stem, "version": 1, "items": [{"id": i, "label": f"item {i}"} for i in range(1, 6)]},
                          ensure_ascii=False, indent=2).encode() + b"\n"
    if ext in (".yaml", ".yml"):
        return f"# {stem}\nrate_limits:\n  default: 120\n  burst: 40\nwebhooks:\n  attempts: 6\n  dead_letter: true\n".encode()
    if ext == ".sql":
        return f"-- {stem}\nCREATE TABLE IF NOT EXISTS example (\n  id bigint PRIMARY KEY,\n  created_at timestamptz NOT NULL\n);\n".encode()
    if ext == ".py":
        return (f'"""{stem}: invented for the dashboard\'s screenshots."""\n\n\ndef run(rows):\n'
                f'    """Return the rows that changed."""\n    return [r for r in rows if r.get("changed")]\n').encode()
    if ext in (".ts", ".tsx"):
        return f"// {stem}: invented\nexport function {stem.replace('-', '_')}() {{\n  return null;\n}}\n".encode()
    if ext == ".tf":
        return f'# {stem}\nvariable "region" {{\n  default = "ap-east-1"\n}}\n'.encode()
    if ext == ".md":
        return (f"# {stem}\n\nInvented for the dashboard's screenshots.\n\n## Steps\n\n1. Read the input.\n2. Write the result.\n\n"
                f"| column | meaning |\n|---|---|\n| day | the local date |\n| amount | in CNY |\n\n```python\nrun(rows)\n```\n").encode()
    return f"{stem}\n\nAn invented note.\n".encode()


def git_init(folder: str) -> None:
    import subprocess
    subprocess.run(["git", "init", "-q", folder], check=True)


def write_tree(folder: str, project: str, tree: list[str]) -> None:
    for rel in tree:
        path = os.path.join(folder, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(file_bytes(rel, project))


# ---------------------------------------------------------------- conversations

def _pick_files(rng: random.Random, tree: list[str], k: int) -> list[str]:
    # A few files are written again and again (weighted to the top of the tree).
    weights = [1.0 / (1 + i * 0.25) for i in range(len(tree))]
    out: list[str] = []
    while len(out) < k:
        f = rng.choices(tree, weights)[0]
        if f not in out:
            out.append(f)
    return out


def rich_claude(home: str, folder: str, sid: str, start: datetime, title: str, rng: random.Random,
                turns: list[tuple[str, str]], files: list[str], unfinished: bool, written: set[str]) -> None:
    enc = "-" + folder.strip("/").replace("/", "-")
    d = os.path.join(home, ".claude", "projects", enc)
    os.makedirs(d, exist_ok=True)
    base = {"sessionId": sid, "cwd": folder, "entrypoint": "cli", "gitBranch": rng.choice(["main", "feat/webhook-retry", "fix/export"])}
    lines: list[dict] = [{"type": "ai-title", "aiTitle": title, "sessionId": sid}]
    t = start
    ctx = rng.randint(18000, 40000)
    per = max(1, -(-len(files) // max(1, len(turns))))
    for n, (user, reply) in enumerate(turns):
        lines.append({**base, "type": "user", "timestamp": iso(t), "message": {"role": "user", "content": user}})
        mine = files[n * per:(n + 1) * per]
        for j, f in enumerate(mine):
            t += timedelta(seconds=rng.randint(15, 120))
            ctx += rng.randint(2000, 6000)
            mid = f"msg_{uuid.UUID(int=rng.getrandbits(128)).hex[:24]}"
            path = os.path.join(folder, f)
            if path in written:
                tool = {"type": "tool_use", "id": f"toolu_{n}_{j}", "name": "Edit",
                        "input": {"file_path": path, "old_string": "a", "new_string": "b"}}
            else:
                tool = {"type": "tool_use", "id": f"toolu_{n}_{j}", "name": "Write", "input": {"file_path": path, "content": "x"}}
                written.add(path)
            usage = {"input_tokens": rng.randint(2, 40), "cache_creation_input_tokens": rng.randint(500, 4000),
                     "cache_read_input_tokens": ctx, "output_tokens": rng.randint(150, 1200)}
            lines.append({**base, "type": "assistant", "timestamp": iso(t),
                          "message": {"id": mid, "role": "assistant", "model": "claude-fixture", "content": [tool], "usage": usage}})
            lines.append({**base, "type": "user", "timestamp": iso(t),
                          "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool["id"], "content": "ok"}]}})
        if unfinished and n == len(turns) - 1:
            t += timedelta(seconds=5)
            lines.append({**base, "type": "assistant", "timestamp": iso(t), "isApiErrorMessage": True, "error": "rate_limit",
                          "message": {"role": "assistant", "model": "<synthetic>",
                                      "content": [{"type": "text", "text": "You've hit your session limit · resets 10pm (Asia/Shanghai)"}]}})
            break
        t += timedelta(seconds=rng.randint(20, 200))
        ctx += rng.randint(2000, 9000)
        mid = f"msg_{uuid.UUID(int=rng.getrandbits(128)).hex[:24]}"
        lines.append({**base, "type": "assistant", "timestamp": iso(t),
                      "message": {"id": mid, "role": "assistant", "model": "claude-fixture", "content": [{"type": "text", "text": reply}],
                                  "usage": {"input_tokens": 3, "cache_creation_input_tokens": rng.randint(300, 2000),
                                            "cache_read_input_tokens": ctx, "output_tokens": rng.randint(200, 2400)}}})
        t += timedelta(minutes=rng.randint(1, 9))
    with open(os.path.join(d, sid + ".jsonl"), "w", encoding="utf-8") as fh:
        for rec in lines:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def rich_codex(home: str, folder: str, tid: str, start: datetime, title: str, rng: random.Random,
               turns: list[tuple[str, str]], files: list[str], written: set[str]) -> None:
    u = start.astimezone(timezone.utc)
    d = os.path.join(home, ".codex", "sessions", f"{u:%Y}", f"{u:%m}", f"{u:%d}")
    os.makedirs(d, exist_ok=True)
    t = start
    lines: list[dict] = [{"timestamp": iso(t), "type": "session_meta",
                          "payload": {"id": tid, "timestamp": iso(t), "cwd": folder, "originator": "codex_cli_rs", "source": "cli"}}]
    thread = 0
    ctx = rng.randint(15000, 30000)
    per = max(1, -(-len(files) // max(1, len(turns))))
    for n, (user, reply) in enumerate(turns):
        lines.append({"timestamp": iso(t), "type": "response_item",
                      "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": user}]}})
        for f in files[n * per:(n + 1) * per]:
            t += timedelta(seconds=rng.randint(15, 120))
            path = os.path.join(folder, f)
            verb = "Update" if path in written else "Add"
            written.add(path)
            lines.append({"timestamp": iso(t), "type": "response_item", "payload": {
                "type": "custom_tool_call", "name": "apply_patch", "input": f"*** Begin Patch\n*** {verb} File: {f}\n+x\n*** End Patch"}})
        t += timedelta(seconds=rng.randint(20, 200))
        ctx += rng.randint(3000, 8000)
        out = rng.randint(100, 1800)
        total = ctx + out
        thread += total
        usage = {"input_tokens": ctx, "cached_input_tokens": ctx - 2000, "cache_write_input_tokens": 0, "output_tokens": out,
                 "reasoning_output_tokens": out // 3, "total_tokens": total}
        lines.append({"timestamp": iso(t), "type": "token_usage_record", "payload": {
            "thread_id": tid, "response_id": f"resp_{rng.getrandbits(64):x}", "usage": usage,
            "thread_token_usage": dict(usage, total_tokens=thread)}})
        lines.append({"timestamp": iso(t), "type": "response_item",
                      "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": reply}]}})
        t += timedelta(minutes=rng.randint(1, 9))
    lines.append({"timestamp": iso(t), "type": "event_msg", "payload": {"type": "task_complete"}})
    with open(os.path.join(d, f"rollout-{u:%Y-%m-%dT%H-%M-%S}-{tid}.jsonl"), "w", encoding="utf-8") as fh:
        for rec in lines:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def session(home: str, name: str, folder: str, i: int, n: int, start: datetime, rng: random.Random, cc: float,
            written: set[str], refs: list[tuple[str, str, str]]) -> None:
    """One session of a rich project: a conversation of two to six turns, writing a few files of the tree."""
    talk = TALK_ZH if name == RICH[2] else TALK_EN
    k = rng.randint(2, 6)
    first = rng.randrange(len(talk))
    turns = [talk[(first + j) % len(talk)] for j in range(k)]
    title = turns[0][0].split("。")[0].split(". ")[0][:80]
    files = _pick_files(rng, TREES[name], rng.randint(0, 5))
    sid = str(uuid.UUID(int=rng.getrandbits(128)))
    limit = name == RICH[0] and i == n - 2   # the one that hit a usage limit: a Claude Code session
    if rng.random() < cc or limit:
        rich_claude(home, folder, sid, start, title, rng, turns, files,
                    unfinished=limit, written=written)
        refs.append(("claude-code", sid, title))
    else:
        rich_codex(home, folder, sid, start, title, rng, turns, files, written)
        refs.append(("codex", sid, title))


# ---------------------------------------------------------------- memory

def _headers() -> dict[str, str]:
    try:
        from agent_os.agent.memory_entries import FORMAT_HEADERS
        return dict(FORMAT_HEADERS)
    except Exception:   # run without the app's code: no format header (the app adds it on the first write)
        return {}


MEM_EN = {
    "state": [("Focus", "Webhook retries ship this week; the dead-letter replay endpoint is behind the admin flag."),
              ("Focus", "The nightly export streams in pages of 5,000 rows; watch the largest tenant's run time."),
              ("Next", "Split the invoices table in production after the read-compatible view has run for a week."),
              ("Next", "Move the last two services onto the gateway's rate limits.")],
    "decisions": ["Retries reuse the jobs table instead of a new queue, because one more queue is one more thing to run at 3 a.m.",
                  "Rate limits live in the gateway, per tenant and per route, because every service needs the same rule.",
                  "The invoices split keeps a view with the old name during the deploy, so reads never break.",
                  "Exports stream instead of loading a tenant into memory, because the largest tenants passed 2 GB.",
                  "The dead-letter replay is an admin endpoint, not a script, so support can run it."],
    "lessons": ["A test that sleeps to wait for a timer is flaky in CI; inject the clock instead.",
                "Check row counts per partition after a backfill: a retried load can duplicate one day.",
                "Read the tenant's size before choosing an export path; the median tenant hides the long tail.",
                "Keep migrations reversible until the view is dropped."],
}
MEM_ZH = {
    "state": [("当前", "退款去重已上线，十月对账差异从 312 笔降到 41 笔。"), ("当前", "微信支付手续费按 0.6% 计算，四舍五入到分。"),
              ("下一步", "把差异明细的标红规则做成配置项。"), ("下一步", "月底导出改为按批写入后，再测一次 11 月的数据量。")],
    "decisions": ["合并前按渠道交易号去重，因为同一笔退款会出现在渠道和银行流水里。", "每个渠道一个工作表，最后一页放差异汇总，财务按渠道核对。",
                  "工具函数集中在 脚本/工具.py，三个渠道脚本共用。"],
    "lessons": ["逐行写 Excel 单元格很慢，按批写入快十倍。", "手续费四舍五入到分要在汇总前做，否则差几分钱。", "导出前先看数据量，月底是平时的五倍。"],
}


def _slug(text: str, i: int) -> str:
    s = "".join(ch.lower() if ch.isascii() and ch.isalnum() else "-" for ch in text)[:28].strip("-")
    return (s or "entry") + f"-{i}"


def write_memory(folder: str, name: str, refs: list[tuple[str, str, str]], now: datetime, rng: random.Random) -> None:
    """All four files, each entry marked by an agent and its session, or by the user (``edited``, no ``by``)."""
    o = os.path.join(folder, "orbital")
    os.makedirs(os.path.join(o, "instructions"), exist_ok=True)
    mem = MEM_ZH if name == RICH[2] else MEM_EN
    heads = _headers()
    with open(os.path.join(o, "instructions", "project_goals.md"), "w", encoding="utf-8") as fh:
        fh.write("每月一号自动对完上个月的账，差异明细交给财务前不需要人工整理。\n" if name == RICH[2] else
                 "The billing and webhook API behind the product. Done for this quarter means per-tenant rate limits, "
                 "webhooks that survive a receiver outage, and a nightly export that finishes for the largest tenants.\n")
    day = lambda k: (now - timedelta(days=k)).strftime("%Y-%m-%d")   # noqa: E731

    def mark(i: int) -> str:
        who = i % 3   # Claude Code, Codex, the user, in turn
        if who == 2 or not refs:
            return f"edited:{day(i)}"
        cands = [r for r in refs if r[0] == ("claude-code" if who == 0 else "codex")] or refs
        agent, sid, _ = cands[(i * 7) % len(cands)]
        return f"by:{agent} session:{agent}:{sid}"

    def write(key: str, fname: str, title: str, body: list[str]) -> None:
        with open(os.path.join(o, fname), "w", encoding="utf-8") as fh:
            if heads.get(key):
                fh.write(heads[key] + "\n")
            fh.write(f"# {title}\n\n" + "\n".join(body).rstrip() + "\n")

    body: list[str] = []
    section = None
    for i, (sec, text) in enumerate(mem["state"]):
        if sec != section:
            body += ([""] if section else []) + [f"## {sec}"]
            section = sec
        body += [f"- {text}", f"  <!--mem id:{_slug(text, i)} created:{day(i + 1)} touched:{day(i)} {mark(i)}-->"]
    write("state", "PROJECT_STATE.md", "PROJECT_STATE", body)
    for key, fname, title in (("decisions", "DECISIONS.md", "DECISIONS"), ("lessons", "LESSONS.md", "LESSONS")):
        body = []
        for i, text in enumerate(mem[key]):
            # The app's shape: the hidden line right under the bullet, the detail after it.
            body.append(f"- {text}")
            body.append(f"  <!--mem id:{_slug(text, i)} created:{day(3 * i + 2)} touched:{day(i)} {mark(i + 1)}-->")
            if i % 2 == 0:
                body.append("  - " + ("考虑过的另一种做法和放弃的理由，写在这一行。" if name == RICH[2]
                                      else "The alternative considered, and why it was not taken, on this indented line."))
        write(key, fname, title, body)


# ---------------------------------------------------------------- the user level

def user_level(home: str) -> None:
    """Preferences, skills, connectors and global instructions for both agents."""
    os.makedirs(os.path.join(home, "orbital"), exist_ok=True)
    with open(os.path.join(home, "orbital", "user_memory.md"), "w", encoding="utf-8") as fh:
        fh.write("- Prefers pnpm over npm <!--from:atlas-api 2026-11-02-->\n"
                 "- Writes commit messages in the imperative <!--from:atlas-api 2026-10-21-->\n"
                 "- 中文回复，代码注释用英文 <!--from:订单对账脚本与月度财务报表自动生成工具 2026-11-08-->\n"
                 "- Runs the test suite before every commit\n"
                 "- Uses 24-hour time and ISO dates <!--from:research-notes 2026-09-30-->\n")
    for root, skills in ((".agents/skills", [("release-notes", "Draft release notes from the week's merged work."),
                                             ("db-migration", "Write a reversible migration with a read-compatible view.")]),
                         (".claude/skills", [("review-pr", "Review an open pull request for correctness first.")]),
                         (".codex/skills", [("spark-port", "Port a SQL job to Spark and compare row counts.")])):
        for name, desc in skills:
            d = os.path.join(home, root, name)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as fh:
                fh.write(f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n\n{desc}\n")
    with open(os.path.join(home, ".claude.json"), "w", encoding="utf-8") as fh:
        json.dump({"mcpServers": {
            "github": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"], "env": {"GITHUB_TOKEN": "invented"}},
            "linear": {"type": "http", "url": "https://mcp.linear.app/sse?key=invented"},
        }}, fh, indent=2)
    os.makedirs(os.path.join(home, ".codex"), exist_ok=True)
    with open(os.path.join(home, ".codex", "config.toml"), "w", encoding="utf-8") as fh:
        fh.write('[mcp_servers.playwright]\ncommand = "npx"\nargs = ["@playwright/mcp@latest"]\n\n'
                 '[mcp_servers.sentry]\nurl = "https://mcp.sentry.dev/mcp"\n')
    os.makedirs(os.path.join(home, ".claude"), exist_ok=True)
    with open(os.path.join(home, ".claude", "CLAUDE.md"), "w", encoding="utf-8") as fh:
        fh.write("# Everywhere\n\n- Answer in the language I write in.\n- Run the tests before saying something is done.\n"
                 "- Never commit without asking.\n")
    with open(os.path.join(home, ".codex", "AGENTS.md"), "w", encoding="utf-8") as fh:
        fh.write("# Global instructions\n\n- Prefer small commits.\n- Explain a change in one sentence before the diff.\n")
