// SPDX-License-Identifier: GPL-3.0-or-later
//
// Fits every agent mark to one optical box, by its viewBox alone (the shapes are never touched): the files in
// web/src/shared/marks/ (whole marks, drawn as images on the dashboard and inline in the launcher) and
// web/src/shared/logos/ (the launcher's colour glyphs). Every page that draws a mark fills one square with the
// file's viewBox, so every mark comes out at one optical size, centred both ways, whatever page or size.
//
// The rule, measured in headless Chrome from the glyph's own pixels (tools/marks_measure.mjs):
//   - centre: the centre of the glyph's drawn bounding box;
//   - size: the square root of the area of its outline's convex hull (its "optical size": a solid square looks
//     bigger than a star of the same width, a circle sits between; equal hull areas are what icon grids such as
//     Material's keylines give: square 18, circle 20, upright 16x20 on a 24 grid);
//   - the viewBox is the square, on that centre, in which that optical size is OPTICAL of the side, or the glyph's
//     longer side when that is longer (a glyph is never cut: only a very spiky one, whose hull is less than
//     OPTICAL of its longer side, can hit that limit, and tools/marks_check.mjs then reports it).
// Antigravity's colour glyph (logos/agcolour.svg: masks and blurs) is fitted by its arch (logos/agarch.svg).
//
//   node tools/fit_marks.mjs            # measure and write each file's viewBox
//   node tools/fit_marks.mjs --check    # exit 1 when a file's viewBox is not the fitted one (a new mark, unfitted)
//   node tools/fit_marks.mjs --print    # the measurements, nothing written
//
// CHROMIUM may name Google Chrome; PLAYWRIGHT_MODULE where Playwright is.

import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { launch, measureRects } from './marks_measure.mjs';

/** The share of the fitted square the glyph's optical size takes: one constant for every mark. */
export const OPTICAL = 0.74;

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const DIRS = ['web/src/shared/marks', 'web/src/shared/logos'];
const BY = { 'logos/agcolour.svg': 'logos/agarch.svg' };
const argv = process.argv.slice(2);
const CHECK = argv.includes('--check'), PRINT = argv.includes('--print');

const files = DIRS.flatMap((d) => readdirSync(join(ROOT, d)).filter((f) => f.endsWith('.svg')).sort().map((f) => `${d.split('/').pop()}/${f}`));
const path = (f) => join(ROOT, 'web/src/shared', f);
const inner = (s) => s.replace(/^[\s\S]*?<svg[^>]*>/, '').replace(/<\/svg>\s*$/, '').replace(/__ID__/g, 'm');

/* each glyph drawn in black on a transparent page, in a window of its own units from -6 to 30, 10 px a unit */
const U = 10, O = -6, SIDE = 36;
const b = await launch();
const COLS = 6, at = (k) => ({ x: (k % COLS) * SIDE * U, y: Math.floor(k / COLS) * SIDE * U, w: SIDE * U, h: SIDE * U });
const ctx = await b.newContext({ viewport: { width: COLS * SIDE * U, height: Math.ceil(files.length / COLS) * SIDE * U }, deviceScaleFactor: 2 });
const p = await ctx.newPage();
const src = (f) => readFileSync(path(BY[f] ?? f), 'utf8');
await p.setContent(`<body style="margin:0;background:transparent">${files.map((f, k) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${O} ${O} ${SIDE} ${SIDE}" width="${SIDE * U}" height="${SIDE * U}"
     style="display:block;fill:#000;position:absolute;left:${at(k).x}px;top:${at(k).y}px">${inner(src(f)).replace(/\bid="([^"]+)"/g, `id="$1-${k}"`).replace(/url\(#([^)]+)\)/g, `url(#$1-${k})`)}</svg>`).join('')}</body>`);
await p.waitForTimeout(200);
const png = await p.screenshot({ omitBackground: true, fullPage: true });
const got = await measureRects(p, png, files.map((_, k) => at(k)), 2);
await b.close();

const r3 = (v) => Math.round(v * 1000) / 1000;
let off = 0;
for (const [k, f] of files.entries()) {
  const g = got[k];
  if (!g) { console.log(`${f}: nothing drawn`); off++; continue; }
  const w = g.w / U, h = g.h / U, cx = g.cx / U + O, cy = g.cy / U + O, opt = Math.sqrt(g.hull) / U, long = Math.max(w, h);
  const V = Math.max(long, opt / OPTICAL);
  const vb = [cx - V / 2, cy - V / 2, V, V].map(r3).join(' ');
  const s = readFileSync(path(f), 'utf8');
  const was = /<svg[^>]*\bviewBox="([^"]*)"/.exec(s)?.[1];
  if (PRINT) {
    console.log(`${f.padEnd(22)} box ${r3(w)}x${r3(h)} at ${r3(cx)},${r3(cy)}  optical ${r3(opt)} (${r3(opt / long)} of its longer side)  viewBox ${vb}${V === long ? '  (its longer side)' : ''}`);
    continue;
  }
  const same = was && was.split(/\s+/).every((v, i) => Math.abs(+v - +vb.split(' ')[i]) < 0.02);
  if (CHECK) { if (!same) { console.log(`${f}: viewBox ${was ?? 'none'}, fitted ${vb}`); off++; } continue; }
  if (!same) {
    writeFileSync(path(f), s.replace(/(<svg[^>]*\b)viewBox="[^"]*"/, `$1viewBox="${vb}"`));
    console.log(`${f}: ${was} -> ${vb}`);
  }
}
if (CHECK) console.log(off ? `${off} not fitted: run node tools/fit_marks.mjs` : `${files.length} marks fitted`);
process.exit(off ? 1 : 0);
