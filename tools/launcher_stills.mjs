// SPDX-License-Identifier: GPL-3.0-or-later
//
// Stills of the launcher's panel beside the prototype's (prototypes/launcher/index.html), at the same size, in one
// image each: the prototype's panel on the left, the built page's on the right. Runs its own headless Chromium
// (Playwright's, from PLAYWRIGHT_MODULE and CHROMIUM), one fresh context per still; nothing else is touched.
// The built page is served by tools/pages_dev.py (`launcher`, the invented home); the prototype is opened from
// its file. The built page's answers are rewritten for states, room left and agent counts the invented home
// cannot produce (tools/launcher_fanout.js), and every start or reveal it sends is a dry run.
//
//   node tools/launcher_stills.mjs [--out docs/build/launcher-shots] [--only name,name]
//       [--set search] [--scratch .scratch/pages] [--name launcher] [--dpr 1]
//
// `--set search`: words typed, found in what was said (docs/build/launcher-shots/search/). `--set start`: the picker
// with the desktop apps' lines (docs/build/launcher-shots/start/). `--set agents`: every agent found on the owner's
// machine in the picker (docs/build/launcher-shots/agents/). `--set picker`: the picker opened in a short panel
// (1, 2 or 3 rows in each tab, 3 or 10 agents, the index still filling), the build alone
// (docs/build/launcher-shots/picker/). `--set one-row`: the picker's one line per agent beside the build it replaced
// (`--before DIR`: the scratch folder of a server running that build, its own `launcher/url`), the other-place
// control and its tooltip, an app-only line, "Continue in", and the Sessions tab's "New session" with no project
// (docs/build/launcher-shots/one-row/). `--set new-session`: the Sessions tab's "New session" row, its picker, with a
// filter, ⌘N, while typing, in a short panel (docs/build/launcher-shots/new-session/). `--scratch` and `--name`:
// where tools/pages_dev.py's run keeps its address and invented home (a scratch under a `.claude/` folder hides every
// artifact: that is Claude Code's own folder, which the artifact rule leaves out). CHROMIUM may name Google Chrome.
//
// `--set send` (docs/build/launcher-shots/send/, docs/architecture.md §35): the Sessions tab's text area, always open,
// as option O of prototypes/launcher/send: at rest, a short task, a nine-line Chinese task (six lines, then it
// scrolls), the agent picker with words (a line that cannot take them, its reason), the project list, a session row
// selected with words, light English and dark Chinese. It needs no host and no Playwright: the built page
// (`--static`, default src/orbital_plugin/static) served by this script, the feed answered inside the page with
// invented agents, sessions and projects (the prototype's), Google Chrome headless with its own --user-data-dir over
// its debugging port (`--chrome`, `--port`). Every start is a dry run there.

import { createRequire } from 'node:module';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);
const argv = process.argv.slice(2);
const flag = (k) => { const i = argv.indexOf('--' + k); return i >= 0 ? argv[i + 1] : undefined; };
const SET = flag('set') ?? 'panel';
const OUT = resolve(ROOT, flag('out') ?? (SET === 'panel' ? 'docs/build/launcher-shots' : `docs/build/launcher-shots/${SET}`));
const ONLY = flag('only')?.split(',');
const DPR = +(flag('dpr') ?? 2);   // `--dpr 1`: stills at 1x (default 2x)
mkdirSync(OUT, { recursive: true });
if (SET === 'send') {
  const { sendStills } = await import('./launcher_send_stills.mjs');
  await sendStills({ root: ROOT, out: OUT, only: ONLY, dpr: DPR, flag });
  process.exit(0);
}
const PW = process.env.PLAYWRIGHT_MODULE ?? `${process.env.HOME}/.npm/_npx/9833c18b2d85bc59/node_modules/playwright`;
const EXE = process.env.CHROMIUM ?? `${process.env.HOME}/Library/Caches/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-mac-arm64/chrome-headless-shell`;
const { chromium } = require(PW);

const SCRATCH = join(resolve(ROOT, flag('scratch') ?? '.scratch/pages'), flag('name') ?? 'launcher');
const url = new URL(readFileSync(join(SCRATCH, 'url'), 'utf8').trim());
const HOME = join(SCRATCH, 'fixture/home');
const PROTO = pathToFileURL(join(ROOT, 'prototypes/launcher/index.html')).href;
const FANOUT = readFileSync(join(ROOT, 'tools/launcher_fanout.js'), 'utf8');
const BEFORE = flag('before') ? new URL(readFileSync(join(resolve(ROOT, flag('before')), flag('name') ?? 'launcher', 'url'), 'utf8').trim()) : null;
const BEFORE_HOME = flag('before') ? join(resolve(ROOT, flag('before')), flag('name') ?? 'launcher', 'fixture/home') : null;

/* each still: the prototype's settings and what is done in it (through its own window.L), the page's address and
   what a person does in it (real mouse and keys) */
const pickerProto = (i) => `L.openDD(document.querySelector('.item[data-i="${i}"] .am'), { mode: 'cont', s: L.RES()[${i}].s })`;
const STILLS = [
  { name: '01-sessions-light-en', proto: 'lang=en&theme=light&states=mixed', mine: 'lang=en&theme=light', vars: { agents: 8, states: 'mixed', quota: 'mixed' } },
  { name: '02-artifacts-light-en', proto: 'lang=en&theme=light&tab=artifacts', mine: 'lang=en&theme=light&tab=artifacts', vars: { agents: 8 } },
  { name: '03-projects-light-en', proto: 'lang=en&theme=light&tab=projects', mine: 'lang=en&theme=light&tab=projects', vars: { agents: 8 } },
  { name: '04-picker-light-en', proto: 'lang=en&theme=light&states=mixed', protoDo: [pickerProto(1)], mine: 'lang=en&theme=light', vars: { agents: 8, states: 'mixed', quota: 'mixed' },
    mineDo: [{ click: '.item[data-i="1"] .am' }] },
  { name: '05-narrowed-light-en', proto: 'lang=en&theme=light', protoDo: ["L.type('export')"], mine: 'lang=en&theme=light', vars: { agents: 8 }, mineDo: [{ type: 'export' }] },
  { name: '06-sessions-dark-zh', proto: 'lang=zh&theme=dark&states=mixed', mine: 'lang=zh&theme=dark', vars: { agents: 8, states: 'mixed', quota: 'mixed' } },
  { name: '07-projects-dark-zh', proto: 'lang=zh&theme=dark&tab=projects', mine: 'lang=zh&theme=dark&tab=projects', vars: { agents: 8 } },
  { name: '08-artifacts-dark-zh', proto: 'lang=zh&theme=dark&tab=artifacts', mine: 'lang=zh&theme=dark&tab=artifacts', vars: { agents: 8 } },
  { name: '09-picker-10-agents-dark-zh', proto: 'lang=zh&theme=dark&agents=10&states=mixed', protoDo: [pickerProto(0)], mine: 'lang=zh&theme=dark', vars: { agents: 10, states: 'mixed', quota: 'mixed' },
    mineDo: [{ click: '.item[data-i="0"] .am' }] },
  { name: '10-long-names-filter-light-zh', proto: 'lang=zh&theme=light', protoDo: ["L.setProj('p3')", 'L.setCur(1)'], mine: 'lang=zh&theme=light', vars: { agents: 8 },
    mineDo: [{ type: 'data-pipeline' }, { click: '.item[data-i="0"] .pj' }, { key: 'Escape' }, { key: 'ArrowDown' }] },
  { name: '11-picker-from-project-light-zh', proto: 'lang=zh&theme=light&tab=projects', protoDo: ['L.setCur(2)', "L.openDD(document.querySelector('.item[data-i=\"2\"] .pk'), { mode: 'fresh', p: L.RES()[2].p.id })"],
    mine: 'lang=zh&theme=light&tab=projects', vars: { agents: 8, quota: 'mixed' }, mineDo: [{ key: 'ArrowDown' }, { key: 'ArrowDown' }, { key: 'Enter' }] },
  { name: '12-sessions-material-on-light-en', proto: 'lang=en&theme=light&states=mixed', mine: 'lang=en&theme=light', mat: true, vars: { agents: 8, states: 'mixed', quota: 'mixed' } },
];

/* words typed: a session found by what was said (en light, zh dark), a title hit, an artifact found by what was said
   when it was written, nothing found. The prototype's own data has its own words for each. */
const SEARCH = [
  { name: '01-said-session-light-en', proto: 'lang=en&theme=light', protoDo: ["L.type('comments')"], mine: 'lang=en&theme=light', vars: { agents: 8 }, mineDo: [{ type: 'dead-letter' }] },
  { name: '02-said-session-dark-zh', proto: 'lang=zh&theme=dark', protoDo: ["L.type('幂等')"], mine: 'lang=zh&theme=dark', vars: { agents: 8 }, mineDo: [{ type: '手续费' }] },
  { name: '03-title-hit-light-en', proto: 'lang=en&theme=light', protoDo: ["L.type('draft')"], mine: 'lang=en&theme=light', vars: { agents: 8 }, mineDo: [{ type: 'nightly' }] },
  { name: '04-said-artifact-light-en', proto: 'lang=en&theme=light&tab=artifacts', protoDo: ["L.type('comments')"], mine: 'lang=en&theme=light&tab=artifacts', vars: { agents: 8 }, mineDo: [{ type: 'dead-letter' }] },
  { name: '05-said-artifact-dark-zh', proto: 'lang=zh&theme=dark&tab=artifacts', protoDo: ["L.type('comments')"], mine: 'lang=zh&theme=dark&tab=artifacts', vars: { agents: 8 }, mineDo: [{ type: '导出' }] },
  { name: '06-nothing-found-light-en', proto: 'lang=en&theme=light', protoDo: ["L.type('zzqxwv')"], mine: 'lang=en&theme=light', vars: { agents: 8 }, mineDo: [{ type: 'zzqxwv' }] },
];

/* where an agent opens: the picker with the Claude and Codex desktop apps as short lines under their command lines
   (docs/build/launcher-shots/start/), the prototype's ten agents (its eight and the two apps) beside the build's eight
   with those two apps here. The build preselects where a new session lands (Codex: its app) and, for a continue, where
   the session ran; the prototype preselects nothing. */
const APPS = { 'claude-code': 'cli', codex: 'app' };
const START = [
  { name: '01-continue-picker-light-en', proto: 'lang=en&theme=light&agents=10&states=mixed', protoDo: [pickerProto(1)], mine: 'lang=en&theme=light',
    vars: { agents: 8, states: 'mixed', quota: 'mixed', apps: APPS }, mineDo: [{ click: '.item[data-i="1"] .am' }] },
  { name: '02-continue-picker-dark-zh', proto: 'lang=zh&theme=dark&agents=10&states=mixed', protoDo: [pickerProto(0)], mine: 'lang=zh&theme=dark',
    vars: { agents: 8, states: 'mixed', quota: 'mixed', apps: APPS }, mineDo: [{ click: '.item[data-i="0"] .am' }] },
  { name: '03-new-in-project-light-zh', proto: 'lang=zh&theme=light&agents=10&tab=projects', protoDo: ['L.setCur(2)', "L.openDD(document.querySelector('.item[data-i=\"2\"] .pk'), { mode: 'fresh', p: L.RES()[2].p.id })"],
    mine: 'lang=zh&theme=light&tab=projects', vars: { agents: 8, quota: 'mixed', apps: APPS }, mineDo: [{ key: 'ArrowDown' }, { key: 'ArrowDown' }, { key: 'Enter' }] },
  { name: '05-new-from-filter-app-learned-light-en', proto: 'lang=en&theme=light&agents=10', protoDo: ["L.setProj('p1')", "document.querySelector('.newb').click()"],
    mine: 'lang=en&theme=light', vars: { agents: 8, quota: 'mixed', apps: { 'claude-code': 'app', codex: 'app' } },
    mineDo: [{ click: '.item[data-i="0"] .pj' }, { click: '.newb' }] },
  { name: '04-new-in-project-dark-en', proto: 'lang=en&theme=dark&agents=10&tab=projects', protoDo: ['L.setCur(0)', "L.openDD(document.querySelector('.item[data-i=\"0\"] .pk'), { mode: 'fresh', p: L.RES()[0].p.id })"],
    mine: 'lang=en&theme=dark&tab=projects', vars: { agents: 8, quota: 'mixed', apps: APPS }, mineDo: [{ key: 'Enter' }] },
];

/* every agent found on the owner's machine (docs/build/launcher-shots/agents/): the picker for a new session lists
   the seventeen that start here (CodeBuddy CN on its app only), the person's used first, scrolled inside the picker;
   a continue lists only the three a session can be continued in. Beside the prototype's ten-agent picker. */
const SCROLL_DD = "document.querySelector('.dd .dds').scrollTop = 1e6";
const AGENTS = [
  { name: '01-new-session-all-agents-light-en', proto: 'lang=en&theme=light&agents=10&tab=projects',
    protoDo: ['L.setCur(2)', "L.openDD(document.querySelector('.item[data-i=\"2\"] .pk'), { mode: 'fresh', p: L.RES()[2].p.id })"],
    mine: 'lang=en&theme=light&tab=projects', vars: { agents: 'all', quota: 'mixed' }, mineDo: [{ key: 'ArrowDown' }, { key: 'ArrowDown' }, { key: 'Enter' }] },
  { name: '02-new-session-all-agents-scrolled-light-en', proto: 'lang=en&theme=light&agents=10&tab=projects',
    protoDo: ['L.setCur(2)', "L.openDD(document.querySelector('.item[data-i=\"2\"] .pk'), { mode: 'fresh', p: L.RES()[2].p.id })"],
    mine: 'lang=en&theme=light&tab=projects', vars: { agents: 'all', quota: 'mixed' },
    mineDo: [{ key: 'ArrowDown' }, { key: 'ArrowDown' }, { key: 'Enter' }, { eval: SCROLL_DD }] },
  { name: '03-new-session-all-agents-dark-zh', proto: 'lang=zh&theme=dark&agents=10&tab=projects',
    protoDo: ['L.setCur(0)', "L.openDD(document.querySelector('.item[data-i=\"0\"] .pk'), { mode: 'fresh', p: L.RES()[0].p.id })"],
    mine: 'lang=zh&theme=dark&tab=projects', vars: { agents: 'all', quota: 'mixed' }, mineDo: [{ key: 'Enter' }] },
  { name: '04-new-session-all-agents-scrolled-dark-zh', proto: 'lang=zh&theme=dark&agents=10&tab=projects',
    protoDo: ['L.setCur(0)', "L.openDD(document.querySelector('.item[data-i=\"0\"] .pk'), { mode: 'fresh', p: L.RES()[0].p.id })"],
    mine: 'lang=zh&theme=dark&tab=projects', vars: { agents: 'all', quota: 'mixed' }, mineDo: [{ key: 'Enter' }, { eval: SCROLL_DD }] },
  { name: '05-continue-only-where-it-can-reach-light-en', proto: 'lang=en&theme=light&agents=10&states=mixed', protoDo: [pickerProto(1)],
    mine: 'lang=en&theme=light', vars: { agents: 'all', states: 'mixed', quota: 'mixed' }, mineDo: [{ click: '.item[data-i="1"] .am' }] },
  { name: '06-continue-only-where-it-can-reach-dark-zh', proto: 'lang=zh&theme=dark&agents=10&states=mixed', protoDo: [pickerProto(0)],
    mine: 'lang=zh&theme=dark', vars: { agents: 'all', states: 'mixed', quota: 'mixed' }, mineDo: [{ click: '.item[data-i="0"] .am' }] },
];
/* the picker in a short panel: it has its whole height, the panel growing under it (logic.ts fitPicker); the build
   alone, framed by the panel as the launcher's window is (a picker past the panel's edge would be cut, as there) */
const PICKER = [];
for (const [lang, theme] of [['en', 'light'], ['zh', 'dark']]) {
  for (const n of [1, 2, 3]) {
    for (const ag of [3, 10]) {
      const vars = { agents: ag, quota: 'mixed', apps: { 'claude-code': 'cli', codex: 'app' }, rows: n, filling: n === 1 };
      const mine = `lang=${lang}&theme=${theme}`;
      PICKER.push({ name: `s-${n}row-${ag}ag-${theme}-${lang}`, mine, vars, mineDo: [{ click: `.item[data-i="${n - 1}"] .am` }] });
      PICKER.push({ name: `p-${n}row-${ag}ag-${theme}-${lang}`, mine: mine + '&tab=projects', vars, mineDo: [{ click: `.item[data-i="${n - 1}"] .t1` }] });
      PICKER.push({ name: `a-${n}row-${ag}ag-${theme}-${lang}`, mine: mine + '&tab=artifacts', vars,
        mineDo: [{ click: '.item[data-i="0"] .pj' }, { click: '.newb' }] });
    }
  }
}

/* one line per agent: the build it replaced on the left (`before`), else the build alone */
const LONG = { names: { 'claude-code': 'Claude Code (Opus, the long name of a custom setup)' } };
const NEWP = [{ key: 'ArrowDown' }, { key: 'ArrowDown' }, { key: 'Enter' }];       // the Projects tab: a project's picker
const ONE_ROW = [];
for (const [lang, theme] of [['en', 'light'], ['zh', 'dark']]) {
  const mine = `lang=${lang}&theme=${theme}`, k = `${theme}-${lang}`;
  ONE_ROW.push(
    { name: `01-new-3-agents-${k}`, before: true, mine: mine + '&tab=projects', vars: { agents: 3, quota: 'mixed', apps: { 'claude-code': 'cli', codex: 'app' } }, mineDo: NEWP },
    { name: `02-new-every-agent-${k}`, before: true, mine: mine + '&tab=projects', vars: { agents: 'all', quota: 'mixed', apps: { codex: 'app' } }, mineDo: NEWP },
    { name: `03-new-every-agent-scrolled-app-only-${k}`, before: true, mine: mine + '&tab=projects', vars: { agents: 'all', quota: 'mixed', apps: { codex: 'app' } },
      mineDo: [...NEWP, { eval: "document.querySelector('.dd .dds').scrollTop = 1e6" }] },
    { name: `04-continue-in-${k}`, before: true, mine, vars: { agents: 'all', states: 'mixed', quota: 'mixed', apps: { codex: 'app' } },
      mineDo: [{ click: '.item[data-i="1"] .am' }] },
    { name: `05-control-tooltip-app-${k}`, alone: true, mine: mine + '&tab=projects', vars: { agents: 3, quota: 'mixed', apps: { 'claude-code': 'cli', codex: 'app' }, terminal: 'Ghostty' },
      mineDo: [...NEWP, { hover: '.dd .ddi[data-ag="claude-code"] .op', wait: 700 }] },
    { name: `06-control-tooltip-terminal-learned-app-${k}`, alone: true, mine: mine + '&tab=projects',
      vars: { agents: 3, quota: 'mixed', apps: { 'claude-code': 'cli', codex: 'app' }, terminal: 'Ghostty' },
      mineDo: [...NEWP, { hover: '.dd .ddi[data-ag="codex"] .op', wait: 700 }] },
    { name: `07-long-name-${k}`, alone: true, mine: mine + '&tab=projects', vars: { agents: 'all', quota: 'mixed', apps: { codex: 'app' }, ...LONG }, mineDo: NEWP },
    { name: `08-sessions-new-no-project-${k}`, alone: true, mine, vars: { agents: 'all', states: 'mixed', quota: 'mixed', apps: { codex: 'app' } } },
    { name: `09-sessions-new-picker-${k}`, alone: true, mine, vars: { agents: 'all', quota: 'mixed', apps: { codex: 'app' } }, mineDo: [{ click: '.item.nw' }] },
    { name: `10-sessions-new-with-filter-${k}`, alone: true, mine, vars: { agents: 'all', quota: 'mixed', apps: { codex: 'app' } },
      mineDo: [{ click: '.item[data-i="0"] .pj' }, { click: '.item.nw' }] },
    { name: `11-default-learned-app-${k}`, alone: true, mine, vars: { agents: 3, quota: 'mixed', apps: { 'claude-code': 'app', codex: 'app' } } },
  );
  for (const n of [1, 2, 3]) {
    ONE_ROW.push({ name: `12-short-${n}row-new-picker-${k}`, alone: true, mine,
      vars: { agents: 'all', quota: 'mixed', apps: { codex: 'app' }, rows: n, filling: n === 1 }, mineDo: [{ click: '.item.nw' }] });
  }
}

/* "New session" as the Sessions tab's first row: at rest (the cursor on the newest session), selected with ↑, its
   picker open (the cursor on the agent used last with room: Codex, used last, learned at its app), with a project
   filter on, opened by ⌘N from another tab, pinned while typing finds nothing, and its picker in a short panel */
const NEW_SESSION = [];
for (const [lang, theme] of [['en', 'light'], ['zh', 'dark']]) {
  const mine = `lang=${lang}&theme=${theme}`, k = `${theme}-${lang}`;
  const vars = { agents: 'all', states: 'mixed', quota: 'mixed', apps: { codex: 'app' } };
  NEW_SESSION.push(
    { name: `01-row-at-rest-${k}`, alone: true, mine, vars },
    { name: `02-row-selected-${k}`, alone: true, mine, vars, mineDo: [{ key: 'ArrowUp' }] },
    { name: `03-picker-on-most-used-${k}`, alone: true, mine, vars, mineDo: [{ click: '.item.nw' }] },
    { name: `04-with-filter-${k}`, alone: true, mine, vars, mineDo: [{ click: '.item[data-i="0"] .pj' }, { key: 'ArrowUp' }] },
    { name: `05-with-filter-picker-${k}`, alone: true, mine, vars, mineDo: [{ click: '.item[data-i="0"] .pj' }, { click: '.item.nw' }] },
    { name: `06-cmd-n-from-projects-${k}`, alone: true, mine: mine + '&tab=projects', vars, mineDo: [{ key: 'Meta+n' }] },
    { name: `07-typed-nothing-found-${k}`, alone: true, mine, vars, mineDo: [{ type: 'zzqxwv', wait: 700 }] },
  );
  for (const n of [1, 2, 3]) {
    NEW_SESSION.push({ name: `08-short-${n}row-picker-${k}`, alone: true, mine,
      vars: { ...vars, rows: n, filling: n === 1 }, mineDo: [{ click: '.item.nw' }] });
  }
}

const b = await chromium.launch({ executablePath: EXE });
const shot = async (side, s) => {
  const ctx = await b.newContext({ viewport: { width: 1400, height: 980 }, deviceScaleFactor: DPR, reducedMotion: 'reduce' });
  const p = await ctx.newPage();
  const errors = [];
  p.on('pageerror', (e) => errors.push(e.message));
  let sel;
  if (side === 'proto') {
    await p.goto(`${PROTO}?v=a&screen=1280&unread=some&quota=mixed&projecticon=a&material=${s.mat ? 'on' : 'off'}&${s.proto}`
      + (/tab=/.test(s.proto) ? '' : '&tab=sessions'));
    await p.waitForTimeout(400);
    for (const code of s.protoDo ?? []) { await p.evaluate(code); await p.waitForTimeout(150); }
    await p.evaluate('L.endMorph(false)');
    sel = '#panel';
  } else {
    await p.addInitScript(`window.__shotVars = ${JSON.stringify({ ...(s.vars ?? {}), ...(side === 'before' ? { old: true } : {}) })};\n${FANOUT}`);
    const [u, home] = side === 'before' ? [BEFORE, BEFORE_HOME] : [url, HOME];
    await p.goto(`${u.origin}/launcher.html?token=${u.searchParams.get('token')}&home=${encodeURIComponent(home)}${s.mat ? '' : '&mat=off'}&${s.mine}`);
    await p.waitForSelector('.list .item, .list .empty');
    await p.waitForTimeout(400);
    for (const a of s.mineDo ?? []) {
      if (a.click) await p.click(a.click);
      if (a.type) await p.keyboard.type(a.type);
      if (a.key) await p.keyboard.press(a.key);
      if (a.eval) await p.evaluate(a.eval);
      if (a.hover) await p.hover(a.hover);
      await p.waitForTimeout(a.wait ?? 400);
    }
    sel = '.panel';
    if (s.alone) {
      const r = await p.evaluate(() => { const x = document.querySelector('.panel').getBoundingClientRect(), d = document.querySelector('.dd')?.getBoundingClientRect();
        return { x: x.left, y: x.top, w: x.width, h: x.height, ddTop: d?.top ?? null, ddBottom: d?.bottom ?? null }; });
      const png = await p.screenshot({ clip: { x: r.x - 22, y: r.y - 22, width: r.w + 44, height: r.h + 44 } });
      const fits = r.ddTop == null ? null : r.ddTop >= r.y - 0.5 && r.ddBottom <= r.y + r.h + 0.5;
      await ctx.close();
      return { png, r, errors, facts: { fits, panel: Math.round(r.h), picker: r.ddTop == null ? null : Math.round(r.ddBottom - r.ddTop) } };
    }
  }
  if (!(s.mineDo ?? []).some((a) => a.hover)) { await p.mouse.move(2, 2); await p.waitForTimeout(250); }
  const r = await p.evaluate((q) => { const x = document.querySelector(q).getBoundingClientRect(); return { x: x.left, y: x.top, w: x.width, h: x.height }; }, sel);
  const M = 22;
  const png = await p.screenshot({ clip: { x: r.x - M, y: r.y - M, width: r.w + 2 * M, height: r.h + 2 * M } });
  const facts = side !== 'proto' ? await p.evaluate(() => ({ rows: document.querySelectorAll('.item').length, sent: window.__launcher }))
    : { rows: await p.evaluate(() => document.querySelectorAll('#list .item').length) };
  await ctx.close();
  return { png, r, errors, facts };
};

for (const s of { search: SEARCH, start: START, agents: AGENTS, picker: PICKER.map((x) => ({ ...x, alone: true })), 'one-row': ONE_ROW,
  'new-session': NEW_SESSION }[SET] ?? STILLS) {
  if (ONLY && !ONLY.includes(s.name)) continue;
  if (s.alone) {
    const m = await shot('mine', s);
    writeFileSync(join(OUT, s.name + '.png'), m.png);
    console.log(s.name, JSON.stringify({ ...m.facts, errors: m.errors }));
    continue;
  }
  const before = s.before && BEFORE;
  const a = await shot(before ? 'before' : 'proto', before ? { ...s, mineDo: s.beforeDo ?? s.mineDo } : s), m = await shot('mine', s);
  const ctx = await b.newContext({ viewport: { width: 1300, height: 800 }, deviceScaleFactor: DPR });
  const p = await ctx.newPage();
  const img = (x) => `data:image/png;base64,${x.png.toString('base64')}`;
  await p.setContent(`<body style="margin:0;background:#C9CCD2;font:12px -apple-system,sans-serif;color:#555">
    <div id="pair" style="display:inline-flex;gap:16px;padding:12px;align-items:flex-start;background:#C9CCD2">
      <figure style="margin:0"><figcaption style="padding:0 0 6px 22px">${before ? 'before (two lines per agent)' : 'prototype'}</figcaption><img src="${img(a)}" style="display:block;width:${a.r.w + 44}px"></figure>
      <figure style="margin:0"><figcaption style="padding:0 0 6px 22px">build</figcaption><img src="${img(m)}" style="display:block;width:${m.r.w + 44}px"></figure>
    </div></body>`);
  await p.waitForTimeout(150);
  writeFileSync(join(OUT, s.name + '.png'), await p.locator('#pair').screenshot());
  await ctx.close();
  console.log(s.name, JSON.stringify({ proto: [a.r.w, a.r.h, a.facts.rows], build: [m.r.w, m.r.h, m.facts.rows], errors: [...a.errors, ...m.errors], sent: m.facts.sent }));
}
await b.close();
