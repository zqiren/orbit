// SPDX-License-Identifier: GPL-3.0-or-later
//
// A project as a sphere, and the centre: the drawing every picture shares
// (the front page's Orbit, the rows' miniatures, a project's own Orbit, the
// You page's glyph). Lifted from the prototype
// (prototypes/dashboard/concepts/orbit-switch/index.html, "drawing"), its
// rules unchanged. The colours are read from the CSS variables on `.of`.

import { AGENT_INFO } from './agents';

export interface OrbitProject {
  key: string;
  name: string;
  /** Tokens per agent. */
  tok: Record<string, number>;
  tokT: number;
  /** Tokens added since the last visit (the pale layer). */
  tokNewT: number;
  /** Days since its last activity; null when it has none. */
  days: number | null;
}

export interface Colours {
  paper: string; ink: string; ink2: string; muted: string; orbit: string; orbitHi: string;
  dust: string; shell: string; body: string; you: string;
  gloss: number; shade: number; dimmed: number; pale: number;
  col: Record<string, string>; aA: Record<string, number>;
}

/* ------------------------------------------------------------------ helpers (lifted) */

export const smooth = (x: number) => { x = Math.max(0, Math.min(1, x)); return x * x * (3 - 2 * x); };
export const ease = (t: number) => (t < 1 ? 1 - Math.pow(1 - t, 1.7) : 1);
export function mulberry32(a: number) {
  return () => {
    a |= 0; a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
export const hashStr = (s: string) => {
  let h = 2166136261;
  for (const ch of String(s)) h = Math.imul(h ^ ch.codePointAt(0)!, 16777619);
  return h >>> 0;
};
const sum = (a: number[]) => a.reduce((s, x) => s + x, 0);

const cssOf = (el: Element, name: string) => getComputedStyle(el).getPropertyValue(name).trim();

export function readColours(root: Element, agents: string[]): Colours {
  const c = (n: string) => cssOf(root, n);
  return {
    paper: c('--card'), ink: c('--ink'), ink2: c('--ink-2'), muted: c('--muted'), orbit: c('--orbit'),
    orbitHi: c('--orbit-hi'), dust: c('--dust'), shell: c('--shell'), body: c('--body'), you: c('--you-ring'),
    gloss: +c('--gloss'), shade: +c('--shade'), dimmed: +c('--dimmed'), pale: +c('--pale'),
    col: Object.fromEntries(agents.map((a) => [a, c(AGENT_INFO[a]?.paint ?? '--other')])),
    aA: Object.fromEntries(agents.map((a) => { const v = AGENT_INFO[a]?.alpha; return [a, v ? +c(v) || 1 : 1]; })),
  };
}

export function prepare(canvas: HTMLCanvasElement, w: number, h: number) {
  const dpr = Math.min(3, window.devicePixelRatio || 1);
  canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext('2d')!; ctx.setTransform(dpr, 0, 0, dpr, 0, 0); return ctx;
}

/** More tokens is never smaller; the biggest is at most five times as wide as one with almost none. */
export const sizeR = (t: number, rMax: number, tokMax: number) =>
  rMax * (0.2 + 0.8 * Math.sqrt(tokMax > 0 ? Math.max(0, t) / tokMax : 0));

/** [outer radius, where the layer of growth starts] */
export function shellOf(p: OrbitProject, rMax: number, tokMax: number): [number, number] {
  const r = sizeR(p.tokT, rMax, tokMax);
  if (!p.tokNewT) return [r, r];
  return [r, Math.min(sizeR(p.tokT - p.tokNewT, rMax, tokMax), r - Math.max(rMax * 0.075, r * 0.13, 2))];
}

/** where the bands of a disc must be cut so each band's area is its agent's share */
function cutsOf(fr: number[]) {
  const F = (y: number) => (Math.asin(y) + y * Math.sqrt(1 - y * y) + Math.PI / 2) / Math.PI;
  const out = [-1]; let acc = 0;
  for (let i = 0; i < fr.length - 1; i++) {
    acc += fr[i]; let lo = -1, hi = 1;
    for (let j = 0; j < 32; j++) { const m = (lo + hi) / 2; if (F(m) < acc) lo = m; else hi = m; }
    out.push((lo + hi) / 2);
  }
  out.push(1); return out;
}
const TILT_B = -0.3;   // the bands lean a little, as a planet's do

/** one project: its agents as bands, shaded as a sphere; around it, apart by a hairline, the layer of growth */
export function paintSphere(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, rin: number,
  by: Record<string, number>, agents: string[], C: Colours, o: { focus?: string | null; alpha?: number } = {}) {
  if (r < 0.4) return;
  const parts = agents.filter((a) => by[a] > 0), tot = sum(parts.map((a) => by[a])), A = o.alpha == null ? 1 : o.alpha;
  const shell = rin < r - 0.05, gap = shell ? Math.min(1.4, Math.max(0.7, (r - rin) * 0.3)) : 0, rc = Math.max(0.4, shell ? rin - gap : r);
  const fd = (a: string) => (!o.focus || o.focus === a ? 1 : C.dimmed);
  ctx.save();
  if (shell) {
    ctx.globalAlpha = A; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.arc(x, y, rin, 0, Math.PI * 2, true);
    if (parts.length) {
      /* the same bands, carried out past the hairline, pale: the body as it is now, its newest layer lighter */
      ctx.save(); ctx.clip('evenodd'); ctx.translate(x, y); ctx.rotate(TILT_B);
      const ys = cutsOf(parts.map((a) => by[a] / tot));
      parts.forEach((a, i) => {
        ctx.globalAlpha = A * C.aA[a] * fd(a) * C.pale; ctx.fillStyle = C.col[a];
        const y0 = i ? ys[i] * rc : -r - 1, y1 = i < parts.length - 1 ? ys[i + 1] * rc : r + 1; ctx.fillRect(-r - 1, y0, 2 * r + 2, y1 - y0);
      });
      ctx.restore();
    } else { ctx.fillStyle = C.shell; ctx.fill('evenodd'); }
  }
  ctx.beginPath(); ctx.arc(x, y, rc, 0, Math.PI * 2);
  ctx.globalAlpha = A; ctx.fillStyle = parts.length ? C.paper : C.body; ctx.fill();
  if (parts.length) {
    ctx.save(); ctx.clip(); ctx.translate(x, y); ctx.rotate(TILT_B);
    const ys = cutsOf(parts.map((a) => by[a] / tot));
    parts.forEach((a, i) => {
      ctx.globalAlpha = A * C.aA[a] * fd(a); ctx.fillStyle = C.col[a];
      const y0 = ys[i] * rc - 0.3, y1 = ys[i + 1] * rc + 0.3; ctx.fillRect(-rc - 1, y0, 2 * rc + 2, y1 - y0);
    });
    ctx.globalAlpha = A; ctx.fillStyle = C.paper; const hw = rc < 6 ? 0.45 : rc < 12 ? 0.7 : 0.9;
    for (let i = 1; i < parts.length; i++) ctx.fillRect(-rc - 1, ys[i] * rc - hw / 2, 2 * rc + 2, hw);
    ctx.restore();
  }
  // light from the upper left, a little shade toward the lower right
  ctx.globalAlpha = A;
  let g = ctx.createRadialGradient(x - rc * 0.42, y - rc * 0.46, 0, x - rc * 0.42, y - rc * 0.46, rc * 1.35);
  g.addColorStop(0, `rgba(255,255,255,${C.gloss})`); g.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = g; ctx.fill();
  g = ctx.createRadialGradient(x + rc * 0.15, y + rc * 0.2, rc * 0.45, x, y, rc * 1.02);
  g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, `rgba(0,0,0,${C.shade})`);
  ctx.fillStyle = g; ctx.fill();
  ctx.restore();
}

/** the centre: you. Flat, unshaded, uncoloured */
export function paintYou(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, C: Colours, o: { alpha?: number; hover?: boolean } = {}) {
  ctx.save(); ctx.globalAlpha = o.alpha == null ? 1 : o.alpha;
  ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fillStyle = C.paper; ctx.fill();
  ctx.lineWidth = Math.max(1, r * 0.05); ctx.strokeStyle = o.hover ? C.ink2 : C.you; ctx.stroke();
  ctx.strokeStyle = o.hover ? C.ink : C.ink2; ctx.lineWidth = Math.max(1.25, r * 0.075); ctx.lineCap = 'round';
  ctx.beginPath(); ctx.arc(x, y - r * 0.2, r * 0.2, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.arc(x, y + r * 0.62, r * 0.42, Math.PI * 1.13, Math.PI * 1.87); ctx.stroke();
  ctx.restore();
}

/** a project's sphere in miniature, for its row */
export function drawMini(canvas: HTMLCanvasElement, p: OrbitProject, size: number, tokMax: number, agents: string[], C: Colours) {
  const ctx = prepare(canvas, size, size), [r, rin] = shellOf(p, size / 2 - 1, tokMax);
  paintSphere(ctx, size / 2, size / 2, r, rin, p.tok, agents, C);
}

/** A project of the front page as the drawing reads it. */
export function orbitProjectOf(p: { key: string; name: string; tokens: Record<string, number>; growth: Record<string, number> | null; last_at: string | null },
  now: number): OrbitProject {
  const tot = (o: Record<string, number> | null | undefined) => Object.values(o ?? {}).reduce((s, x) => s + x, 0);
  const last = p.last_at ? Date.parse(p.last_at) : NaN;
  return { key: p.key, name: p.name, tok: p.tokens, tokT: tot(p.tokens), tokNewT: tot(p.growth),
    days: Number.isNaN(last) ? null : Math.max(0, (now - last) / 864e5) };
}
