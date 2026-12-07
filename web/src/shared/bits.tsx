// SPDX-License-Identifier: GPL-3.0-or-later
//
// Small pieces every page shares: an agent's mark (its name in a quick
// tooltip, never on screen), the prototype's line icons, the highlighted
// match, a project's sphere in miniature, a count with an icon, the hint
// sign.

import { useEffect, useRef, type ReactNode } from 'react';
import { agentName, markSrc, monogram } from './agents';
import { useFront } from './frontData';
import { drawMini, readColours } from './sphere';

/** An agent's mark, its name in a quick tooltip (never on screen). */
export function Mark({ a, sm, tt, cls = '' }: { a: string; sm?: boolean; tt?: string | false; cls?: string }) {
  const src = markSrc(a);
  return (
    <span className={`mark${sm ? ' sm' : ''}${src ? '' : ' mono'}${cls ? ' ' + cls : ''}`} data-tt={tt === false ? undefined : tt ?? agentName(a)}
      role="img" aria-label={agentName(a)}>
      {src ? <img src={src} alt="" /> : <i>{monogram(a)}</i>}
    </span>
  );
}

const escHtml = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));

/** The same mark as HTML, for the tooltips drawn as strings (the pictures', the front page's spheres). */
export function markHtml(a: string, cls = ''): string {
  const src = markSrc(a);
  return `<span class="mark${src ? '' : ' mono'}${cls ? ' ' + cls : ''}" role="img" aria-label="${escHtml(agentName(a))}">`
    + (src ? `<img src="${escHtml(src)}" alt="">` : `<i>${escHtml(monogram(a))}</i>`) + '</span>';
}

/** The prototype's icons (its IC table), drawn on a 24 grid. */
const IC = {
  file: <><path d="M13.5 3.5H7A1.5 1.5 0 0 0 5.5 5v14A1.5 1.5 0 0 0 7 20.5h10a1.5 1.5 0 0 0 1.5-1.5V8.5z" /><path d="M13.5 3.5v5h5" /></>,
  // the four kinds of document an agent makes (core/artifacts.py KINDS): the file, a band, a screen, a grid, lines
  pdf: <><path d="M13.5 3.5H7A1.5 1.5 0 0 0 5.5 5v14A1.5 1.5 0 0 0 7 20.5h10a1.5 1.5 0 0 0 1.5-1.5V8.5z" /><path d="M13.5 3.5v5h5" /><rect x="8.5" y="13" width="7" height="4" rx="1" /></>,
  slides: <><rect x="3.5" y="4.5" width="17" height="11.5" rx="1.5" /><path d="M12 16v3.5M8.5 19.5h7M7.5 9h5M7.5 12h3" /></>,
  sheet: <><rect x="4.5" y="4.5" width="15" height="15" rx="1.5" /><path d="M4.5 9.5h15M4.5 14.5h15M10 9.5v10" /></>,
  doc: <><path d="M13.5 3.5H7A1.5 1.5 0 0 0 5.5 5v14A1.5 1.5 0 0 0 7 20.5h10a1.5 1.5 0 0 0 1.5-1.5V8.5z" /><path d="M13.5 3.5v5h5" /><path d="M8.5 12.5h7M8.5 15.5h7M8.5 9.5h2.5" /></>,
  chat: <path d="M20.5 12a8.5 8.5 0 0 1-12.3 7.6L3.5 20.5l1-4.4A8.5 8.5 0 1 1 20.5 12z" />,
  chevL: <path d="m15 18-6-6 6-6" />,
  chevR: <path d="m9 18 6-6-6-6" />,
  folder: <path d="M3.5 7A1.5 1.5 0 0 1 5 5.5h3.6l2 2H19A1.5 1.5 0 0 1 20.5 9v8.5A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z" />,
  x: <path d="M7 7l10 10M17 7 7 17" />,
  person: <><circle cx="12" cy="8" r="4" /><path d="M4.5 20.5a7.5 7.5 0 0 1 15 0" /></>,
  orbit: <><circle cx="12" cy="12" r="2.7" /><ellipse cx="12" cy="12" rx="9.4" ry="4.3" transform="rotate(-22 12 12)" /></>,
  canopy: <><path d="M12 21v-10.6M12 16l-4.4-3.8M12 13.5l4.3-3.6" /><circle cx="12" cy="7.3" r="2.5" /><circle cx="5.9" cy="10.6" r="2.1" /><circle cx="18.2" cy="8.4" r="2.1" /></>,
  lessons: <path d="M9.5 18h5M10.5 21h3M12 3a6 6 0 0 0-3.8 10.6c.8.7 1.3 1.6 1.3 2.4h5c0-.8.5-1.7 1.3-2.4A6 6 0 0 0 12 3z" />,
} satisfies Record<string, ReactNode>;
export type IconName = keyof typeof IC;

/** An artifact's icon by its name: a PDF, slides, a sheet or a document has its own; Markdown and HTML the file. */
export function fileIcon(name: string): IconName {
  const ext = name.includes('.') ? name.slice(name.lastIndexOf('.') + 1).toLowerCase() : '';
  if (ext === 'pdf') return 'pdf';
  if (['pptx', 'ppt', 'key'].includes(ext)) return 'slides';
  if (['xlsx', 'xls', 'numbers'].includes(ext)) return 'sheet';
  if (['docx', 'doc', 'pages'].includes(ext)) return 'doc';
  return 'file';
}

export function Ic({ n, s = 14, w = 1.7 }: { n: IconName; s?: number; w?: number }) {
  return (
    <svg className="ic" width={s} height={s} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={w}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{IC[n]}</svg>
  );
}

export const SearchIcon = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true">
    <circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" />
  </svg>
);

export const OrbitIcon = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.2" aria-hidden="true"><circle cx="8" cy="8" r="6.2" /></svg>
);

/** The match, marked: the whole words where they occur, else each word of them. */
export function Hl({ text, q }: { text: string; q?: string }) {
  const qs = (q ?? '').trim();
  if (!qs) return <>{text}</>;
  const lo = text.toLowerCase();
  const terms = lo.includes(qs.toLowerCase()) ? [qs.toLowerCase()]
    : qs.toLowerCase().split(/\s+/).filter(Boolean).sort((a, b) => b.length - a.length);
  const out: ReactNode[] = [];
  let i = 0, k = 0;
  while (i < text.length) {
    let at = -1, len = 0;
    for (const t of terms) { const j = lo.indexOf(t, i); if (j >= 0 && (at < 0 || j < at)) { at = j; len = t.length; } }
    if (at < 0) break;
    out.push(text.slice(i, at), <mark key={k++} className="hit">{text.slice(at, at + len)}</mark>);
    i = at + len;
  }
  out.push(text.slice(i));
  return <>{out}</>;
}

/** A needed hint behind a small sign, shown on hover or focus (tap on a phone). */
export function Hint({ tip, side }: { tip: string; side?: 'left' | 'up' }) {
  return <span className={`hint${side ? ' ' + side : ''}`} tabIndex={0} data-tip={tip}>?</span>;
}

/** A project's sphere in miniature. */
export function Mini({ id, size }: { id: string; size: number }) {
  const f = useFront();
  const ref = useRef<HTMLCanvasElement>(null);
  const p = f.orbitOf.get(id);
  useEffect(() => {
    const root = f.root();
    if (ref.current && p && root) drawMini(ref.current, p, size, f.tokMax, f.agents, readColours(root, f.agents));
  }, [p, size, f.tokMax, f.agents, f.theme, f]);
  return <canvas ref={ref} aria-hidden="true" style={{ width: size, height: size }} />;
}

/** A count with an icon and a quick tooltip; empty when zero. */
export function Nf({ icon, n, tt, cls = '' }: { icon?: IconName; n: number | null | undefined; tt?: string; cls?: string }) {
  return (
    <span className={`nf ${cls}`} data-tt={n ? tt : undefined}>
      {n ? <>{icon && <Ic n={icon} s={13} w={1.8} />}{typeof n === 'number' ? n.toLocaleString('en-US') : n}</> : ''}
    </span>
  );
}

/** The agents as toggles (a list's filter), when there are two or more. */
export function AgentFilter({ show, onToggle, attr, agents }: {
  show: Record<string, boolean>; onToggle: (a: string) => void; attr: string; agents?: string[];
}) {
  const f = useFront();
  const list = agents ?? f.listed;
  if (list.length < 2) return null;
  return (
    <div className={`afilter${list.length > 3 ? ' many' : ''}`}>
      {list.map((a) => (
        <button key={a} type="button" tabIndex={attr === 'data-qagent' ? -1 : undefined} {...{ [attr]: a }} aria-pressed={!!show[a]} data-tt={agentName(a)} onClick={() => onToggle(a)}>
          <Mark a={a} tt={false} />
        </button>
      ))}
    </div>
  );
}
