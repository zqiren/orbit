// SPDX-License-Identifier: GPL-3.0-or-later
//
// Saves made in the app's file viewer, and Undo for them.
//
// The plugin's server keeps the previous version of every file the viewer
// saves and names the change in the answer's `X-Orbital-Undo` header
// (docs/build/backend-api.md). The app's viewer saves through its `api()`
// helper, which reads only the body, so the header never reaches it.
//
// FileView saves through `saveFile` below and reads the header itself. The
// app's FileExplorer (ProjectFiles) saves on its own, so `watchSaves` puts a
// pass-through observer on `window.fetch` while a ProjectFiles is mounted: it
// changes nothing about any request or answer, and only reads the header of a
// successful `PUT /api/v2/projects/{id}/files/content`.

export interface FileSave {
  /** The setup's project id the file belongs to. */
  projectId: string;
  /** The file, relative to the project folder. */
  path: string;
  /** The change's id for `POST /api/plugin/undo/{id}`; null when the save
   *  changed nothing (the server sends no header then). */
  undoId: string | null;
}

const CONTENT_ROUTE = /^\/api\/v2\/projects\/([^/]+)\/files\/content$/;

function contentUrl(projectId: string): string {
  return `/api/v2/projects/${encodeURIComponent(projectId)}/files/content`;
}

/** Saves `content` to `path` the way the app's viewer does (last write wins)
 *  and returns the change, or null when the server refused. */
export async function saveFile(projectId: string, path: string, content: string): Promise<FileSave | null> {
  try {
    const res = await fetch(contentUrl(projectId), {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path, content }),
    });
    if (!res.ok) return null;
    return { projectId, path, undoId: res.headers.get('X-Orbital-Undo') };
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// The observer for FileExplorer's own saves.

type SaveListener = (save: FileSave) => void;
const saveListeners = new Set<SaveListener>();
let observing = false;

function requestUrl(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input;
  if (input instanceof URL) return input.href;
  return input.url;
}

function observeFetch(): void {
  if (observing) return;
  observing = true;
  const original = window.fetch;
  window.fetch = async function observedFetch(input: RequestInfo | URL, init?: RequestInit) {
    const res = await original.call(window, input, init);
    if (saveListeners.size === 0 || !res.ok) return res;
    try {
      const method = (init?.method ?? (input instanceof Request ? input.method : 'GET')).toUpperCase();
      if (method !== 'PUT') return res;
      const url = new URL(requestUrl(input), window.location.href);
      const match = url.origin === window.location.origin ? CONTENT_ROUTE.exec(url.pathname) : null;
      if (!match || typeof init?.body !== 'string') return res;
      const path = (JSON.parse(init.body) as { path?: unknown }).path;
      if (typeof path !== 'string') return res;
      const save: FileSave = {
        projectId: decodeURIComponent(match[1]),
        path,
        undoId: res.headers.get('X-Orbital-Undo'),
      };
      for (const listener of [...saveListeners]) listener(save);
    } catch {
      // An observer never breaks the request it watched.
    }
    return res;
  };
}

/** Calls `listener` after every successful save the viewer makes. Returns the
 *  function that stops it. */
export function watchSaves(listener: SaveListener): () => void {
  observeFetch();
  saveListeners.add(listener);
  return () => {
    saveListeners.delete(listener);
  };
}

// ---------------------------------------------------------------------------
// Undo.

type UndoListener = (save: FileSave) => void;
const undoListeners = new Set<UndoListener>();

/** Fires after `undoSave` put a file back, so an open viewer re-reads it. */
export function watchUndos(listener: UndoListener): () => void {
  undoListeners.add(listener);
  return () => {
    undoListeners.delete(listener);
  };
}

export type UndoResult =
  | { ok: true }
  /** 409: the file changed after the save (or it was undone already); the
   *  server's `message` says which. Anything else: the status and detail. */
  | { ok: false; status: number; detail: unknown };

/** Puts back what the file held before `save` (`POST /api/plugin/undo/{id}`).
 *  On success every mounted ProjectFiles / FileView showing that project
 *  re-reads its open file. */
export async function undoSave(save: FileSave): Promise<UndoResult> {
  if (!save.undoId) return { ok: false, status: 0, detail: 'nothing to undo' };
  let res: Response;
  try {
    res = await fetch(`/api/plugin/undo/${encodeURIComponent(save.undoId)}`, { method: 'POST' });
  } catch (e) {
    return { ok: false, status: 0, detail: String(e) };
  }
  if (!res.ok) {
    let detail: unknown = null;
    try {
      detail = ((await res.json()) as { detail?: unknown }).detail ?? null;
    } catch {
      // not JSON
    }
    return { ok: false, status: res.status, detail };
  }
  for (const listener of [...undoListeners]) listener(save);
  return { ok: true };
}
