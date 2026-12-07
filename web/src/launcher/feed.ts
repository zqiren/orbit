// SPDX-License-Identifier: GPL-3.0-or-later
//
// The launcher's routes (docs/build/backend-api.md, "The launcher's feed"), and the two project routes the
// dashboard's pages use for a project's start and its folder. Same-origin fetch carries the run's cookie.

import { api } from '@vendor/config';
import type { FAgent, FArtifact, FProject, FSession, ListAnswer, Place, RBlock, Tab } from './logic';

const e = encodeURIComponent;
const post = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } });

export type Row = FSession | FArtifact | FProject;
export interface ListPage extends ListAnswer { rows: Row[] }

const ROUTE: Record<Tab, 'sessions' | 'artifacts' | 'projects'> = { s: 'sessions', a: 'artifacts', p: 'projects' };

/** One page of a tab's list: newest first, narrowed by `q`. */
export async function list(tab: Tab, q: string, offset: number, limit: number, signal?: AbortSignal): Promise<ListPage> {
  const qs = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  if (q) qs.set('q', q);
  const got = await api<ListAnswer & Record<string, Row[]>>(`/api/plugin/launcher/${ROUTE[tab]}?${qs}`, { signal });
  return { ...got, rows: got[ROUTE[tab]] ?? [] };
}

/** What the selected session row opens to (docs/architecture.md §41): its result as blocks, read when it opens (the
 *  list's pages carry only the line); `reply`, the line it was made from. */
export const result = (ref: string, signal?: AbortSignal) =>
  api<{ session: string; reply: string | null; blocks: RBlock[] }>(`/api/plugin/launcher/result?session=${e(ref)}`, { signal });

/** `terminal`: the name of the terminal a command line opens in (null: not known). Plain: what the host knows, at
 *  once; `fresh`: the host looks again at what is on the machine first (the panel opening). */
export const agents = (fresh = false) =>
  api<{ now: string; agents: FAgent[]; terminal?: string | null }>(`/api/plugin/launcher/agents${fresh ? '?fresh=1' : ''}`);

/** Read (docs/architecture.md §40): these sessions (the selected row's check sign), or every session reading would
 *  change, which the host decides (the top bar's all read: the panel holds only a page of the list). */
export const markRead = (what: { refs: string[] } | { all: true }) =>
  api<{ ok: boolean; seen: number }>('/api/plugin/launcher/seen', post(what));

/** The agent's own desktop app's icon as installed here (a PNG; 404 when it has none). */
export const appIconUrl = (slug: string) => `/api/plugin/launcher/app-icon?agent=${e(slug)}`;

export interface StartBody { agent: string; session?: string; place?: Place; dry_run?: boolean }
export interface StartAnswer {
  ok: boolean; how: string; launched: boolean; argv?: string[]; folder: string | null; session: string | null;
  place?: Place; terminal?: string | null; link?: string | null;
  /** A real launch: the application it opened or reused (a bundle id), for the launcher to bring to the front. */
  front?: string | null;
  /** A task sent from the text area: the agent's own background way with no window made ('background'), or its
   *  terminal opened behind ('terminal'). The panel says nothing about it. */
  via?: 'background' | 'terminal';
  /** A send with no window: the new session's ref, when the agent's way gives it at once. */
  new_session?: string | null;
}

/** Where a session ran: its agent's command line, or its desktop app (null: its file does not say). */
export const placeOf = (ref: string) =>
  api<{ session: string; place: Place | null }>(`/api/plugin/launcher/place?session=${e(ref)}`);

/** A start the host refused: its status, its words, and its kind (the page chooses its own words by it; null: the
 *  answer named none). A start the host did not answer at all throws what fetch throws (a TypeError). */
export class Refused extends Error {
  constructor(public status: number, public detail: string, public kind: string | null) { super(detail); this.name = 'Refused'; }
}

/** The start routes keep `kind` beside `detail` in a refusal, which the shared `api()` drops. */
async function start(path: string, body: unknown): Promise<StartAnswer> {
  const r = await fetch(path, post(body));
  const text = await r.text();
  let got: Record<string, unknown> = {};
  try { got = text ? JSON.parse(text) : {}; } catch { /* not JSON: no kind */ }
  if (!r.ok) {
    throw new Refused(r.status, typeof got.detail === 'string' ? got.detail : text, typeof got.kind === 'string' ? got.kind : null);
  }
  return got as unknown as StartAnswer;
}

/** A new session, or a continue, in a project's folder (the project's route) or in a folder that is in none. */
export const startIn = (where: { project: string } | { folder: string }, body: StartBody) =>
  'project' in where
    ? start(`/api/plugin/projects/${e(where.project)}/start`, body)
    : start('/api/plugin/launcher/start', { ...body, folder: where.folder });

/** A new session with no project: the agent opened plainly (on the command line in the home folder, in a desktop
 *  app its plain new-session link); takes no folder. A send from the Sessions tab's text area (docs/architecture.md
 *  §35): `message`, the typed words, its first message on the command line, opened behind the person (the answer
 *  names no `front`), in `project` (a project's id) or with none. Never a permission level. */
export const startPlain = (body: Omit<StartBody, 'session'> & { message?: string; project?: string }) =>
  start('/api/plugin/launcher/new', body);

/** A project's folder in Finder (the file viewer's route), or a folder in no project; `dry` only checks the folder. */
export const reveal = (where: { project: string; folder: string } | { folder: string }, dry: boolean) =>
  'project' in where && !dry
    ? api<{ revealed: boolean }>(`/api/v2/projects/${e(where.project)}/files/reveal`, post({ path: '' }))
    : api<{ revealed: boolean; argv?: string[] }>('/api/plugin/launcher/reveal', post({ folder: where.folder, dry_run: dry }));
