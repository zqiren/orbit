// SPDX-License-Identifier: GPL-3.0-or-later
//
// tools/launcher_stills.mjs --set send: the Sessions tab's text area (docs/architecture.md §35), the built page in
// Google Chrome headless with its own --user-data-dir, over its debugging port; the page served from `--static`
// (default src/orbital_plugin/static) by this script, the feed answered inside the page. Invented agents, sessions and
// projects (prototypes/launcher/send/src/proto.ts's); no host, nothing written but the stills.
//
//   node tools/launcher_stills.mjs --set send [--static DIR] [--chrome PATH] [--port 9396] [--only name,name] [--dpr 2]

import { spawn, execFileSync } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, normalize, resolve } from 'node:path';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon' };

/* the invented machine: the prototype's clock, agents, sessions and projects */
const NOW = new Date(2026, 10, 29, 11, 5).getTime();
const HR = 3600_000;
const iso = (ms) => new Date(ms).toISOString();
const at = (h, m, dayPlus = 0) => new Date(2026, 10, 29 + dayPlus, h, m).getTime();
const win = (kind, left, reset, seen = 12 * 60_000) => ({ kind, used_pct: 100 - left, left_pct: left, resets_at: iso(reset), reset_passed: false, observed_at: iso(NOW - seen) });
const roomOf = (ws) => ({ windows: ws, left_pct: Math.min(...ws.map((x) => x.left_pct)), out: ws.some((x) => x.used_pct >= 100),
  back_at: ws.find((x) => x.used_pct >= 100)?.resets_at ?? null, observed_at: ws[0].observed_at });
const cli = (slug, name, more = {}) => ({ slug, name, reads: true, starts: true, receives: true, room: null, places: ['cli'], place: 'cli', takes_message: false, ...more });
const appOnly = (slug, name) => ({ slug, name, reads: false, starts: true, receives: false, room: null, places: ['app'], place: 'app', takes_message: false,
  app: { name, opens: 'only', sessions: false } });
const AGENTS = [
  cli('codex', 'Codex', { takes_message: true, places: ['cli', 'app'], app: { name: 'Codex', opens: 'folder', sessions: true },
    room: roomOf([win('five_hour', 64, at(15, 40)), win('weekly', 81, at(9, 0, 4))]) }),
  cli('claude-code', 'Claude Code', { takes_message: true, places: ['cli', 'app'], place: 'app', app: { name: 'Claude', opens: 'folder', sessions: true },
    room: roomOf([win('five_hour', 30, at(14, 30), 50 * 60_000), win('weekly', 70, at(9, 0, 4))]) }),
  cli('cursor', 'Cursor', { fault: { kind: 'signed_out', at: iso(NOW - 3 * HR) } }),
  { slug: 'pi', name: 'Pi', reads: true, starts: false, room: null, missing: { command: 'pi' } },
  cli('kimi-code', 'Kimi Code', { room: roomOf([win('weekly', 18, at(9, 0, 3))]) }),
  cli('minimax-code', 'MiniMax Code', { takes_message: true }),
  cli('antigravity', 'Antigravity'),
  cli('hermes', 'Hermes Agent'),
  appOnly('dsh', 'DeepSeek Harness'),
  appOnly('workbuddy', 'WorkBuddy'),
];
const PROJECTS = [['p-orders', '订单对账'], ['p-atlas', 'atlas-api'], ['p-data', 'data-pipeline-migration'], ['p-brand', '品牌官网改版']]
  .map(([id, name], i) => ({ id, name, folder: `/Users/you/work/${id}`, parent: '/Users/you/work', agents: ['codex', 'claude-code'], at: iso(NOW - (i + 1) * 40 * 60_000) }));
const pid = (name) => PROJECTS.find((p) => p.name === name).id;
const SRC = [
  ['codex', ['订单对账脚本重构', 'Refactor the reconciliation script'], ['已把月度汇总拆成三个函数，测试全部通过。', 'Split the monthly totals into three functions; all tests pass.'], '订单对账', 6 * 60_000, 'unread'],
  ['claude-code', ['修复登录页在 Safari 上的布局', 'Fix the sign-in page layout in Safari'], ['改了 flex 的最小宽度，Safari 17 上已正常。', 'Changed the flex min-width; fine in Safari 17 now.'], 'atlas-api', 52 * 60_000, 'running'],
  ['cursor', ['迁移数据表到 lakehouse', 'Move the tables to the lakehouse'], ['', ''], 'data-pipeline-migration', 3 * HR, 'error'],
  ['kimi-code', ['整理周报模板', 'Tidy the weekly report template'], ['模板改好了，放在 docs/weekly.md。', 'Template updated in docs/weekly.md.'], 'atlas-api', 5 * HR, null],
  ['minimax-code', ['生成财务报表图表', 'Charts for the finance report'], ['', ''], '订单对账', 26 * HR, null],
  ['claude-code', ['API 文档补全', 'Fill in the API docs'], ['补了 12 个接口的说明和示例。', 'Added notes and examples for 12 endpoints.'], 'atlas-api', 2 * 24 * HR, null],
  ['codex', ['看一下 CI 为什么慢', 'Why is CI slow'], ['缓存键每次都变，改成按锁文件算。', 'The cache key changed every run; now keyed on the lock file.'], 'atlas-api', 3 * 24 * HR, null],
];
const sessions = (L) => SRC.map(([agent, title, reply, place, ago, state], i) => ({
  ref: `${agent}:s${i}`, agent, title: title[L], project: pid(place), place, folder: `/Users/you/work/${pid(place)}`, at: iso(NOW - ago),
  reply: reply[L] || null, state, stopped: null, by_agent: false, reopens: true }));

const SHORT = { zh: '把订单对账的月度汇总改成按自然周统计，并补上测试', en: 'Switch the reconciliation totals from months to calendar weeks, and add tests' };
const LONG = [
  '帮我整理订单对账这个项目的月度汇总流程：',
  '1. 先读一遍 scripts/reconcile 下的三个脚本，列出它们各自读写哪些表；',
  '2. 把按月汇总改成按自然周汇总，跨月的那一周算在周四所在的月份里，和财务那边现在手工对账的口径保持一致，不要改动已有的日报逻辑；',
  '3. 汇总结果写到新的 weekly_totals 表，旧的 monthly_totals 先保留；',
  '4. 给每个改动补单元测试，边界情况至少覆盖年初、年末和闰年二月；',
  '5. 跑一遍完整测试，失败的先别改，列出来给我看；',
  '6. 更新 README 里关于汇总口径的说明；',
  '7. 最后用三五句话告诉我改了什么、还有什么风险。',
  '不要提交，也不要推送。',
].join('\n');

/* the feed, answered inside the page (as web/tests/launcher-walk.mjs does) */
const mock = (data) => String.raw`(() => {
  const M = window.__M = ${JSON.stringify(data)};
  const json = (b, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { 'Content-Type': 'application/json' } });
  const real = window.fetch.bind(window);
  window.fetch = (input, init) => {
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    if (!url.pathname.startsWith('/api/')) return real(input, init);
    const name = url.pathname.split('/').pop(), method = ((init && init.method) || 'GET').toUpperCase();
    if (['sessions', 'artifacts', 'projects'].includes(name)) {
      const all = M[name] || [], off = +url.searchParams.get('offset'), lim = +url.searchParams.get('limit');
      return Promise.resolve(json({ now: M.now, complete: true, total: all.length, offset: off, limit: lim, [name]: all.slice(off, off + lim) }));
    }
    if (name === 'agents') return Promise.resolve(json({ now: M.now, agents: M.agents, terminal: 'Terminal' }));
    if (name === 'place') return Promise.resolve(json({ session: url.searchParams.get('session'), place: null }));
    if (method === 'POST') return Promise.resolve(json({ ok: true, how: 'start', launched: false, folder: null, session: null }));
    return Promise.resolve(json({ detail: 'not here' }, 404));
  };
})();`;

export async function sendStills({ root, out, only, dpr, flag }) {
  const STATIC = resolve(root, flag('static') ?? 'src/orbital_plugin/static');
  const PORT = +(flag('port') ?? '9396');
  const CHROME = flag('chrome') ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
  if (!existsSync(join(STATIC, 'launcher.html'))) throw new Error(`--static: no launcher.html in ${STATIC} (pnpm -C web build)`);
  const server = createServer((req, res) => {
    const path = decodeURIComponent(new URL(req.url, 'http://x').pathname);
    const file = normalize(join(STATIC, path === '/' ? 'launcher.html' : path));
    if (!file.startsWith(normalize(STATIC)) || path.startsWith('/api/') || !existsSync(file) || !statSync(file).isFile()) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'Content-Type': TYPES[extname(file)] ?? 'application/octet-stream' });
    res.end(readFileSync(file));
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const ORIGIN = `http://127.0.0.1:${server.address().port}`;
  const profile = mkdtempSync(join(tmpdir(), 'launcher-send-stills-'));
  const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, '--no-first-run',
    '--no-default-browser-check', '--disable-extensions', '--disable-background-networking', '--disable-sync', '--hide-scrollbars', 'about:blank'],
  { stdio: 'ignore' });
  let ws, seq = 0;
  const pending = new Map();
  const send = (method, params = {}) => new Promise((res, rej) => { const id = ++seq; pending.set(id, { res, rej }); ws.send(JSON.stringify({ id, method, params })); });
  const finish = async () => {
    try { await send('Browser.close'); } catch { /* closed */ }
    for (let i = 0; i < 30 && chrome.exitCode === null && chrome.signalCode === null; i++) await sleep(100);
    if (chrome.exitCode === null && chrome.signalCode === null) chrome.kill('SIGKILL');
    server.close();
    await sleep(200);
    rmSync(profile, { recursive: true, force: true });
  };
  try {
    for (let i = 0; ; i++) {
      try { if ((await fetch(`http://127.0.0.1:${PORT}/json/version`)).ok) break; } catch { /* not yet */ }
      if (i > 100) throw new Error('Chrome did not open its debugging port');
      await sleep(100);
    }
    const pids = execFileSync('lsof', ['-nP', `-iTCP:${PORT}`, '-sTCP:LISTEN', '-t'], { encoding: 'utf8' }).split('\n').filter(Boolean).map(Number);
    if (!pids.includes(chrome.pid)) throw new Error(`port ${PORT} is held by ${pids}, not by the Chrome started here (${chrome.pid})`);
    const targets = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
    ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
    await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
    ws.onmessage = (m) => {
      const msg = JSON.parse(m.data);
      if (msg.id && pending.has(msg.id)) { const p = pending.get(msg.id); pending.delete(msg.id); if (msg.error) p.rej(new Error(msg.error.message)); else p.res(msg.result); }
    };
    await send('Page.enable'); await send('Runtime.enable');
    await send('Emulation.setDeviceMetricsOverride', { width: 760, height: 900, deviceScaleFactor: dpr, mobile: false });
    await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] });
    const ev = async (expr) => {
      const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error(`${expr}: ${r.exceptionDetails.exception?.description ?? r.exceptionDetails.text}`);
      return r.result.value;
    };
    const center = (sel) => ev(`(() => { const b = document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2]; })()`);
    const click = async (sel) => {
      const [x, y] = await center(sel);
      for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 });
    };
    const hover = async (sel) => { const [x, y] = await center(sel); await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: x - 4, y }); await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y }); };
    const press = async (key, code, vk) => {
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key, code, windowsVirtualKeyCode: vk });
      await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, windowsVirtualKeyCode: vk });
    };
    let script = null;
    const STILLS = [];
    for (const [lang, theme] of [['en', 'light'], ['zh', 'dark']]) {
      const k = `${theme}-${lang}`, short = SHORT[lang];
      STILLS.push(
        { name: `01-at-rest-${k}`, lang, theme, do: [] },
        { name: `02-short-task-${k}`, lang, theme, do: [{ type: short }] },
        { name: `03-nine-line-chinese-task-${k}`, lang, theme, do: [{ type: LONG }] },
        { name: `04-picker-with-words-${k}`, lang, theme, do: [{ type: short }, { click: '.ft [data-c="ag"]' }, { hover: '.dd .ddi[data-ag="cursor"] .nm > span', wait: 700 }] },
        { name: `05-project-list-${k}`, lang, theme, do: [{ type: short }, { click: '.ft [data-c="pj"]' }] },
        { name: `06-session-row-selected-with-words-${k}`, lang, theme, do: [{ type: short }, { key: ['ArrowDown', 'ArrowDown', 40] }] },
        { name: `07-picker-nothing-typed-${k}`, lang, theme, do: [{ click: '.ft [data-c="ag"]' }] },
      );
    }
    for (const s of STILLS) {
      if (only && !only.includes(s.name)) continue;
      if (script) await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: script });
      const L = s.lang === 'zh' ? 0 : 1;
      script = (await send('Page.addScriptToEvaluateOnNewDocument', { source: mock({ now: iso(NOW), agents: AGENTS, sessions: sessions(L), projects: PROJECTS }) })).identifier;
      await send('Page.navigate', { url: `${ORIGIN}/launcher.html?home=/Users/you&lang=${s.lang}&theme=${s.theme}&mat=off` });
      for (let i = 0; i < 200 && !(await ev('!!document.querySelector(".list .item.s")').catch(() => false)); i++) await sleep(50);
      await ev('document.fonts.ready.then(() => true)');
      await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 740, y: 880 });
      await sleep(400);
      for (const a of s.do) {
        if (a.type) await send('Input.insertText', { text: a.type });
        if (a.click) await click(a.click);
        if (a.hover) await hover(a.hover);
        if (a.key) await press(...a.key);
        await sleep(a.wait ?? 350);
      }
      // the panel, its open list and a shown tooltip, with the prototype's margin
      const r = await ev(`(() => { const rs = [...document.querySelectorAll('.panel, .dd, .tt[data-show="true"]')].map((e) => e.getBoundingClientRect());
        const l = Math.min(...rs.map((x) => x.left)), t = Math.min(...rs.map((x) => x.top)), R = Math.max(...rs.map((x) => x.right)), B = Math.max(...rs.map((x) => x.bottom));
        const ta = document.querySelector('#task');
        return { x: l - 22, y: t - 22, w: R - l + 44, h: B - t + 44, task: ta ? { h: ta.getBoundingClientRect().height, sh: ta.scrollHeight, ch: ta.clientHeight } : null,
          tip: document.querySelector('.tt[data-show="true"]')?.textContent ?? null, foot: document.querySelector('.ft')?.textContent ?? null,
          focus: document.activeElement?.id ?? null }; })()`);
      const shot = await send('Page.captureScreenshot', { format: 'png', clip: { x: Math.max(0, r.x), y: Math.max(0, r.y), width: r.w, height: r.h, scale: 1 } });
      writeFileSync(join(out, s.name + '.png'), Buffer.from(shot.data, 'base64'));
      console.log(s.name, JSON.stringify({ task: r.task, tip: r.tip, foot: r.foot, focus: r.focus }));
    }
  } finally {
    await finish();
  }
}
