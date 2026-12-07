// SPDX-License-Identifier: GPL-3.0-or-later
//
// Numbers and times as the prototype writes them (fmtTok, fmtN, whenG,
// whenF, dayShort). Token and count figures read the same in every language
// (7.14B, 482M, 505k); dates follow the language (11月4日, Nov 4). Times are
// local; "now" is the server's clock.

import type { Locale } from '@vendor/i18n/locales';

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export const DAY = 864e5;

export const fmtN = (n: number): string => Math.round(n).toLocaleString('en-US');

/** 1.18B · 372M · 55.7M · 12k, in Chinese as in English (the owner's
 *  decision of 2026-11-17: not 11.8亿 or 5570万). ``_locale`` stays so the
 *  call sites need not change if that is revisited. */
export function fmtTok(n: number, _locale?: Locale): string {
  n = Math.max(0, Math.round(n));
  if (n >= 1e9) return (n / 1e9).toFixed(2).replace(/0$/, '') + 'B';
  if (n >= 1e8) return Math.round(n / 1e6) + 'M';
  if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M';
  if (n >= 1e3) return Math.round(n / 1e3) + 'k';
  return fmtN(n);
}

export const toTime = (iso: string | null | undefined): number => {
  if (!iso) return NaN;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? NaN : t;
};

const startOfDay = (t: number) => { const d = new Date(t); d.setHours(0, 0, 0, 0); return d.getTime(); };

export type DayGroup = 'today' | 'yesterday' | 'earlier';

export function dayOf(t: number, now: number): DayGroup {
  const today = startOfDay(now);
  if (t >= today) return 'today';
  if (t >= startOfDay(today - DAY / 2)) return 'yesterday';
  return 'earlier';
}

export const hhmm = (t: number): string => {
  const d = new Date(t);
  return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
};

/** Mar 10, 2025 · 2025年3月10日 (the year only when it is not this year, unless asked). */
export function fmtDay(t: number, now: number, locale: Locale, year = false): string {
  const d = new Date(t);
  const showYear = year || d.getFullYear() !== new Date(now).getFullYear();
  if (locale === 'zh') return `${showYear ? d.getFullYear() + '年' : ''}${d.getMonth() + 1}月${d.getDate()}日`;
  return `${MON[d.getMonth()]} ${d.getDate()}${showYear ? ', ' + d.getFullYear() : ''}`;
}

/** A local YYYY-MM-DD, as the event log dates a visit. */
export function fmtIsoDate(date: string, now: number, locale: Locale): string {
  const [y, m, d] = date.split('-').map(Number);
  return fmtDay(new Date(y, m - 1, d, 12).getTime(), now, locale);
}

/** Nov 14 · Mar 2025  /  11月14日 · 2025年3月 */
export function dayShort(t: number, now: number, locale: Locale): string {
  const d = new Date(t);
  const thisYear = d.getFullYear() === new Date(now).getFullYear();
  if (locale === 'zh') return thisYear ? `${d.getMonth() + 1}月${d.getDate()}日` : `${d.getFullYear()}年${d.getMonth() + 1}月`;
  return `${MON[d.getMonth()]} ${thisYear ? d.getDate() : d.getFullYear()}`;
}

/** In a list grouped by day: the time today and yesterday, else the date. */
export const whenG = (t: number, now: number, locale: Locale): string =>
  (dayOf(t, now) === 'earlier' ? dayShort(t, now, locale) : hhmm(t));

/** Ungrouped: the time today, "Yesterday", else the date. */
export function whenF(t: number, now: number, locale: Locale): string {
  const g = dayOf(t, now);
  if (g === 'today') return hhmm(t);
  if (g === 'yesterday') return locale === 'zh' ? '昨天' : 'Yesterday';
  return dayShort(t, now, locale);
}

/** 12m · 2h · 2d, then the date  /  12分钟 · 2小时 · 2天 */
export function ago(t: number, now: number, locale: Locale): string {
  const s = Math.max(0, (now - t) / 1000);
  const zh = locale === 'zh';
  if (s < 3600) return zh ? `${Math.max(1, Math.floor(s / 60))}分钟` : `${Math.max(1, Math.floor(s / 60))}m`;
  if (s < 86400) return zh ? `${Math.floor(s / 3600)}小时` : `${Math.floor(s / 3600)}h`;
  if (s < 7 * 86400) return zh ? `${Math.floor(s / 86400)}天` : `${Math.floor(s / 86400)}d`;
  return dayShort(t, now, locale);
}

/** The tooltip's "12m ago" (dates stay as they are). */
export function agoLong(t: number, now: number, locale: Locale): string {
  const s = ago(t, now, locale);
  if ((now - t) / 1000 >= 7 * 86400) return s;
  return locale === 'zh' ? s + '前' : s + ' ago';
}

/** ~/code/acme-api for a folder under the home folder. */
export function shortPath(path: string, home: string): string {
  const h = home.replace(/[\\/]+$/, '');
  return h && (path === h || path.startsWith(h + '/') || path.startsWith(h + '\\')) ? '~' + path.slice(h.length) : path;
}
