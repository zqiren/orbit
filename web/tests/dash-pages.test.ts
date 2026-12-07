// SPDX-License-Identifier: GPL-3.0-or-later
//
// What the night sweep of the dashboard's pages found broken, from the files as they are:
//   node --test web/tests/dash-pages.test.ts      (tests/test_launcher_panel.py runs every file here)

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const WEB = join(dirname(fileURLToPath(import.meta.url)), '..');
const REPO = join(WEB, '..');
const read = (p: string) => readFileSync(join(REPO, p), 'utf8');

test('setup draws every agent\'s mark from the marks the build carries, not an address the host does not serve', () => {
  // The app's table names /agents/<file>.svg for every agent it knows; its public folder (the build's) has two.
  const icons = read('vendor/web/src/utils/agentIcons.ts');
  const served = new Set(readdirSync(join(REPO, 'vendor/web/public/agents')));
  const named = [...icons.matchAll(/src: '\/agents\/([^']+)'/g)].map((m) => m[1]);
  const unserved = named.filter((f) => !served.has(f));
  assert.ok(unserved.length > 0, 'the app\'s table names marks its public folder does not carry');
  // every one of those is a fitted mark of the pages' own (shared/marks), which markSrc gives
  const own = new Set(readdirSync(join(WEB, 'src/shared/marks')));
  for (const f of unserved) assert.ok(own.has(f), `${f}: a mark in shared/marks`);
  // and setup's agent rows take their mark from there, MessageAvatar only for a monogram
  const step = read('web/src/setup/AgentsStep.tsx');
  assert.match(step, /import \{[^}]*\bmarkSrc\b[^}]*\} from '\.\.\/shared\/agents'/);
  assert.doesNotMatch(step, /<MessageAvatar variant="agent" agentHandle=\{a\.slug\} \/>/);
});

test('the project page\'s Start "…" closes on Escape and on a press outside it, as Continue in\'s "…" does', () => {
  const page = read('web/src/dashboard/project/ProjectPage.tsx');
  const facts = page.slice(page.indexOf('function Facts('));
  // the pop's own closing: an effect while it is open, Escape and a press outside its wrap
  const effect = /useEffect\(\(\) => \{\s*if \(!more\) return;[\s\S]*?\}, \[[^\]]*\bmore\b[^\]]*\]\);/.exec(facts)?.[0] ?? '';
  assert.ok(effect, 'an effect that runs while Start\'s "…" is open');
  assert.match(effect, /'Escape'/);
  assert.match(effect, /addEventListener\('pointerdown'/);
  assert.match(effect, /setMore\(false\)/);
  assert.match(facts, /<span className="agmore" ref=\{moreWrap\}>/);
});

test('the file page\'s quiet search keeps its chip\'s button out of the Tab order while it is out of sight', () => {
  // closed and quiet (the file page's one header) the search is drawn at opacity 0: a focused button there is invisible
  const css = read('web/src/shared/dashboard.css');
  assert.match(css, /\.of \.qs\[data-quiet\]\[data-open="false"\] \{ opacity: 0; pointer-events: none; \}/);
  const search = read('web/src/shared/Search.tsx');
  const chip = /<span className="chip"[\s\S]*?<\/span>\s*\)\}/.exec(search)?.[0] ?? '';
  assert.match(chip, /tabIndex=\{quiet && !open_ \? -1 : undefined\}/);
});

test('the front page\'s latest rows keep their file\'s icon whole beside a very long name', () => {
  // the file button is a flex row whose name is cut with an ellipsis; its 14 px icon must not shrink with it
  // (a 200-character name drew it 2.5 px wide at 1200 and 1.1 px at 390)
  const css = read('web/src/shared/dashboard.css');
  assert.match(css, /\.of \.lrow \.lf \{ display: inline-flex;/);
  assert.match(css, /\.of \.lrow \.lf \.ic \{ flex: none; \}/);
});

// The pages' words (docs/build/pages-dev.md): "Sessions", never "Conversations" (会话, never 对话); "continue", never
// "resume". Two strings say 对话 / "conversation" for something that is not a session, and keep it: the Record hint's
// 一轮对话 (a round: "When a round changes files"), and the heading of the recap block the app writes into a session
// it continues ("Conversation so far": the messages carried in, as the app's own text names them, session/appTexts.ts).
const NOT_A_SESSION = new Set(['project.record.hint', 'session.app.recap']);

test('every string the pages and setup show says session and continue, never conversation, chat or resume', async () => {
  const tables = ['shared/strings.ts', 'dashboard/front/strings.ts', 'dashboard/project/strings.ts',
    'dashboard/session/strings.ts', 'dashboard/file/strings.ts', 'dashboard/you/strings.ts', 'dashboard/pictures/strings.ts'];
  const bad: string[] = [];
  for (const f of tables) {
    const mod = await import(join(WEB, 'src', f));
    const table = Object.values(mod)[0] as Record<string, { zh: string; en: string }>;
    for (const [k, { zh, en }] of Object.entries(table)) {
      if (NOT_A_SESSION.has(k)) continue;
      if (/conversation|\bchats?\b|resum/i.test(en) || /对话|恢复/.test(zh)) bad.push(`${k}: ${zh} / ${en}`);
    }
  }
  assert.deepEqual(bad, []);
  // setup's count under each agent is its sessions, in the words the other pages count sessions with
  const shared = (await import(join(WEB, 'src/shared/strings.ts'))).SHARED_STRINGS;
  const front = (await import(join(WEB, 'src/dashboard/front/strings.ts'))).FRONT_STRINGS;
  assert.deepEqual(shared['plugin.agents.sessions.one'], front['front.sessionsN.one']);
  assert.deepEqual(shared['plugin.agents.sessions.other'], front['front.sessionsN.other']);
  assert.match(read('web/src/setup/AgentsStep.tsx'), /'plugin\.agents\.sessions\.one' : 'plugin\.agents\.sessions\.other'/);
});
