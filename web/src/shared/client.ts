// SPDX-License-Identifier: GPL-3.0-or-later
//
// Every route the dashboard's pages call (docs/build/backend-api.md), typed
// (shared/types.ts). One function per route; each returns the server's
// answer as it is. Errors are the app's ApiError (vendor/web/src/config):
// `status` and `detail`, an object detail (a 409's conflict) stringified;
// `conflictOf` reads it back. The file viewer's own routes
// (/api/v2/projects/{id}/files…) are called by the viewer itself.
//
// Same-origin fetch carries the run's cookie; nothing else is needed.

import { api, ApiError } from '@vendor/config';
import { learnAgents } from './agents';
import type {
  AddEntry, ArtifactResponse, Conflict, EditEntry, EntryFile, FrontResponse, InstructionFile,
  Memory, PreferencesAnswer, ProjectResponse, ProjectSettings, SearchAnswer, SessionResponse,
  StartAnswer, StartRequest, UndoAnswer, WriteAnswer, You,
} from './types';

export { ApiError };

const e = encodeURIComponent;
const project = (id: string) => `/api/plugin/projects/${e(id)}`;
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

function query(params: Record<string, string | number | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v != null && v !== '') q.set(k, String(v));
  const s = q.toString();
  return s ? '?' + s : '';
}

// ---------------------------------------------------------------- reading

/** The front page, or {status: "scanning"} (with the page so far while the first read runs; its files with `artifacts`). */
export const front = (o: { artifacts?: boolean } = {}) => api<FrontResponse>('/api/plugin/front' + query({ artifacts: o.artifacts ? 1 : null }));

/** All four tabs of a project at once. 404 "Project not found". The agents' names are remembered (`learnAgents`). */
export const projectPage = (id: string) => api<ProjectResponse>(project(id)).then((r) => { learnAgents(r.project?.agents_info); return r; });

/** The memory alone (never waits for the scan): refresh after a write. */
export const memory = (id: string) => api<Memory>(project(id) + '/memory');

/** One file's lineage. `path` relative to the project (or absolute). */
export const artifact = (id: string, path: string) =>
  api<ArtifactResponse>(project(id) + '/artifact' + query({ path }));

/** An artifact in no project, by its absolute path: only one the index lists as an artifact (404 otherwise). */
export const looseArtifact = (path: string) => api<ArtifactResponse>('/api/plugin/artifact' + query({ path }));

/** Its content for the viewer (the files route's shape), read only. */
export const artifactContentPath = (path: string) => '/api/plugin/artifact/content' + query({ path });

/** A session and one page of its conversation (newest page unless `before`). 404 when not in this project. */
export const session = (id: string, ref: string, page: { limit?: number; before?: number } = {}) =>
  api<SessionResponse>(project(id) + '/sessions/' + e(ref) + query(page));

/** What the user brings to every project. */
export const you = () => api<You>('/api/plugin/you');

/** An agent's global instruction file, view only. 404 for an agent not shown or with none. */
export const instructions = (agent: string) => api<InstructionFile>('/api/plugin/you/instructions/' + e(agent));

/** The project's record switch (the fixes builder's route). */
export const settings = (id: string) => api<ProjectSettings>(project(id) + '/settings');

/** The search over titles, the words inside sessions, file paths and project names. */
export const search = (q: string, o: { project?: string | null; agents?: string[] | null; limit?: number } = {},
  signal?: AbortSignal) =>
  api<SearchAnswer>('/api/plugin/search' + query({
    q, project: o.project, agents: o.agents?.length ? o.agents.join(',') : null, limit: o.limit,
  }), { signal });

// ---------------------------------------------------------------- writing

/** Add an entry at the end of the file (or of `section`). */
export const addEntry = (id: string, file: EntryFile, body: AddEntry) =>
  api<WriteAnswer>(project(id) + `/memory/${file}/entries`, json('POST', body));

/** Edit one entry. A state entry comes back with a new id. */
export const editEntry = (id: string, file: EntryFile, ref: string, body: EditEntry) =>
  api<WriteAnswer>(project(id) + `/memory/${file}/entries/${e(ref)}`, json('PUT', body));

/** Remove one entry (decisions and lessons are archived). `revision` is required for an `@n` ref. */
export const removeEntry = (id: string, file: EntryFile, ref: string, revision?: string | null) =>
  api<WriteAnswer>(project(id) + `/memory/${file}/entries/${e(ref)}` + query({ revision }), { method: 'DELETE' });

/** Replace the goals file whole; `revision` null means "the file did not exist". */
export const saveGoals = (id: string, text: string, revision: string | null) =>
  api<WriteAnswer>(project(id) + '/memory/goals', json('PUT', { text, revision }));

/** Put back what one write changed (memory, goals, a viewer save, preferences). */
export const undo = (writeId: string) => api<UndoAnswer>('/api/plugin/undo/' + e(writeId), { method: 'POST' });

/** Save the preferences file whole; `revision` null means "the file did not exist". */
export const savePreferences = (content: string, revision: string | null) =>
  api<PreferencesAnswer>('/api/plugin/you/preferences', json('PUT', { content, revision }));

/** Turn recording on or off for a project. */
export const saveSettings = (id: string, body: ProjectSettings) =>
  api<ProjectSettings>(project(id) + '/settings', json('PUT', body));

/** Start an agent in the project, or continue a session in one. Try it with dry_run. In the dashboard's own window,
 *  the application the start opened (`front`) is then brought to the front by the window, which has the person's
 *  click (the host, a background program, cannot): `frontInWindow`. */
export const start = async (id: string, body: StartRequest) => {
  const answer = await api<StartAnswer>(project(id) + '/start', json('POST', body));
  if (answer.front) frontInWindow(answer.front);
  return answer;
};

/** The link to the Orbital app (docs/architecture.md §42): answered only by Orbit's own host (the app's server has no
 *  such route), so the page shows the link only where this answers `link: true`. */
export const orbital = () => api<{ link: boolean; installed: boolean }>('/api/plugin/orbital');

/** The link followed, by the host: the Orbital app opened when it is installed (brought to the front by the
 *  dashboard's own window, `frontInWindow`, as a start's app is), else its site in the browser. */
export const openInOrbital = async (project: string) => {
  const answer = await api<{ to: 'app' | 'site'; front?: string }>('/api/plugin/orbital/open', json('POST', { project }));
  if (answer.front) frontInWindow(answer.front);
  return answer;
};

type Bridge = { postMessage(message: string): unknown };

/** Hand `app` (a start's `front`) to the dashboard's own window (`app.WindowApi.front`), posted straight to
 *  pywebview's bridge in the shape its macOS side reads (webview/platforms/cocoa.py `JSBridge`, then
 *  `front(*params)`). `window.pywebview.api.front` is never there on these pages: pywebview builds it with
 *  `new Function`, which the pages' policy refuses. No answer is waited for (pywebview's reply is refused the same
 *  way). Anywhere else there is no such bridge and nothing is done: an ordinary browser, the launcher's panel (which
 *  hands `front` on with its close, launcher/bridge.ts). */
function frontInWindow(app: string): void {
  const bridge = (window as unknown as { webkit?: { messageHandlers?: { jsBridge?: Bridge } } }).webkit?.messageHandlers?.jsBridge;
  if (!bridge) return;
  try {
    bridge.postMessage(JSON.stringify({ funcName: 'front', params: [app], id: String(Date.now()) }));
  } catch { /* it stays where it opened */ }
}

// ---------------------------------------------------------------- errors

export const isNotFound = (err: unknown): boolean => err instanceof ApiError && err.status === 404;

/** A 409's detail: someone else changed the file (`conflict: true`), or a refusal. Null for any other error. */
export function conflictOf(err: unknown): Conflict | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  try {
    const d = JSON.parse(err.detail);
    if (d && typeof d === 'object' && 'message' in d) return d as Conflict;
  } catch { /* a plain string */ }
  return { conflict: false, message: err.detail };
}
