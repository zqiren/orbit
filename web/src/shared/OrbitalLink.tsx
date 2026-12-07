// SPDX-License-Identifier: GPL-3.0-or-later
//
// The one link from Orbit to the Orbital app (docs/architecture.md §42): in a project page's top bar, before the
// language, the Orbital mark and 在 Orbital 中打开 / Open in Orbital; at a narrow width the mark alone, its words in
// the quick tooltip. A click asks the host (client.openInOrbital), which opens the app when it is installed, else the
// app's site in the browser. Nothing else: no text around it, no badge, no second mention.
//
// Shown only on a page Orbit's own host serves: it draws nothing until GET /api/plugin/orbital answers `link: true`,
// a route the app's server does not have. And the app never has this file: it copies web/src/project-page/ only
// (tests/test_orbital_link.py holds both).

import { useEffect, useState } from 'react';
import * as client from './client';
import { useText } from './useText';
import './orbital-link.css';

const NARROW = '(max-width: 860px)';
/** Asked once per page load: the host's answer does not change while the page is open. */
let asked: Promise<boolean> | null = null;
const here = () => (asked ??= client.orbital().then((a) => a.link === true, () => false));

function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(() => window.matchMedia(NARROW).matches);
  useEffect(() => {
    const mq = window.matchMedia(NARROW);
    const on = () => setNarrow(mq.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);
  return narrow;
}

export default function OrbitalLink({ project }: { project: string }) {
  const t = useText();
  const narrow = useNarrow();
  const [shown, setShown] = useState(false);
  useEffect(() => {
    let live = true;
    void here().then((ok) => { if (live) setShown(ok); });
    return () => { live = false; };
  }, []);
  if (!shown) return null;
  const words = t('shell.openInOrbital');
  return (
    <button type="button" className="orl" data-testid="open-in-orbital" aria-label={words} data-tt={narrow ? words : undefined}
      onClick={() => { void client.openInOrbital(project).catch(() => { /* not opened: the page stays as it is */ }); }}>
      <img src="/icon-192.png" alt="" />{narrow ? null : <span>{words}</span>}
    </button>
  );
}
