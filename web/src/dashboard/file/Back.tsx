// SPDX-License-Identifier: GPL-3.0-or-later
//
// The file page's way back: the shared crumb's (shared/PageFrame.tsx, Crumb)
// words and moves, copied here so the line can fold it. With room, the back
// chevron, then the project and where the reader came from (in the crumb's
// order); without room (`bare`), the chevron alone, the same path in its
// tooltip, so the file's name keeps the room. With its words, the crumb runs
// into the file's name (a last "/"), so the two read as one title.

import { Ic } from '../../shared/bits';
import { entry, goBack, open, projectAt, type Route } from '../../shared/router';
import { FROM_SEARCH } from '../../shared/Search';
import { useText } from '../../shared/useText';

export interface BackPath {
  /** The two places, in the order they read. */
  parts: { label: string; go: () => void }[];
  /** Where the chevron goes. */
  back: () => void;
  /** Where the reader came from (the chevron's label). */
  from: string;
}

export function useBackPath(project: { id: string; name: string }, fallback: Route, fallbackLabel: string): BackPath {
  const t = useText();
  const st = entry();
  const inside = !st.from || st.fromP === project.id;
  const raw = st.from || fallbackLabel;
  const from = raw === FROM_SEARCH ? t('shell.from.search') : raw;
  const back = () => goBack(fallback);
  const proj = { label: project.name, go: () => open(projectAt(project.id)) };
  const came = { label: from, go: back };
  const parts = inside && raw === project.name ? [came] : inside ? [proj, came] : [came, proj];
  return { parts: parts.filter((p) => p.label), back, from };
}

export default function Back({ path, bare }: { path: BackPath; bare: boolean }) {
  const t = useText();
  const full = path.parts.map((p) => p.label).join(' / ');
  return (
    <nav className="crumb fback" aria-label={t('shell.back')} data-bare={bare || undefined}>
      <button type="button" className="ib" aria-label={t('shell.backTo', { to: path.from })} data-tt={bare && full ? full : t('shell.back')}
        onClick={path.back} data-testid="crumb-back"><Ic n="chevL" s={16} w={2} /></button>
      {!bare && path.parts.map((p, i) => (
        <span key={i} className="fbk">
          {i > 0 && <span className="sl">/</span>}
          <button type="button" className="cr" title={p.label} onClick={p.go}>{p.label}</button>
        </span>
      ))}
      {!bare && path.parts.length > 0 && <span className="sl" aria-hidden="true">/</span>}
    </nav>
  );
}

/** How wide the way back's words are, drawn as the line draws them (for deciding whether they fit). */
export function BackMeasure({ path }: { path: BackPath }) {
  return (
    <span className="fmeasure crumb" aria-hidden="true">
      {path.parts.map((p, i) => (
        <span key={i} className="fbk">{i > 0 && <span className="sl">/</span>}<span className="cr">{p.label}</span></span>
      ))}
      {path.parts.length > 0 && <span className="sl">/</span>}
    </span>
  );
}
