// SPDX-License-Identifier: GPL-3.0-or-later
//
// The language switch, as the app's wizard places it (SetupWizard
// LocaleToggle), on a plain select.

import { Globe } from 'lucide-react';
import { useLocale } from '@vendor/i18n/LocaleContext';
import { LOCALES, type Locale } from '@vendor/i18n/locales';
import { useText } from './useText';

export default function LocaleToggle() {
  const t = useText();
  const { locale, setLocale } = useLocale();
  return (
    <div className="inline-flex shrink-0 items-center gap-1.5">
      <Globe className="h-3.5 w-3.5 text-secondary" aria-hidden="true" />
      <select
        aria-label={t('global.language')}
        data-testid="locale-select"
        value={locale}
        onChange={(e) => setLocale(e.target.value as Locale)}
        className="cursor-pointer rounded-lg border border-border bg-card px-2 py-1 text-xs text-primary transition-all duration-150 focus:border-accent focus:outline-none"
      >
        {LOCALES.map((l) => (
          <option key={l.code} value={l.code}>{l.label}</option>
        ))}
      </select>
    </div>
  );
}
