// SPDX-License-Identifier: GPL-3.0-or-later
//
// The marks' one system (shared/agents.ts MARK_FIT, tools/fit_marks.mjs), from the files as they are:
//   node --test web/tests/marks.test.ts      (tests/test_launcher_panel.py runs it)
// What these cannot see, the drawn sizes and centres, tools/marks_check.mjs measures in Chrome.

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const WEB = join(dirname(fileURLToPath(import.meta.url)), '..');
const read = (p: string) => readFileSync(join(WEB, p), 'utf8');
const svgs = (d: string) => readdirSync(join(WEB, d)).filter((f) => f.endsWith('.svg')).map((f) => `${d}/${f}`);
const box = (s: string) => /<svg[^>]*\sviewBox="([^"]*)"/.exec(s)?.[1].trim().split(/\s+/).map(Number);

test('every mark and logo is fitted: a square viewBox of its own, not the file\'s 24 grid', () => {
  const files = [...svgs('src/shared/marks'), ...svgs('src/shared/logos')];
  assert.ok(files.length >= 20);
  for (const f of files) {
    const b = box(read(f));
    assert.ok(b && b.length === 4 && b.every(Number.isFinite), `${f}: a viewBox`);
    assert.equal(b[2], b[3], `${f}: a square viewBox (run node tools/fit_marks.mjs)`);
    assert.notDeepEqual(b, [0, 0, 24, 24], `${f}: fitted (run node tools/fit_marks.mjs)`);
  }
});

test('Antigravity\'s colour glyph carries its arch\'s fit', () => {
  assert.deepEqual(box(read('src/shared/logos/agcolour.svg')), box(read('src/shared/logos/agarch.svg')));
});

test('no logo has a size of its own: every glyph is drawn at MARK_FIT', () => {
  const src = read('src/shared/agents.ts');
  const logos = src.slice(src.indexOf('export const LOGOS'), src.indexOf('};', src.indexOf('export const LOGOS')));
  assert.doesNotMatch(logos, /\bopt\s*:/);
  assert.doesNotMatch(read('src/launcher/marks.ts'), /getBBox|\bL\.opt\b/);
});

test('an image mark in the launcher fills the same square as the inline glyphs', () => {
  const fit = Number(/export const MARK_FIT = ([\d.]+)/.exec(read('src/shared/agents.ts'))?.[1]);
  const css = read('src/launcher/launcher.css');
  const w = /\.mk > \.lg\.im img \{ width: ([\d.]+)%; height: ([\d.]+)%/.exec(css);
  assert.ok(w, 'the image rule');
  assert.equal(+w[1], fit * 100);
  assert.equal(+w[2], fit * 100);
});

// shared/agents.ts as the pages run it: Vite's import.meta.glob given the folders' files as they are.
registerHooks({
  resolve(specifier, context, next) {
    if (!specifier.startsWith('@vendor/')) return next(specifier, context);
    return { url: pathToFileURL(join(WEB, '..', 'vendor/web/src', specifier.slice(8) + '.ts')).href, shortCircuit: true };
  },
  load(url, context, next) {
    if (!url.endsWith('/web/src/shared/agents.ts')) return next(url, context);
    const src = readFileSync(fileURLToPath(url), 'utf8').replace(
      /import\.meta\.glob\('\.\/(\w+)\/\*\.svg', \{ eager: true, query: '\?(url|raw)', import: 'default' \}\)/g,
      (_m, dir, q) => `globalThis.__glob(${JSON.stringify(dir)}, ${JSON.stringify(q)})`);
    return { format: 'module-typescript', source: src, shortCircuit: true };
  },
});
(globalThis as unknown as { __glob: (d: string, q: string) => Record<string, string> }).__glob = (dir, q) =>
  Object.fromEntries(readdirSync(join(WEB, 'src/shared', dir)).filter((f) => f.endsWith('.svg'))
    .map((f) => [`./${dir}/${f}`, q === 'raw' ? read(`src/shared/${dir}/${f}`) : `/assets/${f}`]));

test('the pages draw a mark for every agent the launcher draws a logo for, the launcher\'s own glyph where they had none', async () => {
  const A = await import('../src/shared/agents.ts');
  for (const a of Object.keys(A.LOGOS)) assert.ok(A.markSrc(a), `${a}: a mark on the pages, not its two letters`);
  // where the pages have no file of their own (Antigravity, Cline), the launcher's: its fitted glyph, as one image
  const ag = A.LOGOS.antigravity, src = A.markSrc('antigravity')!;
  assert.match(src, /^data:image\/svg\+xml/);
  const svg = decodeURIComponent(src.slice(src.indexOf(',') + 1));
  assert.equal(box(svg)!.join(' '), A.GLYPHS[ag.g].box.join(' '), 'the logo\'s fitted square, as every mark file');
  assert.ok(svg.includes(A.GLYPHS[ag.g].inner.replace(/__ID__/g, 'antigravity').slice(0, 400)), 'the launcher\'s glyph');
  assert.doesNotMatch(svg, /__ID__|var\(/, 'its own ids, and no page colour an image cannot read');
  // an agent that has a file of its own keeps it
  assert.equal(A.markSrc('claude-code'), '/assets/claude-code.svg');
});

test('a desktop app\'s line is a whole row: no height or pull of its own, so icons never touch', () => {
  const css = read('src/launcher/launcher.css');
  assert.doesNotMatch(css, /\.ddi\.sub\s*\{[^}]*(height|margin-top)\s*:/);
});

test('the water keeps a rim of the tile: drawn inside it, at the rim marks.ts draws it with', () => {
  const css = read('src/launcher/launcher.css'), ts = read('src/launcher/marks.ts');
  const inset = /\.mk > \.wat \{ inset: ([\d.]+)px; \}/.exec(css)?.[1], rim = /\bRIM = ([\d.]+)/.exec(ts)?.[1];
  assert.ok(inset && rim);
  assert.equal(+inset, +rim);
});
