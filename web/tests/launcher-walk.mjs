// SPDX-License-Identifier: GPL-3.0-or-later
//
// The launcher's panel walked as a person uses it, in headless Chrome over its own debugging port, on the built page
// against an invented feed answered inside the page (no host, no agent, nothing written). It covers what the node
// tests cannot: the keys while an input method composes (in Chrome's order and in WebKit's, where the confirming
// Enter comes after compositionend with isComposing false and keyCode 229) in the search field and the text area, the
// list and the words typed while it composes and after it ends, Enter right after typing, a double click on what opens
// a picker, the list read again under the cursor and under an open picker, pages read while the list moves, a host
// that is gone or answers 500 and comes back, and what the closed panel asks of the host.
//
//   (cd web && node_modules/.bin/vite build --outDir /tmp/<yours>/static --emptyOutDir)
//   node web/tests/launcher-walk.mjs --static /tmp/<yours>/static [--port 9395] [--chrome PATH] [--only <part of a name>]
//
// Prints PASS or FAIL per case and exits 1 on any failure. Not run by the suite (it needs a build and Chrome).

import { spawn, execFileSync } from 'node:child_process';
import { createServer } from 'node:http';
import { mkdtempSync, readFileSync, rmSync, existsSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { extname, join, normalize } from 'node:path';

const argv = process.argv.slice(2);
const flag = (k, d) => { const i = argv.indexOf('--' + k); return i >= 0 ? argv[i + 1] : d; };
const STATIC = flag('static');
const PORT = +flag('port', '9395');
const ONLY = flag('only');
const CHROME = flag('chrome', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome');
if (!STATIC || !existsSync(join(STATIC, 'launcher.html'))) { console.error('--static: a built pages folder with launcher.html'); process.exit(2); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------- the built page, served as it is (no host)

const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon' };
const server = createServer((req, res) => {
  const path = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  const file = normalize(join(STATIC, path === '/' ? 'launcher.html' : path));
  if (!file.startsWith(normalize(STATIC)) || path.startsWith('/api/') || !existsSync(file) || !statSync(file).isFile()) { res.writeHead(404); res.end(); return; }
  res.writeHead(200, { 'Content-Type': TYPES[extname(file)] ?? 'application/octet-stream' });
  res.end(readFileSync(file));
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const ORIGIN = `http://127.0.0.1:${server.address().port}`;

// ---------------------------------------------------------------- the invented feed, inside the page (window.__M)

const MOCK = String.raw`(() => {
  // agentsFresh: what the host's fresh look finds (?fresh=1; null: the same as agents); refuse: a start's refusal
  // ({status, body}); agentReads: every read of the agents, 'plain' or 'fresh'
  const M = window.__M = Object.assign({ now: '2026-11-27T10:00:00.000Z', sessions: [], artifacts: [], projects: [], agents: [],
    agentsFresh: null, refuse: null, agentReads: [], freshDelay: 0,
    complete: true, delay: 0, delayFn: null, status: 0, gone: false, starts: [], posts: [], calls: [] }, window.__MI || {});
  const json = (b, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { 'Content-Type': 'application/json' } });
  const has = (r, ws, keys) => ws.every((w) => keys.some((k) => String(r[k] ?? '').toLowerCase().includes(w)));
  const KEYS = ['title', 'reply', 'place', 'name', 'folder'];
  const wordsOf = (q) => (q || '').toLowerCase().split(/\s+/).filter(Boolean);
  const real = window.fetch.bind(window);
  window.fetch = (input, init) => {
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    if (!url.pathname.startsWith('/api/')) return real(input, init);
    const signal = init && init.signal, method = ((init && init.method) || 'GET').toUpperCase(), name = url.pathname.split('/').pop();
    const list = ['sessions', 'artifacts', 'projects'].includes(name);
    const call = { q: url.searchParams.get('q'), offset: +url.searchParams.get('offset') };
    // every read of a list (the panel's own six projects for the foot line's list are not counted: limit 6)
    if (list && +url.searchParams.get('limit') !== 6) M.calls.push(call.q || '');
    return new Promise((ok, no) => {
      if (signal) signal.addEventListener('abort', () => no(new DOMException('aborted', 'AbortError')));
      if (M.gone) { setTimeout(() => no(new TypeError('Failed to fetch')), 5); return; }
      setTimeout(() => {
        if (M.status) return ok(json({ detail: 'boom' }, M.status));
        if (list) {
          const all = M[name].filter((r) => has(r, wordsOf(call.q), KEYS));
          const lim = +url.searchParams.get('limit');
          return ok(json({ now: M.now, complete: M.complete, total: all.length, offset: call.offset, limit: lim, [name]: all.slice(call.offset, call.offset + lim) }));
        }
        if (name === 'agents') {
          const fresh = url.searchParams.get('fresh') === '1';
          M.agentReads.push(fresh ? 'fresh' : 'plain');
          if (fresh && M.agentsFresh) M.agents = M.agentsFresh;     // what the host knows from now on
          return ok(json({ now: M.now, agents: M.agents, terminal: 'Terminal' }));
        }
        if (name === 'place') return ok(json({ session: url.searchParams.get('session'), place: null }));
        if (method === 'POST') {
          M.starts.push(JSON.parse(init.body));
          M.posts.push({ url: url.pathname, body: JSON.parse(init.body) });
          if (M.refuse) return ok(json(M.refuse.body, M.refuse.status));
          return ok(json({ ok: true, how: 'dry', launched: false, folder: null, session: null }));
        }
        ok(json({ detail: 'not here' }, 404));
      }, list ? (M.delayFn ? M.delayFn(call) : M.delay) : method === 'POST' ? (M.postDelay || 0)
        : name === 'agents' && url.searchParams.get('fresh') === '1' ? M.freshDelay : 0);
    });
  };
  // what a person does, as the page receives it: at the field the caret is in (the text area as the panel opens in
  // Sessions, the search field once it is open or in another tab), else the search field
  const q = () => document.querySelector('#q');
  const ta = () => document.querySelector('#task');
  const at = () => (document.activeElement === ta() && ta() ? ta() : q());
  const setVal = (el, v) => Object.getOwnPropertyDescriptor(el === q() ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype, 'value').set.call(el, v);
  const W = window.__W = {
    key(init, el) {
      const e = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
      if (init.keyCode != null) Object.defineProperty(e, 'keyCode', { get: () => init.keyCode });
      if (init.isComposing != null) Object.defineProperty(e, 'isComposing', { get: () => init.isComposing });
      (el || at()).dispatchEvent(e);
    },
    comp(type, data = '') { at().dispatchEvent(new CompositionEvent(type, { bubbles: true, data })); },
    val(v, inputType = 'insertCompositionText') {
      const el = at();
      setVal(el, v);
      el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType, data: v, isComposing: inputType === 'insertCompositionText' }));
    },
    click(sel, detail = 1) { const el = document.querySelector(sel); el.dispatchEvent(new MouseEvent('click', { bubbles: true, detail })); },
    wait: (ms) => new Promise((r) => setTimeout(r, ms)),
    /** An input method composing 'letters' after 'base' (the field's text before it began), one update each 'gap' ms,
     *  in the field the caret is in. */
    async compose(base, letters, gap = 120) {
      W.comp('compositionstart');
      for (let k = 1; k <= letters.length; k++) {
        W.key({ key: letters[k - 1], keyCode: 229, isComposing: true }); W.val(base + letters.slice(0, k)); await W.wait(gap);
      }
    },
    /** The composition ended with the field at 'final', the three events in an engine's order: Chrome (the key, the
     *  input, then compositionend), WebKit (compositionend, the input, the key as keyCode 229 with isComposing false),
     *  WebKit with its key first, and WebKit with no input event at all (the field's text set under the page). */
    finish(order, key, final, data = '') {
      const k = (c) => W.key({ key, keyCode: 229, isComposing: c });
      const it = () => W.val(final, key === 'Escape' || !data ? 'deleteCompositionText' : order === 'Chrome' ? 'insertCompositionText' : 'insertFromComposition');
      if (order === 'Chrome') { k(true); it(); W.comp('compositionend', data); }
      else if (order === 'WebKit') { W.comp('compositionend', data); it(); k(false); }
      else if (order === 'WebKit, key first') { k(false); W.comp('compositionend', data); it(); }
      else { setVal(at(), final); W.comp('compositionend', data); k(false); }
    },
    /** The titles the list shows for what the search field shows now (the feed answered for that text). */
    expect() { return M.sessions.filter((r) => has(r, wordsOf(q().value), KEYS)).slice(0, 50).map((r) => r.title); },
    state() {
      const cur = [...document.querySelectorAll('.list .item[data-cur="true"]')]
        .map((x) => (x.classList.contains('nw') ? 'New session' : x.querySelector('.t1').textContent));
      const dd = document.querySelector('.dd'), t = ta();
      const fe = document.activeElement;
      return { cur, q: q().value, tab: document.querySelector('[aria-selected="true"]').dataset.tab, dd: !!dd,
        // the text area: its words, its height, where the caret is; its foot line as drawn
        task: t ? t.value : null, taH: t ? Math.round(t.getBoundingClientRect().height) : null,
        taScroll: t ? getComputedStyle(t).overflowY : null, focus: fe === t && t ? 'task' : fe === q() ? 'q' : fe?.tagName ?? null,
        find: document.querySelector('.find').classList.contains('on'),
        foot: t ? { ag: document.querySelector('.ft .c-ag .tx').textContent, pj: document.querySelector('.ft .c-pr .tx').textContent,
          hint: document.querySelector('.ft .hint').textContent, idle: document.querySelector('.ft .hint').classList.contains('idle'),
          enter: !!document.querySelector('.ft .hint svg') && getComputedStyle(document.querySelector('.ft .hint svg')).display !== 'none' } : null,
        sent: window.__launcher.sent.slice(), posts: M.posts.slice(),
        ddProj: [...document.querySelectorAll('.dd.pl .ddi')].map((b) => b.textContent),
        ddRow: dd ? (document.querySelector('.am.on')?.closest('.item')?.querySelector('.t1')?.textContent ?? null) : null,
        titles: [...document.querySelectorAll('.list .item.s .t1')].map((e) => e.textContent),
        starts: M.starts.slice(), closed: window.__launcher.sent.some((m) => m.do === 'close'),
        // the quiet line: its words, how many there are, the panel's height
        note: document.querySelector('.panel .note')?.textContent ?? null, notes: document.querySelectorAll('.note').length,
        panelH: Math.round(document.querySelector('.panel').getBoundingClientRect().height),
        ddLines: [...document.querySelectorAll('.dd .ddi')].map((b) => b.dataset.ag ?? '+'),
        ddCur: document.querySelector('.dd .ddi[aria-current="true"]')?.dataset.ag ?? null };
    },
  };
})();`;

const ses = (n, f = () => ({})) => Array.from({ length: n }, (_, i) => ({
  ref: `claude-code:s${i}`, agent: i % 2 ? 'codex' : 'claude-code', title: `Session ${i}`, project: 'p1', place: 'alpha', folder: '/w/alpha',
  at: new Date(Date.parse('2026-11-27T10:00:00Z') - i * 420000).toISOString(), reply: `Reply ${i}`, state: null, stopped: null, by_agent: false,
  reopens: true, ...f(i) }));
const AGENTS = ['claude-code', 'codex', 'cursor'].map((slug) => ({ slug, name: slug, reads: true, starts: true, receives: true, room: null, places: ['cli'], place: 'cli' }));
// the same, as a host that says which take a typed task (the first two)
const AGENTS_T = AGENTS.map((a) => ({ ...a, takes_message: a.slug !== 'cursor' }));

// ---------------------------------------------------------------- our own Chrome

const profile = mkdtempSync(join(tmpdir(), 'launcher-walk-'));
const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, '--no-first-run',
  '--no-default-browser-check', '--disable-extensions', '--disable-background-networking', '--disable-sync', 'about:blank'], { stdio: 'ignore' });
let ws, seq = 0;
const pending = new Map(), events = [];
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
    else if (msg.method) events.push(msg);
  };
  await send('Page.enable'); await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: 700, height: 760, deviceScaleFactor: 1, mobile: false });
} catch (e) { console.error(e.message); await done(2); }

const ev = async (expr) => {
  const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(`${expr}: ${r.exceptionDetails.exception?.description ?? r.exceptionDetails.text}`);
  return r.result.value;
};
const W = (code) => ev(`(async () => { const W = window.__W, M = window.__M; ${code} })()`);
let script = null;
async function load(init, query = 'lang=en&theme=light') {
  if (script) await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: script });
  script = (await send('Page.addScriptToEvaluateOnNewDocument', { source: `window.__MI = ${JSON.stringify(init)};\n${MOCK}` })).identifier;
  events.length = 0;
  await send('Page.navigate', { url: `${ORIGIN}/launcher.html?home=/w&${query}` });
  for (let i = 0; i < 200 && !(await ev('!!document.querySelector(".list .item.s, .list .item.p, .list .empty")').catch(() => false)); i++) await sleep(50);
  await sleep(200);
}
const point = (x, y) => send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y });

let failed = 0;
async function test(name, fn) {
  if (ONLY && !name.includes(ONLY)) return;
  try { const why = await fn(); if (why) { failed++; console.log(`FAIL  ${name}  ${typeof why === 'string' ? why : JSON.stringify(why)}`); } else console.log(`PASS  ${name}`); }
  catch (e) { failed++; console.log(`FAIL  ${name}  ${e.message}`); }
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// ---------------------------------------------------------------- an input method composing

// in the text area (where the caret is as the panel opens) and in the search field (the magnifier opens it)
for (const [where, open] of [['text area', ''], ['search', "W.click('.mg'); await new Promise((r) => setTimeout(r, 50));"]]) {
  for (const engine of ['Chrome', 'WebKit']) {
    // Chrome: keydown (isComposing) then compositionend. WebKit: compositionend, then keydown with isComposing false
    // and keyCode 229.
    const end = (key, data) => (engine === 'Chrome'
      ? `W.key({ key: '${key}', keyCode: 229, isComposing: true }); W.comp('compositionend', '${data}');`
      : `W.comp('compositionend', '${data}'); W.key({ key: '${key}', keyCode: 229, isComposing: false });`);
    const typing = `${open} W.comp('compositionstart'); W.key({ key: 'n', keyCode: 229, isComposing: true }); W.val('n');
      W.key({ key: 'i', keyCode: 229, isComposing: true }); W.val('ni');`;
    await test(`${engine}, ${where}: Enter confirming a candidate opens nothing, starts nothing, sends nothing`, async () => {
      await load({ sessions: ses(20, (i) => (i === 3 ? { title: '你好' } : {})), agents: AGENTS_T });
      const s = await W(`${typing} await new Promise((r) => setTimeout(r, 150));
        ${end('Enter', '你')} W.val('你', 'insertFromComposition'); await new Promise((r) => setTimeout(r, 300)); return W.state();`);
      const got = where === 'search' ? s.q : s.task;
      return s.starts.length || s.dd || s.closed || got !== '你' ? s : null;
    });
    await test(`${engine}, ${where}: arrows picking candidates move neither the row cursor nor the tab`, async () => {
      await load({ sessions: ses(20, (i) => ({ title: `Session ${i} on the mini` })), agents: AGENTS_T });
      const s = await W(`${typing} await new Promise((r) => setTimeout(r, 300)); const a = W.state();
        for (const k of ['ArrowDown', 'ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight', 'Tab']) W.key({ key: k, keyCode: 229, isComposing: true });
        await new Promise((r) => setTimeout(r, 100)); return { a, b: W.state() };`);
      return same(s.a.cur, s.b.cur) && s.b.tab === 's' && !s.b.dd ? null : s;
    });
    await test(`${engine}, ${where}: Escape cancelling the composition keeps the panel open`, async () => {
      await load({ sessions: ses(20), agents: AGENTS_T });
      const s = await W(`${typing} ${end('Escape', '')} W.val('', 'deleteCompositionText'); await new Promise((r) => setTimeout(r, 100)); return W.state();`);
      return s.closed ? s : null;
    });
  }
}

// ---------------------------------------------------------------- the list while an input method composes
// The list never reacts to letters still being composed in the search field (pinyin: "dingdan" finds nothing, the panel
// would shrink under the candidate window); it stays the list for the text before the composition began, and once the
// composition ends, however it ends and in whichever engine's order, it is the list for what the field shows. The
// Enter that confirms a candidate acts on no row.

const ZH = () => ses(30, (i) => ({ title: [`gamma 订单 ${i}`, `gamma ${i}`, `订单 ${i}`, `Session ${i}`][i % 4] }));
const ORDERS = ['Chrome', 'WebKit', 'WebKit, key first', 'WebKit, no input event'];
const FIND = `W.click('.mg'); await W.wait(80);`;
/** Before the composition, while it composes, after it: the field's text and whether the list is the one for it. */
const ime = (before, during, after) => `
  ${FIND} ${before}
  await W.wait(300); const a = W.state(), c0 = M.calls.length;
  ${during}
  await W.wait(300); const b = W.state();
  ${after}
  await W.wait(400); const c = W.state();
  return { a: a.titles, b: b.titles, bq: b.q, c: c.titles, cq: c.q, want: W.expect(), find: c.find, closed: c.closed,
    starts: c.starts.length, dd: c.dd, calls: M.calls.slice(c0) };`;
const imeOk = (s, { bq, cq, calls }) => same(s.b, s.a) && s.bq === bq && s.cq === cq && same(s.c, s.want) && s.c.length > 0
  && !s.closed && !s.starts && !s.dd && (calls == null || same(s.calls, calls));

for (const order of ORDERS) {
  await test(`${order}: a composition confirmed: the list holds while composing, then is the list for the candidate; Enter starts nothing`, async () => {
    await load({ sessions: ZH(), agents: AGENTS });
    const s = await W(ime('', `await W.compose('', 'dingdan');`, `W.finish('${order}', 'Enter', '订单', '订单');`));
    return imeOk(s, { bq: 'dingdan', cq: '订单', calls: ['订单'] }) ? null : s;
  });
  await test(`${order}: a composition cancelled with Escape: the field and the list are what they were`, async () => {
    await load({ sessions: ZH(), agents: AGENTS });
    const s = await W(ime(`W.val('gamma ', 'insertText');`, `await W.compose('gamma ', 'ding');`, `W.finish('${order}', 'Escape', 'gamma ');`));
    return imeOk(s, { bq: 'gamma ding', cq: 'gamma ', calls: [] }) ? null : s;
  });
  await test(`${order}: English typed before and after a composition: the list is for the whole field`, async () => {
    await load({ sessions: ZH(), agents: AGENTS });
    const s = await W(ime(`W.val('gamma', 'insertText'); await W.wait(200); W.val('gamma ', 'insertText');`,
      `await W.compose('gamma ', 'dingdan');`,
      `W.finish('${order}', 'Enter', 'gamma 订单', '订单'); await W.wait(200); W.val('gamma 订单 1', 'insertText');`));
    return imeOk(s, { bq: 'gamma dingdan', cq: 'gamma 订单 1' }) && s.calls.every((q) => !/din/.test(q)) ? null : s;
  });
  await test(`${order}: everything deleted while composing: the list is the one before it began`, async () => {
    await load({ sessions: ZH(), agents: AGENTS });
    const s = await W(ime('', `await W.compose('', 'din'); for (const v of ['di', 'd']) { W.val(v); await W.wait(120); }`,
      `W.finish('${order}', 'Backspace', '');`));
    return imeOk(s, { bq: 'd', cq: '', calls: [] }) ? null : s;
  });
}
await test('a composition that never says it ended is over at the next ordinary edit: the list is for the field', async () => {
  await load({ sessions: ZH(), agents: AGENTS });
  const s = await W(ime('', `await W.compose('', 'ding');`, `W.val('gamma', 'insertText');`));
  return imeOk(s, { bq: 'ding', cq: 'gamma' }) ? null : s;
});
for (const late of ['no compositionend at all', 'compositionend after it closed']) {
  await test(`a composition ended by the panel closing (${late}): opened again, the search is empty and the list whole`, async () => {
    await load({ sessions: ZH(), agents: AGENTS });
    const s = await W(`${FIND} await W.wait(300); const a = W.state().titles; await W.compose('', 'ni'); await W.wait(300); const b = W.state();
      window.orbitPanel.closed(); ${late === 'no compositionend at all' ? '' : `W.finish('WebKit', 'Enter', '你', '你');`}
      await W.wait(200); window.orbitPanel.opened(); await W.wait(400); const c = W.state(), want = W.expect();
      ${FIND} W.val('gamma', 'insertText'); await W.wait(400); const d = W.state();
      return { a, b: b.titles, bq: b.q, c: c.titles, cq: c.q, want, find: c.find, d: d.titles, dwant: W.expect(), starts: d.starts.length };`);
    return same(s.b, s.a) && s.bq === 'ni' && s.cq === '' && same(s.c, s.want) && s.c.length === 30 && !s.find
      && same(s.d, s.dwant) && s.d.length > 0 && !s.starts ? null : s;
  });
}

// ---------------------------------------------------------------- the text area while an input method composes
// The Enter that confirms a candidate never sends the task and never continues a row, in every engine's order, with
// or without words already typed; letters still being composed are no words typed (the hint, the foot line's agent).

const ZH_T = { sessions: ses(20), agents: AGENTS_T.map((a) => ({ ...a, name: { 'claude-code': 'Claude Code', codex: 'Codex', cursor: 'Cursor' }[a.slug] })),
  projects: [{ id: 'p1', name: 'alpha', folder: '/w/alpha', parent: null, agents: ['codex'], at: '2026-11-27T09:00:00Z' }] };
for (const order of ORDERS) {
  for (const base of ['', '修一下 ']) {
    await test(`${order}, text area${base ? ' after words' : ''}: Enter confirming a candidate sends nothing and continues no row; the next Enter sends`, async () => {
      await load(ZH_T, 'lang=zh&theme=light');
      const s = await W(`${base ? `W.val('${base}', 'insertText'); await W.wait(50);` : ''} const a = W.state();
        await W.compose('${base}', 'nihao'); const b = W.state();
        W.finish('${order}', 'Enter', '${base}你好', '你好'); await W.wait(300); const c = W.state();
        W.key({ key: 'Enter', keyCode: 13 }); await W.wait(300); const d = W.state();
        return { a: [a.cur, a.foot.hint], b: [b.task, b.foot.hint], c: { task: c.task, posts: c.posts.length, closed: c.closed, cur: c.cur, dd: c.dd },
          d: { posts: d.posts.map((p) => [p.url, p.body.message, p.body.session]), closed: d.closed } };`);
      const hint0 = base ? '发送' : '新会话';
      return same(s.a[1], hint0) && s.b[0] === `${base}nihao` && s.b[1] === hint0
        && s.c.task === `${base}你好` && s.c.posts === 0 && !s.c.closed && !s.c.dd && same(s.c.cur, ['New session'])
        && same(s.d.posts, [['/api/plugin/launcher/new', `${base}你好`, null]]) && s.d.closed ? null : s;
    });
  }
  await test(`${order}, text area with a session row selected: Enter confirming a candidate continues nothing`, async () => {
    await load(ZH_T, 'lang=zh&theme=light');
    const s = await W(`W.val('修 ', 'insertText'); await W.wait(50); W.key({ key: 'ArrowDown', keyCode: 40 }); await W.wait(50);
      const a = W.state().cur; await W.compose('修 ', 'ni'); W.finish('${order}', 'Enter', '修 你', '你'); await W.wait(300);
      return { a, ...W.state() };`);
    return same(s.a, ['Session 0']) && s.posts.length === 0 && !s.closed && s.task === '修 你' ? null
      : { a: s.a, posts: s.posts, closed: s.closed, task: s.task, cur: s.cur };
  });
}
await test('text area: an agent that cannot take words, chosen, stays in the foot line while pinyin is composed, and gives way once it is confirmed', async () => {
  await load(ZH_T, 'lang=zh&theme=light');
  const s = await W(`W.click('.ft [data-c="ag"]'); await W.wait(250); W.click('.dd .ddi[data-ag="cursor"]'); await W.wait(200);
    const a = W.state().foot.ag; await W.compose('', 'nihao'); const b = W.state().foot.ag;
    W.finish('WebKit', 'Escape', ''); await W.wait(200); const c = W.state().foot.ag;
    await W.compose('', 'nihao'); W.finish('Chrome', 'Enter', '你好', '你好'); await W.wait(200); const d = W.state();
    return { a, b, c, d: d.foot.ag, posts: d.posts.length };`);
  return s.a === 'Cursor' && s.b === 'Cursor' && s.c === 'Cursor' && s.d === 'Claude Code' && !s.posts ? null : s;
});

// ---------------------------------------------------------------- the list read again under the person

await test('the cursor stays on the session the arrow keys put it on when the list is read again with a new one on top', async () => {
  const S = ses(40);
  await load({ sessions: S.slice(1), agents: AGENTS, complete: false });
  const s = await W(`for (let k = 0; k < 3; k++) { W.key({ key: 'ArrowDown' }); await new Promise((r) => setTimeout(r, 0)); } const a = W.state().cur;
    M.sessions.unshift(${JSON.stringify(S[0])}); await new Promise((r) => setTimeout(r, 2000));
    const b = W.state().cur; W.key({ key: 'Enter' }); await new Promise((r) => setTimeout(r, 200)); return { a, b, started: M.starts[0]?.session };`);
  return same(s.a, s.b) && s.started === 'claude-code:s4' ? null : s;
});
await test('the cursor the panel put on the newest row moves to the new newest one', async () => {
  const S = ses(40);
  await load({ sessions: S.slice(1), agents: AGENTS, complete: false });
  const s = await W(`M.sessions.unshift(${JSON.stringify(S[0])}); await new Promise((r) => setTimeout(r, 2000)); return W.state().cur;`);
  return same(s, ['Session 0']) ? null : s;
});
await test('the pointer\'s row stays selected when the list is read again under the resting pointer', async () => {
  const S = ses(40);
  await load({ sessions: S.slice(1), agents: AGENTS, complete: false });
  const r = await ev(`(() => { const b = document.querySelector('.item[data-i="2"]').getBoundingClientRect(); return [b.left + 200, b.top + b.height / 2]; })()`);
  await point(r[0], r[1] - 20); await point(r[0], r[1]); await sleep(100);
  const s = await W(`const a = W.state().cur; M.sessions.unshift(${JSON.stringify(S[0])}); await new Promise((r) => setTimeout(r, 2000)); return { a, b: W.state().cur };`);
  return same(s.a, ['Session 3']) && same(s.b, s.a) ? null : s;
});
await test('an open picker stays at the row of the session it continues, and continues that one', async () => {
  const S = ses(40);
  await load({ sessions: S.slice(1), agents: AGENTS, complete: false });
  const s = await W(`W.click('.item[data-i="2"] .am'); await new Promise((r) => setTimeout(r, 200)); const a = W.state().ddRow;
    M.sessions.unshift(${JSON.stringify(S[0])}); await new Promise((r) => setTimeout(r, 2000)); const b = W.state().ddRow;
    W.key({ key: 'Enter' }); await new Promise((r) => setTimeout(r, 200)); return { a, b, started: M.starts[0]?.session };`);
  return s.a === 'Session 3' && s.b === 'Session 3' && s.started === 'claude-code:s3' ? null : s;
});
await test('a page read after a session moved to the top shows no session twice', async () => {
  await load({ sessions: ses(120), agents: AGENTS });
  const s = await W(`const [x] = M.sessions.splice(80, 1); x.title = 'moved'; M.sessions.unshift(x);
    const l = document.querySelector('.list'); l.scrollTop = l.scrollHeight; await new Promise((r) => setTimeout(r, 500));
    const t = W.state().titles; return t.filter((v, i) => t.indexOf(v) !== i);`);
  return s.length ? s : null;
});
await test('an older, slower answer to the words typed does not replace the newer one', async () => {
  await load({ sessions: ses(60, (i) => ({ title: i % 3 ? `alpha beta ${i}` : `alpha gamma ${i}` })), agents: AGENTS });
  // (in the search field: the magnifier opens it)
  const s = await W(`W.click('.mg'); M.delayFn = (c) => (c.q === 'alpha' ? 800 : 30); W.val('alpha', 'insertText'); await new Promise((r) => setTimeout(r, 100));
    W.val('alpha gamma', 'insertText'); await new Promise((r) => setTimeout(r, 1200)); return W.state().titles;`);
  return s.length && s.every((t) => t.includes('gamma')) ? null : s.slice(0, 4);
});

// ---------------------------------------------------------------- one start per intent, while the host takes its time

await test('Enter twice on a session while the host starts it starts it once', async () => {
  await load({ sessions: ses(10), agents: AGENTS, postDelay: 400 });
  const s = await W(`W.key({ key: 'Enter' }); await new Promise((r) => setTimeout(r, 80)); W.key({ key: 'Enter' });
    await new Promise((r) => setTimeout(r, 800)); return M.starts;`);
  return s.length === 1 ? null : s;
});
await test('a double click on a session row starts it once', async () => {
  await load({ sessions: ses(10), agents: AGENTS, postDelay: 400 });
  const s = await W(`W.click('.item[data-i="2"] .t1'); W.click('.item[data-i="2"] .t1'); await new Promise((r) => setTimeout(r, 800)); return M.starts;`);
  return s.length === 1 ? null : s;
});
await test('Enter twice on a picker line starts one session, and the next open starts again', async () => {
  await load({ sessions: ses(10), agents: AGENTS, postDelay: 400 });
  const s = await W(`W.key({ key: 'ArrowUp' }); await new Promise((r) => setTimeout(r, 0)); W.key({ key: 'Enter' }); await new Promise((r) => setTimeout(r, 150));
    W.key({ key: 'Enter' }); await new Promise((r) => setTimeout(r, 80)); W.key({ key: 'Enter' }); await new Promise((r) => setTimeout(r, 800));
    const once = M.starts.length; window.orbitPanel.closed(); window.orbitPanel.opened(); await new Promise((r) => setTimeout(r, 300));
    W.key({ key: 'Enter' }); await new Promise((r) => setTimeout(r, 800)); return [once, M.starts.length];`);
  return same(s, [1, 2]) ? null : s;
});

// ---------------------------------------------------------------- a key pressed right after typing in the search
// For the 60 to 100 ms between typing and the answer, the old list is on screen: Enter, Tab (and → on a picker line
// reached that way) wait for the answer to the words in the field and act on its first row; the field changing again
// drops them; a click acts on what is on screen; with nothing typed Enter acts at once.

const GAMMA = () => ses(20, (i) => ({ title: i % 3 === 2 ? `gamma ${i}` : `Session ${i}` }));
const SLOW = 'M.delayFn = (c) => (c.q ? 150 : 0);';
await test('Enter right after typing continues the first row of the answer, not the highlighted row of the list before', async () => {
  await load({ sessions: GAMMA(), agents: AGENTS });
  const s = await W(`${FIND} ${SLOW} W.val('gamma', 'insertText'); W.key({ key: 'Enter' }); const early = M.starts.length;
    await W.wait(600); return { early, started: M.starts.map((x) => x.session), closed: W.state().closed };`);
  return s.early === 0 && same(s.started, ['claude-code:s2']) && s.closed ? null : s;
});
await test('Tab right after typing opens the picker at the first row of the answer', async () => {
  await load({ sessions: GAMMA(), agents: AGENTS });
  const s = await W(`${FIND} ${SLOW} W.val('gamma', 'insertText'); W.key({ key: 'Tab' }); await W.wait(600); return W.state();`);
  return s.dd && s.ddRow === 'gamma 2' && !s.starts.length ? null : { dd: s.dd, ddRow: s.ddRow, starts: s.starts };
});
await test('Enter then → right after typing in Projects opens the answer\'s first project at its agent\'s other place', async () => {
  const two = AGENTS.map((a) => (a.slug === 'codex' ? { ...a, places: ['cli', 'app'], place: 'cli', app: { name: 'App', opens: 'folder', sessions: true } } : a));
  await load({ sessions: ses(5), agents: two, projects: Array.from({ length: 12 }, (_, i) => ({ id: `p${i}`, name: i % 4 === 3 ? `omega ${i}` : `project ${i}`,
    folder: `/w/p${i}`, parent: null, agents: ['codex'], at: '2026-11-27T09:00:00Z' })) }, 'lang=en&theme=light&tab=projects');
  const s = await W(`${SLOW} W.val('omega', 'insertText'); W.key({ key: 'Enter' }); W.key({ key: 'ArrowRight' }); await W.wait(600); return M.posts;`);
  return s.length === 1 && s[0].url === '/api/plugin/projects/p3/start' && s[0].body.agent === 'codex' && s[0].body.place === 'app' ? null : s;
});
for (const how of ['more words typed', 'Escape']) {
  await test(`Enter right after typing is dropped when the field changes before the answer (${how})`, async () => {
    await load({ sessions: GAMMA(), agents: AGENTS });
    const s = await W(`${FIND} ${SLOW} W.val('gamma', 'insertText'); W.key({ key: 'Enter' }); await W.wait(40);
      ${how === 'Escape' ? "W.key({ key: 'Escape' });" : "W.val('gamma 1', 'insertText');"} await W.wait(700); return W.state();`);
    return !s.starts.length && !s.closed && !s.dd ? null : { starts: s.starts, closed: s.closed, dd: s.dd, q: s.q };
  });
}
await test('a click right after typing acts on the row on screen', async () => {
  await load({ sessions: GAMMA(), agents: AGENTS });
  const s = await W(`${FIND} ${SLOW} W.val('gamma', 'insertText'); W.click('.item[data-i="1"] .t1'); await W.wait(600); return M.starts.map((x) => x.session);`);
  return same(s, ['claude-code:s1']) ? null : s;
});
await test('Enter with nothing typed acts at once on the row on screen while the list is read again', async () => {
  await load({ sessions: GAMMA(), agents: AGENTS });
  const s = await W(`M.delayFn = () => 300; window.orbitPanel.closed(); window.orbitPanel.opened(); await W.wait(30);
    W.key({ key: 'Enter' }); await W.wait(30); return M.starts.map((x) => x.session);`);
  return same(s, ['claude-code:s0']) ? null : s;
});
await test('the text area\'s words are no search: Enter right after typing them sends them at once', async () => {
  await load({ sessions: GAMMA(), agents: AGENTS_T });
  const s = await W(`${SLOW} W.val('gamma', 'insertText'); W.key({ key: 'Enter' }); await W.wait(50); return M.posts.map((p) => p.body.message);`);
  return same(s, ['gamma']) ? null : s;
});

// ---------------------------------------------------------------- a double click on what opens a picker
// Its first click opens the picker; its second does nothing (it used to close it at once). A single click on what
// opened it still closes it. The second click of a double click on Send or on a picker line starts nothing more.

const mouse = async (x, y, clickCount) => {
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', buttons: 1, clickCount });
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', buttons: 0, clickCount });
};
const SIX = Array.from({ length: 6 }, (_, i) => ({ id: `p${i}`, name: `project ${i}`, folder: `/w/p${i}`, parent: null, agents: ['codex'], at: '2026-11-27T09:00:00Z' }));
for (const [what, tab, sel] of [['the text area\'s agent', 'sessions', '.ft [data-c="ag"]'], ['the text area\'s project', 'sessions', '.ft [data-c="pj"]'],
  ['a project row', 'projects', '.item.p[data-i="1"] .t1'], ['a session\'s agent tile', 'sessions', '.item.s[data-i="1"] .am']]) {
  for (const how of ['mouse', 'dispatched']) {
    await test(`a double click on ${what} (${how}) leaves its picker open; a click on it then closes it`, async () => {
      await load({ sessions: ses(10), agents: AGENTS, projects: SIX }, `lang=en&theme=light&tab=${tab}`);
      let a, b;
      if (how === 'mouse') {
        const [x, y] = await ev(`(() => { const r = document.querySelector('${sel}').getBoundingClientRect(); return [r.left + Math.min(20, r.width / 2), r.top + r.height / 2]; })()`);
        await mouse(x, y, 1); await mouse(x, y, 2); await sleep(300); a = await W('return W.state().dd;');
        await sleep(400); await mouse(x, y, 1); await sleep(300); b = await W('return W.state().dd;');
      } else {
        a = await W(`W.click('${sel}', 1); await W.wait(80); W.click('${sel}', 2); await W.wait(300); return W.state().dd;`);
        b = await W(`W.click('${sel}', 1); await W.wait(300); return W.state().dd;`);
      }
      return a === true && b === false ? null : { afterDouble: a, afterClick: b };
    });
  }
}
await test('a double click on Send sends the task once', async () => {
  await load({ sessions: ses(10), agents: AGENTS_T, postDelay: 400 });
  const s = await W(`W.val('add tests', 'insertText'); await W.wait(50); W.click('.ft .hint', 1); W.click('.ft .hint', 2); await W.wait(800); return M.posts.length;`);
  return s === 1 ? null : s;
});
await test('a double click on "New session here" in Continue in leaves the new session\'s picker open, nothing started', async () => {
  await load({ sessions: ses(10), agents: AGENTS });
  const s = await W(`W.click('.item.s[data-i="1"] .am'); await W.wait(250); const a = W.state().ddLines;
    W.click('.dd .ddi.nw', 1); await W.wait(60); const el = document.querySelector('.dd .ddi[aria-current="true"]') ?? document.querySelector('.dd .ddi');
    el.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 2 })); await W.wait(300); return { a, ...W.state() };`);
  return s.a.includes('+') && s.dd && !s.ddLines.includes('+') && !s.starts.length ? null : { a: s.a, dd: s.dd, lines: s.ddLines, starts: s.starts };
});

// ---------------------------------------------------------------- ⌘N from another tab

for (const tab of ['artifacts', 'projects', 'sessions']) {
  await test(`⌘N from a scrolled ${tab} list selects the text area with the caret in it, the list at its top`, async () => {
    const many = (n, f) => Array.from({ length: n }, (_, i) => f(i));
    await load({ sessions: ses(60), agents: AGENTS,
      artifacts: many(40, (i) => ({ path: `/w/alpha/d${i}.md`, name: `d${i}.md`, kind: 'md', project: 'p1', place: 'alpha', folder: '/w/alpha', at: '2026-11-27T09:00:00Z', agents: ['codex'], sessions: 1, session: 'codex:1', exists: true })),
      projects: many(40, (i) => ({ id: `p${i}`, name: `project ${i}`, folder: `/w/p${i}`, parent: null, agents: ['codex'], at: '2026-11-27T09:00:00Z' })) },
    `lang=en&theme=light&tab=${tab}`);
    const s = await W(`document.querySelector('.list').scrollTop = 600; await new Promise((r) => setTimeout(r, 200));
      W.key({ key: 'n', metaKey: true }); await new Promise((r) => setTimeout(r, 400));
      return { ...W.state(), top: document.querySelector('.list').scrollTop };`);
    return !s.dd && s.tab === 's' && same(s.cur, ['New session']) && s.focus === 'task' && s.top === 0 ? null
      : { dd: s.dd, tab: s.tab, cur: s.cur, focus: s.focus, top: s.top };
  });
}

// ---------------------------------------------------------------- a host that is gone, or answers 500, and comes back

for (const how of ['gone', '500']) {
  await test(`host ${how} as the page loads: the list and the agents come back by themselves, Enter continues`, async () => {
    await load({ sessions: ses(20), agents: AGENTS, ...(how === 'gone' ? { gone: true } : { status: 500 }) });
    const s = await W(`await new Promise((r) => setTimeout(r, 300)); M.gone = false; M.status = 0; await new Promise((r) => setTimeout(r, 2500));
      W.key({ key: 'Enter' }); await new Promise((r) => setTimeout(r, 200)); return { rows: W.state().titles.length, started: M.starts[0]?.session, dd: W.state().dd };`);
    return s.rows === 20 && s.started === 'claude-code:s0' ? null : s;
  });
  await test(`host ${how} as the panel opens again: the list catches up while it is open`, async () => {
    await load({ sessions: ses(20), agents: AGENTS });
    const s = await W(`${how === 'gone' ? 'M.gone = true' : 'M.status = 500'}; M.sessions.unshift({ ...M.sessions[0], ref: 'claude-code:new', title: 'Newest' });
      window.orbitPanel.closed(); window.orbitPanel.opened(); await new Promise((r) => setTimeout(r, 400));
      M.gone = false; M.status = 0; await new Promise((r) => setTimeout(r, 2500)); return W.state().titles[0];`);
    return s === 'Newest' ? null : s;
  });
}

// ---------------------------------------------------------------- the closed panel asks the host nothing

await test('while the index fills, the closed panel reads nothing; opened, it reads again and keeps filling', async () => {
  await load({ sessions: ses(20), agents: AGENTS, complete: false });
  const s = await W(`await W.wait(2000); const open1 = M.calls.length; window.orbitPanel.closed(); await W.wait(200); const c0 = M.calls.length;
    await W.wait(4000); const c1 = M.calls.length; window.orbitPanel.opened(); await W.wait(3300);
    return { whileOpen: open1, whileClosed: c1 - c0, afterOpen: M.calls.length - c1 };`);
  return s.whileOpen >= 2 && s.whileClosed === 0 && s.afterOpen >= 3 ? null : s;
});
await test('with the host gone, the closed panel reads nothing; opened, it catches up once the host is back', async () => {
  await load({ sessions: ses(20), agents: AGENTS });
  const s = await W(`M.gone = true; window.orbitPanel.closed(); window.orbitPanel.opened(); await W.wait(2000); const open1 = M.calls.length;
    window.orbitPanel.closed(); await W.wait(200); const c0 = M.calls.length; const r0 = M.agentReads.length; await W.wait(4000);
    const c1 = M.calls.length, r1 = M.agentReads.length;
    M.sessions.unshift({ ...M.sessions[0], ref: 'claude-code:new', title: 'Newest' }); window.orbitPanel.opened(); await W.wait(400);
    M.gone = false; await W.wait(2500); return { open1, whileClosed: c1 - c0, agentsClosed: r1 - r0, top: W.state().titles[0] };`);
  return s.open1 >= 2 && s.whileClosed === 0 && s.agentsClosed === 0 && s.top === 'Newest' ? null : s;
});

// ---------------------------------------------------------------- the one quiet line (2026-11-27)

const NAMED = AGENTS.map((a) => ({ ...a, name: { 'claude-code': 'Claude Code', codex: 'Codex', cursor: 'Cursor' }[a.slug] }));
const NOT_HERE = { status: 409, body: { detail: 'Claude Code is not installed on this computer', kind: 'not_installed' } };
const wait = (ms) => `await new Promise((r) => setTimeout(r, ${ms}));`;

await test('a refused start keeps the panel open and says why in one line, in the page\'s own words', async () => {
  await load({ sessions: ses(20), agents: NAMED, refuse: NOT_HERE });
  const s = await W(`W.key({ key: 'Enter' }); ${wait(300)} return W.state();`);
  return s.starts.length === 1 && !s.closed && s.note === 'Claude Code is not installed' && s.notes === 1 ? null : s;
});
await test('the refusal\'s line stays with no timer, and goes on the next key', async () => {
  await load({ sessions: ses(20), agents: NAMED, refuse: NOT_HERE });
  const s = await W(`W.key({ key: 'Enter' }); ${wait(3000)} const a = W.state().note; W.key({ key: 'ArrowDown' }); ${wait(100)}
    return { a, b: W.state().note };`);
  return s.a === 'Claude Code is not installed' && s.b === null ? null : s;
});
await test('the refusal\'s line goes on a tab change and on the panel opening again', async () => {
  await load({ sessions: ses(20), agents: NAMED, refuse: NOT_HERE });
  const s = await W(`W.key({ key: 'Enter' }); ${wait(300)} const a = W.state().note; W.click('[data-tab="a"]'); ${wait(100)} const b = W.state().note;
    W.click('[data-tab="s"]'); ${wait(300)} W.key({ key: 'Enter' }); ${wait(300)} const c = W.state().note;
    window.orbitPanel.closed(); window.orbitPanel.opened(); ${wait(300)} return { a, b, c, d: W.state().note };`);
  return s.a && s.b === null && s.c && s.d === null ? null : s;
});
await test('a second refusal replaces the first: one line, never two', async () => {
  await load({ sessions: ses(20), agents: NAMED, refuse: NOT_HERE });
  const s = await W(`W.key({ key: 'Enter' }); ${wait(300)}
    M.refuse = { status: 500, body: { detail: 'Terminal did not open', kind: 'terminal_failed' } };
    W.key({ key: 'Enter' }); ${wait(300)} return W.state();`);
  return s.notes === 1 && s.note === 'The terminal did not open' && !s.closed ? null : s;
});
await test('a refusal of a kind the page has no words for, or of none, gets the plain line, never the host\'s words', async () => {
  await load({ sessions: ses(20), agents: NAMED, refuse: { status: 500, body: { detail: 'internal error' } } });
  const s = await W(`W.key({ key: 'Enter' }); ${wait(300)} const a = W.state().note;
    M.refuse = { status: 409, body: { detail: 'something new', kind: 'not_yet_known' } }; W.key({ key: 'Enter' }); ${wait(300)}
    return { a, b: W.state().note };`);
  return s.a === 'Could not open' && s.b === 'Could not open' ? null : s;
});
await test('in Chinese, the agent\'s name from the page\'s own list', async () => {
  await load({ sessions: ses(20), agents: NAMED, refuse: NOT_HERE }, 'lang=zh&theme=dark');
  const s = await W(`W.key({ key: 'Enter' }); ${wait(300)} return W.state();`);
  return s.note === '未安装 Claude Code' ? null : s;
});
await test('a refusal from a picker line: the picker closes, the panel stays open, the line names that agent', async () => {
  await load({ sessions: ses(20), agents: NAMED, refuse: { status: 409, body: { detail: 'x', kind: 'not_installed' } } });
  const s = await W(`W.key({ key: 'Tab' }); ${wait(200)} W.key({ key: 'ArrowDown' }); ${wait(50)} const on = W.state().ddCur;
    W.key({ key: 'Enter' }); ${wait(300)} return { on, ...W.state() };`);
  return s.on === 'codex' && s.starts[0]?.agent === 'codex' && !s.dd && !s.closed && s.note === 'Codex is not installed' ? null : s;
});
await test('after a refusal the agents are read again (one the host cannot start is no longer offered)', async () => {
  await load({ sessions: ses(20), agents: NAMED, refuse: NOT_HERE });
  const s = await W(`const a = M.agentReads.length; M.agents = M.agents.filter((x) => x.slug !== 'claude-code');
    W.key({ key: 'Enter' }); ${wait(300)} W.key({ key: 'Tab' }); ${wait(200)} return { a, reads: M.agentReads.slice(a), lines: W.state().ddLines };`);
  return s.reads.length >= 1 && !s.lines.includes('claude-code') ? null : s;
});
await test('while the host does not answer: "Orbit is starting again…"; it goes by itself once the host answers', async () => {
  await load({ sessions: ses(20), agents: NAMED });
  const s = await W(`M.gone = true; window.orbitPanel.closed(); window.orbitPanel.opened(); ${wait(400)} const a = W.state();
    M.gone = false; ${wait(2000)} return { a: a.note, n: a.notes, b: W.state().note };`);
  return s.a === 'Orbit is starting again…' && s.n === 1 && s.b === null ? null : s;
});
await test('the host away as the page loads: the line, then none once it answers', async () => {
  await load({ sessions: ses(20), agents: NAMED, gone: true });
  const s = await W(`${wait(300)} const a = W.state().note; M.gone = false; ${wait(2000)} return { a, b: W.state().note, rows: W.state().titles.length };`);
  return s.a === 'Orbit is starting again…' && s.b === null && s.rows === 20 ? null : s;
});
await test('a host that answers with an error is not "starting again"', async () => {
  await load({ sessions: ses(20), agents: NAMED });
  const s = await W(`M.status = 500; window.orbitPanel.closed(); window.orbitPanel.opened(); ${wait(400)} const a = W.state().note; M.status = 0;
    return a;`);
  return s === null ? null : s;
});
await test('a start the host does not answer at all: the host away, not a refusal', async () => {
  await load({ sessions: ses(20), agents: NAMED });
  const s = await W(`M.gone = true; W.key({ key: 'Enter' }); ${wait(300)} const a = W.state(); M.gone = false; ${wait(2000)}
    return { a: a.note, closed: a.closed, b: W.state().note };`);
  return s.a === 'Orbit is starting again…' && !s.closed && s.b === null ? null : s;
});
await test('the line at the list\'s cap leaves the panel as tall as it was; with no session it adds one line', async () => {
  await load({ sessions: ses(20), agents: NAMED, refuse: NOT_HERE });
  const s = await W(`const a = W.state().panelH; W.key({ key: 'Enter' }); ${wait(300)} return { a, b: W.state().panelH, note: W.state().note };`);
  await load({ sessions: [], agents: NAMED, refuse: NOT_HERE });
  const z = await W(`const a = W.state().panelH; W.key({ key: 'Enter' }); ${wait(200)} W.key({ key: 'Enter' }); ${wait(300)}
    return { a, b: W.state().panelH, note: W.state().note };`);
  return s.note && s.a === s.b && z.note && z.b === z.a + 24 ? null : { s, z };
});

// ---------------------------------------------------------------- the agents true when the panel opens (2026-11-27)

await test('opening reads the agents at once, then the host\'s fresh look; nothing more while open or closed', async () => {
  await load({ sessions: ses(20), agents: NAMED });
  const s = await W(`const a = M.agentReads.slice(); ${wait(3000)} const b = M.agentReads.length;
    window.orbitPanel.closed(); ${wait(3000)} const c = M.agentReads.length; window.orbitPanel.opened(); ${wait(300)}
    return { a, b, c, d: M.agentReads.slice(c) };`);
  return same(s.a, ['plain', 'fresh']) && s.b === 2 && s.c === 2 && same(s.d, ['plain', 'fresh']) ? null : s;
});
await test('an agent the fresh look finds appears in the open picker in place; the cursor stays on its line', async () => {
  const two = NAMED.slice(0, 2);
  await load({ sessions: ses(20), agents: two });
  const s = await W(`M.agentsFresh = ${JSON.stringify([NAMED[2], ...two])}; M.freshDelay = 800; window.orbitPanel.closed(); window.orbitPanel.opened(); ${wait(150)} W.key({ key: 'Tab' }); ${wait(100)}
    const a = W.state(); ${wait(1200)} return { a: [a.ddLines, a.ddCur], b: [W.state().ddLines, W.state().ddCur], starts: M.starts.length };`);
  return !s.a[0].includes('cursor') && s.b[0].includes('cursor') && s.a[1] === 'claude-code' && s.b[1] === 'claude-code' && !s.starts
    ? null : s;
});
await test('the agent the picker\'s cursor is on goes in the fresh look: on no line, and Enter starts nothing', async () => {
  await load({ sessions: ses(20), agents: NAMED });
  const s = await W(`M.agentsFresh = ${JSON.stringify(NAMED.filter((a) => a.slug !== 'codex'))}; M.freshDelay = 800; window.orbitPanel.closed(); window.orbitPanel.opened(); ${wait(150)} W.key({ key: 'Tab' }); ${wait(100)}
    W.key({ key: 'ArrowDown' }); ${wait(50)} const a = W.state().ddCur; ${wait(1200)} const b = W.state();
    W.key({ key: 'Enter' }); ${wait(300)} return { a, lines: b.ddLines, b: b.ddCur, starts: M.starts.length, dd: W.state().dd };`);
  return s.a === 'codex' && !s.lines.includes('codex') && s.b === null && s.starts === 0 && s.dd ? null : s;
});

// ---------------------------------------------------------------- an agent's status in the picker (option A, 2026-11-27)

const H3 = new Date(Date.parse('2026-11-27T10:00:00Z') - 3 * 3600_000).toISOString();
const BACK = new Date(Date.parse('2026-11-27T10:00:00Z') + 2 * 3600_000).toISOString();
const OUT = { windows: [{ kind: 'five_hour', used_pct: 100, left_pct: 0, resets_at: BACK, reset_passed: false, observed_at: H3 }],
  left_pct: 0, out: true, back_at: BACK, observed_at: H3 };
const ST = {
  cx: { slug: 'codex', name: 'Codex', reads: true, starts: true, receives: true, room: OUT, places: ['cli'], place: 'cli' },
  cu: { slug: 'cursor', name: 'Cursor', reads: true, starts: true, receives: true, room: null, places: ['cli'], place: 'cli',
    fault: { kind: 'signed_out', at: H3 } },
  pi: { slug: 'pi', name: 'Pi', reads: true, starts: false, receives: false, room: null, missing: { command: 'pi' } },
  km: { slug: 'kimi-code', name: 'Kimi Code', reads: true, starts: true, receives: true, room: null, places: ['cli'], place: 'cli' },
  cc: { slug: 'claude-code', name: 'Claude Code', reads: true, starts: true, receives: true, room: null, places: ['cli'], place: 'cli' },
};
const STATUS = [ST.cx, ST.cu, ST.pi, ST.km, ST.cc];
// the text area's agent picker (its foot line's agent), with nothing typed: the new session's agents as built
const newPicker = `W.click('.ft [data-c="ag"]'); ${wait(250)}`;
// the line of `ag`: its sign, its name's centre, and the tip shown (its words, its box)
const LINE = `const box = (el) => { const r = el.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom }; };
  const line = (ag) => { const b = document.querySelector('.dd .ddi[data-ag="' + ag + '"]'); if (!b) return null;
    const nm = b.querySelector('.nm > span').getBoundingClientRect(), sg = b.querySelector('.sg');
    return { sg: sg ? box(sg) : null, x: nm.left + nm.width / 2, y: nm.top + nm.height / 2, off: b.dataset.x === 'no' }; };
  const tip = () => { const t = document.querySelector('.tt'); return t.dataset.show === 'true' ? { text: t.textContent, box: box(t) } : null; };`;
const hover = async (ag) => {
  const l = await W(`${LINE} return line('${ag}');`);
  await point(l.x, l.y);
  await sleep(450);
  return W(`${LINE} return { line: line('${ag}'), tip: tip(), cur: W.state().ddCur };`);
};
const apart = (a, b) => !a || !b || a.r <= b.l || b.r <= a.l || a.b <= b.t || b.b <= a.t;

await test('status: a sign at the end of an abnormal line only; one that cannot start is in its place, muted', async () => {
  await load({ sessions: ses(20), agents: STATUS });
  const s = await W(`${newPicker} return [...document.querySelectorAll('.dd .ddi')].map((b) => [b.dataset.ag, !!b.querySelector('.sg'), b.dataset.x ?? '',
    getComputedStyle(b.querySelector('.nm')).color]);`);
  const by = Object.fromEntries(s.map((x) => [x[0], x]));
  const order = s.map((x) => x[0]).join(',');
  return order === 'codex,cursor,pi,kimi-code,claude-code' && !by.codex[1] && by.cursor[1] && by.pi[1] && !by['kimi-code'][1]
    && by.pi[2] === 'no' && by.pi[3] !== by['kimi-code'][3] && by.cursor[3] === by['kimi-code'][3] ? null : s;
});
await test('status: the reason shows on hover anywhere on the line (its name), over the sign, never covering it', async () => {
  await load({ sessions: ses(20), agents: STATUS });
  await W(newPicker);
  const cu = await hover('cursor'), pi = await hover('pi'), cx = await hover('codex'), km = await hover('kimi-code');
  return cu.tip?.text === 'Not signed in · 3h' && apart(cu.tip.box, cu.line.sg)
    && pi.tip?.text === 'Command pi not found' && apart(pi.tip.box, pi.line.sg)
    && /^\d\d:\d\d$/.test(cx.tip?.text ?? '') && km.tip === null ? null : { cu, pi, cx, km };
});
await test('status: in Chinese, the same words from the page\'s own list', async () => {
  await load({ sessions: ses(20), agents: STATUS }, 'lang=zh&theme=dark');
  await W(newPicker);
  const cu = await hover('cursor'), pi = await hover('pi');
  return cu.tip?.text === '未登录 · 3 小时' && pi.tip?.text === '未找到命令 pi' ? null : { cu, pi };
});
await test('status: the pointer gives a line that cannot start no cursor; a click on it starts nothing', async () => {
  await load({ sessions: ses(20), agents: STATUS });
  await W(newPicker);
  const a = (await hover('claude-code')).cur, b = (await hover('pi')).cur;
  const s = await W(`W.click('.dd .ddi[data-ag="pi"]'); ${wait(300)} return W.state();`);
  return a === 'claude-code' && b === 'claude-code' && s.dd && s.starts.length === 0 ? null : { a, b, s };
});
await test('status: the arrow keys skip a line that cannot start, both ways', async () => {
  await load({ sessions: ses(20), agents: STATUS });
  const s = await W(`${newPicker} const at = [W.state().ddCur];
    for (const k of ['ArrowUp', 'ArrowUp', 'ArrowDown', 'ArrowDown']) { W.key({ key: k }); ${wait(40)} at.push(W.state().ddCur); }
    return at;`);
  // starts on Kimi Code (the first healthy line: Codex is out, Cursor failed); up: Cursor (pi skipped), Codex; down back
  return same(s, ['kimi-code', 'cursor', 'codex', 'cursor', 'kimi-code']) ? null : s;
});
await test('status: with no healthy line, today\'s rule (the first with room, a failed one); none with room: none', async () => {
  await load({ sessions: ses(20), agents: [ST.cx, ST.cu, ST.pi] });
  const a = await W(`${newPicker} return W.state().ddCur;`);
  await load({ sessions: ses(20), agents: [ST.cx, ST.pi] });
  const b = await W(`${newPicker} const c = W.state().ddCur; W.key({ key: 'Enter' }); ${wait(300)} return { c, starts: M.starts.length };`);
  return a === 'cursor' && b.c === null && b.starts === 0 ? null : { a, b };
});
await test('status: a failed or out line can still be picked by the keys and Enter, and Enter then starts it', async () => {
  await load({ sessions: ses(20), agents: STATUS });
  // (Enter on the text area: ↑ selects it, the first session row being the selected one with nothing typed)
  const s = await W(`${newPicker} W.key({ key: 'ArrowUp' }); ${wait(40)} W.key({ key: 'Enter' }); ${wait(300)} const a = W.state();
    W.key({ key: 'ArrowUp' }); ${wait(40)} W.key({ key: 'Enter' }); ${wait(300)}
    return { a: { dd: a.dd, ag: a.foot.ag, starts: a.starts.length }, b: W.state() };`);
  return !s.a.dd && s.a.ag === 'Cursor' && !s.a.starts && s.b.starts[0]?.agent === 'cursor' && !s.b.starts[0].session && s.b.closed ? null : s;
});
await test('status: Continue in lists only the agents that can take the session; its own failed agent is not preselected', async () => {
  await load({ sessions: ses(20, () => ({ agent: 'cursor' })), agents: STATUS });
  const s = await W(`W.key({ key: 'Tab' }); ${wait(250)} return W.state();`);
  return same(s.ddLines, ['codex', 'cursor', 'kimi-code', 'claude-code', '+']) && s.ddCur === null ? null : s;
});
await test('status: an update under the open picker: the sign arrives in place, the cursor stays; its line made unstartable holds none', async () => {
  await load({ sessions: ses(20), agents: [ST.km, ST.cc] });
  const fresh = [ST.km, { ...ST.cc, fault: { kind: 'no_balance', at: H3 } }];
  const s = await W(`M.agentsFresh = ${JSON.stringify(fresh)}; M.freshDelay = 800; window.orbitPanel.closed(); window.orbitPanel.opened(); ${wait(150)}
    ${newPicker} W.key({ key: 'ArrowDown' }); ${wait(40)} const a = W.state().ddCur; ${wait(1000)}
    const b = { cur: W.state().ddCur, sg: !!document.querySelector('.dd .ddi[data-ag="claude-code"] .sg') };
    M.agentsFresh = ${JSON.stringify([ST.km, { ...ST.cc, starts: false, places: undefined, place: undefined, missing: { command: 'claude' } }])};
    window.orbitPanel.closed(); window.orbitPanel.opened(); ${wait(150)} ${newPicker} W.key({ key: 'ArrowDown' }); ${wait(40)}
    const c = W.state().ddCur; ${wait(1000)} const d = W.state(); W.key({ key: 'Enter' }); ${wait(300)}
    return { a, b, c, d: d.ddCur, lines: d.ddLines, starts: M.starts.length };`);
  return s.a === 'claude-code' && s.b.cur === 'claude-code' && s.b.sg && s.c === 'claude-code' && s.d === null
    && same(s.lines, ['kimi-code', 'claude-code']) && s.starts === 0 ? null : s;
});

// ---------------------------------------------------------------- the text area sends a task (2026-11-30, §35)

// typed as a person types: Chrome's own keys, at the focused field
const typeText = (text) => send('Input.insertText', { text });
const press = (key, { shift = false, meta = false, text } = {}) => {
  const codes = { Enter: 13, ArrowUp: 38, ArrowDown: 40, Escape: 27, a: 65, f: 70 };
  const base = { key, code: key.length === 1 ? `Key${key.toUpperCase()}` : key, windowsVirtualKeyCode: codes[key] ?? 0,
    modifiers: (shift ? 8 : 0) | (meta ? 4 : 0) };
  return send('Input.dispatchKeyEvent', { type: 'keyDown', ...base, ...(text != null ? { text } : {}) })
    .then(() => send('Input.dispatchKeyEvent', { type: 'keyUp', ...base }));
};
const NAMED_T = NAMED.map((a) => ({ ...a, takes_message: a.slug !== 'cursor' }));
const PROJS = [{ id: 'p1', name: 'alpha', folder: '/w/alpha', parent: null, agents: ['codex'], at: '2026-11-27T09:00:00Z' },
  { id: 'p2', name: 'beta', folder: '/w/beta', parent: null, agents: ['codex'], at: '2026-11-26T09:00:00Z' }];
const SEND = { sessions: ses(20), agents: NAMED_T, projects: PROJS };
const NEW_URL = '/api/plugin/launcher/new';

await test('send: the caret is in the text area when the panel opens, and again when it opens again', async () => {
  await load(SEND);
  const a = await W('return W.state();');
  const b = await W(`document.activeElement.blur(); window.orbitPanel.closed(); window.orbitPanel.opened(); ${wait(200)} return W.state();`);
  return a.focus === 'task' && b.focus === 'task' && same(a.cur, ['Session 0']) && same(b.cur, ['Session 0']) ? null : { a, b };
});
await test('send: typing lands in the text area, not the search; a key with the focus elsewhere goes there too', async () => {
  await load(SEND);
  await typeText('add tests');
  const a = await W('return W.state();');
  await W(`document.activeElement.blur(); ${wait(50)}`);
  await press('a', { text: 'a' });
  await sleep(100);
  const b = await W('return W.state();');
  return a.task === 'add tests' && a.q === '' && !a.find && same(a.cur, ['New session']) && b.task === 'add testsa' && b.focus === 'task'
    ? null : { a, b };
});
await test('send: with nothing typed Enter continues the first session row, as built', async () => {
  await load(SEND);
  await press('Enter');
  await sleep(300);
  const s = await W('return W.state();');
  return s.posts.length === 1 && s.posts[0].body.session === 'claude-code:s0' && s.closed ? null : s;
});
await test('send: ↑ from the first session row selects the text area; Enter there launches a new session as before', async () => {
  await load(SEND);
  await press('ArrowUp');
  const a = await W('return W.state();');
  await press('Enter');
  await sleep(300);
  const s = await W('return W.state();');
  const p = s.posts[0];
  // the newest session's project (alpha): a launch there with nothing typed, through the project's route, in front
  return same(a.cur, ['New session']) && a.foot.hint === 'New session' && !a.foot.idle && a.foot.enter
    && p?.url === '/api/plugin/projects/p1/start' && p.body.agent === 'claude-code' && !('message' in p.body) && !p.body.session
    && s.closed ? null : { a, s };
});
await test('send: words then Enter send them, with the project, to /launcher/new; the panel closes behind with no front', async () => {
  await load(SEND);
  await typeText('add tests');
  const a = await W('return W.state();');
  await press('Enter');
  await sleep(300);
  const s = await W('return W.state();');
  const p = s.posts[0], close = s.sent.find((m) => m.do === 'close');
  return a.foot.hint === 'Send' && a.foot.ag === 'Claude Code' && a.foot.pj === 'alpha'
    && s.posts.length === 1 && p.url === NEW_URL && same(p.body, { agent: 'claude-code', message: 'add tests', project: 'p1', dry_run: true })
    && close?.pulse === '1' && !('front' in close) && s.task === '' ? null : { a, s };
});
await test('send: the hint is muted with no ↵ while a session row is selected; ↓ then Enter continues it and keeps the words', async () => {
  await load(SEND);
  await typeText('add tests');
  await press('ArrowDown');
  const a = await W('return W.state();');
  await press('Enter');
  await sleep(300);
  const s = await W('return W.state();');
  return same(a.cur, ['Session 0']) && a.foot.idle && !a.foot.enter && a.foot.hint === 'Send'
    && s.posts.length === 1 && s.posts[0].body.session === 'claude-code:s0' && !('message' in s.posts[0].body) && s.task === 'add tests'
    ? null : { a, s };
});
await test('send: the words kept open the panel on the text area, selected', async () => {
  await load(SEND);
  await typeText('add tests');
  await press('Escape');
  const s = await W(`const a = W.state(); window.orbitPanel.closed(); window.orbitPanel.opened(); ${wait(200)} return { a, b: W.state() };`);
  return s.a.closed && s.b.task === 'add tests' && same(s.b.cur, ['New session']) && s.b.focus === 'task' ? null : s;
});
await test('send: Shift+Enter is a new line; nothing is sent', async () => {
  await load(SEND);
  await typeText('one');
  await press('Enter', { shift: true, text: '\r' });
  await typeText('two');
  await sleep(100);
  const s = await W('return W.state();');
  return s.task === 'one\ntwo' && s.posts.length === 0 && !s.closed && s.taH === 36 ? null : s;
});
await test('send: one line when empty, six at most, then it scrolls inside itself', async () => {
  await load(SEND, 'lang=zh&theme=light');
  const a = await W('return W.state();');
  const nine = Array.from({ length: 9 }, (_, i) => `第 ${i + 1} 步：把订单对账的月度汇总改成按自然周统计`).join('\n');
  await typeText(nine);
  await sleep(100);
  const b = await W(`const t = document.querySelector('#task'); return { ...W.state(), over: t.scrollHeight > t.clientHeight };`);
  await W(`W.val('', 'deleteContentBackward'); ${wait(100)}`);
  const c = await W('return W.state();');
  return a.taH === 18 && b.taH === 108 && b.taScroll === 'auto' && b.over && c.taH === 18 && c.foot.hint === '新会话' ? null : { a, b, c };
});
await test('send: an input method composing Enter sends nothing (the caret\'s own text area)', async () => {
  await load(SEND);
  const s = await W(`W.comp('compositionstart'); W.key({ key: 'n', keyCode: 229, isComposing: true }); W.val('n');
    W.key({ key: 'Enter', keyCode: 229, isComposing: true }); W.comp('compositionend', '你'); W.val('你', 'insertFromComposition');
    ${wait(200)} return W.state();`);
  return s.task === '你' && s.posts.length === 0 && !s.closed ? null : s;
});
await test('send: with words an agent that cannot take them cannot be picked, its reason on hover; with none it can', async () => {
  await load(SEND);
  const a = await W(`${newPicker} return [...document.querySelectorAll('.dd .ddi')].map((b) => [b.dataset.ag, b.dataset.x ?? '', b.dataset.st]);`);
  await W(`W.key({ key: 'Escape' }); ${wait(50)}`);
  await typeText('add tests');
  const b = await W(`${newPicker} return [...document.querySelectorAll('.dd .ddi')].map((b) => [b.dataset.ag, b.dataset.x ?? '', b.dataset.st]);`);
  const h = await hover('cursor');
  const c = await W(`W.click('.dd .ddi[data-ag="cursor"]'); ${wait(200)} return W.state();`);
  return same(a.map((x) => x[1]), ['', '', '']) && same(b, [['claude-code', '', 'ok'], ['codex', '', 'ok'], ['cursor', 'no', 'task']])
    && h.tip?.text === "Opens only; can't take a task" && h.cur !== 'cursor' && c.dd && c.foot.ag === 'Claude Code' && c.posts.length === 0
    ? null : { a, b, h, c };
});
await test('send: an agent chosen that cannot take words gives way to the one used last that can, and comes back', async () => {
  await load(SEND);
  await W(`${newPicker} W.click('.dd .ddi[data-ag="cursor"]'); ${wait(200)}`);
  const a = await W('return W.state();');
  await typeText('add tests');
  const b = await W('return W.state();');
  await W(`W.val('', 'deleteContentBackward'); ${wait(100)}`);
  const c = await W('return W.state();');
  return !a.dd && a.foot.ag === 'Cursor' && b.foot.ag === 'Claude Code' && c.foot.ag === 'Cursor' ? null : { a: a.foot, b: b.foot, c: c.foot };
});
await test('send: the project list: the projects used last, then No project; its pick goes with the send', async () => {
  await load(SEND, 'lang=zh&theme=dark');
  const s = await W(`W.click('.ft [data-c="pj"]'); ${wait(250)} const a = W.state().ddProj;
    W.key({ key: 'ArrowDown' }); ${wait(30)} W.key({ key: 'ArrowDown' }); ${wait(30)} W.key({ key: 'Enter' }); ${wait(100)}
    const b = W.state(); return { a, b };`);
  await typeText('加测试');
  await press('Enter');
  await sleep(300);
  const c = await W('return W.state();');
  return same(s.a, ['alpha', 'beta', '不选项目']) && !s.b.dd && s.b.foot.pj === '不选项目' && s.b.focus === 'task'
    && same(c.posts[0]?.body, { agent: 'claude-code', message: '加测试', dry_run: true }) && c.posts[0].url === NEW_URL ? null : { s, c };
});
await test('send: the pointer can click the Send hint', async () => {
  await load(SEND);
  await typeText('add tests');
  const s = await W(`W.click('.ft .hint'); ${wait(300)} return W.state();`);
  return s.posts.length === 1 && s.posts[0].body.message === 'add tests' && s.closed ? null : s;
});
await test('send: refused, the panel stays open with the words and says why in its own words', async () => {
  await load({ ...SEND, refuse: { status: 409, body: { detail: 'x', kind: 'opens_bare' } } });
  await typeText('add tests');
  await press('Enter');
  await sleep(300);
  const s = await W('return W.state();');
  return !s.closed && s.task === 'add tests' && s.note === "Claude Code opens only; can't take a task" ? null : s;
});
await test('send: search by the magnifier and by ⌘F; Esc closes it and the caret goes back to the text area', async () => {
  await load(SEND);
  const a = await W(`W.click('.mg'); ${wait(100)} return W.state();`);
  await typeText('Session 1');
  await sleep(300);
  const b = await W('return W.state();');
  await press('Escape');
  await sleep(100);
  const c = await W('return W.state();');
  await press('f', { meta: true });
  await sleep(100);
  const d = await W('return W.state();');
  return a.focus === 'q' && a.find && b.q === 'Session 1' && b.task === '' && b.titles.every((x) => x.includes('Session 1'))
    && c.q === '' && !c.find && c.focus === 'task' && d.focus === 'q' && d.find ? null : { a, b, c, d };
});

console.log(failed ? `${failed} failed` : 'all passed');
await done(failed ? 1 : 0);
