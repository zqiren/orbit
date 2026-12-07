// SPDX-License-Identifier: GPL-3.0-or-later
//
// The portrait: every project a sphere in orbit around the user. Ported from
// the prototype (prototypes/dashboard/concepts/orbit-pages/index.html,
// "drawing" and "the hero"), with its rules unchanged:
//
// * size: r = rMax · (0.2 + 0.8 · √(tokens ÷ the most tokens));
// * bands: each agent's share of the tokens, cut so each band's area is its
//   share, leaning a little;
// * the pale outer layer: tokens added since the last visit, at least a
//   visible thickness;
// * distance from the centre: how recently the project was active, on a
//   compressed (log) scale, never two on one orbit;
// * the spheres: every project that grew since the last visit, then the
//   most tokens, up to twelve (seven when narrow); the rest a belt of dust;
// * a project's place on its orbit is a hash of its folder, the same on
//   every visit.
//
// A click opens what it hits, as in the prototype: a sphere, its name or a
// speck of dust opens that project, the centre opens "You" (``onOpen``).
//
// Live (``setLive``): while the first read runs, the picture is built from
// what is read so far. A sphere appears when its project's first session is
// read and grows as its tokens are counted; sizes are measured against the
// largest project's figure as it will be (the server's share of tokens
// read, ``scaleMax``), so a sphere never has to shrink when a larger one
// catches up. Every change is eased (sizes, orbits, places, each agent's
// share); while live, nothing shrinks, and a sphere stays a sphere. When the
// complete data arrives (``endLive``) the same easing carries the picture
// to exactly what a launch with caches draws, then stops; the names fade in.

import { mulberry32, hashStr, paintSphere, paintYou, prepare, readColours, shellOf, smooth,
  type Colours, type OrbitProject } from '../../shared/sphere';

export { ease, type OrbitProject } from '../../shared/sphere';

interface Body {
  p: OrbitProject; rx: number; ry: number; r: number; rin: number; a0: number; w: number;
  delay: number; la: number; side: string | null; text: string | null; tw: number;
  x: number; y: number; depth: number; g: number; gs: number; box: number[] | null;
  /** the orbit line's strength */
  og: number;
  /** where the easing is going (build's values) */
  T: { r: number; rin: number; rx: number; a0: number };
  tok: Record<string, number>;
}

interface Dust {
  p: OrbitProject; rx: number; ry: number; dy: number; a0: number; w: number; r: number;
  delay: number; x: number; y: number; g: number;
}

/** what a sphere (or a speck) shows now, on its way to its targets */
interface Shown { r: number; rin: number; rx: number; a0: number; g: number; tok: Record<string, number> }

const TAU_SIZE = 0.5, TAU_APPEAR = 0.6, LABEL_MS = 700;
const wrapA = (a: number) => Math.atan2(Math.sin(a), Math.cos(a));

/** The centre: you. */
export const YOU = { you: true } as const;
type Hit = Body | Dust | typeof YOU;

const MIN_SPAN_DAYS = 30;
const angleOf = (p: OrbitProject) => mulberry32(hashStr(p.key + ':angle'))() * Math.PI * 2;
const hitBox = (a: number[], b: number[]) => a[0] < b[0] + b[2] && b[0] < a[0] + a[2] && a[1] < b[1] + b[3] && b[1] < a[1] + a[3];
function clipText(ctx: CanvasRenderingContext2D, s: string, maxW: number) {
  if (ctx.measureText(s).width <= maxW) return s;
  const ch = [...s]; while (ch.length > 1 && ctx.measureText(ch.join('') + '…').width > maxW) ch.pop();
  return ch.join('') + '…';
}

/* ------------------------------------------------------------------ the hero */

export interface OrbitOptions {
  root: Element;                 // where the colour variables are read
  stage: HTMLElement;
  canvas: HTMLCanvasElement;
  tip: HTMLElement;
  hint: HTMLElement;
  motion: boolean;
  frame: number | null;          // ?frame=: the intro frozen at that point
  /** The tooltip of a project, or of the centre (null). */
  tipHtml: (p: OrbitProject | null) => string;
  /** A click: the project's key, or null for the centre. */
  onOpen?: (key: string | null) => void;
}

export class Orbit {
  o: OrbitOptions;
  agents: string[] = [];
  projects: OrbitProject[] | null = null;
  tokMax = 0;
  W = 0; H = 0; cx = 0; cy = 0; tilt = 0.44; rMax = 30; rc = 17; narrow = false;
  bodies: Body[] = []; dust: Dust[] = []; order: Body[] = [];
  t = 0; hover: Hit | null = null; progress = 1; focus: string | null = null;
  inside = false; visible = true; centreShown = false;
  /** The picture is the Tree: the Orbit is not drawn and does not move. */
  paused = false;
  /** The first read is under way: the picture is what is read so far. */
  live = false;
  /** Live: the tokens the sizes are measured against (the largest project's, as it will be). */
  scaleMax = 0;
  private easing = false; private lastEase = 0; private shown = new Map<string, Shown>();
  private sticky = new Set<string>(); private labelsFrom = 0;
  C: Colours | null = null; ctx: CanvasRenderingContext2D | null = null;
  hintBox: number[] | null = null;
  private raf = 0; private lastT = 0; private lastDraw = 0; private disposed = false;
  private cleanup: Array<() => void> = [];

  constructor(o: OrbitOptions) {
    this.o = o;
    const { canvas, stage } = o;
    const on = <K extends keyof HTMLElementEventMap>(el: HTMLElement | Document, ev: K, fn: (e: HTMLElementEventMap[K]) => void) => {
      el.addEventListener(ev, fn as EventListener); this.cleanup.push(() => el.removeEventListener(ev, fn as EventListener));
    };
    on(canvas, 'pointermove', (e) => { if (this.progress >= 1 && !this.live) this.hoverAt(e.clientX, e.clientY); });
    on(canvas, 'pointerdown', (e) => { if (this.progress >= 1 && !this.live) this.hoverAt(e.clientX, e.clientY); });
    on(canvas, 'pointerleave', (e) => { if (e.pointerType === 'mouse') this.hoverOut(); });
    on(canvas, 'click', (e) => {
      if (this.progress < 1 || this.live || !this.o.onOpen) return;
      const r = canvas.getBoundingClientRect(), t = this.hitAt(e.clientX - r.left, e.clientY - r.top);
      if (!t) return;
      this.hoverOut();
      this.o.onOpen('you' in t ? null : t.p.key);
    });
    /* the system stands still while the pointer is over it */
    on(stage, 'pointerenter', (e) => { if (e.pointerType === 'mouse') this.inside = true; });
    on(stage, 'pointerleave', () => { this.inside = false; });
    on(document, 'pointerdown', (e) => { if (!(e.target as Element).closest?.('canvas.disc') && this.hover) this.hoverOut(); });
    const vis = () => { if (!document.hidden) this.run(); };
    document.addEventListener('visibilitychange', vis); this.cleanup.push(() => document.removeEventListener('visibilitychange', vis));
    const io = new IntersectionObserver((es) => { this.visible = es[0].isIntersecting; if (this.visible) this.run(); });
    io.observe(stage); this.cleanup.push(() => io.disconnect());
    let rz: ReturnType<typeof setTimeout> | undefined;
    const ro = new ResizeObserver(() => { clearTimeout(rz); rz = setTimeout(() => { this.build(); this.draw(); }, 60); });
    ro.observe(stage); this.cleanup.push(() => { ro.disconnect(); clearTimeout(rz); });
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.raf); this.raf = 0;
    this.cleanup.forEach((f) => f());
  }

  setData(projects: OrbitProject[], agents: string[]) {
    this.projects = projects; this.agents = agents;
    this.tokMax = Math.max(0, ...projects.map((p) => p.tokT));
    if (this.live) this.tokMax = Math.max(this.tokMax, this.scaleMax);
    this.build();
  }

  /** The picture so far, while the first read runs (see the top). */
  setLive(projects: OrbitProject[], agents: string[], scaleMax: number) {
    this.live = true; this.easing = true; this.progress = 1; this.scaleMax = scaleMax;
    this.setData(projects, agents); this.run();
  }

  /** The read is over: the complete data next (``setData``), eased into place. */
  endLive() {
    if (!this.live) return;
    this.live = false; this.scaleMax = 0; this.sticky.clear(); this.easing = true;
    this.labelsFrom = performance.now(); this.lastDraw = 0;
  }

  recolour() { this.C = readColours(this.o.root, this.agents); this.draw(); }

  build() {
    const { stage, canvas, hint } = this.o;
    const W = stage.clientWidth, H = stage.clientHeight; if (!W || !H) return;
    const narrow = W < 600, rMax = Math.max(17, Math.min(42, W * (narrow ? 0.058 : 0.046)));
    Object.assign(this, { W, H, narrow, rMax, rc: rMax * 0.56, cx: W / 2, cy: H / 2, C: readColours(this.o.root, this.agents), ctx: prepare(canvas, W, H) });
    const edge = W / 2 - (narrow ? rMax * 0.6 + 4 : rMax + 14);
    const tilt = this.tilt = Math.max(0.36, Math.min(narrow ? 0.72 : 0.52, (H / 2 - rMax - 14) / edge));
    const R0 = this.rc + rMax * 1.8, R1 = edge * (narrow ? 0.74 : 0.84);   // narrow: more room between the last orbit and the dust, for names
    const all = this.projects ?? [];
    /* the spheres: every project that grew since the last visit, then the most tokens; nearer the centre, the more recently active */
    const n = narrow ? 7 : 12, pick = all.filter((p) => p.tokNewT > 0 || (this.live && this.sticky.has(p.key)));
    for (const p of all.slice().sort((a, b) => b.tokT - a.tokT)) { if (pick.length >= n) break; if (!pick.includes(p)) pick.push(p); }
    if (this.live) pick.forEach((p) => this.sticky.add(p.key));
    const daysOf = (p: OrbitProject) => (p.days == null ? Infinity : p.days);
    const rec = pick.slice().sort((a, b) => daysOf(a) - daysOf(b) || b.tokT - a.tokT);
    const finite = rec.map(daysOf).filter((d) => Number.isFinite(d));
    /* the scale runs to the oldest sphere, but over at least a month, so one or two young projects do not land on the
       outermost orbit just for being the oldest there is (the prototype's history spans a year and a half, where this never binds) */
    const D = Math.max(MIN_SPAN_DAYS, ...finite);
    /* never active: the outermost orbit */
    const lg = (d: number) => (!Number.isFinite(d) ? 1 : Math.pow(Math.log(1 + d) / Math.log(1 + D), 0.75));
    const gap = (narrow ? 9 : 13) / (R1 - R0);
    let pos: number[] = []; rec.forEach((p, i) => pos.push(i ? Math.max(lg(daysOf(p)), pos[i - 1] + gap) : lg(daysOf(p))));
    const top = pos[pos.length - 1]; if (top > 1) pos = pos.map((u) => pos[0] + (u - pos[0]) * (1 - pos[0]) / (top - pos[0] || 1));
    this.bodies = rec.map((p, i) => {
      const rx = R0 + pos[i] * (R1 - R0), [r, rin] = shellOf(p, rMax, this.tokMax);
      return { p, rx, ry: rx * tilt, r, rin, a0: angleOf(p), w: Math.PI * 2 / (300 * Math.pow(rx / R0, 1.2)),
        delay: 0.06 + 0.4 * i / Math.max(1, rec.length - 1), la: 0, side: null, text: null, tw: 0,
        x: 0, y: 0, depth: 0, g: 1, gs: 1, og: 1, box: null, T: { r, rin, rx, a0: 0 }, tok: p.tok };
    });
    /* the angle is the project's own; only where two would sit on each other on arrival does one step along its orbit */
    const placed: Array<{ x: number; y: number; r: number }> = [];
    for (const b of this.bodies.slice().sort((x, y) => y.r - x.r)) {
      for (let k = 0; k < 40; k++) {
        const x = b.rx * Math.cos(b.a0), y = b.ry * Math.sin(b.a0);
        if (k === 39 || (!placed.some((o) => Math.hypot(o.x - x, o.y - y) < o.r + b.r + 10) && Math.hypot(x, y) > this.rc + b.r + 6)) { placed.push({ x, y, r: b.r }); break; }
        b.a0 += 0.23;
      }
    }
    for (const b of this.bodies) b.T.a0 = b.a0;
    /* the long tail: a belt of dust past the last orbit */
    const rest = all.filter((p) => !pick.includes(p)), mr = Math.max(0, ...rest.map((p) => p.tokT)), B0 = edge * 0.9, B1 = edge * 1.0;
    this.dust = rest.map((p) => {
      const h = mulberry32(hashStr(p.key + ':dust')), rx = B0 + (B1 - B0) * h();
      return { p, rx, ry: rx * tilt, dy: (h() - 0.5) * (narrow ? 8 : 14), a0: angleOf(p), w: Math.PI * 2 / (1500 * rx / B0),
        r: (0.9 + 1.4 * Math.sqrt(mr > 0 ? p.tokT / mr : 0)) * (narrow ? 0.9 : 1), delay: 0.42 + 0.4 * h(), x: 0, y: 0, g: 1 };
    });
    if (this.easing) this.stepEase(0);
    /* the one hint sits just past the right end of the belt, beside what it explains */
    const hx = Math.min(W - 18, this.cx + B1 + 16), hy = this.cy + B1 * tilt * 0.42;
    hint.style.transform = `translate(${Math.round(hx - 7)}px, ${Math.round(hy - 7)}px)`;
    hint.hidden = !this.projects || !all.length;
    this.hintBox = this.projects ? [hx - 12, hy - 12, 24, 24] : null;
  }

  /** Carry each sphere and speck toward its targets (``dt`` seconds on); once
   * the read is over and everything is there, stop: from then on the values
   * drawn are build's own, exactly. */
  private stepEase(dt: number) {
    const k = 1 - Math.exp(-dt / TAU_SIZE), ka = 1 - Math.exp(-dt / TAU_APPEAR);
    let moving = false;
    const near = (a: number, b: number, e: number) => Math.abs(a - b) <= e;
    for (const b of this.bodies) {
      const T = b.T, key = b.p.key;
      let s = this.shown.get(key);
      if (!s) { s = { r: 0, rin: 0, rx: T.rx, a0: T.a0, g: 0, tok: { ...b.p.tok } }; this.shown.set(key, s); }
      const r = this.live ? Math.max(s.r, T.r) : T.r, rin = this.live ? Math.max(s.rin, T.rin) : T.rin;
      s.r += (r - s.r) * k; s.rin = Math.min(s.r, s.rin + (rin - s.rin) * k);
      s.rx += (T.rx - s.rx) * k; s.a0 += wrapA(T.a0 - s.a0) * k; s.g += (1 - s.g) * ka;
      const tok: Record<string, number> = {};
      for (const a of this.agents) {
        const want = b.p.tok[a] ?? 0, cur = s.tok[a] ?? 0;
        tok[a] = this.live ? Math.max(cur, cur + (want - cur) * k) : cur + (want - cur) * k;
        if (!near(tok[a], want, Math.max(1, want * 1e-4))) moving = true;
      }
      s.tok = tok;
      if (!near(s.r, T.r, 0.02) || !near(s.rin, T.rin, 0.02) || !near(s.rx, T.rx, 0.05) || !near(wrapA(T.a0 - s.a0), 0, 1e-3) || s.g < 0.999) moving = true;
      b.r = s.r; b.rin = s.rin; b.rx = s.rx; b.ry = s.rx * this.tilt; b.a0 = s.a0; b.tok = s.tok;
    }
    for (const d of this.dust) {
      const key = 'dust:' + d.p.key;
      let s = this.shown.get(key);
      if (!s) { s = { r: 0, rin: 0, rx: d.rx, a0: d.a0, g: 0, tok: {} }; this.shown.set(key, s); }
      s.g += (1 - s.g) * ka; d.g = s.g;
      if (s.g < 0.999) moving = true;
    }
    if (!moving && !this.live && dt > 0) {
      // there: build's values, exactly, and no more easing
      this.easing = false;
      for (const b of this.bodies) { b.r = b.T.r; b.rin = b.T.rin; b.rx = b.T.rx; b.ry = b.T.rx * this.tilt; b.a0 = b.T.a0; b.tok = b.p.tok; }
      for (const d of this.dust) d.g = 1;
    }
  }

  draw() {
    const { ctx, W, H, cx, cy, C } = this; if (!ctx || !C || this.disposed) return;
    if (this.easing) {
      const now = performance.now(), dt = this.lastEase ? Math.min(0.1, (now - this.lastEase) / 1000) : 0;
      this.lastEase = now; this.stepEase(dt);
    }
    const p = this.progress, intro = p < 1, t = this.t, hov = this.hover;
    const onBody = !!hov && hov !== YOU && !('dy' in hov);
    ctx.clearRect(0, 0, W, H);
    for (const b of this.bodies) {
      const a = b.a0 + b.w * t; b.x = cx + b.rx * Math.cos(a); b.y = cy + b.ry * Math.sin(a); b.depth = Math.sin(a);
      b.g = intro ? smooth((p - b.delay) / 0.4) : 1; b.gs = intro ? smooth((p - 0.84) / 0.14) : 1;
      // live: a sphere grows from nothing by its size; its orbit fades in with it
      b.og = b.g * (this.easing ? this.shown.get(b.p.key)?.g ?? 1 : 1);
    }
    // the dust
    ctx.fillStyle = C.dust;
    for (const d of this.dust) {
      const a = d.a0 + d.w * t; d.x = cx + d.rx * Math.cos(a); d.y = cy + d.ry * Math.sin(a) + d.dy;
      const g = (intro ? smooth((p - d.delay) / 0.3) : 1) * d.g; if (!g) continue;
      ctx.globalAlpha = g * (hov && hov !== d ? 0.55 : 1);
      ctx.beginPath(); ctx.arc(d.x, d.y, d === hov ? d.r + 1.6 : d.r, 0, Math.PI * 2); ctx.fill();
    }
    ctx.globalAlpha = 1;
    const orbit = (b: Body, front: boolean) => {
      if (!b.og) return; ctx.globalAlpha = b.og; ctx.strokeStyle = b === hov ? C.orbitHi : C.orbit; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.ellipse(cx, cy, b.rx, b.ry, 0, front ? 0 : Math.PI, front ? Math.PI : Math.PI * 2); ctx.stroke(); ctx.globalAlpha = 1;
    };
    const body = (b: Body) => {
      if (!b.g) return; const core = b.rin * b.g;
      paintSphere(ctx, b.x, b.y, core + (b.r - b.rin) * b.gs * b.g, core, b.tok, this.agents, C, { focus: this.focus, alpha: onBody && hov !== b ? 0.42 : 1 });
    };
    const back = this.bodies.filter((b) => b.depth < 0).sort((a, b) => a.depth - b.depth);
    const front = this.bodies.filter((b) => b.depth >= 0).sort((a, b) => a.depth - b.depth);
    this.bodies.forEach((b) => orbit(b, false)); back.forEach(body);
    const yg = intro && !this.centreShown ? smooth(p / 0.22) : 1;
    if (yg) paintYou(ctx, cx, cy, this.rc * (0.6 + 0.4 * yg), C, { alpha: yg * (onBody ? 0.5 : 1), hover: hov === YOU });
    this.bodies.forEach((b) => orbit(b, true)); front.forEach(body);
    this.order = back.concat(front);
    this.drawLabels();
  }

  /** names beside the larger spheres, never over another name or a sphere; a name with nowhere to go waits for hover */
  drawLabels() {
    const { ctx, C, narrow } = this; if (!ctx || !C) return;
    const p = this.progress, hov = this.hover;
    // names: after the intro, or once the read is over (they fade in as the picture settles)
    const la = (p < 1 ? smooth((p - 0.86) / 0.14) : 1) * (this.live ? 0 : this.labelsFrom ? smooth((performance.now() - this.labelsFrom) / LABEL_MS) : 1);
    if (!la) { for (const b of this.bodies) b.box = null; return; }
    const fs = narrow ? 11 : 12, h = fs + 4, maxW = narrow ? 104 : 168, K = narrow ? 5 : 8;
    ctx.font = `500 ${fs}px Geist, -apple-system, 'PingFang SC', system-ui, sans-serif`; ctx.textBaseline = 'middle'; ctx.textAlign = 'left';
    const elig = this.bodies.slice().sort((a, b) => b.r - a.r).slice(0, K), boxes: number[][] = this.hintBox ? [this.hintBox] : [];
    const others: Array<[Body | null, number, number, number]> = [
      ...this.bodies.map((b): [Body | null, number, number, number] => [b, b.x, b.y, b.r]), [null, this.cx, this.cy, this.rc]];
    const gapTo = (x: number, y: number, r: number, bx: number[]) => Math.hypot(x - Math.max(bx[0], Math.min(x, bx[0] + bx[2])), y - Math.max(bx[1], Math.min(y, bx[1] + bx[3]))) - r;
    for (const b of this.bodies) if (!elig.includes(b)) b.box = null;
    for (const b of elig) {
      if (!b.text) { b.text = clipText(ctx, b.p.name, maxW); b.tw = ctx.measureText(b.text).width; }
      const w = b.tw, d = b.r * 0.72, gp = 7;
      const at: Record<string, [number, number]> = {
        r: [b.x + b.r + gp, b.y - h / 2], l: [b.x - b.r - gp - w, b.y - h / 2], t: [b.x - w / 2, b.y - b.r - 4 - h], b: [b.x - w / 2, b.y + b.r + 4],
        tr: [b.x + d + 3, b.y - d - h + 1], br: [b.x + d + 3, b.y + d - 1], tl: [b.x - d - 3 - w, b.y - d - h + 1], bl: [b.x - d - 3 - w, b.y + d - 1],
      };
      let got: [string, number[], number[]] | null = null;
      for (const s of [b.side, 'r', 'l', 'tr', 'br', 'tl', 'bl', 't', 'b']) {
        if (!s) continue;
        const box = [at[s][0], at[s][1], w, h], pad = [box[0] - 4, box[1] - 2, w + 8, h + 4];
        if (pad[0] < 2 || pad[1] < 2 || pad[0] + pad[2] > this.W - 2 || pad[1] + pad[3] > this.H - 2) continue;
        if (boxes.some((o) => hitBox(o, pad))) continue;
        /* attached: clearly nearer its own sphere than any other sphere or the centre, and over no speck of dust */
        const own = Math.max(0, gapTo(b.x, b.y, b.r, box));
        if (others.some(([o, x, y, r]) => o !== b && gapTo(x, y, r, box) < Math.max(own + (narrow ? 10 : 14), own * 2.2))) continue;
        if (this.dust.some((q) => q.x > pad[0] - 3 && q.x < pad[0] + pad[2] + 3 && q.y > pad[1] - 3 && q.y < pad[1] + pad[3] + 3)) continue;
        got = [s, box, pad]; break;
      }
      if (!got) { b.box = null; b.la = 0; continue; }
      if (got[0] !== b.side) b.la = 0;
      b.side = got[0]; b.box = got[1]; boxes.push(got[2]);
      b.la = this.o.motion && this.o.frame === null ? Math.min(1, b.la + 0.08) : 1;
      const a = la * b.la * (hov && hov !== YOU && !('dy' in hov) && hov !== b ? 0.45 : 1);
      // a quiet patch of the page under the name, so no orbit line runs through the letters
      ctx.globalAlpha = a * 0.92; ctx.fillStyle = C.paper; ctx.beginPath(); ctx.roundRect(got[2][0], got[2][1], got[2][2], got[2][3], 5); ctx.fill();
      ctx.globalAlpha = a; ctx.fillStyle = hov === b ? C.ink : C.ink2; ctx.fillText(b.text, b.box[0], b.box[1] + h / 2 + 0.5);
    }
    ctx.globalAlpha = 1;
  }

  hitAt(x: number, y: number): Hit | null {
    const o = this.order, near = (b: Body) => Math.hypot(x - b.x, y - b.y) < Math.max(b.r + 3, 8);
    for (let i = o.length - 1; i >= 0; i--) if (o[i].depth >= 0 && near(o[i])) return o[i];
    if (Math.hypot(x - this.cx, y - this.cy) < this.rc + 3) return YOU;
    for (let i = o.length - 1; i >= 0; i--) if (near(o[i])) return o[i];
    for (const b of o) if (b.box && b.la > 0.5 && x >= b.box[0] - 2 && x <= b.box[0] + b.box[2] + 2 && y >= b.box[1] && y <= b.box[1] + b.box[3]) return b;
    let best: Dust | null = null, bd = 7;
    for (const d of this.dust) { const e = Math.hypot(x - d.x, y - d.y); if (e < bd) { bd = e; best = d; } }
    return best;
  }

  hoverAt(clientX: number, clientY: number) {
    const rect = this.o.canvas.getBoundingClientRect(), x = clientX - rect.left, y = clientY - rect.top;
    const t = this.progress >= 1 ? this.hitAt(x, y) : null;
    if (t !== this.hover) { this.hover = t; this.o.canvas.dataset.hit = String(!!t && !!this.o.onOpen); this.draw(); }
    const tip = this.o.tip;
    if (!t) { tip.dataset.show = 'false'; return; }
    tip.innerHTML = this.o.tipHtml('you' in t ? null : t.p); tip.dataset.show = 'true';
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    let tx = x + 16, ty = y + 16;
    if (tx + tw > rect.width) tx = x - tw - 16;
    if (ty + th > rect.height) ty = y - th - 16;
    tip.style.transform = `translate(${Math.max(0, tx)}px, ${Math.max(0, ty)}px)`;
  }

  /** the tooltip of a project by name, or of the centre ("you"): the review hook ?hover= */
  hoverName(name: string) {
    const b = name === 'you' ? null : this.bodies.find((x) => x.p.name === name); if (!b && name !== 'you') return;
    const rect = this.o.canvas.getBoundingClientRect();
    this.inside = true; this.hoverAt(rect.left + (b ? b.x : this.cx) + 2, rect.top + (b ? b.y : this.cy) + 2);
  }

  hoverOut() { this.hover = null; this.o.tip.dataset.show = 'false'; this.o.canvas.dataset.hit = 'false'; this.draw(); }

  setFocus(a: string | null) { if (this.focus === a || this.progress < 1 || this.live) return; this.focus = a; this.draw(); }

  /* motion: slow, stopped while the pointer is over the system, off for reduced motion */
  private tick = (now: number) => {
    this.raf = 0;
    if (this.disposed || this.paused || document.hidden || !this.visible || this.progress < 1 || !this.projects) { this.lastT = 0; return; }
    const dt = this.lastT ? Math.min(0.1, (now - this.lastT) / 1000) : 0; this.lastT = now;
    if (!this.inside && this.o.motion) this.t += dt;
    const fading = !!this.labelsFrom && now - this.labelsFrom < LABEL_MS + 100;
    if (now - this.lastDraw > 30) { this.lastDraw = now; this.draw(); }
    if (this.o.motion || this.easing || fading) this.raf = requestAnimationFrame(this.tick);
  };

  run() { if ((this.o.motion || this.easing || this.labelsFrom) && this.o.frame === null && !this.raf && !this.disposed) { this.lastT = 0; this.raf = requestAnimationFrame(this.tick); } }
}
