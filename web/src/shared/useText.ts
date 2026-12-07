// SPDX-License-Identifier: GPL-3.0-or-later
//
// t(key) over the plugin's strings and the app's, in the app's locale. The
// same function for as long as the locale stays, so it can sit in a
// dependency list.
//
// The plugin's strings are one file per page folder, merged here, so the
// pages' builders never edit one file: shared/strings.ts ("plugin.", "shell."),
// dashboard/front/strings.ts ("front."), project/ ("project."), session/
// ("session."), file/ ("file."), you/ ("you."), pictures/ ("pictures.").
// A key outside its file's prefix, or the same key in two files, is reported
// in the console when the page loads.

import { useCallback } from 'react';
import { STRINGS, type StringEntry, type StringKey } from '@vendor/i18n/strings';
import { useLocale } from '@vendor/i18n/LocaleContext';
import { interpolate, resolve, type TVars } from '@vendor/i18n/useT';
import { FRONT_STRINGS } from '../dashboard/front/strings';
import { PROJECT_STRINGS } from '../dashboard/project/strings';
import { SESSION_STRINGS } from '../dashboard/session/strings';
import { FILE_STRINGS } from '../dashboard/file/strings';
import { YOU_STRINGS } from '../dashboard/you/strings';
import { PICTURES_STRINGS } from '../dashboard/pictures/strings';
import { SHARED_STRINGS } from './strings';

const PARTS: Array<[string[], Record<string, StringEntry>]> = [
  [['plugin.', 'shell.'], SHARED_STRINGS],
  [['front.'], FRONT_STRINGS],
  [['project.'], PROJECT_STRINGS],
  [['session.'], SESSION_STRINGS],
  [['file.'], FILE_STRINGS],
  [['you.'], YOU_STRINGS],
  [['pictures.'], PICTURES_STRINGS],
];

export const PLUGIN_STRINGS = {
  ...SHARED_STRINGS, ...FRONT_STRINGS, ...PROJECT_STRINGS, ...SESSION_STRINGS, ...FILE_STRINGS,
  ...YOU_STRINGS, ...PICTURES_STRINGS,
};

(() => {
  const seen = new Set<string>();
  for (const [prefixes, part] of PARTS) {
    for (const k of Object.keys(part)) {
      if (!prefixes.some((p) => k.startsWith(p))) console.error(`[strings] ${k} is not under ${prefixes.join(' or ')}`);
      if (seen.has(k)) console.error(`[strings] ${k} is defined twice`);
      seen.add(k);
    }
  }
})();

export type PluginKey = keyof typeof PLUGIN_STRINGS;
export type TextKey = PluginKey | StringKey;
export type Text = (key: TextKey, vars?: TVars) => string;

export function useText(): Text {
  const { locale } = useLocale();
  return useCallback<Text>((key, vars) => {
    const entry = ((PLUGIN_STRINGS as Record<string, StringEntry>)[key]
      ?? (STRINGS as Record<string, StringEntry>)[key]);
    return interpolate(resolve(entry, locale, key), vars);
  }, [locale]);
}
