// SPDX-License-Identifier: GPL-3.0-or-later
//
// The front page's Tree: every project a tree, the forest of Canopy
// (prototypes/dashboard/concepts/orbit-switch, Tree on the front page;
// ../graph-canopy, embedded). Each tree is its project's folders as agents
// wrote in them, named at its foot; the tree under the pointer steps forward
// with its agents' links and one line of its story (when it began, its
// files, what is new since the last visit). A tree clicked opens that
// project, in Tree as well (the view is the dashboard's).
//
// Trees are planted in the order the projects began, each on the next spot
// of a sunflower spiral, and every position inside a tree is its own path's:
// the forest is the same on every visit, and a project begun later is
// planted on the next spot without moving any tree already there.
//
// Review hooks: ?motion=0 (no turning), ?hover=<project name>.

import { useEffect, useMemo, useRef } from 'react';
import { useLocale } from '@vendor/i18n/LocaleContext';
import { agentName } from '../../shared/agents';
import { toTime } from '../../shared/format';
import { useTheme } from '../../shared/frontData';
import type { FrontReady } from '../../shared/types';
import { useText } from '../../shared/useText';
import { Canopy } from './canopy/view';
import { Quiet, plural, useTreeAgents, useWords } from './common';
import { forestTrees, pictureAgents, sinceOf } from './model';
import './pictures.css';

export interface FrontTreeProps {
  /** The front page's data, as GET /api/plugin/front answers it. */
  data: FrontReady;
  /** Open a project's page (its setup id). */
  onProject: (id: string) => void;
  /** The first read is under way: `data` is the part read so far, and grows (each folder and file grows in). */
  live?: boolean;
}

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));

export default function FrontTree({ data, onProject, live = false }: FrontTreeProps) {
  const t = useText();
  const { locale } = useLocale();
  const theme = useTheme();
  const rootRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const viewRef = useRef<Canopy | null>(null);
  const onProjectRef = useRef(onProject); onProjectRef.current = onProject;
  const dataRef = useRef(data); dataRef.current = data;
  const tRef = useRef(t); tRef.current = t;

  const now = toTime(data.now) || Date.now();
  const since = sinceOf(data);
  const slugs = useMemo(() => pictureAgents(data.agents, (a) => data.totals.sessions[a] ?? 0), [data.agents, data.totals]);
  const AG = useTreeAgents(slugs, () => viewRef.current?.kick());
  const words = useWords(t, locale, now, since);
  const forest = useMemo(() => forestTrees(data, slugs, since), [data, slugs, since]);
  const any = forest.trees.some((x) => x.files.length);
  const forestRef = useRef(forest); forestRef.current = forest;
  const liveRef = useRef(live); liveRef.current = live;

  const params = useMemo(() => {
    const Q = new URLSearchParams(location.search);
    return { motion: !matchMedia('(prefers-reduced-motion: reduce)').matches && Q.get('motion') !== '0', hover: Q.get('hover') };
  }, []);

  useEffect(() => {
    if (!any) return;
    const v = new Canopy({
      root: rootRef.current!, canvas: canvasRef.current!, tip: tipRef.current!, pin: null, list: null, kind: 'all', agents: AG, words,
      motion: params.motion, onEnter: (id) => onProjectRef.current(id), openLabel: '', markHtml: () => '',
      markTip: (a) => {
        const slug = AG[a]?.slug ?? '', n = dataRef.current.totals.sessions[slug] ?? 0;
        return `<div class="n">${esc(agentName(slug))}</div><div class="r"><span>${esc(plural(tRef.current, 'pictures.sessions', n))}</span></div>`;
      },
    });
    viewRef.current = v;
    v.setLive(liveRef.current);
    v.setData(forestRef.current.trees); v.resize();
    // the type first, then the picture fades in
    let gone = false;
    void document.fonts.ready.then(() => { if (gone) return; v.draw(); canvasRef.current?.classList.remove('fade'); if (params.hover) v.hoverName(params.hover); });
    return () => { gone = true; v.dispose(); viewRef.current = null; };
  }, [any, AG, words, params]);

  // new data: the same picture, with what was added (nothing already drawn moves)
  useEffect(() => {
    const v = viewRef.current; if (!v) return;
    if (v.input !== forest.trees) v.setData(forest.trees);
    Object.assign(canvasRef.current!, { __outside: forest.outside });
  }, [forest]);

  useEffect(() => { viewRef.current?.kick(); }, [theme, locale]);
  useEffect(() => { viewRef.current?.setLive(live); }, [live]);

  return (
    <div className="cnp" ref={rootRef} data-testid="front-tree">
      {any ? (
        <>
          <canvas className="cnp-c fade" ref={canvasRef} role="img" aria-label={t('pictures.tree.label')} data-testid="front-tree-canvas" />
          <div className="cnp-tip" ref={tipRef} />
        </>
      ) : <Quiet icon="canopy" testid="front-tree-empty" />}
    </div>
  );
}
