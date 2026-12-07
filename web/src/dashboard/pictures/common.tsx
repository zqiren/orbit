// SPDX-License-Identifier: GPL-3.0-or-later
//
// What the two pictures share on the page: the agents as the Tree draws
// them, the words it sets on the canvas, an agent's mark as HTML for the
// tooltips and the card, and the quiet mark shown while there is nothing to
// draw (a project still being read, or one no agent has written in yet).

import { useMemo, useRef } from 'react';
import type { Locale } from '@vendor/i18n/locales';
import { markSrc } from '../../shared/agents';
import { Ic, markHtml as sharedMarkHtml } from '../../shared/bits';
import { fmtDay, fmtN } from '../../shared/format';
import type { Text } from '../../shared/useText';
import { treeAgents, type TreeAgent } from './canopy/agents';
import type { Words } from './canopy/render';
import type { Tree } from './canopy/scene';

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** Mar 2025 · 2025年3月 */
export const fmtMonth = (t: number, locale: Locale) => {
  const d = new Date(t);
  return locale === 'zh' ? `${d.getFullYear()}年${d.getMonth() + 1}月` : `${MON[d.getMonth()]} ${d.getFullYear()}`;
};

export const markHtml = (slug: string) => sharedMarkHtml(slug);

export const plural = (t: Text, key: 'pictures.files' | 'pictures.edits' | 'pictures.sessions', n: number) =>
  t(`${key}.${n === 1 ? 'one' : 'other'}`, { n: fmtN(n) });

/** The agents, as the Tree draws them; `kick` redraws when an agent's mark (an image) has loaded. */
export function useTreeAgents(slugs: string[], kick: () => void): TreeAgent[] {
  const kickRef = useRef(kick); kickRef.current = kick;
  const key = slugs.join(',');
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => treeAgents(slugs, markSrc, () => kickRef.current()), [key]);
}

/** The words set on the canvas, read through a ref so a language change needs no new picture. */
export function useWords(t: Text, locale: Locale, now: number, since: number | null): Words {
  const ref = useRef({ t, locale, now, since }); ref.current = { t, locale, now, since };
  return useMemo<Words>(() => ({
    files: (n) => plural(ref.current.t, 'pictures.files', n),
    story: (tree: Tree) => {
      const { t: tt, locale: loc, now: nw, since: sn } = ref.current;
      const bits: string[] = [];
      if (Number.isFinite(tree.p.born)) bits.push(tt('front.since', { date: fmtMonth(tree.p.born, loc) }));
      bits.push(plural(tt, 'pictures.files', tree.root.leaves));
      if (tree.root.fresh && sn != null) bits.push(tt('front.tip.since', { n: fmtN(tree.root.fresh), date: fmtDay(sn, nw, loc) }));
      return bits.join('  ·  ');
    },
  }), []);
}

/** Nothing to draw: the picture's mark, quiet. */
export function Quiet({ icon, testid }: { icon: 'canopy' | 'orbit' | 'folder'; testid: string }) {
  return <div className="cnp-quiet" data-testid={testid} aria-hidden="true"><Ic n={icon} s={40} w={1.1} /></div>;
}
