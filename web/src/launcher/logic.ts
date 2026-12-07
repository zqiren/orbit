// SPDX-License-Identifier: GPL-3.0-or-later
//
// The launcher's rules that are not drawing (prototypes/launcher/index.html): what the feed's answers mean for a
// row, a mark and the picker. Pure, with no imports, so node runs its test as it is (web/tests/launcher-logic.test.ts).

// ---------------------------------------------------------------- the feed's shapes (docs/build/backend-api.md)

export type State = 'needs' | 'running' | 'error' | 'unread' | null;

export interface FSession {
  ref: string; agent: string; title: string | null; project: string | null; place: string | null;
  folder: string | null; at: string; reply: string | null; state: State; stopped: string | null; by_agent: boolean;
  /** It counts on the mark (new and wants the person). */
  counts?: boolean;
  /** With words typed: the sentence said in the session the words were found in, when the title lacks some. */
  said?: string | null;
  /** Its own agent reopens it with nothing typed (the agent's own resume; dashboard/start.py's rule). */
  reopens?: boolean;
  /** Its result (the agent's final message, cleaned) is longer than its line (`reply`, cut at 160): the selected row
   *  opens to more of it (docs/architecture.md §41). */
  more?: boolean;
}
export interface FArtifact {
  path: string; name: string; kind: string; project: string | null; place: string | null; folder: string | null;
  at: string; agents: string[]; sessions: number; session: string; exists: boolean;
  /** With words typed: the sentence said when it was written that the words were found in, when its path and
   *  project lack some. */
  said?: string | null;
}
export interface FProject { id: string; name: string; folder: string; parent: string | null; agents: string[]; at: string | null }
export interface FWindow {
  kind: 'five_hour' | 'weekly' | 'weekly_opus' | 'weekly_sonnet' | 'monthly' | string;
  used_pct: number | null; left_pct: number | null; resets_at: string | null; reset_passed: boolean; observed_at: string;
}
export interface FRoom { windows: FWindow[]; left_pct: number | null; out: boolean; back_at: string | null; observed_at: string }
/** Where an agent opens: its command line in a terminal, or its desktop app (core/places.py). */
export type Place = 'cli' | 'app';
/** Its desktop app, where `places` has it: the app's name; how it opens from here (`folder`: on a new session in the
 *  folder; `only`: the app itself, brought forward, with no folder: it has no way to be opened at one); `sessions`:
 *  it opens a session too (its own, or one Orbit landed in it), so a continue can open there. */
export interface FApp { name: string; opens: 'folder' | 'only'; sessions: boolean }
/** `places`: where it can open here, the command line first; `place`: where a new session lands (where it was
 *  last used). Absent when it cannot be started here. `receives`: another agent's session can be continued in it
 *  with nothing typed (Orbit lands it there); an agent that would open a new session with nothing of the other's
 *  is never offered for it. A session's own agent is offered when it reopens that session (`FSession.reopens`).
 *  The feed's order is the person's: the agents used last first. */
export interface FAgent {
  slug: string; name: string; reads: boolean; starts: boolean; receives?: boolean; room: FRoom | null;
  places?: Place[]; place?: Place; app?: FApp;
  /** Its newest session ended, within the error window, on something the person must fix (core/agents/endings.py):
   *  the kind, and when it ended. Absent: none. */
  fault?: { kind: string; at: string };
  /** It cannot be started here and why: its command (by its name), or its desktop app, is not found. */
  missing?: { command?: string; app?: boolean };
  /** A task typed in the Sessions tab's text area can be its new session's first message (its module takes one and
   *  its command line is here; a desktop app is only opened). Absent (an older host): it cannot. */
  takes_message?: boolean;
}
export interface ListAnswer { now: string; complete: boolean; total: number; offset: number; limit: number }

export type Tab = 's' | 'a' | 'p';
/** What the list is narrowed to: a project (by its id), or a folder that is in no project. */
export type Filter = { kind: 'project'; id: string; name: string; folder: string | null } | { kind: 'folder'; folder: string; name: string };

const MIN = 60_000, H = 60, D = 24 * H, W = 7 * D;
export const toMs = (iso: string | null | undefined): number => (iso ? Date.parse(iso) : NaN);

// ---------------------------------------------------------------- time

export interface AgoWords { now: string; m: (n: number) => string; h: (n: number) => string; yest: string; d: (n: number) => string; w: (n: number) => string }

/** The prototype's ago(): minutes, hours, yesterday, days, weeks. */
export function ago(at: string | null, now: string, w: AgoWords): string {
  const t = toMs(at), n = toMs(now);
  if (Number.isNaN(t) || Number.isNaN(n)) return '';
  const m = Math.max(0, Math.floor((n - t) / MIN));
  return m < 1 ? w.now : m < H ? w.m(m) : m < D ? w.h(Math.round(m / H)) : m < 2 * D ? w.yest
    : m < W ? w.d(Math.round(m / D)) : w.w(Math.round(m / W));
}

const two = (v: number) => String(v).padStart(2, '0');
/** When a limit comes back: the clock time when that is today, otherwise the day (the prototype's whenShort). */
export function whenShort(at: number, now: number, days: string[]): string {
  const a = new Date(at), b = new Date(now);
  const sameDay = a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  return sameDay ? `${two(a.getHours())}:${two(a.getMinutes())}` : days[a.getDay()];
}

// ---------------------------------------------------------------- states

/** The dot's class for a state (blue done, green running, yellow needs you, red error). */
export const DOT: Record<string, string> = { unread: 'done', running: 'run', needs: 'need', error: 'fail' };

/** The count on the resting mark: the rows the feed says count (dashboard/feed.py Feed.counted, the one rule: needs
 *  you; done or stopped on a failure while nobody watched, after Orbit first started, not looked at since). A red
 *  row of an old failure is not counted. */
export const attention = (rows: { counts?: boolean }[]): number => rows.filter((r) => r.counts === true).length;

// ---------------------------------------------------------------- read (docs/architecture.md §40)

/** What reading a session row would change: its done dot, or a new failure's count. Never needs you, running, an old
 *  failure, nothing (the host's own rule for "all read" is the same: dashboard/feed.py Feed.readable). */
export const readable = (r: { state: State; counts?: boolean }): boolean =>
  r.state === 'unread' || (r.state === 'error' && r.counts === true);
/** A row read: the done dot goes; a failure stops counting and keeps its red dot; any other row is as it was. It stays
 *  where it is in the list. */
export function readRow<T extends { state: State; counts?: boolean }>(r: T): T {
  if (!readable(r)) return r;
  return r.state === 'unread' ? { ...r, state: null, counts: false } : { ...r, counts: false };
}
/** ⇧⌘U marks the selected row read, ⌥⇧⌘U all (⌃ for ⌘ too, as ⌘F and ⌘N take it). By the key's place, not its
 *  character: ⌥ makes U another character (a dead key on a US layout), and Shift its capital. */
export const readKey = (e: { code: string; shift?: boolean; alt?: boolean; meta?: boolean; ctrl?: boolean }): 'one' | 'all' | null =>
  e.code === 'KeyU' && e.shift && (e.meta || e.ctrl) ? (e.alt ? 'all' : 'one') : null;

// ---------------------------------------------------------------- the pointer

/** Whether a pointer event is the pointer moving (so the row under it becomes the selected one): not its first sight
 *  (a panel opening under a resting pointer), and not the same screen point again (a list scrolling under a still
 *  pointer, or the same movement told twice). */
export const pointerMoved = (last: { x: number; y: number } | null, now: { x: number; y: number }): boolean =>
  last != null && (last.x !== now.x || last.y !== now.y);

// ---------------------------------------------------------------- the cursor and the list read again under it

/** A row by what it is (its session, its file, its project), not by where it is in the list. */
export const rowKey = (r: FSession | FArtifact | FProject): string =>
  'ref' in r ? r.ref : 'path' in r ? r.path : r.id;

/** Where the cursor is: `i`, the index it was put at; `key`, the row the person put it on (the arrow keys, the
 *  pointer, a click), null where the panel put it itself (on opening, on typing, on a tab: the newest row). */
export interface Cur { i: number; key: string | null }

/** The cursor's index in the list as it is now (`keys`, each row's rowKey): the row the person put it on wherever
 *  it moved to as the list was read again (a new session on top, a session with a new turn); that row gone, or none
 *  put, the index, kept inside the list. `lo`: the first index it can take (-1, the Sessions tab's "New session"). */
export function cursorAt(keys: string[], c: Cur, lo: number): number {
  if (c.key != null) { const k = keys.indexOf(c.key); if (k >= 0) return k; }
  return keys.length ? Math.max(lo, Math.min(c.i, keys.length - 1)) : lo;
}

/** The next page added to the rows shown, with no row twice: the list moves under its pages while they are read (a
 *  session with a new turn goes to the top, so the next page starts with a row already shown). */
export function addPage<T extends FSession | FArtifact | FProject>(rows: T[], page: T[]): T[] {
  const seen = new Set(rows.map(rowKey)), out = [...rows];
  for (const r of page) { const k = rowKey(r); if (!seen.has(k)) { seen.add(k); out.push(r); } }
  return out;
}

// ---------------------------------------------------------------- room left (the prototype's quota, mstate and limits)

const OLD_MS = 6 * H * MIN;

export interface Quota {
  room: number; state: 'room' | 'low' | 'out'; back: number | null; old: boolean; reset: number | null;
}

/** What the launcher reads off an agent's figures. A window whose reset has passed is free; an old figure (more than
 *  six hours) keeps its share, still. Null: the agent records nothing, or nothing with a share. */
export function quota(room: FRoom | null | undefined, now: number): Quota | null {
  if (!room) return null;
  const wins = room.windows.map((x) => {
    const passed = x.reset_passed || (x.resets_at != null && toMs(x.resets_at) <= now);
    const used = passed ? 0 : x.used_pct;
    return { used, reset: x.resets_at ? toMs(x.resets_at) : null, passed, old: now - toMs(x.observed_at) > OLD_MS && !passed };
  }).filter((x) => x.used != null) as { used: number; reset: number | null; passed: boolean; old: boolean }[];
  if (room.out && !wins.some((x) => x.used >= 100)) {
    return { room: 0, state: 'out', back: room.back_at ? toMs(room.back_at) : null, old: false, reset: null };
  }
  if (!wins.length) return null;
  const bind = wins.reduce((a, b) => (b.used > a.used ? b : a));
  const left = Math.max(0, Math.round(100 - bind.used));
  const state = left <= 0 ? 'out' : left <= 20 ? 'low' : 'room';
  const outs = wins.filter((x) => x.used >= 100 && x.reset != null).map((x) => x.reset as number);
  const back = state === 'out' ? (outs.length ? Math.max(...outs) : room.back_at ? toMs(room.back_at) : null) : null;
  return { room: left, state, back, old: bind.old, reset: bind.passed ? null : bind.reset };
}

export type MarkState = { s: 'none' } | { s: 'out' } | { s: 'room' | 'low'; left: number; old: boolean };

export function markState(room: FRoom | null | undefined, now: number): MarkState {
  const q = quota(room, now);
  if (!q) return { s: 'none' };
  if (q.state === 'out') return { s: 'out' };
  return { s: q.state, left: q.room, old: q.old };
}

export interface Limit { left: number; out: boolean; back: number | null; old: boolean }

/** Each limit on its own, for the picker's two columns: the five-hour one and the tighter weekly one. */
export function limits(room: FRoom | null | undefined, now: number): { h5: Limit | null; wk: Limit | null } {
  const one = (x: FWindow | undefined): Limit | null => {
    if (!x || x.used_pct == null) return null;
    const passed = x.reset_passed || (x.resets_at != null && toMs(x.resets_at) <= now);
    const used = passed ? 0 : x.used_pct;
    return { left: Math.max(0, Math.round(100 - used)), out: used >= 100, back: x.resets_at ? toMs(x.resets_at) : null,
      old: now - toMs(x.observed_at) > OLD_MS && !passed };
  };
  const ws = room?.windows ?? [];
  const weekly = ws.filter((x) => x.kind.startsWith('weekly') && x.used_pct != null)
    .sort((a, b) => (b.used_pct as number) - (a.used_pct as number));
  return { h5: one(ws.find((x) => x.kind === 'five_hour')), wk: one(weekly[0]) };
}

/** One line of the picker: an agent, opened at `place` (Enter or a click: where the person works with it, or where
 *  the continued session ran), with `other`, its other place here when it has two (→ or the row's small control: the
 *  person's own pick); or a new session here. */
export type DDItem = { ag: string; place: Place; other?: Place; off?: true } | { nw: true };

/** The picker's lines, one per agent: each agent of `order` that can be started here, in the feed's order (the agents
 *  the person used last first, then the rest in a stable order). A continue offers only the agents the session `s`
 *  can be continued in (its own agent when it reopens it, another when it takes it with nothing typed), each only at
 *  the places that can open it (a desktop app that opens no session is not one), its own agent where the session ran
 *  (`sp`), and ends with a new session here. */
export function pickerItems(agents: FAgent[], order: string[], cont: boolean,
  s?: { agent: string; reopens?: boolean }, sp?: Place | null): DDItem[] {
  const items: DDItem[] = [];
  const want = new Set(order);
  for (const a of agents) {
    // a new session's picker shows an agent that cannot be started here, in its place (`off`: it cannot be picked),
    // when the feed says why; a continue offers only what can take the session
    if (want.has(a.slug) && !a.starts && !cont && (a.missing?.command || a.missing?.app)) {
      items.push({ ag: a.slug, place: a.missing.app && !a.missing.command ? 'app' : 'cli', off: true });
      continue;
    }
    if (!want.has(a.slug) || !a.starts || (cont && !continuesIn(a, s))) continue;
    const ps = (a.places?.length ? a.places : (['cli'] as Place[])).filter((p) => !cont || p === 'cli' || !!a.app?.sessions);
    if (!ps.length) continue;
    const pref = cont && s?.agent === a.slug && sp ? sp : a.place;
    const place = pref && ps.includes(pref) ? pref : ps[0];
    const other = ps.find((p) => p !== place);
    items.push(other ? { ag: a.slug, place, other } : { ag: a.slug, place });
  }
  return cont ? [...items, { nw: true }] : items;
}

/** Where the picker's cursor starts: on `ag`'s line, when `ag` can be started here and has room (`strict`: and is
 *  healthy, `lineStatus`); else on nothing (-1), as the prototype has it. */
export function pickerCur(items: DDItem[], agents: FAgent[], ag: string | undefined, now: number, strict = false): number {
  if (!ag || !(strict ? healthy(ag, agents, now) : opensHere(ag, agents, now))) return -1;
  return items.findIndex((x) => 'ag' in x && x.ag === ag && !x.off);
}

/** Where the picker's cursor starts among `cands` (in order: a continue's own agent; a new session's preferred agent,
 *  then the agents' order): the first healthy one; with no healthy line in the picker at all, today's rule among the
 *  lines that can be picked (the first with room: a failed one's sign may be stale); else none (-1). An agent out of
 *  room, or whose last session needs a fix, is never preselected while a healthy line can be. */
export function startCur(items: DDItem[], agents: FAgent[], cands: (string | undefined)[], now: number): number {
  const first = (strict: boolean) => {
    for (const ag of cands) { const k = pickerCur(items, agents, ag, now, strict); if (k >= 0) return k; }
    return -1;
  };
  const k = first(true);
  if (k >= 0) return k;
  return items.some((x) => 'ag' in x && !x.off && healthy(x.ag, agents, now)) ? -1 : first(false);
}

/** The agent the picker of a new session with no project (the Sessions tab's "New session", ⌘N) starts on: the first
 *  line of the picker's own order (the agent the person used last) that is healthy, else the first with room, else its
 *  first line that can be picked (the cursor then starts on none: `pickerCur` never preselects an agent out of room);
 *  null: none can be started here. */
export function defaultLine(items: DDItem[], agents: FAgent[], now: number): Extract<DDItem, { ag: string }> | null {
  const lines = items.filter((x): x is Extract<DDItem, { ag: string }> => 'ag' in x && !x.off);
  return lines.find((x) => healthy(x.ag, agents, now)) ?? lines.find((x) => opensHere(x.ag, agents, now)) ?? lines[0] ?? null;
}

/** A line the person can pick: every line but an agent that cannot be started here. */
export const pickable = (x: DDItem): boolean => 'nw' in x || !x.off;

/** The line the arrow keys (or Tab) go to from `cur` (-1: none, so the first, or with `up` the last), skipping the
 *  lines that cannot be picked, round the ends; -1 when no line can be picked. */
export function ddStep(items: DDItem[], cur: number, up: boolean): number {
  const n = items.length;
  if (cur < 0 || cur >= n) {
    const ks = items.map((x, i) => (pickable(x) ? i : -1)).filter((i) => i >= 0);
    return ks.length ? ks[up ? ks.length - 1 : 0] : -1;
  }
  for (let d = 1; d <= n; d++) {
    const i = (((cur + (up ? -d : d)) % n) + n) % n;
    if (pickable(items[i])) return i;
  }
  return -1;
}

/** The kinds of a last session's fault the page has words for (strings.ts `launcher.why.<kind>`); another (a newer
 *  host's) shows nothing. */
export const FAULTS = ['signed_out', 'no_balance', 'plan', 'usage_limit', 'model'] as const;
export type Fault = (typeof FAULTS)[number];

/** What a picker line says beyond a healthy one's (only an unusable or abnormal agent): `off`, it cannot be started
 *  here (its command, by name, or its app not found); `fault`, its last session ended on something the person must fix
 *  (the kind, when); `out`, out of room until a time (today's form). A usage limit the room already says is out is the
 *  room's (no second sign); another fault on an agent that is out is its own. */
export type LineStatus = { s: 'ok' } | { s: 'out' } | { s: 'fault'; kind: Fault; at: string }
  | { s: 'off'; command: string | null; app: boolean };

export function lineStatus(a: FAgent | undefined, now: number): LineStatus {
  if (!a) return { s: 'ok' };
  if (!a.starts) return { s: 'off', command: a.missing?.command ?? null, app: !!a.missing?.app };
  const out = quota(a.room, now)?.state === 'out';
  const k = a.fault?.kind as Fault | undefined;
  if (a.fault && k && (FAULTS as readonly string[]).includes(k) && !(out && k === 'usage_limit')) {
    return { s: 'fault', kind: k, at: a.fault.at };
  }
  return out ? { s: 'out' } : { s: 'ok' };
}

/** It can be started here, has room, and its last session needs no fix. */
function healthy(agent: string, agents: FAgent[], now: number): boolean {
  return lineStatus(agents.find((x) => x.slug === agent), now).s === 'ok' && opensHere(agent, agents, now);
}

/** What a line asks the host to open. Enter or a click: its agent and no place, so the host's own rule opens it where
 *  the line says (where the person works with it, or where the continued session ran; core/places.py `choose`), and
 *  it is not the person's pick. `other` (→, or the line's small control): its other place, asked for, which the host
 *  records as the person's pick (`picked`). Null: the line has no other place, or is not an agent's. */
export function lineAsk(x: DDItem | undefined, other: boolean): { agent: string; place?: Place } | null {
  if (!x || !('ag' in x)) return null;
  if (!other) return { agent: x.ag };
  return x.other ? { agent: x.ag, place: x.other } : null;
}

/** A picker line by what it is (its agent, or the new session here), not by where it is in the picker. */
export const ddKey = (x: DDItem): string => ('nw' in x ? '+' : x.ag);

/** The picker's cursor in its lines as they are now: held on the line it was on (`key`, ddKey), wherever that line
 *  moved to as the agents were read again (one found or gone since); that line gone, or one that cannot be picked
 *  now, or none, on no line (-1), so Enter starts nothing until the person moves it, never the next agent in its
 *  place. */
export function ddCursor(items: DDItem[], key: string | null): number {
  const k = key == null ? -1 : items.findIndex((x) => ddKey(x) === key);
  // a line that cannot be picked now (its agent's command gone meanwhile) holds no cursor either
  return k >= 0 && !pickable(items[k]) ? -1 : k;
}

/** The agents' fresh answer says something other than the one shown (only then is it drawn again). */
export const agentsChanged = (shown: FAgent[], got: FAgent[]): boolean => JSON.stringify(shown) !== JSON.stringify(got);

// ---------------------------------------------------------------- the one quiet line (a start refused, the host away)

/** The kinds of refusal the start routes send (`kind`, docs/build/backend-api.md "Starting an agent") that the
 *  launcher can meet, each with its own line (strings.ts `launcher.no.<kind>`). Any other, or none: the plain line
 *  (`other`). The page never shows the host's own words. */
export const REFUSALS = ['not_installed', 'cannot_open', 'cannot_reopen', 'cannot_take', 'cannot_continue', 'needs_words',
  'opens_bare', 'session_file_gone', 'land_failed', 'not_built', 'terminal_failed', 'project_gone', 'folder_gone', 'folder_unknown',
  'session_gone', 'reading', 'unknown_agent', 'hidden', 'cannot_start'] as const;
export type Refusal = (typeof REFUSALS)[number] | 'other';

/** The line a refusal of this kind gets. */
export const refusalOf = (kind: string | null | undefined): Refusal =>
  (REFUSALS as readonly string[]).includes(kind ?? '') ? (kind as Refusal) : 'other';

/** The host did not answer at all (gone, or starting again): a failed fetch, not an answer with an error, and not a
 *  read the page gave up itself. */
export const hostAway = (err: unknown): boolean => err instanceof TypeError;

/** The one line at the panel's foot: the host away, else the refusal of the last start, else none. */
export const quietLine = (away: boolean, refused: string | null, awayWords = ''): string | null =>
  (away ? awayWords : refused);

/** The row opens only the app (a desktop app with no way to be opened at the folder): it says so. */
export const appOnly = (x: DDItem, agents: FAgent[]): boolean =>
  'ag' in x && x.place === 'app' && agents.find((a) => a.slug === x.ag)?.app?.opens === 'only';

/** It can be started here and has room. */
function opensHere(agent: string, agents: FAgent[], now: number): boolean {
  const a = agents.find((x) => x.slug === agent);
  return !!a?.starts && quota(a.room, now)?.state !== 'out';
}

/** Whether the session `s` can be continued in `a`: its own agent when it reopens it, another when that one takes it
 *  with nothing typed. */
function continuesIn(a: FAgent, s?: { agent: string; reopens?: boolean }): boolean {
  return s && a.slug === s.agent ? !!s.reopens : !!a.receives;
}

/** The agent a continue uses without asking: the session's own, when it can be started here, reopens the session
 *  (`reopens`) and has room. Otherwise the row opens the picker: never a new empty session called a continue. */
export function ownReady(s: { agent: string; reopens?: boolean }, agents: FAgent[], now: number): boolean {
  return opensHere(s.agent, agents, now) && !!s.reopens;
}

// ---------------------------------------------------------------- typing and narrowing

/** Typed words, as the routes take them. */
export const words = (q: string): string[] => q.toLowerCase().split(/\s+/).filter(Boolean);

/** A field an input method may compose in (the search field, the text area) and the text the panel acts on. `box`:
 *  what the field shows, every update an input method puts in it included; `held`: while an input method composes
 *  (pinyin with its candidates showing), the field's text before the composition began, else null. The panel acts on
 *  `settled`: the held text while composing, the field's own otherwise. So half-composed letters are never searched
 *  and never count as words typed, and the moment a composition ends (compositionend in either engine's order, an
 *  ordinary edit after one that never said it ended, the panel closing) the panel acts on what the field shows: there
 *  is no state in which it could stay on the held text. */
export interface Typing { box: string; held: string | null }
export type TypingEvent =
  | { e: 'start' }                    // compositionstart
  // the field's text changed (an input event: typed, or an update of the composition); `composing`: the event's own
  // isComposing, where it says (false: no composition is going on, so one never said to have ended is over)
  | { e: 'input'; value: string; composing?: boolean }
  | { e: 'end'; value: string }       // compositionend, with the field's text then (WebKit: before its final input event)
  | { e: 'set'; value: string };      // the panel set the field itself (cleared by Escape, emptied as it opens, sent)
export const TYPED0: Typing = { box: '', held: null };
export function typing(s: Typing, ev: TypingEvent): Typing {
  if (ev.e === 'start') return s.held != null ? s : { box: s.box, held: s.box };
  if (ev.e === 'input') return { box: ev.value, held: ev.composing === false ? null : s.held };
  return { box: ev.value, held: null };
}
export const settled = (s: Typing): string => s.held ?? s.box;

/** Enter and Tab in the search field, pressed after typing and before the answer to the words typed has arrived (the
 *  list on screen is still the one before them): they wait for that answer and act on it. A key pressed while one
 *  waits (↑↓ ← →, Enter, Tab: → on a picker line Enter reached) waits behind it, in order. With nothing typed, or a
 *  picker open, a key acts at once on what is on screen. */
export function keyWaits(key: string, s: { waiting: boolean; words: boolean; ready: boolean; picker: boolean }): boolean {
  if (s.waiting) return ['Enter', 'Tab', 'ArrowDown', 'ArrowUp', 'ArrowRight', 'ArrowLeft'].includes(key);
  return (key === 'Enter' || key === 'Tab') && s.words && !s.ready && !s.picker;
}

/** What is asked of a route: the typed words, and with a filter its name's words too, so the answer holds every row
 *  of that project or folder (the routes take no filter of their own; the page keeps the rows that are in it). */
export function routeWords(q: string, f: Filter | null): string {
  const ws = words(q);
  if (f) for (const w of words(f.name)) if (!ws.includes(w)) ws.push(w);
  return ws.slice(0, 8).join(' ');
}

const norm = (p: string | null | undefined) => (p ?? '').replace(/[\\/]+$/, '');

export function inFilter(row: { project?: string | null; id?: string; folder?: string | null }, f: Filter | null): boolean {
  if (!f) return true;
  if (f.kind === 'project') return (row.project ?? row.id) === f.id;
  return !row.project && !row.id && norm(row.folder) === norm(f.folder);
}

/** The filter a row's place sets (its project, else its folder); null when it has neither. */
export function filterOf(row: { project: string | null; place: string | null; folder: string | null }): Filter | null {
  if (row.project) return { kind: 'project', id: row.project, name: row.place ?? row.project, folder: null };
  if (row.folder) return { kind: 'folder', folder: row.folder, name: row.place ?? row.folder };
  return null;
}

export interface Seg { t: string; hit: boolean }

/** The text cut into what matched and what did not (the prototype's hl). */
export function marked(text: string, ws: string[]): Seg[] {
  if (!ws.length || !text) return [{ t: text, hit: false }];
  const lo = text.toLowerCase(), on = new Array<boolean>(text.length).fill(false);
  for (const w of ws) { let i = lo.indexOf(w); while (i >= 0) { for (let k = i; k < i + w.length; k++) on[k] = true; i = lo.indexOf(w, i + w.length); } }
  const out: Seg[] = [];
  for (let i = 0; i < text.length; i++) {
    if (out.length && out[out.length - 1].hit === on[i]) out[out.length - 1].t += text[i];
    else out.push({ t: text[i], hit: on[i] });
  }
  return out;
}

/** The sentence that matched, cut so the match is in view (the prototype's hlSaid): a match more than 30 characters
 *  in starts the line 12 before it. With no match in it, the sentence as it is. */
export function saidCut(text: string, ws: string[]): string {
  const lo = text.toLowerCase(), at = ws.map((w) => lo.indexOf(w)).filter((x) => x >= 0);
  const i = at.length ? Math.min(...at) : -1;
  return i > 30 ? '…' + text.slice(i - 12) : text;
}

/** A session's second line is what was said when the search found it there and not in its title (the prototype's
 *  rule, on the typed words): some word is not in the title, and the sentence holds one. */
export function saidShown(title: string | null, said: string | null | undefined, ws: string[]): boolean {
  if (!ws.length || !said) return false;
  const t = (title ?? '').toLowerCase(), s = said.toLowerCase();
  return !ws.every((w) => t.includes(w)) && ws.some((w) => s.includes(w));
}

// ---------------------------------------------------------------- paths

export function shortPath(path: string, home: string | null): string {
  const h = norm(home);
  return h && (path === h || path.startsWith(h + '/')) ? '~' + path.slice(h.length) : path;
}

/** A project's folder line: its own folder's path, the home as ~, in two parts: `head`, the path to it, and `tail`,
 *  the folder itself with the "/" before it (what a click opens). */
export function folderLine(folder: string, home: string | null): { head: string; tail: string } {
  const s = shortPath(norm(folder) || folder, home);
  const i = s.lastIndexOf('/');
  return i < 0 ? { head: '', tail: s } : { head: s.slice(0, i), tail: s.slice(i) };
}

/** The folder line cut to `room` (as `measure` measures text): the head gives way first, at its end, so the path
 *  loses its middle and keeps its start and its last part; the last part is cut (at its start, never its end) only
 *  when it is wider than the room by itself, and then the head is gone. Cut by characters, so the "…" sits right
 *  against what follows it. */
export function fitFolderLine(folder: string, home: string | null, room: number,
  measure: (s: string) => number): { head: string; tail: string } {
  const { head, tail } = folderLine(folder, home);
  if (measure(head + tail) <= room) return { head, tail };
  // the largest n for which ok(n), ok monotone (true up to some n), n in [0, max]
  const most = (max: number, ok: (n: number) => boolean) => {
    let lo = 0, hi = max;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (ok(mid)) lo = mid; else hi = mid - 1; }
    return lo;
  };
  const tw = measure(tail);
  if (tw <= room - measure('…')) {
    const h = [...head], left = room - tw;
    const n = most(h.length, (k) => measure(h.slice(0, k).join('') + '…') <= left);
    return { head: h.slice(0, n).join('') + '…', tail };
  }
  if (tw <= room) return { head: '', tail };
  const t = [...tail];
  const n = most(t.length, (k) => measure('…' + t.slice(t.length - k).join('')) <= room);
  return { head: '', tail: '…' + t.slice(t.length - n).join('') };
}

/** An artifact's folder relative to its place (the prototype's dir), '' at its top. */
export function relDir(path: string, folder: string | null): string {
  const dir = path.slice(0, Math.max(0, path.lastIndexOf('/')));
  const f = norm(folder);
  if (f && (dir === f || dir.startsWith(f + '/'))) return dir.slice(f.length + 1);
  return dir;
}

/** The artifacts whose name is in their place twice: only those show their folder after the name. */
export function twins(rows: FArtifact[]): Set<string> {
  const seen = new Map<string, number>();
  const key = (a: FArtifact) => (a.project ?? a.folder ?? '') + '/' + a.name;
  for (const a of rows) seen.set(key(a), (seen.get(key(a)) ?? 0) + 1);
  return new Set(rows.filter((a) => (seen.get(key(a)) ?? 0) > 1).map((a) => a.path));
}

/** What kind of file, by its extension: six kinds have a mark of their own, anything else is 'other'. */
export function kindOf(name: string): 'md' | 'web' | 'slides' | 'pdf' | 'sheet' | 'doc' | 'other' {
  const ext = name.includes('.') ? name.slice(name.lastIndexOf('.') + 1).toLowerCase() : '';
  if (ext === 'md' || ext === 'markdown') return 'md';
  if (ext === 'html' || ext === 'htm') return 'web';
  if (['pptx', 'ppt', 'key', 'odp'].includes(ext)) return 'slides';
  if (ext === 'pdf') return 'pdf';
  if (['xlsx', 'xls', 'csv', 'numbers', 'ods'].includes(ext)) return 'sheet';
  if (['docx', 'doc', 'pages', 'odt'].includes(ext)) return 'doc';
  return 'other';
}

// ---------------------------------------------------------------- where the picker and a tip go (placeDD, showTip)

export interface Box { left: number; top: number; right: number; bottom: number; width: number; height: number }

/** The picker under the tile that opened it, its tiles centred under that tile; never outside the panel: under the
 *  tile when it fits, else above when that fits, else on the roomier side with its list scrolling. `listH` is the
 *  scrolling part's height; the answer's `listMax` is set when it must be shortened. */
export function placePicker(anchor: Box, ddW: number, ddH: number, listH: number, B: Box, centred: boolean, pad = 6):
  { x: number; y: number; listMax: number | null } {
  const below = B.bottom - pad - (anchor.bottom + 4), above = anchor.top - 4 - (B.top + pad);
  const down = ddH <= below || (ddH > above && below >= above), room = down ? below : above;
  let h = ddH, listMax: number | null = null;
  if (h > room) { listMax = Math.max(96, listH - (h - room)); h = h - (listH - listMax); }
  let x = centred ? anchor.left + anchor.width / 2 - 23 : anchor.right - ddW;
  x = Math.max(B.left + pad, Math.min(x, B.right - pad - ddW));
  const y = down ? anchor.bottom + 4 : anchor.top - 4 - h;
  return { x: Math.round(x), y: Math.round(y), listMax };
}

/** The picker in a panel that can grow (the launcher's window takes the page's height, keeping its top): the
 *  prototype's rule (`placePicker`) in the panel as it is; only when neither side gives the picker its whole height
 *  there (a short list: few rows, or an index still filling), the same rule in the panel as tall as `room` (the
 *  height under the panel's top that the window can take), and `grow`, the panel's height that holds it. The panel
 *  takes that height while the picker is open and its own when it closes. */
export function fitPicker(anchor: Box, ddW: number, ddH: number, listH: number, B: Box, room: number, centred: boolean,
  pad = 6): { x: number; y: number; listMax: number | null; grow: number | null } {
  const at = placePicker(anchor, ddW, ddH, listH, B, centred, pad);
  if (at.listMax == null || room <= B.height) return { ...at, grow: null };
  const R: Box = { ...B, bottom: B.top + room, height: room };
  const g = placePicker(anchor, ddW, ddH, listH, R, centred, pad);
  const h = g.listMax == null ? ddH : ddH - (listH - g.listMax);
  const bottom = g.y + h + pad;
  return { ...g, grow: bottom > B.bottom ? Math.ceil(bottom - B.top) : null };
}

/** A tooltip over its element (below it when there is no room above, or when asked), kept inside the panel. */
export function placeTip(el: Box, w: number, h: number, B: Box, where: 'up' | 'down'): { x: number; y: number } {
  const x = Math.min(Math.max(B.left + 6, el.left + el.width / 2 - w / 2), B.right - w - 6);
  const above = el.top - h - 8, below = el.bottom + 8;
  let y = where === 'down' || above < B.top + 4 ? below : above;
  if (y + h > B.bottom - 4 && above >= B.top + 4) y = above;
  return { x: Math.round(x), y: Math.round(y) };
}

// ---------------------------------------------------------------- the Sessions tab's text area (docs/architecture.md §35)

/** It can take a typed task as its new session's first message (the feed's `takes_message`). */
export const takesTask = (a: FAgent | undefined): boolean => !!a?.starts && a.takes_message === true;

/** The picker's lines while words are typed: an agent that cannot take them cannot be picked (`off`, the built
 *  treatment of an agent that cannot start); one that can opens at its command line, the one place words go (a
 *  desktop app is only opened), so it has no other place there. */
export function taskItems(items: DDItem[], agents: FAgent[]): DDItem[] {
  return items.map((x) => {
    if (!('ag' in x) || x.off) return x;
    return takesTask(agents.find((a) => a.slug === x.ag)) ? { ag: x.ag, place: 'cli' as const } : { ...x, off: true as const };
  });
}

/** A picker line that cannot be picked only because it cannot take the typed words (its reason: "Opens only; can't
 *  take a task"), not because it cannot start here. */
export const taskOff = (x: DDItem, agents: FAgent[]): boolean =>
  'ag' in x && !!x.off && !!agents.find((a) => a.slug === x.ag)?.starts;

/** The agent the foot line shows, which a launch (nothing typed) or a send (`words`) goes to, and where it opens:
 *  the one the person chose in its picker, while it can be started here (and, with words, take them); else the agent
 *  used last that is healthy (`defaultLine`), among those that take words when there are words, so the chosen one
 *  comes back once the words are cleared. With words the place is always the command line. Null: none can. */
export function footAgent(chosen: { agent: string; place?: Place } | null, words: boolean, agents: FAgent[], order: string[],
  now: number): { ag: string; place: Place } | null {
  const all = pickerItems(agents, order, false);
  const items = words ? taskItems(all, agents) : all;
  const mine = chosen ? items.find((x): x is Extract<DDItem, { ag: string }> => 'ag' in x && x.ag === chosen.agent && !x.off) : undefined;
  if (mine) {
    const asked = chosen?.place;
    return { ag: mine.ag, place: words ? 'cli' : asked && (asked === mine.place || asked === mine.other) ? asked : mine.place };
  }
  const d = defaultLine(items, agents, now);
  return d ? { ag: d.ag, place: words ? 'cli' : d.place } : null;
}

/** Where a new session from the text area starts: a project (by its id), a folder that is in no project (only
 *  from a folder filter), or none (null: no project, the home folder). */
export type Spot = { project: string; name: string } | { folder: string; name: string } | null;

/** The foot line's project: the person's pick in its list (`picked`, a project or null for "No project"; undefined:
 *  none made since the panel opened); else the project filter's; else the folder filter's; else the project of the
 *  newest session (`top`, the list's first row when the panel opened). A folder takes no typed task (the send route
 *  takes a project only), so while words are typed a folder reads as no project. */
export function footSpot(picked: Spot | undefined, filter: Filter | null, top: Spot, words: boolean): Spot {
  const s: Spot = picked !== undefined ? picked
    : filter ? (filter.kind === 'project' ? { project: filter.id, name: filter.name } : { folder: filter.folder, name: filter.name })
      : top;
  return s && 'folder' in s && words ? null : s;
}

/** The text area's height: one line when empty, growing with the text up to `max` lines, then it scrolls inside
 *  itself (`scroll`). `content`: its scrollHeight at no height. */
export function taskHeight(content: number, lh = 18, max = 6): { h: number; scroll: boolean } {
  return { h: Math.max(lh, Math.min(content, max * lh)), scroll: content > max * lh + 1 };
}

/** A key in the text area, as the person meant it (the caret stays in the text area; the selection is in the
 *  list, as in Spotlight). `cur`: the selected row (-1: the text area); `words`: something is typed; `rows`: the
 *  sessions shown; `lastLine`: the caret is on the text's last line as drawn.
 *    ime     an input method is composing: its key, never the panel's
 *    find    ⌘F: the search field      new: ⌘N
 *    move    ↑ ↓ on a session row, or ↓ from the text's last line: the selection to `to` (↑ from the first session
 *            row: the text area)
 *    enter   Enter on the selected row (the text area: send with words, launch with none; a session: continue)
 *    tab     ← → with nothing typed: the next tab, as built
 *    cont    Tab: the selected session's "Continue in" picker, as built
 *    esc     Esc
 *    text    the text area's own (a character, the caret moving, Shift+Enter's new line) */
export type TaskAct = { do: 'ime' | 'find' | 'new' | 'enter' | 'cont' | 'esc' | 'text' } | { do: 'move'; to: number }
  | { do: 'tab'; dir: -1 | 1 };
export function taskKey(e: { key: string; shift?: boolean; alt?: boolean; meta?: boolean; ctrl?: boolean; composing?: boolean },
  s: { cur: number; words: boolean; rows: number; lastLine: boolean }): TaskAct {
  if (e.composing) return { do: 'ime' };
  const cmd = (e.meta || e.ctrl) && !e.alt, k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (cmd && !e.shift && k === 'f') return { do: 'find' };
  if (cmd && k === 'n') return { do: 'new' };
  const plain = !e.shift && !e.alt && !e.meta && !e.ctrl;
  if ((k === 'ArrowUp' || k === 'ArrowDown') && plain) {
    const down = k === 'ArrowDown';
    if (s.cur >= 0) return { do: 'move', to: Math.max(-1, Math.min(s.cur + (down ? 1 : -1), s.rows - 1)) };
    return down && s.rows > 0 && s.lastLine ? { do: 'move', to: 0 } : { do: 'text' };
  }
  if (k === 'Enter' && !e.shift && !e.alt) return { do: 'enter' };
  if ((k === 'ArrowLeft' || k === 'ArrowRight') && plain && !s.words) return { do: 'tab', dir: k === 'ArrowLeft' ? -1 : 1 };
  if (k === 'Tab' && !e.meta && !e.ctrl && !e.alt) return { do: 'cont' };
  if (k === 'Escape') return { do: 'esc' };
  return { do: 'text' };
}

// ---------------------------------------------------------------- a row that opens to its result (docs/architecture.md §41)

/** One block of a result (GET /api/plugin/launcher/result): a paragraph, or a list item with its mark (a number as
 *  written, or •); `gap`: what the host left out of a long result's middle. `cont`: it goes on from the row's own
 *  line (the page's, splitFirst). */
export interface RBlock { t?: string; m?: string; gap?: boolean; cont?: boolean }
/** One block as an opened row draws it: `cont` goes on from the row's own line (no paragraph gap before it), `clamp`
 *  cuts it to that many lines; `sep` is the quiet ⋯ between the opening and the ending. */
export interface Shown { t: string; m?: string; cont?: boolean; clamp?: number }
export type Opened = (Shown | { sep: true })[];

/** The rest before the selected row opens: longer than the panel's tips (300 to 380 ms), so passing over rows opens
 *  nothing (prototypes/launcher/result, option C). */
export const REST_MS = 500;
/** The opened row's lines, its own line counted: 6 at most; past that the opening's first 3 and the ending's last
 *  paragraph from its start, up to 3. */
export const CAP = 6, OPEN_L = 3, END_L = 3;

/** The selected row may open: its line is its result (not a search's found sentence) and holds less than all of it
 *  (the result is longer than the line, or the line does not fit its row). */
export function mayOpen(s: { reply: string | null; more?: boolean } | undefined, o: { said: boolean; overflow: boolean }): boolean {
  return !!s && !!s.reply && !o.said && (!!s.more || o.overflow);
}

/** The row's own line becomes the opening's first line (the first `fit` characters of the first block); the rest of
 *  that block goes on below it, then the other blocks. A list item's mark is not on the line. */
export function splitFirst(blocks: RBlock[], fit: number): { line: string; rest: RBlock[] } {
  const [b0, ...rest] = blocks;
  if (!b0 || b0.gap || b0.t == null) return { line: '', rest: blocks };
  const cs = Array.from(b0.t), line = cs.slice(0, fit).join('').trimEnd(), tail = cs.slice(fit).join('').trim();
  return { line, rest: tail ? [{ t: tail, cont: true }, ...rest] : rest };
}

const WIDE = /[⺀-鿿豈-﫿＀-￯　-〿]/;
/** How many characters of `s` go on the row's line: `fits(n)` says whether the first n characters fit. A Latin word
 *  is not split and a closing mark does not start the next line (the prototype's fitPrefix). */
export function fitPrefix(s: string, fits: (n: number) => boolean): number {
  const cs = Array.from(s);
  if (fits(cs.length)) return cs.length;
  let lo = 0, hi = cs.length;
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (fits(mid)) lo = mid; else hi = mid - 1; }
  let k = lo;
  const word = (c: string | undefined) => !!c && !/\s/.test(c) && !WIDE.test(c);
  if (word(cs[k - 1]) && word(cs[k])) { let j = k; while (j > 0 && word(cs[j - 1])) j--; if (j > 0) k = j; }
  while (k > 1 && /[，。！？；：、）」』,.;:!?)]/.test(cs[k] ?? '')) k--;
  return k;
}

/** What an opened row shows of `blocks` (after the row's own line), each block `lines[i]` lines tall at the row's
 *  width (the prototype's compose, "Opening + ending"): within `budget` lines all of them; past it the opening
 *  (`openL` lines, its last block cut), a quiet ⋯, and the ending: whole paragraphs from the end up to `endL` lines,
 *  or the last one alone from its start; one long paragraph's ending is its last sentence. A `gap` (the host left the
 *  middle out) is always past the budget and never drawn. */
export function compose(blocks: RBlock[], lines: number[], budget: number, openL: number, endL: number): Opened {
  const n = blocks.length, gap = blocks.some((b) => b.gap);
  const sh = (b: RBlock, clamp?: number): Shown => ({ t: b.t ?? '', ...(b.m ? { m: b.m } : {}),
    ...(b.cont ? { cont: true } : {}), ...(clamp ? { clamp } : {}) });
  if (!gap && lines.reduce((a, b) => a + b, 0) <= budget) return blocks.map((b) => sh(b));
  const clamp: Record<number, number> = {};
  let used = 0, oEnd = -1, oCut = false;
  for (let i = 0; i < n; i++) {
    if (blocks[i].gap) break;
    if (used + lines[i] <= openL) { used += lines[i]; oEnd = i; continue; }
    if (openL - used > 0) { oEnd = i; oCut = true; clamp[i] = openL - used; }
    break;
  }
  let eStart = n, eu = 0;
  for (let j = n - 1; j > oEnd; j--) {
    if (blocks[j].gap) break;
    if (eu + lines[j] <= endL) { eu += lines[j]; eStart = j; continue; }
    if (eStart === n) { eStart = j; clamp[j] = endL; }
    break;
  }
  const out: Opened = [];
  for (let i = 0; i <= oEnd; i++) out.push(sh(blocks[i], clamp[i]));
  let end: Shown[] = [];
  for (let j = eStart; j < n; j++) end.push(sh(blocks[j], clamp[j]));
  if (eStart === n && oCut && oEnd === n - 1) {
    // one long paragraph: its last sentence is its ending
    const ss = (blocks[oEnd].t ?? '').match(/[^。！？.!?]+[。！？.!?]*\s*/g) ?? [];
    const last = ss.length > 1 ? ss[ss.length - 1].trim() : '';
    if (last) end = [{ t: last, clamp: endL }];
  }
  if (end.length && (oCut || eStart > oEnd + 1 || eStart === n)) {
    out.push({ sep: true });
    const { cont: _c, ...first } = end[0];
    end[0] = first;
  }
  return [...out, ...end];
}

/** How far the opened row rises so it is whole in sight, and how much the list must grow beneath it when even that
 *  is not enough (a short list: the window then takes the panel's height, as for the picker). `top`: the row's top in
 *  the list's content; `h`: the opened row's height, `rowH` the row's own; `view`: the list's scroll offset and
 *  height; `floor`: the highest the row may rise to (the "New session" row's bottom). */
export function openFit(top: number, h: number, rowH: number, view: { scroll: number; height: number }, floor: number):
  { lift: number; grow: number } {
  const room = view.scroll + view.height - top;
  const lift = Math.max(0, Math.min(h - room + 2, h - rowH, top - Math.max(view.scroll, floor)));
  // what rising could not give, with the same 2 px to spare beneath it
  const need = h - lift - room;
  return { lift, grow: need > 0 ? Math.ceil(need + 2) : 0 };
}
