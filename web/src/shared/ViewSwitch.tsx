// SPDX-License-Identifier: GPL-3.0-or-later
//
// Orbit or Tree: one quiet pair of icons at the picture's top right (inside
// a `.stage`, as `.psw`), the same on the front page and on a project's
// tabs. One choice for the whole dashboard, remembered and named in the
// address (shared/router.ts: setView, useView).

import { Ic } from './bits';
import { setView, useView, type View } from './router';
import { useText } from './useText';

export default function ViewSwitch() {
  const t = useText();
  const view = useView();
  const btn = (v: View, icon: 'orbit' | 'canopy', label: string) => (
    <button type="button" data-mode={v} aria-pressed={view === v} aria-label={label} data-tt={label}
      data-testid={`view-${v}`} onClick={() => setView(v)}><Ic n={icon} s={15} w={1.6} /></button>
  );
  return (
    <span className="vsw psw" role="group" aria-label={t('shell.view')}>
      {btn('orbit', 'orbit', t('shell.view.orbit'))}
      {btn('tree', 'canopy', t('shell.view.tree'))}
    </span>
  );
}
