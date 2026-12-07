// SPDX-License-Identifier: GPL-3.0-or-later
//
// Screenshots of the plugin's pages from headless Chrome, driven over its
// debugging port. Starts its own Chrome with its own profile folder and
// port, checks that the process listening on that port is the one it
// started, runs a plan, and quits Chrome.
//
//   node tools/screenshots.mjs plan.json
//
// plan.json: { "url": "<the address orbital printed>", "out": "<folder>",
//              "port": 9333, "steps": [ ... ] }
// Steps, run in order (each an object with one action key):
//   { "size": [1200, 900] }                 viewport in CSS pixels
//   { "prefs": { "theme": "dark", "locale": "zh" } }  localStorage, then reload
//   { "go": "/setup" }                      same-origin path
//   { "waitFor": "css selector", "timeout": 30000 }
//   { "waitGone": "css selector", "timeout": 30000 }
//   { "click": "css selector" }
//   { "clickText": "button text" }          the first button with that text
//   { "input": "css selector", "value": "text", "enter": true }
//   { "eval": "js expression" }             result printed
//   { "sleep": 500 }
//   { "shot": "name" }                      full-page PNG into out/name.png
//   { "shot": "name", "viewport": true }    only what the window shows

import { spawn, execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const plan = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const port = plan.port ?? 9333;
const out = plan.out;
mkdirSync(out, { recursive: true });
const origin = new URL(plan.url).origin;
const profile = mkdtempSync(join(tmpdir(), 'orbital-shots-'));

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const chrome = spawn(CHROME, [
  '--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
  '--no-first-run', '--no-default-browser-check', '--disable-extensions',
  '--disable-background-networking', '--disable-sync', '--hide-scrollbars',
  'about:blank',
], { stdio: 'ignore' });

async function cleanup() {
  try { chrome.kill('SIGTERM'); } catch { /* gone */ }
  await sleep(500);
  rmSync(profile, { recursive: true, force: true });
}

async function waitForPort() {
  for (let i = 0; i < 100; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${port}/json/version`);
      if (r.ok) return;
    } catch { /* not yet */ }
    await sleep(100);
  }
  throw new Error('Chrome did not open its debugging port');
}

function listenerIsOurs() {
  // The process listening on the port must be the Chrome started above.
  const pids = execFileSync('lsof', ['-nP', `-iTCP:${port}`, '-sTCP:LISTEN', '-t'], { encoding: 'utf8' })
    .split('\n').filter(Boolean).map(Number);
  if (!pids.includes(chrome.pid)) {
    throw new Error(`port ${port} is held by ${pids.join(',')}, not by our Chrome ${chrome.pid}`);
  }
}

let ws;
let seq = 0;
const pending = new Map();
const events = [];

function send(method, params = {}) {
  const id = ++seq;
  ws.send(JSON.stringify({ id, method, params }));
  return new Promise((resolve, reject) => pending.set(id, { resolve, reject, method }));
}

async function connect() {
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const page = targets.find((t) => t.type === 'page');
  ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) {
      const p = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) p.reject(new Error(`${p.method}: ${msg.error.message}`));
      else p.resolve(msg.result);
    } else if (msg.method) {
      events.push(msg);
      if (msg.method === 'Runtime.exceptionThrown') {
        console.error('page exception:', msg.params.exceptionDetails?.exception?.description);
      }
    }
  };
  await send('Page.enable');
  await send('Runtime.enable');
}

let size = [1200, 900];

async function setSize(w, h) {
  await send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 2, mobile: false });
}

async function evaluate(expr) {
  const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(`eval failed: ${expr}: ${r.exceptionDetails.text}`);
  return r.result.value;
}

async function navigate(url) {
  events.length = 0;
  await send('Page.navigate', { url });
  for (let i = 0; i < 200; i++) {
    if (events.some((e) => e.method === 'Page.loadEventFired')) return;
    await sleep(50);
  }
  throw new Error(`no load event for ${url}`);
}

async function waitFor(selector, timeout = 30000, gone = false) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const there = await evaluate(`!!document.querySelector(${JSON.stringify(selector)})`);
    if (there !== gone) return;
    await sleep(150);
  }
  throw new Error(`${gone ? 'still there' : 'not found'}: ${selector}`);
}

async function shot(name, viewportOnly = false) {
  await sleep(250);
  if (viewportOnly) {
    await evaluate('window.scrollTo(0, 0)');
    const r = await send('Page.captureScreenshot', { format: 'png' });
    writeFileSync(join(out, `${name}.png`), Buffer.from(r.data, 'base64'));
    console.log(`shot ${name}.png ${size[0]}x${size[1]}`);
    return;
  }
  const metrics = await send('Page.getLayoutMetrics');
  const h = Math.max(size[1], Math.ceil(metrics.cssContentSize.height));
  await setSize(size[0], h);
  await sleep(150);
  const r = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
  writeFileSync(join(out, `${name}.png`), Buffer.from(r.data, 'base64'));
  await setSize(size[0], size[1]);
  console.log(`shot ${name}.png ${size[0]}x${h}`);
}

try {
  await waitForPort();
  listenerIsOurs();
  await connect();
  await setSize(...size);
  await navigate(plan.url);
  for (const step of plan.steps) {
    if (step.size) { size = step.size; await setSize(...size); }
    else if (step.prefs) {
      const sets = Object.entries({ theme: 'orbital.theme', locale: 'orbital.locale' })
        .filter(([k]) => step.prefs[k])
        .map(([k, key]) => `localStorage.setItem(${JSON.stringify(key)}, ${JSON.stringify(step.prefs[k])})`);
      await evaluate(sets.join(';'));
      await navigate(await evaluate('location.href'));
    }
    else if (step.go) await navigate(origin + step.go);
    else if (step.waitFor) await waitFor(step.waitFor, step.timeout);
    else if (step.waitGone) await waitFor(step.waitGone, step.timeout, true);
    else if (step.click) {
      const ok = await evaluate(`(() => { const el = document.querySelector(${JSON.stringify(step.click)}); if (!el) return false; el.click(); return true; })()`);
      if (!ok) throw new Error(`nothing to click: ${step.click}`);
      await sleep(150);
    }
    else if (step.clickText) {
      const ok = await evaluate(`(() => { const el = [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === ${JSON.stringify(step.clickText)}); if (!el) return false; el.click(); return true; })()`);
      if (!ok) throw new Error(`no button: ${step.clickText}`);
      await sleep(300);
    }
    else if (step.input) {
      // React's own value setter, then the events its handlers listen to.
      const ok = await evaluate(`(() => {
        const el = document.querySelector(${JSON.stringify(step.input)}); if (!el) return false;
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, ${JSON.stringify(step.value)});
        el.dispatchEvent(new Event('input', { bubbles: true }));
        ${step.enter ? "el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));" : ''}
        return true; })()`);
      if (!ok) throw new Error(`no input: ${step.input}`);
      await sleep(500);
    }
    else if (step.eval) console.log('eval:', JSON.stringify(await evaluate(step.eval)));
    else if (step.sleep) await sleep(step.sleep);
    else if (step.shot) await shot(step.shot, !!step.viewport);
  }
} catch (e) {
  console.error(e.message);
  process.exitCode = 1;
} finally {
  try { ws?.close(); } catch { /* closed */ }
  await cleanup();
}
