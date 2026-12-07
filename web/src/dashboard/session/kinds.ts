// SPDX-License-Identifier: GPL-3.0-or-later
//
// What a "user" message really is. In the owner's long sessions most of the
// user's turns were not typed by the user: Claude Code puts a message from
// another session (`<teammate-message …>`, with its own instruction to the
// agent after it) and a background task's report (`<task-notification>`)
// into the conversation as user turns. They are shown as one quiet line that
// opens, not as the user's bubble, and the list of the user's own turns
// leaves them out. Everything else stays the user's words, as written.

export type Kind =
  | { kind: 'own' }
  | { kind: 'teammate'; from: string; summary: string; body: string }
  | { kind: 'task'; summary: string; status: string; body: string };

const TEAMMATE = /^\s*(?:Another Claude session sent a message:\s*)?<teammate-message\b([^>]*)>([\s\S]*?)<\/teammate-message>/;
const TASK = /^\s*<task-notification>([\s\S]*?)(?:<\/task-notification>|$)/;

const attr = (attrs: string, name: string) => {
  const m = new RegExp(`\\b${name}="([^"]*)"`).exec(attrs);
  return m ? m[1] : '';
};
const tag = (s: string, name: string) => {
  const m = new RegExp(`<${name}>([\\s\\S]*?)</${name}>`).exec(s);
  return m ? m[1].trim() : '';
};

/** The words of a message body sent as JSON or with its line breaks escaped. */
export function readable(body: string): string {
  const b = body.trim();
  if (b.startsWith('{') && b.endsWith('}')) {
    try {
      const o = JSON.parse(b) as unknown;
      if (o && typeof o === 'object' && !Array.isArray(o)) {
        const strings = Object.values(o as Record<string, unknown>).filter((v): v is string => typeof v === 'string' && !!v.trim());
        if (strings.length === Object.keys(o as object).length && strings.length) return strings.join('\n\n');
        return '```json\n' + JSON.stringify(o, null, 2) + '\n```';
      }
    } catch { /* not JSON: as it is */ }
  }
  if (!b.includes('\n') && b.includes('\\n')) return b.replace(/\\n/g, '\n').replace(/\\t/g, '\t').replace(/\\"/g, '"');
  return b;
}

const cache = new Map<string, Kind>();

export function kindOf(text: string): Kind {
  const hit = cache.get(text);
  if (hit) return hit;
  let k: Kind = { kind: 'own' };
  const t = TEAMMATE.exec(text);
  if (t) {
    k = { kind: 'teammate', from: attr(t[1], 'teammate_id'), summary: attr(t[1], 'summary'), body: readable(t[2]) };
  } else {
    const n = TASK.exec(text);
    if (n) k = { kind: 'task', summary: tag(n[1], 'summary'), status: tag(n[1], 'status'), body: readable(tag(n[1], 'result')) };
  }
  if (cache.size > 2000) cache.clear();
  cache.set(text, k);
  return k;
}

/** The first line worth showing of a text (Markdown marks dropped). */
export function firstLine(text: string): string {
  for (const raw of text.split('\n')) {
    const l = raw.replace(/^[#>*\-\s\d.`]+/, '').replace(/[*_`]/g, '').trim();
    if (l) return l;
  }
  return '';
}

/** The search's words, as the page marks them: each word, or each "quoted phrase". */
export function wordsOf(q: string | null | undefined): string[] {
  const out: string[] = [];
  for (const m of (q ?? '').matchAll(/"([^"]*)"|(\S+)/g)) {
    const w = (m[1] ?? m[2] ?? '').trim();
    if (w) out.push(w.toLowerCase());
  }
  return out.sort((a, b) => b.length - a.length);
}

export const matches = (text: string, words: string[]) => {
  if (!words.length) return false;
  const lo = text.toLowerCase();
  return words.every((w) => lo.includes(w)) || words.some((w) => lo.includes(w));
};
