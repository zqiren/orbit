// SPDX-License-Identifier: GPL-3.0-or-later
//
// What the launcher draws as markup (prototypes/launcher/index.html, amark, kindMark, projHead, the Lucide icons,
// the logo), as the prototype writes it, so the same elements and classes reach the same rules. The agents' looks
// are in shared/agents.ts (LOGOS, GLYPHS, the marks); an agent with none wears its two letters. Every glyph is drawn
// the one way, from its fitted file (`tile`), so none can come out at a size or place of its own.

import { GLYPHS, logoOf, MARK_FIT, markGlyph, markSrc, monogram, nearBlack, type Glyph } from '../shared/agents';
import type { MarkState } from './logic';

export const esc = (s: string) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));

/* the Orbit logo, the prototype's logoSvg, never re-formed */
const logoSvg = (ink: string) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="26 29 136 136"><circle cx="95.5" cy="95.5" r="51" fill="#F4A38C"/><path d="M142.5 60C138 97 117 129 62 140" fill="none" stroke="${ink}" stroke-width="4.6" stroke-linecap="round"/><path d="M30 122Q53 122 70 141.5V161H45Q30 161 30 146Z" fill="${ink}"/><circle cx="144" cy="47.5" r="14.5" fill="#C1292E"/></svg>`;
const svgUri = (s: string) => 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(s);
export const LOGO = { light: svgUri(logoSvg('#1A1A2E')), dark: svgUri(logoSvg('#E8EAED')) };

// ---------------------------------------------------------------- icons: Lucide at a 1.5 stroke

const lu = (d: string, sz = 14) => `<svg class="ico${sz <= 12 ? ' sm' : ''}" width="${sz}" height="${sz}" viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
const LU = {
  search: '<path d="m21 21-4.34-4.34"/><circle cx="11" cy="11" r="8"/>',
  enter: '<path d="M20 4v7a4 4 0 0 1-4 4H4"/><path d="m9 10-5 5 5 5"/>',
  plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  checks: '<path d="M18 6 7 17l-5-5"/><path d="m22 10-7.5 7.5L13 16"/>',
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  folder: '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
  rot: '<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/>',
  appWin: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M10 4v4"/><path d="M2 8h20"/><path d="M6 4v4"/>',
  term: '<path d="M12 19h8"/><path d="m4 17 6-6-6-6"/>',
  alert: '<circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
  ban: '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
  dashGrid: '<rect width="7" height="9" x="3" y="3" rx="1"/><rect width="7" height="5" x="14" y="3" rx="1"/><rect width="7" height="9" x="14" y="12" rx="1"/><rect width="7" height="5" x="3" y="16" rx="1"/>',
  chev: '<path d="m6 9 6 6 6-6"/>',
};
export const ICON = {
  folder: lu(LU.folder), folder16: lu(LU.folder, 16), plusS: lu(LU.plus), x: lu(LU.x, 12), mg: lu(LU.search, 16),
  enter: lu(LU.enter, 12), checkS: lu(LU.check, 12), rot: lu(LU.rot, 11), dash: lu(LU.dashGrid, 16),
  appWin: lu(LU.appWin, 14), appWinS: lu(LU.appWin, 12), term: lu(LU.term, 12), plus16: lu(LU.plus, 16),
  // a picker line's status sign (option A): its last session needs a fix; it cannot be started here
  alert: lu(LU.alert, 12), ban: lu(LU.ban, 12),
  // the text area's foot line (prototypes/launcher/send, option O): a chip's chevron, the folder on a small tile
  chev: lu(LU.chev, 10).replace('class="ico sm"', 'class="ico sm cv"'), folderS: lu(LU.folder, 10),
  // read (prototypes/launcher/read, row A and all read 1): the selected row's check, the top bar's double check
  check: lu(LU.check), checks: lu(LU.checks, 16),
};

/** A project's folder on the Projects rows' tile (`projHead`), at `px`: the foot line's project chip (16) and the
 *  project list's lines (22). */
export const folderTile = (px: number) =>
  `<span class="mk none" style="width:${px}px;height:${px}px"><span class="sf"></span><span class="lg phl">${px >= 22 ? ICON.folder : ICON.folderS}</span></span>`;

/** A desktop app's own icon (read from the installed app, feed.appIconUrl) on the marks' tile: their outer size,
 *  their rounding and their edge, so an agent's command line and its app read as one column. `src`: the icon cut to
 *  its own shape (`trimIcon`), so the transparent margin an app icon carries does not make it smaller. */
export const appMark = (src: string, px: number) =>
  `<span class="mk app" style="width:${px}px;height:${px}px"><img class="lg" src="${esc(src)}" alt=""></span>`;

/** A glyph on the marks' plain tile (their size, rounding, surface and edge): a place with no icon of its own (the
 *  terminal; a desktop app whose icon is not there). */
export const plainTile = (glyph: string, px: number) =>
  `<span class="mk none gt" style="width:${px}px;height:${px}px"><span class="sf"></span><span class="lg gx">${glyph}</span></span>`;

/** An app icon cut to its own shape: the square around its pixels at least half opaque (its drop shadow and margin
 *  left out), as a picture the tile fills. The icon's own address when it cannot be read. */
export function trimIcon(im: HTMLImageElement): string {
  try {
    const W = im.naturalWidth, H = im.naturalHeight;
    const c = document.createElement('canvas'); c.width = W; c.height = H;
    const x = c.getContext('2d')!; x.drawImage(im, 0, 0);
    const d = x.getImageData(0, 0, W, H).data;
    let x0 = W, y0 = H, x1 = -1, y1 = -1;
    for (let y = 0; y < H; y++) for (let i = 0; i < W; i++) {
      if (d[(y * W + i) * 4 + 3] < 128) continue;
      if (i < x0) x0 = i; if (i > x1) x1 = i; if (y < y0) y0 = y; if (y > y1) y1 = y;
    }
    if (x1 < 0) return im.src;
    const side = Math.max(x1 - x0 + 1, y1 - y0 + 1), o = document.createElement('canvas');
    o.width = o.height = side;
    o.getContext('2d')!.drawImage(c, (x0 + x1 + 1 - side) / 2, (y0 + y1 + 1 - side) / 2, side, side, 0, 0, side, side);
    return o.toDataURL('image/png');
  } catch { return im.src; }
}

// ---------------------------------------------------------------- the agent marks (amark)

/* a fitted glyph on a tile: the file's viewBox (the fitted square, tools/fit_marks.mjs) widened around its centre so
   that square is MARK_FIT of the tile: the one size and centre every mark is drawn at, whichever file it is */
function tile(g: Glyph): string {
  const [x, y, w, h] = g.box, side = Math.max(w, h) / MARK_FIT;
  return [x + w / 2 - side / 2, y + h / 2 - side / 2, side, side].map((v) => +v.toFixed(3)).join(' ');
}

/* the surface's height: half of crest to trough, in tile units (about 2px crest to trough on the 28px tile), so its
   drift (launcher.css wvA) can be seen at tile size */
const WAVE_A = .85;
/* the tile's corner radius as a share of its side (launcher.css .mk, 6.2 of 24), and the rim of surface the water
   keeps from the tile's edge (launcher.css .mk > .wat) */
const TILE_R = .2583, RIM = 1;
let UID = 0;

/** An agent's tile: the plain tile, the wash of what is used with its wavy surface, or full when out; the logo on
 *  top, once, in its own colours, whatever the state. `px`: the tile's drawn size. */
export function amark(slug: string, px: number, st: MarkState): string {
  // One markup per agent, size and state, so a row drawn again keeps its element (and its wave keeps drifting).
  const key = `${slug}|${px}|${JSON.stringify(st)}`;
  let got = MARKS.get(key);
  if (got == null) { got = drawMark(slug, px, st); MARKS.set(key, got); }
  return got;
}
const MARKS = new Map<string, string>();

function drawMark(slug: string, px: number, st: MarkState): string {
  const n = ++UID, u = px / 24;
  const k = st.s === 'none' || st.s === 'out' ? st.s : st.left >= 100 ? 'fresh' : st.s;
  const L = logoOf(slug), G = L ? GLYPHS[L.g] : markGlyph(slug);
  let svg: string;
  if (G) {
    let defs = '', paint: string;
    if (L?.grad) {
      const [dir, stops] = L.grad;
      defs += `<linearGradient id="g${n}" x1="0" y1="0" x2="${dir === 'h' ? 1 : 0}" y2="${dir === 'v' ? 1 : 0}">${stops.map(([o, c]) => `<stop offset="${o}" stop-color="${c}"/>`).join('')}</linearGradient>`;
      paint = `url(#g${n})`;
    } else if (L) paint = L.c ?? 'var(--ink)';
    else paint = !G.fill || nearBlack(G.fill) ? 'var(--ink)' : G.fill;   // a black mark in the page's ink (dark-safe)
    let gl = G.inner;
    gl = gl.replace(/__ID__/g, 'a' + n);     // a glyph's own masks and filters, one set per mark
    if (!L) gl = gl.replace(/\bid="([^"]+)"/g, `id="$1-m${n}"`).replace(/url\(#([^)]+)\)/g, `url(#$1-m${n})`);
    gl = gl.replace(/stroke="currentColor"/g, `style="stroke:${paint}"`);
    if (L?.dot) gl = gl.replace('<path ', `<path style="fill:${L.dot}" `);
    const glyph = `<g class="gl" style="fill:${paint}"${G.rule ? ` fill-rule="${G.rule}"` : ''}>${gl}</g>`;
    svg = `<svg class="lg" viewBox="${tile(G)}" width="${px}" height="${px}">${defs ? `<defs>${defs}</defs>` : ''}${glyph}</svg>`;
  } else {
    const src = markSrc(slug);
    svg = `<span class="lg im">${src ? `<img src="${esc(src)}" alt="">` : `<i>${esc(monogram(slug))}</i>`}</span>`;
  }
  let wash = '', moving = false;
  if (k === 'room' || k === 'low') {
    const left = (st as { left: number }).left;
    const f2 = (v: number) => +v.toFixed(2);
    const lv = (100 - left) / 100, a = WAVE_A * u, lam = 24 * u, m = 2 * u + 1;
    const Wd = f2(120 * u), top = f2((1 - lv) * px - m), h = f2(px - top + 1);
    let d = `M0 ${f2(m)}`;
    for (let j = 0; j < 10; j++) d += j ? `t${f2(lam / 2)} 0` : `q${f2(lam / 4)} ${f2(-2 * a)} ${f2(lam / 2)} 0`;
    // the level is the tile's; the water is drawn RIM inside the tile (below), so its own box starts RIM in
    wash = `<span class="wv" style="left:${f2(-48 * u - RIM)}px;top:${f2(top - RIM)}px;width:${Wd}px;height:${h}px;clip-path:path('${d}V${h}H0Z')">`
      + `<svg class="eg" width="${Wd}" height="${h}"><path d="${d}"/></svg></span>`;
    moving = true;
  } else if (k === 'out') wash = '<span class="wv full"></span>';
  const old = st.s === 'room' || st.s === 'low' ? st.old : false;
  // The water sits RIM inside the tile, its corners concentric with the tile's: every tile keeps the same rim of
  // its surface and the same edge, so a tile with water reads as the same tile, the water inside it, not as a
  // filled shape larger than the plain tiles beside it.
  const wat = wash ? `<span class="wat" style="border-radius:${+(px * TILE_R - RIM).toFixed(2)}px">${wash}</span>` : '';
  return `<span class="mk ${k}${old ? ' old' : ''}${moving ? ' wave' : ''}" data-ag="${esc(slug)}" style="width:${px}px;height:${px}px">`
    + `<span class="sf"></span>${wat}${svg}</span>`;
}

// ---------------------------------------------------------------- the head of a project's row (A: a folder in the tile)

export const projHead = () =>
  `<span class="mk none" style="width:28px;height:28px"><span class="sf"></span><span class="lg phl">${ICON.folder16}</span></span>`;
/** The Sessions tab's "New session" row: the plus on the same tile. */
export const newHead = () =>
  `<span class="mk none" style="width:28px;height:28px"><span class="sf"></span><span class="lg phl">${ICON.plus16}</span></span>`;

// ---------------------------------------------------------------- what kind of file (kindMark)

const PV_SIZE: Record<string, [number, number]> = { md: [16, 20], pdf: [16, 20], doc: [16, 20], other: [16, 20], sheet: [18, 18], web: [22, 16], slides: [24, 14] };

const KINDS = new Map<string, string>();
export function kindMark(k: 'md' | 'web' | 'slides' | 'pdf' | 'sheet' | 'doc' | 'other'): string {
  if (!KINDS.has(k)) KINDS.set(k, drawKind(k));
  return KINDS.get(k)!;
}

function drawKind(k: 'md' | 'web' | 'slides' | 'pdf' | 'sheet' | 'doc' | 'other'): string {
  const n = ++UID, [w, h] = PV_SIZE[k];
  const r = (x: number, y: number, wd: number, ht: number, o: number, fill = 'var(--pv-ink)') =>
    `<rect x="${x}" y="${y}" width="${wd}" height="${ht}" rx="${Math.min(.5, ht / 2)}" fill="${fill}" opacity="${o}"/>`;
  const lines = (x: number, y0: number, ws: number[], gap = 2.1, o = .42) => ws.map((wd, i) => wd ? r(x, y0 + i * gap, wd, .9, o) : '').join('');
  let in_ = '';
  if (k === 'md') in_ = r(2.5, 3, 6.5, 1.5, .75) + lines(2.5, 6.3, [11, 9]) + [10.5, 12.6, 14.7].map((y, i) => r(2.6, y, .9, .9, .55) + r(4.3, y, [8, 6.5, 7.2][i], .9, .42)).join('') + lines(2.5, 17, [10]);
  else if (k === 'pdf') in_ = r(2.5, 3, 8.5, 1.4, .72) + lines(2.5, 6, [11, 11, 11, 7.5], 1.9)
    + `<rect x="1.5" y="13.4" width="9.5" height="4.6" rx="1.1" fill="var(--pv-pdf)" opacity="1"/>` + r(3, 15.25, 6.5, .9, 1, 'var(--pv-paper)');
  else if (k === 'doc') in_ = r(2.5, 3, 7.5, 1.5, 1, 'var(--pv-acc)') + lines(2.5, 6.4, [11, 11, 9.5], 2.1)
    + lines(2.5, 13.2, [11, 11, 6.5], 2.1);
  else if (k === 'sheet') {
    const xs = [6, 12], ys = [5.5, 8.6, 11.7, 14.8];
    in_ = `<rect x="0" y="0" width="18" height="4.4" fill="var(--pv-head)" opacity="1"/>`
      + ys.map((y) => `<path d="M0 ${y}h18" stroke="var(--pv-ink)" stroke-width=".6" opacity=".34"/>`).join('')
      + xs.map((x) => `<path d="M${x} 4.4v13.6" stroke="var(--pv-ink)" stroke-width=".6" opacity=".34"/>`).join('')
      + [6.6, 9.7, 12.8, 15.9].map((y, i) => r(1.4, y, [3, 3.6, 2.6, 3.4][i], .8, .45) + r(7.4 + [0, .6, .2, .9][i], y, 3.2, .8, .36) + r(13.2 + [.5, 0, .8, .2][i], y, 3.2, .8, .36)).join('');
  } else if (k === 'web') in_ = `<rect width="22" height="3.6" fill="var(--pv-ink)" opacity="0.14"/>`
    + ['var(--pv-d1)', 'var(--pv-d2)', 'var(--pv-d3)'].map((c, i) => `<circle cx="${2.4 + i * 1.9}" cy="1.85" r=".75" fill="${c}" opacity="1"/>`).join('')
    + r(4.5, 6.4, 13, 1.6, .75) + r(6.5, 9.2, 9, .9, .42) + r(8.5, 11.4, 5, 2, 1, 'var(--pv-acc)');
  else if (k === 'slides') in_ = r(2.2, 2.4, 9.5, 2, .78) + lines(2.2, 6.4, [7, 8, 6], 1.9)
    + [[14, 5], [16.6, 7.2], [19.2, 9]].map(([x, ht]) => r(x, 11.4 - ht, 2, ht, 1, 'var(--pv-sld)')).join('') + r(13.4, 11.5, 8.6, .5, .32);
  else in_ = `<path d="M10.5 .5V4a1.5 1.5 0 0 0 1.5 1.5h3.5z" fill="var(--pv-ink)" opacity=".1"/><path d="M10.5 .5V4a1.5 1.5 0 0 0 1.5 1.5h3.5" fill="none" stroke="var(--pv-edge)" stroke-width="1"/>`;
  const shape = k === 'other' ? `<path d="M2.3 .5h8.2l5 5v12.2a1.8 1.8 0 0 1-1.8 1.8H2.3a1.8 1.8 0 0 1-1.8-1.8V2.3a1.8 1.8 0 0 1 1.8-1.8z"/>`
    : `<rect x=".5" y=".5" width="${w - 1}" height="${h - 1}" rx="${k === 'slides' || k === 'web' ? 1.6 : 1.8}"/>`;
  return `<svg class="pv" data-k="${k}" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true">`
    + `<defs><clipPath id="pvc${n}">${shape}</clipPath></defs>`
    + `<g class="pg">${shape}</g><g clip-path="url(#pvc${n})">${in_}</g><g class="pe">${shape}</g></svg>`;
}
