// SPDX-License-Identifier: GPL-3.0-or-later
//
// The picture at the top of a project's tabs (prototypes/dashboard/concepts/
// orbit-switch: buildPOrbit, mountCanopy), in either view, one choice:
//
// * Orbit: the project at the centre, its main folders as spheres around
//   it, sized by the agents' writes to their files, split by agent; the
//   smaller folders and the loose files as dust (./projectOrbit.ts). A
//   sphere clicked chooses its folder.
// * Tree: Canopy's tree of the project (./canopy). A folder clicked opens
//   it; its files then carry pointers and show which agents edited them; a
//   file clicked is chosen (its card has Open). Save image (the icon in the
//   corner): a wide or a square picture, project and folder names on unless
//   switched off, file names never.
//
// What is chosen is the page's, in the address (`chosen`, `onChoose`): the
// same folder stays chosen across Orbit | Tree and a reload, and is drawn
// chosen on load. Only files agents really wrote are drawn (the project's
// artifacts inside its folder); files written outside it are left out.
//
// The project page renders it inside its `.stage` beside the Orbit | Tree
// switch; the Artifacts tab lists what is in the chosen folder.
//
// Review hooks: ?motion=0 (no motion), ?hover=<folder path or name>|centre.

import { useEffect, useMemo, useRef, useState } from 'react';
import { useLocale } from '@vendor/i18n/LocaleContext';
import { agentName } from '../../shared/agents';
import { agoLong, fmtDay, fmtN, toTime, whenF } from '../../shared/format';
import { useFrontMaybe, useTheme } from '../../shared/frontData';
import { fileAt, open, type View } from '../../shared/router';
import type { ProjectReady, ProjectResponse } from '../../shared/types';
import { useText } from '../../shared/useText';
import { buildScene, type CNode } from './canopy/scene';
import { Canopy, type Counts, type Level } from './canopy/view';
import { Quiet, markHtml, plural, useTreeAgents, useWords } from './common';
import { orbitItems, pictureAgents, projectFiles, sinceOf, type OrbitItem, type ProjectFiles } from './model';
import { ProjectOrbit } from './projectOrbit';
import './pictures.css';

/** What is chosen in the picture: a folder, or a file (paths relative to the project). */
export interface Chosen { kind: 'folder' | 'file'; path: string }

export interface ProjectPictureProps {
  view: View;
  /** The project page's data (GET /api/plugin/projects/{id}); may still be scanning (no sessions or artifacts yet). */
  data: ProjectResponse;
  /** The folder or file chosen now, from the address. */
  chosen: Chosen | null;
  /** The user chose something in the picture, or cleared the choice (null). */
  onChoose: (c: Chosen | null) => void;
}

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));
const inFolder = (path: string, c: string) => !c || path === c || path.startsWith(c + '/');
const useParams = () => useMemo(() => {
  const Q = new URLSearchParams(location.search);
  return { motion: !matchMedia('(prefers-reduced-motion: reduce)').matches && Q.get('motion') !== '0', hover: Q.get('hover') };
}, []);
const typing = (e: KeyboardEvent) => { const el = e.target as HTMLElement | null; return !!el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable); };

export default function ProjectPicture({ view, data, chosen, onChoose }: ProjectPictureProps) {
  const front = useFrontMaybe();
  const since = sinceOf(front?.data);
  const ready = data.status === 'ready' ? data : null;
  const slugs = useMemo(() => pictureAgents(data.project.agents, ready ? (a) => ready.by_agent[a]?.sessions ?? 0 : undefined),
    [data.project.agents, ready]);
  const files = useMemo(() => (ready ? projectFiles(ready, slugs, since) : null), [ready, slugs, since]);
  if (!ready || !files) return view === 'tree'
    ? <div className="frame tree cnp"><Quiet icon="canopy" testid="project-tree-quiet" /></div>
    : <Quiet icon="orbit" testid="project-orbit-quiet" />;
  if (view === 'tree') {
    if (!files.tree.files.length) return <div className="frame tree cnp"><Quiet icon="canopy" testid="project-tree-empty" /></div>;
    return <ProjectTree data={ready} files={files} slugs={slugs} since={since} chosen={chosen} onChoose={onChoose} />;
  }
  return <ProjectOrbitView data={ready} files={files} slugs={slugs} since={since} chosen={chosen} onChoose={onChoose} />;
}

interface Inner { data: ProjectReady; files: ProjectFiles; slugs: string[]; since: number | null; chosen: Chosen | null; onChoose: (c: Chosen | null) => void }

/** sessions per agent that wrote anything under a folder, and the earliest write there */
function folderFacts(n: CNode, files: ProjectFiles, slugs: string[]) {
  const seen = slugs.map(() => new Set<string>()); let first = Infinity;
  const walk = (k: CNode) => {
    for (const f of k.files) {
      const a = files.byPath.get(f.path); if (!a) continue;
      const t = toTime(a.first_at); if (t < first) first = t;
      for (const r of a.lineage) { const i = slugs.indexOf(r.agent); if (i >= 0) seen[i].add(r.session); }
    }
    k.kids.forEach(walk);
  };
  walk(n);
  return { conv: seen.map((s) => s.size), since: first };
}

/* ------------------------------------------------------------------ Tree */

function ProjectTree({ data, files, slugs, since, chosen, onChoose }: Inner) {
  const t = useText();
  const { locale } = useLocale();
  const theme = useTheme();
  const params = useParams();
  const rootRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const pinRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const sheetRef = useRef<HTMLDivElement>(null);
  const saveRef = useRef<HTMLButtonElement>(null);
  const viewRef = useRef<Canopy | null>(null);
  const live = useRef({ data, files, slugs, t, locale, onChoose, chosen });
  live.current = { data, files, slugs, t, locale, onChoose, chosen };
  const [sheet, setSheet] = useState(false);
  const [names, setNames] = useState(true);
  const [previews, setPreviews] = useState<{ wide: string; square: string } | null>(null);

  const now = toTime(data.now) || Date.now();
  const AG = useTreeAgents(slugs, () => viewRef.current?.kick());
  const words = useWords(t, locale, now, since);

  useEffect(() => {
    const L = () => live.current;
    const v = new Canopy({
      root: rootRef.current!, canvas: canvasRef.current!, tip: tipRef.current!, pin: pinRef.current, list: listRef.current, kind: 'project',
      agents: AG, words, motion: params.motion, openLabel: L().t('pictures.open'), markHtml,
      onChoose: (c) => L().onChoose(c),
      onOpenFile: (rel) => open(fileAt(L().data.project.id, rel)),
      fileInfo: (path) => {
        const a = L().files.byPath.get(path); if (!a) return null;
        return { name: a.name, ed: a.agents, rows: a.lineage.map((r): [string, string, string, number] => [r.agent, r.title, r.at ? whenF(toTime(r.at), now, L().locale) : '', r.edits]) };
      },
      markTip: (a, _lv: Level, folder) => {
        const slug = AG[a]?.slug ?? '';
        const n = folder ? folderFacts(folder, L().files, L().slugs).conv[a] : L().data.by_agent[slug]?.sessions ?? 0;
        return `<div class="n">${esc(agentName(slug))}</div><div class="r"><span>${esc(plural(L().t, 'pictures.sessions', n))}</span></div>`;
      },
      counts: (_lv, folder): Counts => {
        const { data: d, files: fs, slugs: sl } = L();
        if (folder) { const f = folderFacts(folder, fs, sl); return { conv: f.conv, files: folder.leaves, learn: null, since: f.since, folder: true }; }
        const learn = d.memory.files.filter((f) => f.key === 'decisions' || f.key === 'lessons').reduce((s, f) => s + f.entries.length, 0);
        return { conv: sl.map((s) => d.by_agent[s]?.sessions ?? 0), files: fs.tree.files.length, learn, since: fs.tree.born, folder: false };
      },
      posterWords: { sessions: L().t('front.sessions'), files: L().t('pictures.files.word'), learnings: L().t('front.learnings'),
        since: (x) => L().t('front.since', { date: fmtDay(x, now, L().locale, true) }) },
    });
    viewRef.current = v;
    v.setData([live.current.files.tree]); v.resize();
    v.go(live.current.chosen, true);
    Object.assign(canvasRef.current!, { __outside: live.current.files.outside, __deleted: live.current.files.deleted });
    let gone = false;
    void document.fonts.ready.then(() => { if (gone) return; v.fillCard(); v.draw(); canvasRef.current?.classList.remove('fade'); if (params.hover) v.hoverName(params.hover); });
    return () => { gone = true; v.dispose(); viewRef.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [AG, words, params]);

  // new data: the same tree, with what was added
  useEffect(() => {
    const v = viewRef.current; if (!v) return;
    if (v.input[0] !== files.tree) { v.setData([files.tree]); v.go(live.current.chosen, true); }
    Object.assign(canvasRef.current!, { __outside: files.outside, __deleted: files.deleted });
  }, [files]);

  // the address changed (the page, Back, the list beside): the tree goes there
  const ck = chosen ? chosen.kind + ':' + chosen.path : '';
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    viewRef.current?.go(live.current.chosen, false);
  }, [ck]);

  useEffect(() => { const v = viewRef.current; if (v) { v.fillCard(); v.renderList(); v.kick(); } }, [theme, locale]);

  // Save image: the sheet, its two previews, and the file
  const refresh = (nm = names) => {
    const v = viewRef.current; if (!v) return;
    setPreviews({ wide: v.poster('wide', nm, 0.5).toDataURL('image/png'), square: v.poster('square', nm, 0.5).toDataURL('image/png') });
    v.draw();
  };
  const save = (fmt: 'wide' | 'square') => {
    const v = viewRef.current; if (!v) return;
    const cv = v.poster(fmt, names, 2); v.draw();
    const kind = v.LV.kind === 'folder' ? 'folder' : 'project';
    cv.toBlob((b) => {
      if (!b) return;
      const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = `orbital-${kind}-${fmt}.png`;
      document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    }, 'image/png');
  };
  useEffect(() => {
    if (!sheet) return;
    const away = (e: MouseEvent) => { if (!sheetRef.current?.contains(e.target as Node) && !saveRef.current?.contains(e.target as Node)) setSheet(false); };
    document.addEventListener('click', away);
    return () => document.removeEventListener('click', away);
  }, [sheet]);

  // Escape: the sheet first, then a level up (the chosen file, then the folder), as the tree does itself
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented || typing(e)) return;
      if (sheet) { setSheet(false); e.preventDefault(); return; }
      if (viewRef.current?.up()) e.preventDefault();
    };
    document.addEventListener('keydown', key);
    return () => document.removeEventListener('keydown', key);
  }, [sheet]);

  const dl = <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M8 2.5v7.5" /><path d="M4.9 7.1 8 10.2l3.1-3.1" /><path d="M3 12.9h10" /></svg>;
  return (
    <div className="frame tree cnp" ref={rootRef} data-testid="project-tree">
      <canvas className="cnp-c fade" ref={canvasRef} role="img" aria-label={t('pictures.tree.project')} data-testid="project-tree-canvas" />
      <div className="cnp-tip" ref={tipRef} />
      <div className="cnp-pin" ref={pinRef} data-show="false" role="dialog" />
      <div className="cnp-list" ref={listRef} data-show="false" />
      <button type="button" className="cnp-save" ref={saveRef} aria-haspopup="dialog" aria-expanded={sheet} aria-label={t('pictures.save')} data-tt={t('pictures.save')}
        data-testid="tree-save" onClick={() => { const o = !sheet; setSheet(o); if (o) refresh(); }}>
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M8 2.5v7.5" /><path d="M4.9 7.1 8 10.2l3.1-3.1" /><path d="M3 12.9h10" /></svg>
      </button>
      <div className="cnp-sheet" ref={sheetRef} role="dialog" aria-label={t('pictures.save')} data-open={sheet} data-testid="tree-sheet">
        <div className="cards">
          <button type="button" className="card" aria-label={t('pictures.save.wide')} data-testid="save-wide" onClick={() => save('wide')}>
            {previews && <img alt="" src={previews.wide} />}<span className="dl">{dl}</span></button>
          <button type="button" className="card" aria-label={t('pictures.save.square')} data-testid="save-square" onClick={() => save('square')}>
            {previews && <img alt="" src={previews.square} />}<span className="dl">{dl}</span></button>
        </div>
        <label className="names"><span>{t('pictures.names')}</span>
          <input type="checkbox" checked={names} data-testid="save-names" onChange={(e) => { setNames(e.target.checked); refresh(e.target.checked); }} /><i className="switch" /></label>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ Orbit */

function ProjectOrbitView({ data, files, slugs, since, chosen, onChoose }: Inner) {
  const t = useText();
  const { locale } = useLocale();
  const theme = useTheme();
  const params = useParams();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const orbitRef = useRef<ProjectOrbit | null>(null);
  const now = toTime(data.now) || Date.now();
  const model = useMemo(() => {
    const sc = buildScene([files.tree], 'project', slugs.length);
    return orbitItems(sc, slugs, files.byPath, since);
  }, [files, slugs, since]);
  const live = useRef({ model, t, locale, onChoose, chosen, data, since });
  live.current = { model, t, locale, onChoose, chosen, data, since };

  const lit = (c: Chosen | null): Set<OrbitItem> | null => {
    if (!c) return null;
    if (c.kind === 'file') { const b = model.itemOf(c.path); return b ? new Set([b]) : null; }
    const out = model.items.filter((b) => (c.path && inFolder(b.cpath, c.path)) || (!b.file && inFolder(c.path, b.cpath)));
    return out.length ? new Set(out) : null;
  };

  useEffect(() => {
    const canvas = canvasRef.current!, stage = canvas.parentElement as HTMLElement;
    const L = () => live.current;
    const o = new ProjectOrbit({
      root: stage.closest('.of') ?? document.documentElement, stage, canvas, tip: tipRef.current!, motion: params.motion, key: data.project.key,
      onChoose: (p) => L().onChoose(p ? { kind: p.file ? 'file' : 'folder', path: p.cpath } : null),
      tipHtml: (p) => {
        const { t: tt, locale: loc, data: d, since: sn, model: m } = L();
        const it = p ?? { cpath: d.project.name, tok: Object.fromEntries(slugs.map((s) => [s, m.items.reduce((x, b) => x + (b.tok[s] ?? 0), 0)])),
          tokT: m.items.reduce((x, b) => x + b.tokT, 0), tokNewT: m.items.reduce((x, b) => x + b.tokNewT, 0), t: Math.max(...m.items.map((b) => b.t).filter(Number.isFinite)) };
        const who = slugs.filter((s) => it.tok[s]);
        let h = `<div class="d">${esc(p ? p.cpath : d.project.name)}</div>`;
        h += `<div class="r"><span>${esc(plural(tt, 'pictures.edits', it.tokT))}</span>${it.tokNewT && sn != null ? `<span>${esc(tt('front.tip.since', { n: fmtN(it.tokNewT), date: fmtDay(sn, now, loc) }))}</span>` : ''}</div>`;
        if (who.length) h += `<div class="r">${who.map((s) => `<span>${markHtml(s)}${fmtN(it.tok[s])}</span>`).join('')}</div>`;
        if (Number.isFinite(it.t)) h += `<div class="r mut"><span>${esc(agoLong(it.t, now, loc))}</span></div>`;
        return h;
      },
    });
    orbitRef.current = o;
    o.setData(live.current.model.items, slugs, now);
    o.chosen = lit(live.current.chosen);
    o.draw(); o.run();
    let gone = false;
    void document.fonts.ready.then(() => { if (gone) return; o.build(); o.draw(); if (params.hover) o.hoverName(params.hover); });
    return () => { gone = true; o.dispose(); orbitRef.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slugs, params, data.project.key]);

  useEffect(() => { const o = orbitRef.current; if (!o) return; o.setData(model.items, slugs, now); o.setChosen(lit(chosen)); }, [model]);   // eslint-disable-line react-hooks/exhaustive-deps
  const ck = chosen ? chosen.kind + ':' + chosen.path : '';
  useEffect(() => { orbitRef.current?.setChosen(lit(live.current.chosen)); }, [ck]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { orbitRef.current?.recolour(); }, [theme]);

  // Escape: what is chosen lets go
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented || typing(e) || !live.current.chosen) return;
      e.preventDefault(); live.current.onChoose(null);
    };
    document.addEventListener('keydown', key);
    return () => document.removeEventListener('keydown', key);
  }, []);

  return (
    <>
      <canvas className="disc pdisc" ref={canvasRef} role="img" aria-label={t('pictures.project.label')} data-testid="project-orbit" />
      <div className="tip" ref={tipRef} />
    </>
  );
}
