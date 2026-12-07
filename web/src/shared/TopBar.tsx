// SPDX-License-Identifier: GPL-3.0-or-later
//
// The top bar of every page (the prototype's .top and .pp-top): on the front
// page the Orbit mark; below it, the mark with a back chevron, which goes
// home. The one search in the middle, carrying the project as a chip on a
// page inside a project. At the right the language (every page) and what the
// page adds (the front page: Import projects). On a project's page, before them, the one link to the Orbital app
// (OrbitalLink: shown only on a page Orbit's own host serves).

import type { ReactNode } from 'react';
import { Globe } from 'lucide-react';
import { useLocale } from '@vendor/i18n/LocaleContext';
import { LOCALES, type Locale } from '@vendor/i18n/locales';
import { Ic } from './bits';
import OrbitalLink from './OrbitalLink';
import { goHome, useRoute } from './router';
import Search, { type SearchProps } from './Search';
import { useText } from './useText';

export function LanguageButton() {
  const t = useText();
  const { locale, setLocale } = useLocale();
  return (
    <span className="ib" data-tt={LOCALES.find((l) => l.code === locale)?.label}>
      <Globe size={15} strokeWidth={1.7} aria-hidden="true" />
      <select aria-label={t('global.language')} value={locale} data-testid="locale-select"
        onChange={(e) => setLocale(e.target.value as Locale)}>
        {LOCALES.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
      </select>
    </span>
  );
}

export interface TopBarProps extends SearchProps {
  /** The front page: the mark alone, no way back. */
  home?: boolean;
  /** Icons before the language, at the right. */
  acts?: ReactNode;
}

export default function TopBar({ home, acts, scope, onShowAll }: TopBarProps) {
  const t = useText();
  const { route } = useRoute();
  return (
    <header className="top" data-testid="top-bar">
      {home ? (
        <><img src="/icon-192.png" alt="" />Orbit</>
      ) : (
        <button type="button" className="pp-back" onClick={goHome} aria-label={t('shell.home')} data-testid="go-home">
          <Ic n="chevL" s={16} w={2} /><img src="/icon-192.png" alt="" />Orbit
        </button>
      )}
      <Search scope={scope} onShowAll={onShowAll} />
      <div className="acts">{route.page === 'project' ? <OrbitalLink project={route.project} /> : null}{acts}<LanguageButton /></div>
    </header>
  );
}
