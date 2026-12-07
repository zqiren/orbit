// SPDX-License-Identifier: GPL-3.0-or-later
//
// Measures every agent mark as the launcher draws it, in headless Chrome, and fails when one is off:
//   - the glyph's optical size (the square root of the area of its outline's convex hull, tools/fit_marks.mjs) against
//     the median of its list, and the centre of its drawn bounding box against its tile's centre;
//   - the tiles of one list: one outer size;
//   - the picker's rows (one per agent, its mark the app's own icon where the row opens the app): one icon column (left
//     edge, centre, size), the names on one left edge and centred on their tile, no two icons nearer than 4 px; an
//     app's own icon filling its tile;
//   - the other-place control at a row's end: one column (left edge, centre), one size, centred on its row, at least
//     4 px from the meters and from the name (in English and Chinese, with a long name), its app icon filling its tile;
//   - in dark, no glyph near black (a black mark vanishes on the dark tile).
// In the picker (every agent, both desktop apps), the session rows (28 px) and the Projects rows' bare logos (18 px).
//
// What is measured is what is drawn: the page is shot at 4x on a transparent background with the tiles' surface,
// water and edge hidden, and each glyph is the pixels left in its tile (tools/marks_measure.mjs). An image mark and
// an inline one are measured the same way.
//
//   node tools/marks_check.mjs [--scratch DIR] [--name launcher] [--json out.json] [--theme light|dark] [--dump DIR]
//
// The page is served by tools/pages_dev.py (`--scratch DIR NAME`), on invented data. Exit 1 when anything is past
// its tolerance. CHROMIUM may name Google Chrome; PLAYWRIGHT_MODULE where Playwright is.

import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { launch, luminance, measureRects } from './marks_measure.mjs';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const argv = process.argv.slice(2);
const flag = (k) => { const i = argv.indexOf('--' + k); return i >= 0 ? argv[i + 1] : undefined; };
const SCRATCH = join(resolve(ROOT, flag('scratch') ?? '.scratch/pages'), flag('name') ?? 'launcher');
const url = new URL(readFileSync(join(SCRATCH, 'url'), 'utf8').trim());
const HOME = join(SCRATCH, 'fixture/home');
const FANOUT = readFileSync(join(ROOT, 'tools/launcher_fanout.js'), 'utf8');
const THEMES = flag('theme') ? [flag('theme')] : ['light', 'dark'];
const DPR = 4;

/* tolerances: optical size within 4% of its list's median; the glyph's centre within 2% of the tile's size of the
   tile's centre; one list's tiles one size to .25 px; a row's name centred on its tile to .75 px; icons 4 px apart;
   in dark a glyph's mean colour at least .05 luminance (near black is below .01) */
const TOL = { size: 0.04, centre: 0.02, tile: 0.25, line: 0.75, gap: 4, dark: 0.05 };

/* hide everything but the glyphs: the tiles' surface, water and edge, and every surface behind them */
const BARE = `
  html, body, .lp, .panel, .dd, .dds, .ddi, .item, .row { background: transparent !important; box-shadow: none !important;
    backdrop-filter: none !important; -webkit-backdrop-filter: none !important; }
  .mk > .sf, .mk > .wat { visibility: hidden !important; }
  .mk::after, .mk::before { display: none !important; }
  .bdg, .dd .ddh, .dd .nm, .dd .mtw, .row .tx, .row .tc, .row .pj, .ctx { visibility: hidden !important; }
  .dd .dds { max-height: none !important; overflow: visible !important; } .list { max-height: none !important; }`;

const b = await launch();
const fails = [];
const report = {};
const fmt = (v) => (Math.round(v * 100) / 100).toFixed(2);

async function open(theme, tab, vars, steps, lang = 'en') {
  const ctx = await b.newContext({ viewport: { width: 900, height: 1200 }, deviceScaleFactor: DPR, reducedMotion: 'reduce' });
  const p = await ctx.newPage();
  await p.addInitScript(`window.__shotVars = ${JSON.stringify(vars)};\n${FANOUT}`);
  await p.goto(`${url.origin}/launcher.html?token=${url.searchParams.get('token')}&home=${encodeURIComponent(HOME)}&mat=off&lang=${lang}&theme=${theme}${tab ? '&tab=' + tab : ''}`);
  await p.waitForSelector('.list .item, .list .empty');
  await p.waitForTimeout(400);
  for (const s of steps) { if (s.key) await p.keyboard.press(s.key); await p.waitForTimeout(400); }
  return { ctx, p };
}

/* every tile under each selector, measured from one shot of the page (so a row drawn again in between cannot move a
   tile under its crop); the picker's list unrolled so every tile is on screen at once */
async function glyphs(p, sels, extra = '') {
  if (flag('zoom')) await zoom(p, sels[0]);
  await p.addStyleTag({ content: BARE + extra });
  await p.waitForTimeout(600);
  const out = await p.evaluate((qs) => qs.map((q) => [...document.querySelectorAll(q)].map((e) => {
    const r = e.getBoundingClientRect();
    return { x: r.left, y: r.top, w: r.width, h: r.height,
      who: e.closest('[data-ag]')?.dataset.ag ?? e.closest('.ddi')?.querySelector('.nm span')?.textContent ?? e.closest('.item')?.querySelector('.t1')?.textContent ?? '' };
  })), sels);
  const png = await p.screenshot({ omitBackground: true, fullPage: true, animations: 'disabled' });
  if (flag('dump')) writeFileSync(join(resolve(ROOT, flag('dump')), sels[0].replace(/[^a-z0-9]+/gi, '_') + '.png'), png);
  const flat = out.flat(), g = await measureRects(p, png, flat, DPR);
  let k = 0;
  return out.map((list) => list.map((box) => ({ box, g: g[k++] })));
}

/* `--zoom DIR`: the column of those tiles as drawn (surface, water, edge), with the names beside them, at 4x */
let ZN = 0;
async function zoom(p, sel) {
  const r = await p.evaluate((q) => {
    const all = [...document.querySelectorAll(q)].map((e) => e.getBoundingClientRect());
    if (!all.length) return null;
    const pick = document.querySelector('.dd .dds');
    if (pick && q.startsWith('.dd')) { pick.style.maxHeight = 'none'; pick.style.overflow = 'visible'; }
    const box = (q.startsWith('.dd') ? document.querySelector('.dd') : document.querySelector('.list')).getBoundingClientRect();
    const xs = all.map((a) => a.left), x0 = Math.min(...xs) - 12;
    const wide = q.includes('pam') ? Math.max(...all.map((a) => a.right)) - x0 + 12 : 190;
    return { x: Math.max(0, x0), y: box.top, width: wide, height: Math.min(box.height + 200, 1100) };
  }, sel);
  if (!r) return;
  await p.waitForTimeout(300);
  const r2 = await p.evaluate((q) => { const b = (q.startsWith('.dd') ? document.querySelector('.dd') : document.querySelector('.list')).getBoundingClientRect(); return b.height; }, sel);
  r.height = Math.min(r2, 1150);
  const name = `${String(++ZN).padStart(2, '0')}-${sel.startsWith('.dd') ? 'picker' : sel.includes('pam') ? 'projects' : 'sessions'}-${await p.evaluate(() => document.documentElement.dataset.theme || 'light')}`;
  writeFileSync(join(resolve(ROOT, flag('zoom')), name + '.png'), await p.screenshot({ clip: r, animations: 'disabled' }));
}

function judge(set, list, theme) {
  const seen = new Set(), ok = list.filter((o) => o.g && !seen.has(o.box.who) && seen.add(o.box.who));
  const tiles = [...new Set(ok.map((o) => +fmt(o.box.w)))];
  const opt = ok.map((o) => Math.sqrt(o.g.hull)).sort((x, y) => x - y);
  const med = opt[Math.floor(opt.length / 2)];
  const rows = ok.map((o) => {
    const size = Math.sqrt(o.g.hull), dx = o.g.cx - o.g.W / 2, dy = o.g.cy - o.g.H / 2, lum = luminance(o.g.rgb);
    const bad = [];
    if (Math.abs(size / med - 1) > TOL.size) bad.push(`optical ${fmt(size)} against ${fmt(med)}`);
    if (Math.hypot(dx, dy) > TOL.centre * o.box.w) bad.push(`centre off by ${fmt(dx)}, ${fmt(dy)}`);
    if (theme === 'dark' && lum < TOL.dark) bad.push(`near black in dark (luminance ${lum.toFixed(3)})`);
    if (bad.length) fails.push(`${set}: ${o.box.who} ${bad.join('; ')}`);
    return { who: o.box.who, tile: +fmt(o.box.w), bbox: [+fmt(o.g.w), +fmt(o.g.h)], optical: +fmt(size), dx: +fmt(dx), dy: +fmt(dy), luminance: +lum.toFixed(3) };
  });
  if (tiles.length > 1 && Math.max(...tiles) - Math.min(...tiles) > TOL.tile) fails.push(`${set}: tiles of ${tiles.join(', ')} px`);
  const sizes = rows.map((r) => r.optical);
  report[set] = { median: +fmt(med), spread: [Math.min(...sizes), Math.max(...sizes)], rows };
  console.log(`\n${set}  optical ${fmt(Math.min(...sizes))}..${fmt(Math.max(...sizes))} (median ${fmt(med)}, ${fmt((Math.max(...sizes) / Math.min(...sizes) - 1) * 100)}% apart), tiles ${tiles.join(', ')}`);
  for (const r of rows) console.log(`  ${r.who.slice(0, 22).padEnd(22)} tile ${fmt(r.tile)}  box ${fmt(r.bbox[0])}x${fmt(r.bbox[1])}  optical ${fmt(r.optical)}  centre ${fmt(r.dx)}, ${fmt(r.dy)}  luminance ${r.luminance}`);
}

/* an app's own icon fills its tile (cut to its own shape, marks.ts trimIcon) */
function apps(set, list) {
  for (const o of list) {
    if (!o.g) continue;
    const short = Math.min(o.g.w, o.g.h);
    if (short < o.box.w - 1) fails.push(`${set}: ${o.box.who}'s icon fills ${fmt(o.g.w)}x${fmt(o.g.h)} of a ${fmt(o.box.w)} px tile`);
    console.log(`  app icon ${fmt(o.g.w)}x${fmt(o.g.h)} in a ${fmt(o.box.w)} px tile`);
  }
}

/* the picker's rows: one icon column (left edge, centre, size), the names on one left edge, each centred on its tile,
   no two icons touching */
async function rows(p, set) {
  const r = await p.evaluate(() => [...document.querySelectorAll('.dd .ddi')].filter((x) => !x.classList.contains('nw')).map((x) => {
    const m = x.querySelector('.mc > .mk, .mc > svg'), n = x.querySelector('.nm > span');
    const a = m.getBoundingClientRect(), t = n.getBoundingClientRect(), mc = x.querySelector('.mc').getBoundingClientRect();
    return { who: (x.classList.contains('sub') ? 'app: ' : '') + n.textContent, icon: { l: a.left, t: a.top, w: a.width, h: a.height, cy: a.top + a.height / 2, cx: a.left + a.width / 2 },
      col: { l: mc.left, cx: mc.left + mc.width / 2, cy: mc.top + mc.height / 2 }, text: { l: t.left, cy: t.top + t.height / 2 } };
  }));
  const tiles = r.filter((x) => x.icon.w >= 20);   // the tiles, the apps' icons with them (not the window glyph)
  const spread = (v) => Math.max(...v) - Math.min(...v);
  const out = { colLeft: +fmt(spread(r.map((x) => x.col.l))), iconLeft: +fmt(spread(tiles.map((x) => x.icon.l))), iconCentre: +fmt(spread(r.map((x) => x.icon.cx))),
    textLeft: +fmt(spread(r.map((x) => x.text.l))), sizes: [...new Set(tiles.map((x) => +fmt(x.icon.w)))], gaps: [], offCentre: [], pitch: [] };
  for (let k = 0; k < r.length; k++) {
    const x = r[k];
    if (Math.abs(x.text.cy - x.col.cy) > TOL.line) out.offCentre.push(`${x.who} ${fmt(x.text.cy - x.col.cy)}`);
    if (k) {
      out.gaps.push(+fmt(x.icon.t - (r[k - 1].icon.t + r[k - 1].icon.h)));
      out.pitch.push(+fmt(x.col.cy - r[k - 1].col.cy));
    }
  }
  if (out.iconLeft > TOL.tile) fails.push(`${set}: icons' left edges spread ${out.iconLeft} px`);
  if (out.iconCentre > TOL.tile) fails.push(`${set}: icons' centres spread ${out.iconCentre} px`);
  if (out.textLeft > TOL.tile) fails.push(`${set}: names' left edges spread ${out.textLeft} px`);
  if (out.sizes.length > 1) fails.push(`${set}: icons of ${out.sizes.join(', ')} px`);
  if (out.offCentre.length) fails.push(`${set}: names off their tile's centre line: ${out.offCentre.join(', ')}`);
  const near = r.slice(1).map((x, k) => [x, out.gaps[k]]).filter(([, g]) => g < TOL.gap);
  for (const [x, g] of near) fails.push(`${set}: ${x.who}'s icon ${fmt(g)} px from the one above`);
  if (spread(out.pitch) > TOL.tile) fails.push(`${set}: rows ${[...new Set(out.pitch)].join(', ')} px apart`);
  report[set] = out;
  console.log(`\n${set}  icons' left edges spread ${out.iconLeft}, centres ${out.iconCentre}, sizes ${out.sizes.join(', ')}; names' left edges spread ${out.textLeft}`);
  console.log(`  rows ${[...new Set(out.pitch)].join(', ')} px apart; icons ${[...new Set(out.gaps)].join(', ')} px apart; names off centre: ${out.offCentre.join(', ') || 'none'}`);
}

/* the other-place control at the end of a row: one column, one size, centred on its row, clear of the meters and the
   name */
async function controls(p, set) {
  const r = await p.evaluate(() => [...document.querySelectorAll('.dd .ddi')].filter((x) => x.querySelector('.op')).map((x) => {
    const box = (e) => { const a = e.getBoundingClientRect(); return { l: a.left, r: a.right, t: a.top, b: a.bottom, w: a.width, cx: a.left + a.width / 2, cy: a.top + a.height / 2 }; };
    const m = box(x.querySelector('.op > .mk')), row = box(x), nm = x.querySelector('.nm');
    const meters = [...x.querySelectorAll('.mtw')].map((e) => { const i = e.querySelector('.mt, .mtb, .mtn'); return i ? box(i).r : box(e).l; });
    const text = [...nm.children].map((e) => box(e).r);
    return { who: nm.querySelector('span').textContent, m, row, meter: meters.length ? Math.max(...meters) : null, text: Math.max(...text) };
  }));
  if (!r.length) { fails.push(`${set}: no row has the other-place control`); return; }
  const spread = (v) => Math.max(...v) - Math.min(...v);
  const out = { rows: r.length, left: +fmt(spread(r.map((x) => x.m.l))), centre: +fmt(spread(r.map((x) => x.m.cx))),
    sizes: [...new Set(r.map((x) => +fmt(x.m.w)))], toMeters: [], toName: [], offCentre: [] };
  for (const x of r) {
    if (x.meter != null) out.toMeters.push(+fmt(x.m.l - x.meter));
    out.toName.push(+fmt(x.m.l - x.text));
    if (Math.abs(x.m.cy - x.row.cy) > TOL.line) out.offCentre.push(`${x.who} ${fmt(x.m.cy - x.row.cy)}`);
  }
  if (out.left > TOL.tile || out.centre > TOL.tile) fails.push(`${set}: controls' left edges spread ${out.left}, centres ${out.centre} px`);
  if (out.sizes.length > 1) fails.push(`${set}: controls of ${out.sizes.join(', ')} px`);
  if (out.offCentre.length) fails.push(`${set}: controls off their row's centre line: ${out.offCentre.join(', ')}`);
  for (const [k, g] of out.toMeters.entries()) if (g < TOL.gap) fails.push(`${set}: ${r[k].who}'s control ${fmt(g)} px from its meters`);
  for (const [k, g] of out.toName.entries()) if (g < TOL.gap) fails.push(`${set}: ${r[k].who}'s control ${fmt(g)} px from its name`);
  report[set] = out;
  console.log(`\n${set}  ${out.rows} controls, left edges spread ${out.left}, centres ${out.centre}, sizes ${out.sizes.join(', ')}; `
    + `nearest the meters ${Math.min(...out.toMeters)} px, the name ${Math.min(...out.toName)} px; off centre: ${out.offCentre.join(', ') || 'none'}`);
}

const PICK = { agents: 'all', quota: 'mixed', apps: { 'claude-code': 'cli', codex: 'app' } };
const LONG = { ...PICK, names: { 'claude-code': 'Claude Code (Opus, the long name of a custom setup)', codex: 'Codex 的一个很长很长的名字' } };
const NEWP = [{ key: 'ArrowDown' }, { key: 'ArrowDown' }, { key: 'Enter' }];
for (const theme of THEMES) {
  {
    const { ctx, p } = await open(theme, 'projects', PICK, NEWP);
    await rows(p, `picker rows (${theme})`);
    await controls(p, `picker controls (${theme})`);
    const [marks, icons, ops] = await glyphs(p, ['.dd .ddi:not(.nw) .mc > .mk:not(.app):not(.gt)', '.dd .ddi .mc > .mk.app',
      '.dd .ddi .op > .mk.app'], ' .list, .top { visibility: hidden !important; }');
    judge(`picker marks, 22 px (${theme})`, marks, theme);
    apps(`picker apps (${theme})`, icons);
    apps(`picker controls' apps (${theme})`, ops);
    await ctx.close();
  }
  for (const lang of ['en', 'zh']) {
    const { ctx, p } = await open(theme, 'projects', LONG, NEWP, lang);
    await controls(p, `picker controls, long names (${theme}, ${lang})`);
    await ctx.close();
  }
  {
    const { ctx, p } = await open(theme, '', { agents: 'all', states: 'mixed', quota: 'mixed' }, []);
    judge(`session rows, 28 px (${theme})`, (await glyphs(p, ['.list .item .am > .mk']))[0], theme);
    await ctx.close();
  }
  {
    const { ctx, p } = await open(theme, 'projects', { agents: 10 }, []);
    judge(`projects' logos, 18 px (${theme})`, (await glyphs(p, ['.list .pam > .mk']))[0], theme);
    await ctx.close();
  }
}
await b.close();
const j = flag('json');
if (j) writeFileSync(resolve(ROOT, j), JSON.stringify({ tolerances: TOL, report, fails }, null, 2) + '\n');
console.log(fails.length ? `\n${fails.length} off:\n  ${fails.join('\n  ')}` : '\nevery mark within tolerance');
process.exit(fails.length ? 1 : 0);
