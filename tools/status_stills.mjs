// SPDX-License-Identifier: GPL-3.0-or-later
//
// Stills of the launcher's picker with each agent's status (the owner's option A, 27 Nov 2026), on the built page
// against an invented feed answered inside the page (no host, no agent, nothing written), in headless Google Chrome
// over its own debugging port and its own profile (web/tests/launcher-walk.mjs's harness).
//
//   (cd web && node_modules/.bin/vite build --outDir /tmp/<yours>/static --emptyOutDir)
//   node tools/status_stills.mjs --static /tmp/<yours>/static [--out docs/build/launcher-shots/status] [--port 9396]

import { spawn, execFileSync } from 'node:child_process';
import { createServer } from 'node:http';
import { mkdtempSync, mkdirSync, readFileSync, rmSync, existsSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, extname, join, normalize, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const argv = process.argv.slice(2);
const flag = (k, d) => { const i = argv.indexOf('--' + k); return i >= 0 ? argv[i + 1] : d; };
const STATIC = flag('static');
const OUT = resolve(ROOT, flag('out', 'docs/build/launcher-shots/status'));
const PORT = +flag('port', '9396');
const CHROME = flag('chrome', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome');
if (!STATIC || !existsSync(join(STATIC, 'launcher.html'))) { console.error('--static: a built pages folder with launcher.html'); process.exit(2); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.svg': 'image/svg+xml', '.png': 'image/png' };
const server = createServer((req, res) => {
  const path = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  const file = normalize(join(STATIC, path === '/' ? 'launcher.html' : path));
  if (!file.startsWith(normalize(STATIC)) || path.startsWith('/api/') || !existsSync(file) || !statSync(file).isFile()) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { 'Content-Type': TYPES[extname(file)] ?? 'application/octet-stream' });
  res.end(readFileSync(file));
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const ORIGIN = `http://127.0.0.1:${server.address().port}`;

// ---------------------------------------------------------------- the invented machine (27 Nov 2026, 11:05 local)

const NOW = new Date(2026, 10, 27, 11, 5).toISOString();
const ago = (h) => new Date(Date.parse(NOW) - h * 3600_000).toISOString();
const at = (h, m) => new Date(2026, 10, 27, h, m).toISOString();
const win = (kind, used, reset) => ({ kind, used_pct: used, left_pct: 100 - used, resets_at: reset, reset_passed: false, observed_at: ago(0.2) });
const room = (ws) => ({ windows: ws, left_pct: Math.min(...ws.map((w) => 100 - w.used_pct)), out: ws.some((w) => w.used_pct >= 100),
  back_at: ws.find((w) => w.used_pct >= 100)?.resets_at ?? null, observed_at: ago(0.2) });
const A = (slug, name, x = {}) => ({ slug, name, reads: true, starts: true, receives: true, room: null, places: ['cli'], place: 'cli', ...x });
const OFF = (slug, name, missing) => ({ slug, name, reads: true, starts: false, receives: false, room: null, missing });
const fault = (kind, h) => ({ fault: { kind, at: ago(h) } });
const TEN = [
  A('codex', 'Codex', { room: room([win('five_hour', 100, at(14, 30)), win('weekly', 40, new Date(2026, 10, 30, 9, 0).toISOString())]) }),
  A('claude-code', 'Claude Code', { room: room([win('five_hour', 36, at(15, 40)), win('weekly', 19, null)]), ...fault('signed_out', 3) }),
  A('cursor', 'Cursor', fault('no_balance', 26)),
  OFF('pi', 'Pi', { command: 'pi' }),
  A('kimi-code', 'Kimi Code', fault('plan', 5)),
  A('minimax-code', 'MiniMax Code', fault('usage_limit', 0.6)),
  A('antigravity', 'Antigravity'),
  A('kilo-code', 'Kilo Code Extended Research Preview Agent', fault('model', 50)),
  A('doubao', '豆包 CLI 企业版深度研究智能体助手'),
  OFF('workbuddy', 'WorkBuddy', { app: true }),
];
const THREE = [TEN[1], TEN[0], TEN[3]];
const SES = (agents) => ['订单对账脚本重构', 'Fix the sign-in page layout', '迁移数据表到 lakehouse', 'Tidy the weekly report', 'Why is CI slow']
  .map((title, i) => ({ ref: `x:s${i}`, agent: agents[i % agents.length], title, project: 'p1', place: 'atlas-api', folder: '/w/atlas',
    at: ago(i * 5 + 0.1), reply: 'Split the totals into three functions; all tests pass.', state: null, stopped: null, by_agent: false, reopens: true }));

const MOCK = String.raw`(() => {
  const M = window.__M = window.__MI;
  const json = (b, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { 'Content-Type': 'application/json' } });
  const real = window.fetch.bind(window);
  window.fetch = (input, init) => {
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    if (!url.pathname.startsWith('/api/')) return real(input, init);
    const name = url.pathname.split('/').pop();
    if (['sessions', 'artifacts', 'projects'].includes(name)) {
      const rows = M[name] || [];
      return Promise.resolve(json({ now: M.now, complete: true, total: rows.length, offset: 0, limit: 50, [name]: rows }));
    }
    if (name === 'agents') return Promise.resolve(json({ now: M.now, agents: M.agents, terminal: 'Terminal' }));
    if (name === 'place') return Promise.resolve(json({ session: url.searchParams.get('session'), place: null }));
    return Promise.resolve(json({ detail: 'not here' }, 404));
  };
})();`;

// ---------------------------------------------------------------- our own Chrome

const profile = mkdtempSync(join(tmpdir(), 'status-stills-'));
const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, '--no-first-run',
  '--no-default-browser-check', '--disable-extensions', '--disable-background-networking', '--disable-sync', 'about:blank'], { stdio: 'ignore' });
let ws, seq = 0;
const pending = new Map();
const send = (method, params = {}) => new Promise((res, rej) => { const id = ++seq; pending.set(id, { res, rej }); ws.send(JSON.stringify({ id, method, params })); });
async function done(code) {
  try { await send('Browser.close'); } catch { /* closed */ }
  for (let i = 0; i < 30 && chrome.exitCode === null && chrome.signalCode === null; i++) await sleep(100);
  if (chrome.exitCode === null && chrome.signalCode === null) chrome.kill('SIGKILL');
  server.close();
  await sleep(200);
  rmSync(profile, { recursive: true, force: true });
  process.exit(code);
}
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
  await send('Emulation.setDeviceMetricsOverride', { width: 680, height: 720, deviceScaleFactor: 2, mobile: false });
} catch (e) { console.error(e.message); await done(2); }

const ev = async (expr) => {
  const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(`${expr}: ${r.exceptionDetails.exception?.description ?? r.exceptionDetails.text}`);
  return r.result.value;
};
let script = null;
async function load(init, query) {
  if (script) await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: script });
  script = (await send('Page.addScriptToEvaluateOnNewDocument', { source: `window.__MI = ${JSON.stringify(init)};\n${MOCK}` })).identifier;
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: query.includes('dark') ? 'dark' : 'light' }] });
  await send('Page.navigate', { url: `${ORIGIN}/launcher.html?home=/w&${query}` });
  for (let i = 0; i < 200 && !(await ev('!!document.querySelector(".list .item.s")').catch(() => false)); i++) await sleep(50);
  await ev('document.fonts.ready.then(() => true)');
  await sleep(300);
}
const key = (init) => ev(`document.querySelector('#q').dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...${JSON.stringify(init)} }))`);
const point = (x, y) => send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y });

async function still(name, { agents, lang, theme, mode = 'fresh', tip = null }) {
  const sessions = SES(mode === 'cont' ? ['claude-code', 'codex'] : agents.map((a) => a.slug).filter((s) => s !== 'pi' && s !== 'workbuddy'));
  await load({ now: NOW, sessions, agents }, `lang=${lang}&theme=${theme}`);
  await point(2, 2);
  if (mode === 'cont') await key({ key: 'Tab' }); else await key({ key: 'n', metaKey: true });
  await sleep(300);
  if (tip) {
    const p = await ev(`(() => { const r = document.querySelector('.dd .ddi[data-ag="${tip}"] .nm > span').getBoundingClientRect();
      return { x: r.left + Math.min(r.width / 2, 40), y: r.top + r.height / 2 }; })()`);
    await point(p.x, p.y);
    await sleep(500);
  }
  const box = await ev(`(() => { const rs = [...document.querySelectorAll('.panel, .dd, .tt[data-show="true"]')].map((e) => e.getBoundingClientRect());
    const l = Math.min(...rs.map((r) => r.left)), t = Math.min(...rs.map((r) => r.top));
    return { x: Math.max(0, l - 16), y: Math.max(0, t - 16), w: Math.max(...rs.map((r) => r.right)) - l + 32, h: Math.max(...rs.map((r) => r.bottom)) - t + 32,
      tip: document.querySelector('.tt[data-show="true"]')?.textContent ?? null, cur: document.querySelector('.dd .ddi[aria-current="true"]')?.dataset.ag ?? null,
      ddW: Math.round(document.querySelector('.dd').getBoundingClientRect().width) }; })()`);
  const shot = await send('Page.captureScreenshot', { format: 'png', clip: { x: box.x, y: box.y, width: box.w, height: box.h, scale: 1 } });
  writeFileSync(join(OUT, name + '.png'), Buffer.from(shot.data, 'base64'));
  console.log(`${name}  picker ${box.ddW}px  cursor ${box.cur}  tip ${JSON.stringify(box.tip)}`);
}

mkdirSync(OUT, { recursive: true });
const S = [
  ['01-new-10-agents-light-en', { agents: TEN, lang: 'en', theme: 'light' }],
  ['02-new-10-agents-dark-zh', { agents: TEN, lang: 'zh', theme: 'dark' }],
  ['03-new-3-agents-light-en', { agents: THREE, lang: 'en', theme: 'light' }],
  ['04-new-3-agents-dark-zh', { agents: THREE, lang: 'zh', theme: 'dark' }],
  ['05-tip-signed-out-light-en', { agents: TEN, lang: 'en', theme: 'light', tip: 'claude-code' }],
  ['06-tip-no-balance-light-en', { agents: TEN, lang: 'en', theme: 'light', tip: 'cursor' }],
  ['07-tip-command-not-found-light-en', { agents: TEN, lang: 'en', theme: 'light', tip: 'pi' }],
  ['08-tip-plan-light-en', { agents: TEN, lang: 'en', theme: 'light', tip: 'kimi-code' }],
  ['09-tip-usage-limit-light-en', { agents: TEN, lang: 'en', theme: 'light', tip: 'minimax-code' }],
  ['10-tip-model-long-name-light-en', { agents: TEN, lang: 'en', theme: 'light', tip: 'kilo-code' }],
  ['11-tip-app-not-found-light-en', { agents: TEN, lang: 'en', theme: 'light', tip: 'workbuddy' }],
  ['12-tip-out-until-light-en', { agents: TEN, lang: 'en', theme: 'light', tip: 'codex' }],
  ['13-tip-signed-out-dark-zh', { agents: TEN, lang: 'zh', theme: 'dark', tip: 'claude-code' }],
  ['14-tip-command-not-found-dark-zh', { agents: TEN, lang: 'zh', theme: 'dark', tip: 'pi' }],
  ['15-tip-model-long-name-dark-zh', { agents: TEN, lang: 'zh', theme: 'dark', tip: 'kilo-code' }],
  ['16-continue-in-10-agents-light-en', { agents: TEN, lang: 'en', theme: 'light', mode: 'cont' }],
  ['17-continue-in-tip-dark-zh', { agents: TEN, lang: 'zh', theme: 'dark', mode: 'cont', tip: 'claude-code' }],
  ['18-continue-in-3-agents-light-en', { agents: THREE, lang: 'en', theme: 'light', mode: 'cont', tip: 'codex' }],
];
try {
  for (const [name, o] of S) await still(name, o);
} catch (e) { console.error(e.message); await done(1); }
await done(0);
