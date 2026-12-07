// SPDX-License-Identifier: GPL-3.0-or-later
//
// The preferences file, line by line. The server saves the whole file
// (PUT /api/plugin/you/preferences), so every change here is made on the
// text as read: one line added, replaced or taken out, and every other byte
// left exactly as it was. Lines are split the way the server numbers them
// (Python's str.splitlines), so an entry's `line` is an index here.
//
// A line is what the app's remember_about_user writes:
//   - <the fact> <!--from:<project> <YYYY-MM-DD>-->
// A line added by hand gets the date alone (<!--from:YYYY-MM-DD-->), which
// the server reads as "no project, that day". Editing keeps the line's own
// bullet and origin and replaces only the fact.

/** Python's str.splitlines boundaries, longest first. */
const BREAK = /\r\n|[\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029]/g;
const STAMP = /\s*<!--from:.*?-->\s*$/;

export interface Split { lines: string[]; breaks: string[] }

/** `lines[i]` followed by `breaks[i]` ("" for a last line without one). */
export function split(text: string): Split {
  const lines: string[] = [], breaks: string[] = [];
  let at = 0;
  for (const m of text.matchAll(BREAK)) {
    lines.push(text.slice(at, m.index));
    breaks.push(m[0]);
    at = m.index! + m[0].length;
  }
  if (at < text.length) { lines.push(text.slice(at)); breaks.push(''); }
  return { lines, breaks };
}

const join = ({ lines, breaks }: Split) => lines.map((l, i) => l + breaks[i]).join('');

/** What the user typed, as one line: newlines become spaces, a typed bullet is dropped. */
export function oneLine(text: string): string {
  const t = text.split(/\s+/).filter(Boolean).join(' ');
  return t.startsWith('- ') ? t.slice(2).trim() : t;
}

/** The file with `fact` as a new last line, dated `day` (YYYY-MM-DD). */
export function addLine(content: string, fact: string, day: string): string {
  const sep = content && !/[\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029]$/.test(content) ? '\n' : '';
  return content + sep + `- ${fact} <!--from:${day}-->\n`;
}

/** Line `i` with its fact replaced; its indent, bullet and origin kept. Null when there is no such line. */
export function editLine(content: string, i: number, fact: string): string | null {
  const s = split(content);
  const raw = s.lines[i];
  if (raw == null || !raw.trim()) return null;
  const stamp = raw.match(STAMP)?.[0] ?? '';
  const body = stamp ? raw.slice(0, raw.length - stamp.length) : raw;
  const indent = body.match(/^\s*/)![0];
  const bullet = body.slice(indent.length).startsWith('- ') ? '- ' : '';
  s.lines[i] = indent + bullet + fact + stamp;
  return join(s);
}

/** The file without line `i` and its line break; every other line, its break included, as it was. */
export function removeLine(content: string, i: number): string | null {
  const s = split(content);
  if (s.lines[i] == null) return null;
  s.lines.splice(i, 1);
  s.breaks.splice(i, 1);
  return join(s);
}

/** The line `raw` in `content`: at `near` if it is still there, else the only line equal to it. */
export function find(content: string, raw: string, near: number): number {
  const { lines } = split(content);
  if (lines[near] === raw) return near;
  const at = lines.flatMap((l, i) => (l === raw ? [i] : []));
  return at.length === 1 ? at[0] : -1;
}

export const lineAt = (content: string, i: number): string | undefined => split(content).lines[i];
