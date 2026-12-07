// SPDX-License-Identifier: GPL-3.0-or-later
//
// A start from the dashboard's own window hands the application it opened (`front`) to the window
// (web/src/shared/client.ts `start`, docs/architecture.md §31), run by node on the file as it is:
//   node --test web/tests/window-front.test.ts      (tests/test_launcher_panel.py runs every file here)
//
// The window as the page really sees it (seen 2026-11-27 in a scratch window): `window.pywebview` is there with an
// empty `api` (pywebview builds its functions with `new Function`, which the pages' policy refuses), and pywebview's
// bridge `window.webkit.messageHandlers.jsBridge` is there. The app's `api` and the agents' table are stand-ins.

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';

const stubs: Record<string, string> = {
  '@vendor/config': `export class ApiError extends Error {
      constructor(status, detail) { super(detail); this.status = status; this.detail = detail; } }
    export const api = (path, init) => globalThis.__api(path, init);`,
  './agents': 'export const learnAgents = () => {};',
};
registerHooks({
  resolve(specifier, context, next) {
    if (specifier in stubs && (specifier.startsWith('@') || context.parentURL?.endsWith('/shared/client.ts'))) {
      return { url: 'data:text/javascript,' + encodeURIComponent(stubs[specifier]), shortCircuit: true };
    }
    return next(specifier, context);
  },
});

const g = globalThis as unknown as { window?: unknown; __api?: (path: string, init?: RequestInit) => Promise<unknown> };
const client = await import('../src/shared/client.ts');

function answering(answer: object) {
  const asked: { path: string; body: unknown }[] = [];
  g.__api = async (path, init) => { asked.push({ path, body: JSON.parse(String(init?.body)) }); return answer; };
  return asked;
}

/** The dashboard's window: pywebview's object with its empty `api`, and its bridge, which records each post. */
function inTheWindow() {
  const posts: unknown[] = [];
  g.window = {
    pywebview: { platform: 'cocoa', api: {} },
    webkit: { messageHandlers: { jsBridge: { postMessage: (m: unknown) => { posts.push(m); } } } },
  };
  return posts;
}

test('a start whose answer names an application hands it to the window through pywebview\'s bridge', async () => {
  const posts = inTheWindow();
  const asked = answering({ ok: true, launched: true, front: 'com.mitchellh.ghostty' });
  const answer = await client.start('proj_1', { agent: 'codex', message: 'hi' });
  assert.equal(answer.front, 'com.mitchellh.ghostty');
  assert.deepEqual(asked, [{ path: '/api/plugin/projects/proj_1/start', body: { agent: 'codex', message: 'hi' } }]);
  assert.equal(posts.length, 1, 'one post to the window, though window.pywebview.api is empty');
  // the shape pywebview's macOS bridge reads (webview/platforms/cocoa.py JSBridge: json.loads, then
  // js_bridge_call(window, funcName, params, id), which calls front(*params)), and the one name the window's
  // guard passes on (core/hostos/macos_window.py from_page, tests/test_window_bridge.py)
  assert.equal(typeof posts[0], 'string');
  const body = JSON.parse(posts[0] as string);
  assert.deepEqual(Object.keys(body).sort(), ['funcName', 'id', 'params']);
  assert.equal(body.funcName, 'front');
  assert.deepEqual(body.params, ['com.mitchellh.ghostty']);
  assert.equal(typeof body.id, 'string');
});

test('a start that opened nothing (a dry run, a refusal\'s answer) posts nothing', async () => {
  const posts = inTheWindow();
  answering({ ok: true, launched: false, how: 'start', argv: ['codex'] });
  await client.start('proj_1', { agent: 'codex', dry_run: true });
  answering({ ok: true, launched: true, front: null });
  await client.start('proj_1', { agent: 'codex' });
  assert.deepEqual(posts, []);
});

test('outside the window nothing is handed on and the start is answered as it is', async () => {
  // an ordinary browser
  g.window = {};
  answering({ ok: true, launched: true, front: 'com.openai.codex' });
  assert.equal((await client.start('p', { agent: 'codex' })).front, 'com.openai.codex');
  // the launcher's panel: its own handler (`orbit`, web/src/launcher/bridge.ts), never pywebview's
  const panel: unknown[] = [];
  g.window = { webkit: { messageHandlers: { orbit: { postMessage: (m: unknown) => { panel.push(m); } } } } };
  assert.equal((await client.start('p', { agent: 'codex' })).front, 'com.openai.codex');
  assert.deepEqual(panel, []);
});

test('a bridge that refuses the post does not fail the start', async () => {
  g.window = { webkit: { messageHandlers: { jsBridge: { postMessage: () => { throw new Error('gone'); } } } } };
  answering({ ok: true, launched: true, front: 'com.openai.codex' });
  assert.equal((await client.start('p', { agent: 'codex' })).launched, true);
});
