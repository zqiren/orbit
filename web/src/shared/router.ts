// SPDX-License-Identifier: GPL-3.0-or-later
//
// Every page has an address, in the prototype's shape
// (prototypes/dashboard/concepts/orbit-switch/index.html: lensHash, readHash,
// hashOf, showYou):
//
//   /                                   the front page (the Projects lens)
//   /#sessions[&agent=a,b] · #artifacts[&agent=…] · #agents      its other lenses
//   /#project=<id>                      a project (its Artifacts tab)
//   /#project=<id>&artifacts · &sessions · &files                 its tabs
//   /#project=<id>&memory=<file>[&entry=<id>]                     one memory file, read whole (an entry marked)
//        … [&folder=<path> | &pick=<file>]   what is chosen in the picture
//   /#project=<id>&session=<ref>[&expand=artifacts,memory]        a session
//        … [&at=<message>][&hl=<words>]   opened at a search hit: that message, the words marked
//   /#project=<id>&file=<path>[&lineage]                          a file (relative, or absolute outside the folder)
//   /#file=<absolute path>                                        an artifact in no project (project: '')
//   /#you[&file=<instruction path>][&skills | &connectors | &instructions]
//   … &view=tree on the front page and a project's tabs: the picture is the Tree
//   ?q=<words>[&qa=<agents>][&scope=all][&qx=convs|arts|projects]: the search open (any page)
//   /setup                              setup, as before (shared/navigate.ts)
//
// Values are percent-encoded; a session ref's ":" travels as %3A.
//
// Moving to another page pushes a history entry that remembers where it came
// from (`from`, a label; `fromP`, the project it was in; `home`, it came from
// the front page) and where the page left was scrolled (`y`), so Back and
// Forward land where they were. Tabs, lens filters and picks replace the
// entry. Orbit or Tree is one remembered choice (localStorage
// "orbital-view"); an address that names it wins when the page loads, and
// every address written afterwards carries the choice in force.

import { useEffect, useState } from 'react';

export type Lens = 'projects' | 'sessions' | 'artifacts' | 'agents';
export type ProjectTab = 'artifacts' | 'sessions' | 'files';
export type MemoryFileKey = 'goals' | 'state' | 'decisions' | 'lessons';
export type View = 'orbit' | 'tree';
export type YouSection = 'skills' | 'connectors' | 'instructions';

export type FrontRoute = { page: 'front'; lens: Lens; /** the agents shown; [] = all */ agents: string[] };
export type ProjectRoute = {
  page: 'project'; project: string; tab: ProjectTab;
  /** What is chosen in the picture: a folder, or a file (relative paths). */
  folder: string | null; pick: string | null;
};
/** One memory file of a project; `memory` null: the file the entry is in (an old address with only &entry=). */
export type MemoryRoute = { page: 'memory'; project: string; memory: MemoryFileKey | null; entry: string | null };
export type SessionRoute = {
  page: 'session'; project: string; session: string; expand: string[];
  /** A search hit: the message to open at (the page's index), and the words to mark. */
  at?: number | null; hl?: string | null;
};
/** `project` '': an artifact in no project, `file` its absolute path (no lineage). */
export type FileRoute = { page: 'file'; project: string; file: string; lineage: boolean };
export type YouRoute = { page: 'you'; file: string | null; section: YouSection | null };
export type Route = FrontRoute | ProjectRoute | MemoryRoute | SessionRoute | FileRoute | YouRoute;

/** history.state of an entry the router pushed. */
export interface Entry {
  /** What the page it came from is called (the crumb's "back to"). */
  from?: string;
  /** The project it came from, when it was inside one. */
  fromP?: string | null;
  /** It came from the front page: Back is the way home. */
  home?: boolean;
  /** How far the page was scrolled when it was left. */
  y?: number;
  /** The front page's own state (how many rows shown). */
  front?: { n?: number; all?: boolean; scroll?: boolean };
  [k: string]: unknown;
}

const EVENT = 'orbital:route';
const VIEW_KEY = 'orbital-view';
const SEARCH_KEYS = ['q', 'qa', 'scope', 'qx'];

// ---------------------------------------------------------------- parse and format

function kvOf(hash: string): Map<string, string> {
  const out = new Map<string, string>();
  for (const part of hash.replace(/^#/, '').split('&')) {
    if (!part) continue;
    const i = part.indexOf('=');
    try {
      out.set(decodeURIComponent(i < 0 ? part : part.slice(0, i)), i < 0 ? '' : decodeURIComponent(part.slice(i + 1)));
    } catch { /* a malformed part is ignored */ }
  }
  return out;
}

export const front = (lens: Lens = 'projects', agents: string[] = []): FrontRoute => ({ page: 'front', lens, agents });
const MEM_KEYS: MemoryFileKey[] = ['goals', 'state', 'decisions', 'lessons'];
/** A memory file's key from an address (the app's file names and "now" land on theirs). */
export function memoryKeyOf(s: string | null | undefined): MemoryFileKey | null {
  if (!s) return null;
  const k = s.toLowerCase().replace(/\.md$/, '');
  if ((MEM_KEYS as string[]).includes(k)) return k as MemoryFileKey;
  return k === 'now' || k === 'project_state' ? 'state' : k === 'goal' ? 'goals' : null;
}
export const memoryAt = (project: string, memory: MemoryFileKey | null, entry: string | null = null): MemoryRoute =>
  ({ page: 'memory', project, memory, entry });

/**
 * A project's page on a tab (Artifacts by default). The old Memory tab's
 * options (`tab: 'memory'`, `memory`, `entry`) open that memory file's page.
 */
export function projectAt(project: string, o?: { tab?: ProjectTab; folder?: string | null; pick?: string | null }): ProjectRoute;
export function projectAt(project: string, o: { tab?: ProjectTab | 'memory'; memory?: string | null; entry?: string | null; folder?: string | null; pick?: string | null }): Route;
export function projectAt(project: string, o: { tab?: ProjectTab | 'memory'; memory?: string | null; entry?: string | null; folder?: string | null; pick?: string | null } = {}): Route {
  if (o.tab === 'memory' || o.memory || o.entry) {
    const k = memoryKeyOf(o.memory);
    if (k || o.entry) return memoryAt(project, k, o.entry ?? null);
  }
  const tab: ProjectTab = o.tab && o.tab !== 'memory' ? o.tab : 'artifacts';
  return { page: 'project', project, tab, folder: o.folder ?? null, pick: o.pick ?? null };
}
export const sessionAt = (project: string, session: string, expand: string[] = [],
  hit: { at?: number | null; hl?: string | null } = {}): SessionRoute =>
  ({ page: 'session', project, session, expand, at: hit.at ?? null, hl: hit.hl || null });
export const fileAt = (project: string, file: string, lineage = false): FileRoute => ({ page: 'file', project, file, lineage });
export const youAt = (file: string | null = null, section: YouSection | null = null): YouRoute => ({ page: 'you', file, section });

export function parseHash(hash: string): Route {
  const kv = kvOf(hash);
  if (/^#?you(&|$)/.test(hash)) {
    const section = (['skills', 'connectors', 'instructions'] as const).find((k) => kv.has(k)) ?? null;
    return youAt(kv.get('file') || null, section);
  }
  const id = kv.get('project');
  if (/^#?project=/.test(hash) && id) {
    const session = kv.get('session');
    if (session) {
      const at = /^\d+$/.test(kv.get('at') ?? '') ? Number(kv.get('at')) : null;
      return sessionAt(id, session, (kv.get('expand') ?? '').split(',').filter((x) => x === 'artifacts' || x === 'memory'),
        { at, hl: kv.get('hl') || null });
    }
    const file = kv.get('file');
    if (file) return fileAt(id, file, kv.has('lineage'));
    const tab: ProjectTab | null = kv.has('artifacts') || kv.has('canopy') ? 'artifacts'
      : kv.has('sessions') || kv.has('conversations') ? 'sessions' : kv.has('files') ? 'files' : null;
    // A memory file (the old Memory tab's &memory= and &entry=): its own page. An unknown file name lands on the project.
    const mem = memoryKeyOf(kv.get('memory'));
    const ent = kv.get('entry') || null;
    if (!tab && (mem || ent)) return memoryAt(id, mem, ent);
    return projectAt(id, { tab: tab ?? 'artifacts', folder: kv.has('folder') ? kv.get('folder')! : null, pick: kv.get('pick') || null });
  }
  // An artifact in no project: its absolute path, and no project.
  if (/^#?file=/.test(hash) && kv.get('file')) return fileAt('', kv.get('file')!);
  const first = hash.replace(/^#/, '').split('&')[0];
  const lens: Lens = first === 'sessions' || first === 'conversations' ? 'sessions'
    : first === 'artifacts' ? 'artifacts' : first === 'agents' ? 'agents' : 'projects';
  return front(lens, lens === 'sessions' || lens === 'artifacts' ? (kv.get('agent') ?? '').split(',').filter(Boolean) : []);
}

/** The view an address names, if it names one (&view=, or the old #forest and &canopy). */
export function viewOfHash(hash: string): View | null {
  const m = /(?:^#|&)view=(tree|orbit)(?:&|$)/.exec(hash);
  if (m) return m[1] as View;
  return /^#forest(&|$)/.test(hash) || (/^#project=/.test(hash) && /&canopy(&|$)/.test(hash)) ? 'tree' : null;
}

/** Pages that carry the picture, and so the view. */
export const hasPicture = (r: Route): boolean => r.page === 'front' || r.page === 'project';

export function formatHash(r: Route, view: View = currentView()): string {
  const e = encodeURIComponent, tree = view === 'tree' && hasPicture(r);
  switch (r.page) {
    case 'front': {
      if (r.lens === 'projects') return tree ? '#view=tree' : '';
      const ag = (r.lens === 'sessions' || r.lens === 'artifacts') && r.agents.length ? '&agent=' + r.agents.map(e).join(',') : '';
      return '#' + r.lens + ag + (tree ? '&view=tree' : '');
    }
    case 'project': {
      let h = '#project=' + e(r.project) + '&' + r.tab;
      h += r.pick ? '&pick=' + e(r.pick) : r.folder != null ? '&folder=' + e(r.folder) : '';
      return h + (tree ? '&view=tree' : '');
    }
    case 'memory':
      return '#project=' + e(r.project) + (r.memory ? '&memory=' + r.memory : '') + (r.entry ? '&entry=' + e(r.entry) : '');
    case 'session':
      return '#project=' + e(r.project) + '&session=' + e(r.session) + (r.expand.length ? '&expand=' + r.expand.join(',') : '')
        + (r.at != null ? '&at=' + r.at : '') + (r.hl ? '&hl=' + e(r.hl) : '');
    case 'file':
      if (!r.project) return '#file=' + e(r.file);
      return '#project=' + e(r.project) + '&file=' + e(r.file) + (r.lineage ? '&lineage' : '');
    case 'you':
      return '#you' + (r.file ? '&file=' + e(r.file) : '') + (r.section ? '&' + r.section : '');
  }
}

/** A stable name of the page itself (not its tab or filters): a change means "another page". */
export function pageKey(r: Route): string {
  switch (r.page) {
    case 'front': return 'front';
    case 'project': return 'project:' + r.project;
    case 'memory': return 'memory:' + r.project;
    case 'session': return 'session:' + r.project + ':' + r.session;
    case 'file': return 'file:' + r.project + ':' + r.file;
    case 'you': return 'you:' + (r.file ?? '');
  }
}

// ---------------------------------------------------------------- the view (Orbit | Tree)

let view: View = (() => {
  const fromHash = viewOfHash(location.hash);
  if (fromHash) return fromHash;
  try { return localStorage.getItem(VIEW_KEY) === 'tree' ? 'tree' : 'orbit'; } catch { return 'orbit'; }
})();

export const currentView = (): View => view;

/** Switch the picture for the whole dashboard; remembered, and written into this page's address. */
export function setView(v: View): void {
  if (v === view) return;
  view = v;
  try { localStorage.setItem(VIEW_KEY, v); } catch { /* private mode */ }
  const r = currentRoute();
  if (hasPicture(r)) history.replaceState(history.state, '', location.pathname + location.search + formatHash(r));
  emit(false);
}

// ---------------------------------------------------------------- history

export const currentRoute = (): Route => parseHash(location.hash);
export const entry = (): Entry => (history.state && typeof history.state === 'object' ? history.state as Entry : {});

/** The scroll to restore once the page it belongs to has drawn (see useRestoreScroll). */
let pendingY: number | null = null;
let lastPopped = false;

function emit(popped: boolean) {
  lastPopped = popped;
  window.dispatchEvent(new CustomEvent(EVENT, { detail: { popped } }));
}

function pathWithoutSearch(): string {
  const u = new URL(location.href);
  for (const k of SEARCH_KEYS) u.searchParams.delete(k);
  return u.pathname.replace(/^\/setup\/?$/, '/') + u.search;
}

/** What this page is called, for the way back from the next one. */
let hereLabel = '';
export function setHereLabel(label: string): void { hereLabel = label; }

/**
 * Go to another page: a new history entry, remembering where it came from.
 * `from` names this page for the next one's crumb (default: what the page
 * set with setHereLabel).
 */
export function open(r: Route, o: { from?: string; state?: Entry } = {}): void {
  const cur = currentRoute();
  history.replaceState({ ...entry(), y: window.scrollY }, '', location.href);
  const inside = cur.page !== 'front' && cur.page !== 'you' ? cur.project : null;
  const label = o.from ?? hereLabel;
  const st: Entry = { from: label, fromP: label === 'Search' ? null : inside, home: cur.page === 'front', ...o.state };
  history.pushState(st, '', pathWithoutSearch() + formatHash(r));
  pendingY = null;
  window.scrollTo(0, 0);
  emit(false);
}

/** The same page in another state that Back should return to (the front page's lens): a new entry, the scroll kept. */
export function push(r: Route, state: Entry = {}): void {
  history.replaceState({ ...entry(), y: window.scrollY }, '', location.href);
  const { from, fromP, home } = entry();
  history.pushState({ from, fromP, home, ...state }, '', location.pathname + location.search + formatHash(r));
  pendingY = null;
  emit(false);
}

/** The same page in another state (a tab, a filter, a pick): this entry, rewritten. */
export function replace(r: Route, state?: Entry): void {
  history.replaceState(state ?? entry(), '', location.pathname + location.search + formatHash(r));
  emit(false);
}

/** Keep something in this entry's state (no re-render). */
export function remember(patch: Entry): void {
  history.replaceState({ ...entry(), ...patch }, '', location.href);
}

/** The Orbit mark: home, by going back when the front page is the entry before. */
export function goHome(): void {
  if (entry().home) { history.back(); return; }
  open(front());
}

/** A crumb's back: where the user came from; opened directly, `fallback` (the tab it sits under). */
export function goBack(fallback: Route): void {
  if (entry().from) { history.back(); return; }
  replace(fallback);
}

/** The search's own words in the address (replace only). */
export function setSearchParams(params: Record<string, string> | null): void {
  const u = new URL(location.href);
  for (const k of SEARCH_KEYS) u.searchParams.delete(k);
  if (params) for (const [k, v] of Object.entries(params)) u.searchParams.set(k, v);
  history.replaceState(history.state, '', u.pathname + u.search + u.hash);
}

export const searchParams = (): URLSearchParams => new URLSearchParams(location.search);

if (typeof window !== 'undefined') {
  if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
  window.addEventListener('popstate', () => {
    const y = entry().y;
    pendingY = typeof y === 'number' ? y : null;
    // An entry with no state is a new one the address made (a hash typed or a link followed, not Back or
    // Forward over entries the router wrote): a view it names wins, and is remembered.
    const named = history.state == null ? viewOfHash(location.hash) : null;
    if (named && named !== view) {
      view = named;
      try { localStorage.setItem(VIEW_KEY, named); } catch { /* private mode */ }
    }
    // Otherwise the remembered view wins over the one the entry was written with (the prototype's rule).
    const r = currentRoute();
    if (hasPicture(r) && location.hash !== formatHash(r) && !(location.hash === '#' && formatHash(r) === '')) {
      history.replaceState(history.state, '', location.pathname + location.search + formatHash(r));
    }
    emit(true);
  });
}

// ---------------------------------------------------------------- hooks

export interface RouteState {
  route: Route;
  view: View;
  /** The last change came from Back or Forward. */
  popped: boolean;
  /** Changes on every move, so effects can follow it. */
  stamp: number;
}

let stamp = 0;

/** The page the address names, the view, and whether the last move was Back/Forward. */
export function useRoute(): RouteState {
  const [st, setSt] = useState<RouteState>(() => ({ route: currentRoute(), view, popped: false, stamp }));
  useEffect(() => {
    const update = () => setSt({ route: currentRoute(), view, popped: lastPopped, stamp: ++stamp });
    window.addEventListener(EVENT, update);
    return () => window.removeEventListener(EVENT, update);
  }, []);
  return st;
}

/** The view alone. */
export function useView(): View {
  return useRoute().view;
}

/**
 * Scroll back to where the page was when Back or Forward lands on it, once
 * `ready` (its data drawn). A page reached any other way starts at the top.
 */
export function useRestoreScroll(ready: boolean): void {
  useEffect(() => {
    if (!ready || pendingY == null) return;
    const y = pendingY;
    pendingY = null;
    requestAnimationFrame(() => window.scrollTo(0, y));
  });
}

/** For /setup → / (shared/navigate.ts). */
export function notify(): void { emit(false); }
