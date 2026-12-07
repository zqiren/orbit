// SPDX-License-Identifier: GPL-3.0-or-later
//
// How an entry is laid out for reading, from what the file already says.
// Display only: nothing here changes what is written, and the editor always
// shows the entry exactly as it is in the file.
//
// - Sections: the file's own `## ` headings (each entry's `section`), in file
//   order; entries before any heading form the first group, with no title.
// - A leading date ("2026-11-18: …", "2026-11-18：…", "2026-11-18 — …",
//   "2026-11-18 …") is taken out of the sentence and shown beside it. Only a
//   real date at the very start, followed by a separator and more words.
// - Detail lines become notes: "- " items (nested by their indent), "1." items
//   with their number, plain lines (often "**Why:** …"), and a `supersedes:`
//   line, which names the old wording this entry replaced.

import type { Entry } from '../../shared/types';

// ---------------------------------------------------------------- sections

export interface Group { section: string | null; entries: Entry[]; /** Its place among the titled groups, or -1. */ si: number }

export function groupsOf(entries: Entry[]): Group[] {
  const out: Group[] = [];
  let si = 0;
  for (const e of entries) {
    const last = out[out.length - 1];
    if (last && last.section === e.section) last.entries.push(e);
    else out.push({ section: e.section, entries: [e], si: e.section == null ? -1 : si++ });
  }
  return out;
}

// ---------------------------------------------------------------- the date

const LEAD_DATE = /^(\d{4})-(\d{2})-(\d{2})(?:\s*[:：]\s*|\s+[—–-]+\s+|\s+)(?=\S)/;

/** The date an entry starts with, and the words after it; null when it does not truly start with a date. */
export function leadDate(text: string): { date: string; rest: string } | null {
  const m = LEAD_DATE.exec(text);
  if (!m) return null;
  const mo = Number(m[2]), d = Number(m[3]);
  if (mo < 1 || mo > 12 || d < 1 || d > 31) return null;
  return { date: `${m[1]}-${m[2]}-${m[3]}`, rest: text.slice(m[0].length) };
}

/** The quiet date: "Nov 18" / "11月18日" this year, else with the year. */
export function quietDate(iso: string, now: number, zh: boolean): string {
  const [y, m, d] = iso.split('-').map(Number);
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const thisYear = y === new Date(now).getFullYear();
  if (zh) return thisYear ? `${m}月${d}日` : `${y}年${m}月${d}日`;
  return thisYear ? `${MON[m - 1]} ${d}` : `${MON[m - 1]} ${d}, ${y}`;
}

// ---------------------------------------------------------------- the words

/** Marks that inline Markdown would draw; a line without any is shown as plain text, unparsed. */
export const hasMarks = (s: string) => /[`*_~[\]<>&\\]|https?:\/\/|www\.|@/.test(s);

/** The whole line is one bold span: it carries no emphasis, so it reads at the entry's weight. */
export const wholeBold = (s: string) => /^\*\*[^*]/.test(s) && /[^*]\*\*$/.test(s) && s.split('**').length === 3;

/** Width in Latin letters (a CJK character counts two): what decides whether an entry might fold. */
export function weight(s: string): number {
  let n = 0;
  for (const ch of s) n += ch.codePointAt(0)! > 0x2e80 ? 2 : 1;
  return n;
}

// ---------------------------------------------------------------- the notes

export interface Note { kind: 'item' | 'num' | 'line' | 'sup'; depth: number; text: string; num?: string }

const SUP = /^supersedes\s*[:：]\s*/i;

export function notesOf(detail: string): Note[] {
  const out: Note[] = [];
  let lastIndent = -1;
  for (const raw of detail.split('\n')) {
    if (!raw.trim()) continue;
    const indent = raw.length - raw.replace(/^\s+/, '').length;
    const s = raw.trim();
    const depth = Math.min(3, Math.floor(indent / 2));
    let m: RegExpExecArray | null;
    if (SUP.test(s)) out.push({ kind: 'sup', depth: 0, text: s.replace(SUP, '') });
    else if ((m = /^[-*+]\s+/.exec(s))) out.push({ kind: 'item', depth, text: s.slice(m[0].length) });
    else if ((m = /^(\d{1,4}[.)])\s+/.exec(s))) out.push({ kind: 'num', depth, text: s.slice(m[0].length), num: m[1] });
    else {
      const prev = out[out.length - 1];
      // A line indented under an item continues it.
      if (prev && prev.kind !== 'sup' && indent > lastIndent) { prev.text += ' ' + s; continue; }
      out.push({ kind: 'line', depth, text: s });
    }
    lastIndent = indent;
  }
  return out;
}
