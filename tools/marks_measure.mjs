// SPDX-License-Identifier: GPL-3.0-or-later
//
// How a drawn mark is measured (tools/fit_marks.mjs, which fits the files, and tools/marks_check.mjs, which checks
// the pages): from the pixels of one shot, each rect's glyph is what has alpha of at least one half; its drawn
// bounding box, the box's centre, the area of its convex hull, and its mean colour (alpha-weighted, 0..255).

import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const PW = process.env.PLAYWRIGHT_MODULE ?? `${process.env.HOME}/.npm/_npx/9833c18b2d85bc59/node_modules/playwright`;
const EXE = process.env.CHROMIUM ?? `${process.env.HOME}/Library/Caches/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-mac-arm64/chrome-headless-shell`;

export const launch = () => require(PW).chromium.launch({ executablePath: EXE });

/** `rects` in CSS px of a shot taken at `dpr`; the results in the same units. */
export async function measureRects(page, png, rects, dpr) {
  return page.evaluate(async ([b64, dpr, rects]) => {
    const im = new Image(); im.src = 'data:image/png;base64,' + b64; await im.decode();
    return rects.map((r) => {
      const W = Math.round(r.w * dpr), H = Math.round(r.h * dpr);
      const c = document.createElement('canvas'); c.width = W; c.height = H;
      const x = c.getContext('2d'); x.drawImage(im, Math.round(r.x * dpr), Math.round(r.y * dpr), W, H, 0, 0, W, H);
      const d = x.getImageData(0, 0, W, H).data;
      let x0 = W, y0 = H, x1 = -1, y1 = -1, sa = 0, sr = 0, sg = 0, sb = 0;
      const left = new Array(H).fill(-1), right = new Array(H).fill(-1);
      for (let y = 0; y < H; y++) for (let i = 0; i < W; i++) {
        const k = (y * W + i) * 4, a = d[k + 3];
        if (a) { sa += a; sr += d[k] * a; sg += d[k + 1] * a; sb += d[k + 2] * a; }
        if (a < 128) continue;
        if (i < x0) x0 = i; if (i > x1) x1 = i; if (y < y0) y0 = y; if (y > y1) y1 = y;
        if (left[y] < 0) left[y] = i; right[y] = i;
      }
      if (x1 < 0) return null;
      /* the convex hull of the rows' outermost pixels' corners (Andrew's monotone chain) */
      const pts = [];
      for (let y = 0; y < H; y++) if (left[y] >= 0) pts.push([left[y], y], [left[y], y + 1], [right[y] + 1, y], [right[y] + 1, y + 1]);
      pts.sort((p, q) => p[0] - q[0] || p[1] - q[1]);
      const cr = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
      const lo = [], hi = [];
      for (const p of pts) { while (lo.length >= 2 && cr(lo[lo.length - 2], lo[lo.length - 1], p) <= 0) lo.pop(); lo.push(p); }
      for (const p of pts.slice().reverse()) { while (hi.length >= 2 && cr(hi[hi.length - 2], hi[hi.length - 1], p) <= 0) hi.pop(); hi.push(p); }
      const hull = lo.slice(0, -1).concat(hi.slice(0, -1));
      let A = 0; for (let k = 0; k < hull.length; k++) { const p = hull[k], q = hull[(k + 1) % hull.length]; A += p[0] * q[1] - q[0] * p[1]; }
      const s = 1 / dpr;
      return { w: (x1 + 1 - x0) * s, h: (y1 + 1 - y0) * s, cx: (x0 + x1 + 1) / 2 * s, cy: (y0 + y1 + 1) / 2 * s,
        hull: Math.abs(A) / 2 * s * s, W: W * s, H: H * s, rgb: [sr / sa, sg / sa, sb / sa] };
    });
  }, [png.toString('base64'), dpr, rects]);
}

/** Relative luminance (WCAG) of an sRGB colour, 0..255 a channel. */
export const luminance = ([r, g, b]) => {
  const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
};
