// SPDX-License-Identifier: GPL-3.0-or-later
//
// The pictures' data, from what the server answers: a project's files (its
// artifacts inside its folder: only files agents really wrote), every
// project's files for the forest, and a project's main folders for its
// Orbit. Nothing is invented: edits are the sessions' writes, the time is
// the sessions', "new" is made since the last visit.

import { agentsHere, inSlotOrder } from '../../shared/agents';
import { toTime } from '../../shared/format';
import type { Artifact, FrontReady, ProjectReady } from '../../shared/types';
import { treeUnits, type CNode, type FileIn, type Scene, type TreeIn } from './canopy/scene';

/** The last visit's day (local midnight), or null with no visit to compare. */
export function sinceOf(front: FrontReady | null | undefined): number | null {
  const d = front?.since?.date; if (!d) return null;
  const [y, m, day] = d.split('-').map(Number);
  const t = new Date(y, m - 1, day).getTime();
  return Number.isNaN(t) ? null : t;
}

const fresh = (first: string | null | undefined, since: number | null) => since != null && toTime(first) >= since;

export interface ProjectFiles {
  tree: TreeIn;
  /** by the path inside the project */
  byPath: Map<string, Artifact>;
  /** written outside the project's folder: not drawn */
  outside: number;
  /** drawn, though no longer on disk */
  deleted: number;
}

export function projectFiles(d: ProjectReady, agents: string[], since: number | null): ProjectFiles {
  const byPath = new Map<string, Artifact>(); let outside = 0, deleted = 0;
  const files: FileIn[] = [];
  for (const a of d.artifacts) {
    if (a.rel == null || !a.rel || a.rel.startsWith('../')) { outside++; continue; }
    if (byPath.has(a.rel)) continue;
    byPath.set(a.rel, a);
    if (!a.exists) deleted++;
    files.push({ path: a.rel, ed: agents.map((s) => a.agents[s] ?? 0), fresh: fresh(a.first_at, since) });
  }
  const born = Math.min(...d.sessions.map((s) => toTime(s.started_at)).filter(Number.isFinite), ...d.artifacts.map((a) => toTime(a.first_at)).filter(Number.isFinite));
  return { tree: { id: d.project.id, key: d.project.key, name: d.project.name, born, files }, byPath, outside, deleted };
}

/** The agents a picture shows, in slot order: with more than two, those with sessions in it (the lists' rule). */
export const pictureAgents = (shown: string[], sessions?: (a: string) => number): string[] =>
  inSlotOrder(sessions ? agentsHere(shown, sessions) : shown);

export interface ForestData { trees: TreeIn[]; outside: number }

/** Every project as the forest's tree, those with no files too (each keeps its spot). */
export function forestTrees(f: FrontReady, agents: string[], since: number | null): ForestData {
  const by = new Map<string, FileIn[]>(); let outside = 0;
  const seen = new Set<string>();
  for (const a of f.artifacts) {
    if (a.rel == null || !a.rel || a.rel.startsWith('../')) { outside++; continue; }
    const k = a.project + '\u0000' + a.rel; if (seen.has(k)) continue; seen.add(k);
    let l = by.get(a.project); if (!l) by.set(a.project, l = []);
    l.push({ path: a.rel, ed: agents.map((s) => a.agents[s] ?? 0), fresh: fresh(a.first_at, since) });
  }
  const trees = f.projects.map((p) => ({ id: p.id, key: p.key, name: p.name, born: toTime(p.first_at), files: by.get(p.id) ?? [] }));
  return { trees, outside };
}

/* ------------------------------------------------------------------ a project's Orbit: its main folders */

export interface OrbitItem {
  id: string;
  /** the path inside the project: a folder's, or a file's */
  cpath: string;
  name: string;
  big: boolean;
  file: boolean;
  /** edits per agent slug (the sphere's split); tokT the total, as the shared sphere drawing reads it */
  tok: Record<string, number>;
  tokT: number;
  /** edits since the last visit (the pale layer) */
  tokNewT: number;
  /** last written (ms), NaN when unknown */
  t: number;
  key: string;
}

/**
 * One item per main folder the tree names, then one per file under none of them (the prototype's folderModel, on edits:
 * a folder has no token figure, so its size is the writes the agents made to its files, split by agent, the pale layer
 * the writes since the last visit).
 */
export function orbitItems(sc: Scene, agents: string[], byPath: Map<string, Artifact>, since: number | null) {
  const units = treeUnits(sc);
  const items: OrbitItem[] = [];
  const of = new Map<CNode, OrbitItem>();
  const mk = (cpath: string, name: string, big: boolean, file: boolean): OrbitItem =>
    ({ id: (file ? 'f:' : 'd:') + cpath, cpath, name, big, file, tok: Object.fromEntries(agents.map((a) => [a, 0])), tokT: 0, tokNewT: 0, t: NaN, key: (file ? 'f:' : 'd:') + cpath });
  for (const u of units) { const it = mk(u.node.path, u.name, !!u.big, false); items.push(it); of.set(u.node, it); }
  const holder = (n: CNode) => { for (let k: CNode | undefined = n; k; k = k.parent) { const it = of.get(k); if (it) return it; } return null; };
  const itemOfPath = new Map<string, OrbitItem>();
  for (const f of sc.L.file) {
    let it = holder(f.folder);
    if (!it) { it = mk(f.path, f.path.slice(f.path.lastIndexOf('/') + 1), false, true); items.push(it); }
    itemOfPath.set(f.path, it);
    const a = byPath.get(f.path);
    agents.forEach((s, i) => { it!.tok[s] += f.ed[i]; it!.tokT += f.ed[i]; });
    if (a) {
      const t = toTime(a.at); if (Number.isFinite(t) && !(t <= it.t)) it.t = t;
      if (since != null) for (const r of a.lineage) if (toTime(r.at) >= since && agents.includes(r.agent)) it.tokNewT += Math.max(1, r.edits);
    }
  }
  for (const it of items) it.tokNewT = Math.min(it.tokNewT, it.tokT);
  return { items, itemOf: (path: string) => itemOfPath.get(path) ?? null };
}
