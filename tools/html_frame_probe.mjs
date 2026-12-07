// SPDX-License-Identifier: GPL-3.0-or-later
//
// How long an HTML file takes to show in the dashboard's file page, in headless Chrome, and what its frame
// could and could not load (docs/build/html-artifact-report.md). For each file page given, a fresh load of the
// dashboard at that page, then, from the navigation's start:
//
//   page   the file page's header is drawn ([data-testid=file-line])
//   frame  the viewer's <iframe> is in the page
//   paint  the frame's own first contentful paint (its Paint Timing, read inside the frame, whichever process
//          draws it; Chrome gives none to some sandboxed frames)
//   load   the frame's load event (its Navigation Timing)
//   note   the plugin's note over the frame, when there is one ([data-testid=html-note])
//
// and every request the frame made, with its status, and every console message (CSP refusals among them).
//
//   node tools/html_frame_probe.mjs --url <the dashboard's address with its token> --port 9381 \
//        [--profile DIR] [--runs 3] [--json out.json] '#project=<id>&file=<rel>' ...
//
// Starts its own Chrome (`--user-data-dir` its own temporary folder unless --profile) and checks that the
// process on --port is that Chrome. Invented data only.

import { spawn, execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const argv = process.argv.slice(2);
const flag = (k) => { const i = argv.indexOf('--' + k); return i >= 0 ? argv.splice(i, 2)[1] : undefined; };
const url = flag('url');
const port = Number(flag('port') ?? 9381);
const runs = Number(flag('runs') ?? 3);
const jsonOut = flag('json');
const givenProfile = flag('profile');
const pages = argv;
if (!url || !pages.length) throw new Error('give --url and at least one #project=…&file=… page');
const origin = new URL(url).origin;
const profile = givenProfile ?? mkdtempSync(join(tmpdir(), 'orbital-html-probe-'));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
  '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-background-networking',
  '--disable-sync', '--hide-scrollbars', '--lang=en-US', 'about:blank'], { stdio: 'ignore' });

let ws; let seq = 0;
const pending = new Map();
const handlers = [];
function send(method, params = {}, sessionId) {
  const id = ++seq;
  ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
  return new Promise((res, rej) => pending.set(id, { res, rej, method }));
}

async function main() {
  for (let i = 0; i < 100; i++) {
    try { if ((await fetch(`http://127.0.0.1:${port}/json/version`)).ok) break; } catch { /* not yet */ }
    await sleep(100);
  }
  const pids = execFileSync('lsof', ['-nP', `-iTCP:${port}`, '-sTCP:LISTEN', '-t'], { encoding: 'utf8' }).split('\n').filter(Boolean).map(Number);
  if (!pids.includes(chrome.pid)) throw new Error(`port ${port} is not our Chrome`);
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) {
      const p = pending.get(msg.id); pending.delete(msg.id);
      if (msg.error) p.rej(new Error(`${p.method}: ${msg.error.message}`)); else p.res(msg.result);
    } else if (msg.method) for (const h of handlers) h(msg);
  };
  // every frame, in this process or another: its lifecycle, its requests, its console
  const enable = async (sid) => {
    await send('Page.enable', {}, sid);
    await send('Page.setLifecycleEventsEnabled', { enabled: true }, sid);
    await send('Network.enable', {}, sid);
    await send('Runtime.enable', {}, sid);
    await send('Log.enable', {}, sid);
    await send('Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: true, flatten: true }, sid);
    if (sid) await send('Runtime.runIfWaitingForDebugger', {}, sid);
  };
  handlers.push((msg) => { if (msg.method === 'Target.attachedToTarget') void enable(msg.params.sessionId).catch(() => {}); });
  await enable();
  await send('Emulation.setDeviceMetricsOverride', { width: 1200, height: 860, deviceScaleFactor: 1, mobile: false });
  // the token, once (it becomes the cookie)
  await send('Page.navigate', { url });
  await sleep(1500);

  const evaluate = async (expr, sid, contextId) => {
    const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true, ...(contextId ? { contextId } : {}) }, sid);
    return r.result?.value;
  };
  // every page's default execution context, by frame: the frame's own clock and what it drew are read inside it
  const contexts = new Map();
  handlers.push((msg) => {
    if (msg.method === 'Runtime.executionContextCreated') {
      const c = msg.params.context;
      if (c.auxData?.isDefault) contexts.set(c.auxData.frameId, { sid: msg.sessionId, id: c.id, origin: c.origin });
    } else if (msg.method === 'Runtime.executionContextDestroyed') {
      for (const [f, c] of contexts) if (c.id === msg.params.executionContextId && c.sid === msg.sessionId) contexts.delete(f);
    }
  });
  const FRAME_STATE = `(() => { const fcp = performance.getEntriesByType('paint').find((e) => e.name === 'first-contentful-paint');
    const b = document.body; const vis = b ? [...b.querySelectorAll('*')].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }).length : 0;
    const nav = performance.getEntriesByType('navigation')[0];
    return { fcp: fcp ? performance.timeOrigin + fcp.startTime : null,
      loaded: nav && nav.loadEventEnd ? performance.timeOrigin + nav.loadEventEnd : null, ready: document.readyState, text: b ? b.innerText.trim().length : 0, visible: vis,
      attack: window.__attack && window.__attack.done ? window.__attack : null,
      origin: self.origin, href: location.href.slice(0, 120), fonts: [...document.fonts].filter((f) => f.status === 'loaded').length,
      cookie: (() => { try { return document.cookie; } catch (e) { return 'refused: ' + e.name; } })() }; })()`;
  const results = [];
  for (const page of pages) {
    for (let r = 0; r < runs; r++) {
      const log = { page, run: r, requests: [], console: [] };
      await send('Page.navigate', { url: 'about:blank' });
      await sleep(300);
      contexts.clear();
      const reqs = new Map();
      const on = (msg) => {
        const p = msg.params || {};
        if (msg.method === 'Network.requestWillBeSent') {
          reqs.set(p.requestId, { url: p.request.url.replace(origin, ''), type: p.type, t0: p.timestamp });
        } else if (msg.method === 'Network.responseReceived') {
          const q = reqs.get(p.requestId); if (q) { q.status = p.response.status; q.t1 = p.timestamp; }
        } else if (msg.method === 'Network.loadingFailed') {
          const q = reqs.get(p.requestId); if (q) q.failed = p.blockedReason || p.corsErrorStatus?.corsError || p.errorText;
        } else if (msg.method === 'Log.entryAdded') {
          log.console.push(`${p.entry.source}: ${p.entry.text}`.slice(0, 200));
        } else if (msg.method === 'Runtime.consoleAPICalled') {
          log.console.push(`console.${p.type}: ${p.args.map((a) => a.value ?? a.description).join(' ')}`.slice(0, 200));
        }
      };
      handlers.push(on);
      await send('Network.clearBrowserCache');
      const { frameId: top } = await send('Page.navigate', { url: `${origin}/${page}` });
      const start = Date.now();
      let t0 = null;
      while (Date.now() - start < 12000) {
        if (t0 == null) t0 = await evaluate('location.href.startsWith("http") ? performance.timeOrigin : null').catch(() => null);
        const got = await evaluate(`(() => { const f = document.querySelector('[data-testid=file-view] iframe[data-oframe]') ?? document.querySelector('[data-testid=file-view] iframe');
          return { line: !!document.querySelector('[data-testid=file-line]'), frame: !!f, src: f ? (f.getAttribute('src') ? 'src' : (f.hasAttribute('srcdoc') ? 'srcdoc' : '')) : null,
            note: document.querySelector('[data-testid=html-note]')?.getAttribute('data-kind') ?? null }; })()`).catch(() => null);
        const ms = Date.now() - start;
        if (got?.line && log.page_ms == null) log.page_ms = ms;
        if (got?.frame && log.frame_ms == null) { log.frame_ms = ms; log.frame = got.src; }
        if (got?.note && log.note == null) { log.note = got.note; log.note_ms = ms; }
        // the frame's document as it is now (the viewer's copy is replaced by the file's address: the last one)
        if (log.frame_ms != null) {
          for (const [fid, c] of contexts) {
            if (fid === top) continue;
            const st = await evaluate(FRAME_STATE, c.sid, c.id).catch(() => null);
            if (!st) continue;
            const want = log.frame === 'src' ? st.href.startsWith('http') : true;
            if (want && st.fcp) log.paint_ms = Math.round(st.fcp - t0);
            if (want && st.loaded) log.load_ms = Math.round(st.loaded - t0);
            if (want) log.inner = st;
          }
        }
        if ((log.paint_ms != null || log.load_ms != null || log.note) && ms > (log.note_ms ?? log.frame_ms) + 1500
          && (!page.includes('probe%2F') && !page.includes('probe/') || log.inner?.attack || ms > 8000)) break;
        await sleep(25);
      }
      handlers.splice(handlers.indexOf(on), 1);
      const first = Math.min(...[...reqs.values()].map((q) => q.t0));
      const at = (x) => (x == null ? '?' : Math.round((x - first) * 1000));
      log.requests = [...reqs.values()].filter((q) => (process.env.PROBE_ALL || !q.url.startsWith('/assets/')) && !q.url.startsWith('data:'))
        .map((q) => `${q.status ?? '-'} ${q.failed ?? ''} ${q.type} ${at(q.t0)}-${at(q.t1)}ms ${q.url.slice(0, 110)}`.replace(/\s+/g, ' '));
      results.push(log);
      console.log(JSON.stringify({ page: decodeURIComponent(page).replace(/^#project=[^&]+&file=/, '').replace(/^#file=/, ''), run: r,
        page_ms: log.page_ms, frame_ms: log.frame_ms, paint_ms: log.paint_ms ?? null, load_ms: log.load_ms ?? null, note: log.note, frame: log.frame,
        drawn: log.inner ? { text: log.inner.text, visible: log.inner.visible, fonts: log.inner.fonts, origin: log.inner.origin, cookie: log.inner.cookie, href: log.inner.href.replace(origin, "").slice(0, 40) } : null }));
      if (log.inner?.attack) for (const [k, v] of Object.entries(log.inner.attack)) if (k !== 'done') console.log('   tried', k, '=>', v);
      if (r === 0 || process.env.PROBE_ALL) {
        for (const q of log.requests) console.log('   req', q);
        for (const c of log.console) console.log('   log', c);
      }
    }
  }
  if (jsonOut) writeFileSync(jsonOut, JSON.stringify(results, null, 2));
}

main().catch((e) => { console.error(e); process.exitCode = 1; }).finally(async () => {
  try { await send('Browser.close'); } catch { /* closed */ }
  await sleep(300);
  if (chrome.exitCode === null) { try { chrome.kill('SIGKILL'); } catch { /* gone */ } }
  if (!givenProfile) rmSync(profile, { recursive: true, force: true });
});
