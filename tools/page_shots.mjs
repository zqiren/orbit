// SPDX-License-Identifier: GPL-3.0-or-later
//
// Stills and walks of the dashboard's pages in headless Chrome, driven over
// its debugging port with real input (mouse and keys go through Chrome's
// input pipeline, as a person's would). Several can run at once: each
// takes its own port and profile folder, and checks that the process
// listening on the port is the Chrome it started.
//
//   node tools/page_shots.mjs plan.json [--port 9351] [--profile DIR] [--url URL] [--out DIR]
//
// --url defaults to plan.url, else the address in .scratch/pages/<plan.name>/url
// (what tools/pages_dev.py wrote). --profile defaults to a fresh temporary
// folder (removed after); a given one is kept.
//
// plan.json: { "url"?, "name"?, "out", "port"?, "init"?, "initVars"?, "steps": [ ... ] }. `init`: script files
// (relative to the repository) run in every page before its own scripts, with `window.__shotVars = initVars`
// set first (tools/agents_fanout.js rewrites the answers the pages read, for stills with more agents).
// The page's exceptions, console errors and warnings, and every request answered 400 or more (or failed) are
// printed as they happen, on stderr. Steps, in order:
//   { "size": [1200, 900] }                  viewport in CSS pixels
//   { "prefs": { "theme": "dark", "locale": "zh", "view": "tree" } }  localStorage, then reload
//   { "go": "/#project=…" }                  same-origin address (a full load)
//   { "hash": "#you" }                       change the hash in the page (no load; a history entry)
//   { "waitFor": "css" , "timeout": 30000 }  { "waitGone": "css" }
//   { "click": "css" }                       a real click at the element's centre
//   { "clickAt": [x, y] }                    a real click at viewport coordinates
//   { "hover": "css" } · { "hoverAt": [x, y] }
//   { "clickSphere": "<project name>" | "you" }   a real click on the front page's sphere (or centre)
//   { "key": "Enter" | "ArrowDown" | "Escape" | "/" | "Backspace" | "k" | "Tab", "meta"?: true }
//   { "type": "words" }                      typed into what has the focus
//   { "back": true } · { "forward": true } · { "reload": true }
//   { "scroll": 600 }                        window.scrollTo(0, y)
//   { "expect": "js expression", "label"? }  must be truthy, else the run fails (printed either way)
//   { "eval": "js expression" }              result printed
//   { "note": "words" }                      printed, to mark where a walk is in the log
//   { "tabWalk": 30 }                        Tab that many times from the top: each control reached, and whether its
//                                            focus is drawn (an outline or a ring) and on screen
//   { "sleep": 500 }
//   { "shot": "name", "viewport"?: true }    PNG into out/name.png (full page unless viewport)

import { spawn, execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

const argv = process.argv.slice(2);
const flag = (k) => { const i = argv.indexOf('--' + k); return i >= 0 ? argv[i + 1] : undefined; };
const plan = JSON.parse(readFileSync(argv[0], 'utf8'));
const port = Number(flag('port') ?? plan.port ?? 9351);
const out = resolve(flag('out') ?? plan.out);
let url = flag('url') ?? plan.url;
if (!url && plan.name) url = readFileSync(join(ROOT, '.scratch', 'pages', plan.name, 'url'), 'utf8').trim();
if (!url) throw new Error('no address: give --url, plan.url or plan.name');
mkdirSync(out, { recursive: true });
const origin = new URL(url).origin;
const givenProfile = flag('profile');
const profile = givenProfile ? resolve(givenProfile) : mkdtempSync(join(tmpdir(), 'orbital-pages-'));
mkdirSync(profile, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const chrome = spawn(CHROME, [
  '--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
  '--no-first-run', '--no-default-browser-check', '--disable-extensions',
  '--disable-background-networking', '--disable-sync', '--hide-scrollbars', '--lang=en-US',
  'about:blank',
], { stdio: 'ignore' });

async function cleanup() {
  try { await send('Browser.close'); } catch { /* closed */ }
  for (let i = 0; i < 30 && chrome.exitCode === null && chrome.signalCode === null; i++) await sleep(100);
  if (chrome.exitCode === null && chrome.signalCode === null) { try { chrome.kill('SIGKILL'); } catch { /* gone */ } }
  await sleep(200);
  if (!givenProfile) rmSync(profile, { recursive: true, force: true });
}

async function waitForPort() {
  for (let i = 0; i < 100; i++) {
    try { const r = await fetch(`http://127.0.0.1:${port}/json/version`); if (r.ok) return; } catch { /* not yet */ }
    await sleep(100);
  }
  throw new Error('Chrome did not open its debugging port');
}

function listenerIsOurs() {
  const pids = execFileSync('lsof', ['-nP', `-iTCP:${port}`, '-sTCP:LISTEN', '-t'], { encoding: 'utf8' })
    .split('\n').filter(Boolean).map(Number);
  if (!pids.includes(chrome.pid)) throw new Error(`port ${port} is held by ${pids.join(',')}, not by our Chrome ${chrome.pid}`);
}

let ws; let seq = 0;
const pending = new Map();
const events = [];
const requests = new Map();
function send(method, params = {}) {
  const id = ++seq;
  ws.send(JSON.stringify({ id, method, params }));
  return new Promise((res, rej) => pending.set(id, { res, rej, method }));
}
async function connect() {
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  ws = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) {
      const p = pending.get(msg.id); pending.delete(msg.id);
      if (msg.error) p.rej(new Error(`${p.method}: ${msg.error.message}`)); else p.res(msg.result);
    } else if (msg.method) {
      events.push(msg);
      if (msg.method === 'Runtime.exceptionThrown') console.error('page exception:', msg.params.exceptionDetails?.exception?.description);
      if (msg.method === 'Runtime.consoleAPICalled' && (msg.params.type === 'error' || msg.params.type === 'warning')) {
        console.error(`console.${msg.params.type === 'error' ? 'error' : 'warn'}:`, msg.params.args.map((a) => a.value ?? a.description).join(' '));
      }
      if (msg.method === 'Log.entryAdded' && (msg.params.entry.level === 'error' || msg.params.entry.level === 'warning')) {
        const e = msg.params.entry;
        console.error(`log.${e.level}:`, e.text, e.url ?? '');
      }
      if (msg.method === 'Network.requestWillBeSent') requests.set(msg.params.requestId, msg.params.request);
      if (msg.method === 'Network.responseReceived' && msg.params.response.status >= 400) {
        const q = requests.get(msg.params.requestId);
        console.error(`request ${msg.params.response.status}:`, q?.method ?? '', msg.params.response.url.replace(/token=[^&]*/, 'token=…'));
      }
      if (msg.method === 'Network.loadingFailed' && !msg.params.canceled) {
        const q = requests.get(msg.params.requestId);
        console.error('request failed:', msg.params.errorText, q?.method ?? '', (q?.url ?? '').replace(/token=[^&]*/, 'token=…'));
      }
    }
  };
  await send('Page.enable'); await send('Runtime.enable'); await send('Log.enable'); await send('Network.enable');
}

let size = [1200, 900];
const setSize = (w, h) => send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 2, mobile: false });
async function evaluate(expr) {
  const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(`eval failed: ${expr}: ${r.exceptionDetails.exception?.description ?? r.exceptionDetails.text}`);
  return r.result.value;
}
async function navigate(to) {
  events.length = 0;
  const here = await evaluate('location.href').catch(() => '');
  if (here && here.split('#')[0] === to.split('#')[0] && here !== 'about:blank') {
    await evaluate(`location.replace(${JSON.stringify(to)})`); await sleep(100);
    await send('Page.reload', {});
  } else await send('Page.navigate', { url: to });
  for (let i = 0; i < 200; i++) { if (events.some((e) => e.method === 'Page.loadEventFired')) return; await sleep(50); }
  throw new Error(`no load event for ${to}`);
}
async function waitFor(selector, timeout = 30000, gone = false) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    if (await evaluate(`!!document.querySelector(${JSON.stringify(selector)})`) !== gone) return;
    await sleep(150);
  }
  throw new Error(`${gone ? 'still there' : 'not found'}: ${selector}`);
}
async function centreOf(selector) {
  const c = await evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return null;
    el.scrollIntoView({ block: 'center', inline: 'center' }); const r = el.getBoundingClientRect();
    return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
  if (!c) throw new Error(`nothing at ${selector}`);
  await sleep(120);
  return evaluate(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
}
async function mouse(x, y, click = true) {
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y });
  await sleep(60);
  if (!click) return;
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
  await sleep(250);
}
const KEYS = {
  Enter: { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r' },
  Escape: { key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 },
  ArrowDown: { key: 'ArrowDown', code: 'ArrowDown', windowsVirtualKeyCode: 40 },
  ArrowUp: { key: 'ArrowUp', code: 'ArrowUp', windowsVirtualKeyCode: 38 },
  Backspace: { key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8 },
  '/': { key: '/', code: 'Slash', windowsVirtualKeyCode: 191, text: '/' },
  k: { key: 'k', code: 'KeyK', windowsVirtualKeyCode: 75 },
  Tab: { key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 },
};
async function key(name, meta) {
  const k = KEYS[name]; if (!k) throw new Error(`no key ${name}`);
  const modifiers = meta ? 4 : 0;
  await send('Input.dispatchKeyEvent', { type: k.text && !meta ? 'keyDown' : 'rawKeyDown', modifiers, ...k, ...(meta ? { text: undefined } : {}) });
  await send('Input.dispatchKeyEvent', { type: 'keyUp', modifiers, ...k });
  await sleep(250);
}
async function shot(name, viewportOnly = false) {
  await sleep(300);
  if (viewportOnly) {
    const r = await send('Page.captureScreenshot', { format: 'png' });
    writeFileSync(join(out, `${name}.png`), Buffer.from(r.data, 'base64'));
    console.log(`shot ${name}.png ${size[0]}x${size[1]}`); return;
  }
  const y = await evaluate('window.scrollY');
  const metrics = await send('Page.getLayoutMetrics');
  const h = Math.max(size[1], Math.ceil(metrics.cssContentSize.height));
  await setSize(size[0], h); await sleep(200);
  const r = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
  writeFileSync(join(out, `${name}.png`), Buffer.from(r.data, 'base64'));
  await setSize(size[0], size[1]); await evaluate(`window.scrollTo(0, ${y})`);
  console.log(`shot ${name}.png ${size[0]}x${h}`);
}

let failed = 0;
try {
  await waitForPort(); listenerIsOurs(); await connect();
  for (const f of [].concat(plan.init ?? [])) {
    const source = `window.__shotVars = ${JSON.stringify(plan.initVars ?? {})};\n` + readFileSync(resolve(ROOT, f), 'utf8');
    await send('Page.addScriptToEvaluateOnNewDocument', { source });
  }
  await setSize(...size);
  await navigate(url);
  for (const step of plan.steps) {
    if (step.size) { size = step.size; await setSize(...size); }
    else if (step.prefs) {
      const map = { theme: 'orbital.theme', locale: 'orbital.locale', view: 'orbital-view' };
      await evaluate(Object.entries(step.prefs).map(([k, v]) => `localStorage.setItem(${JSON.stringify(map[k] ?? k)}, ${JSON.stringify(v)})`).join(';'));
      await navigate(await evaluate('location.href'));
    }
    else if (step.go) await navigate(origin + step.go);
    else if (step.hash) { await evaluate(`(history.pushState(null, '', ${JSON.stringify(step.hash)}), dispatchEvent(new PopStateEvent('popstate')))`); await sleep(300); }
    else if (step.waitFor) await waitFor(step.waitFor, step.timeout);
    else if (step.waitGone) await waitFor(step.waitGone, step.timeout, true);
    else if (step.click) { const [x, y] = await centreOf(step.click); await mouse(x, y); }
    else if (step.clickAt) await mouse(...step.clickAt);
    else if (step.hover) { const [x, y] = await centreOf(step.hover); await mouse(x, y, false); }
    else if (step.hoverAt) await mouse(...step.hoverAt, false);
    else if (step.clickSphere) {
      const at = await evaluate(`(() => { const c = document.querySelector('[data-testid=front-disc]'); const r = c.getBoundingClientRect();
        const p = c.__spheres?.().find((b) => b.name === ${JSON.stringify(step.clickSphere)}); if (!p) return null; return [r.left + p.x, r.top + p.y]; })()`);
      if (!at) throw new Error(`no sphere ${step.clickSphere}`);
      await mouse(at[0], at[1], false); await sleep(200); await mouse(at[0], at[1]);
    }
    else if (step.key) await key(step.key, step.meta);
    else if (step.type) { await send('Input.insertText', { text: step.type }); await sleep(400); }
    else if (step.back) { await evaluate('history.back()'); await sleep(600); }
    else if (step.forward) { await evaluate('history.forward()'); await sleep(600); }
    else if (step.reload) {
      events.length = 0; await send('Page.reload', {});
      for (let i = 0; i < 200 && !events.some((e) => e.method === 'Page.loadEventFired'); i++) await sleep(50);
    }
    else if (step.scroll != null) { await evaluate(`window.scrollTo(0, ${step.scroll})`); await sleep(200); }
    else if (step.expect) {
      let ok = false, err = '';
      for (let i = 0; i < (step.tries ?? 20); i++) {
        try { ok = await evaluate(`!!(${step.expect})`); } catch (e) { err = e.message; }
        if (ok) break; await sleep(200);
      }
      console.log(`${ok ? 'ok  ' : 'FAIL'} ${step.label ?? step.expect}${ok || !err ? '' : ' (' + err + ')'}`);
      if (!ok) failed++;
    }
    else if (step.note) console.log(`-- ${step.note}`);
    else if (step.tabWalk) {
      // Tab through the page: what has the focus each time, and whether its focus is drawn
      await evaluate('document.activeElement?.blur(), window.scrollTo(0, 0)');
      const seen = [];
      for (let i = 0; i < step.tabWalk; i++) {
        await key('Tab');
        const f = await evaluate(`(() => { const el = document.activeElement; if (!el || el === document.body) return null;
          const cs = getComputedStyle(el), r = el.getBoundingClientRect();
          const drawn = (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0) || (cs.boxShadow && cs.boxShadow !== 'none');
          const name = (el.getAttribute('aria-label') || el.getAttribute('data-tt') || el.title || el.textContent || el.getAttribute('placeholder') || '').trim().slice(0, 40);
          return { tag: el.tagName.toLowerCase(), name, drawn, shown: r.width > 0 && r.height > 0 }; })()`);
        if (!f) { seen.push('(body)'); continue; }
        seen.push(`${f.tag}:${f.name || '?'}${f.drawn ? '' : ' [NO FOCUS RING]'}${f.shown ? '' : ' [HIDDEN]'}`);
      }
      console.log('tab:', seen.join(' | '));
    }
    else if (step.eval) console.log('eval:', JSON.stringify(await evaluate(step.eval)));
    else if (step.sleep) await sleep(step.sleep);
    else if (step.shot) await shot(step.shot, !!step.viewport);
  }
  if (failed) { console.error(`${failed} expectation(s) failed`); process.exitCode = 1; }
} catch (e) {
  console.error(e.message);
  process.exitCode = 1;
} finally {
  await cleanup();
  try { ws?.close(); } catch { /* closed */ }
}
if (!existsSync(out)) mkdirSync(out, { recursive: true });
