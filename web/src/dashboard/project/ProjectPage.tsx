// SPDX-License-Identifier: GPL-3.0-or-later
//
// A project's page, #project=<id> with its tab (&artifacts, the default;
// &sessions, &files) and what is chosen in the picture (&folder=, &pick=),
// ported from prototypes/dashboard/concepts/orbit-switch (renderPage,
// renderMeta, renderTabs). It is the overview and the way in, and holds no
// long content: the top (the facts on the left: the token total the big
// number, sessions per agent, learnings, what a new session loads, Start and
// Record; the picture on the right with the Orbit | Tree switch, the pictures
// builder's slot), the four memory files as rows that open their reader
// (dashboard/memory), then the three tabs. Laid out for the 1200×800 window
// the dashboard opens in: all of that is on the first screen. A folder chosen
// in the picture shows the Artifacts tab narrowed to it. While the history is
// still read the memory rows already work; the tabs wait (Files does not).

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Hint, Mark } from '../../shared/bits';
import { agentName, agentsHere, inSlotOrder, startableOf } from '../../shared/agents';
import * as client from '../../shared/client';
import { fmtN, fmtTok, shortPath, toTime } from '../../shared/format';
import { useFrontMaybe } from '../../shared/frontData';
import PageFrame from '../../shared/PageFrame';
import { shownCommand, StartBox } from '../../shared/StartBox';
import { entry, remember, replace, useView, type ProjectRoute, type ProjectTab } from '../../shared/router';
import type { Memory, ProjectReady, ProjectResponse, StartAnswer } from '../../shared/types';
import { useText, type TextKey } from '../../shared/useText';
import ViewSwitch from '../../shared/ViewSwitch';
import { ProjectFiles, undoSave, type FileSave } from '../files';
import ProjectPicture, { type Chosen } from '../pictures/ProjectPicture';
import { AgentToggles, Dots, ToastHost, useToast } from './bits';
import { ArtifactsTab, SessionsTab } from './Lists';
import MemoryRows from './MemoryRows';
import './project.css';

const TABS: Array<[ProjectTab, TextKey]> = [
  ['artifacts', 'project.tab.artifacts'],
  ['sessions', 'project.tab.sessions'], ['files', 'project.tab.files'],
];

export default function ProjectPage({ route }: { route: ProjectRoute }) {
  const t = useText();
  return (
    <PageFrame<ProjectResponse> wide whileScanning project={route.project} load={() => client.projectPage(route.project)} deps={[route.project]}
      title={(d) => d.project.name} here={() => t(TABS.find(([k]) => k === route.tab)![1])}>
      {(d, { scanning }) => <div className="ppj"><ToastHost><Body route={route} data={d} scanning={scanning} /></ToastHost></div>}
    </PageFrame>
  );
}

const isReady = (d: ProjectResponse): d is ProjectReady => d.status === 'ready';
const reduced = () => typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches;

function Body({ route, data, scanning }: { route: ProjectRoute; data: ProjectResponse; scanning: boolean }) {
  const t = useText();
  const view = useView();
  const toast = useToast();
  const home = useFrontMaybe()?.data.home ?? '';
  const p = data.project;
  const ready = isReady(data) ? data : null;
  const now = ready ? toTime(ready.now) || Date.now() : Date.now();
  const agents = useMemo(() => inSlotOrder(p.agents), [p.agents]);
  // The agents this project's lists and counts show: with more than two, those with sessions here.
  const here = ready ? agentsHere(agents, (a) => ready.by_agent[a]?.sessions ?? 0) : agents;

  const memory: Memory = data.memory;

  // The agents shown in the lists, kept in this history entry so Back finds them as they were.
  const [show, setShowState] = useState<Record<string, boolean>>(() => {
    const kept = entry().show as Record<string, boolean> | undefined;
    return Object.fromEntries(agents.map((a) => [a, kept?.[a] ?? true]));
  });
  const setShow = (s: Record<string, boolean>) => { setShowState(s); remember({ show: s }); };

  const chosen: Chosen | null = route.pick ? { kind: 'file', path: route.pick } : route.folder != null ? { kind: 'folder', path: route.folder } : null;
  const tabsRef = useRef<HTMLDivElement>(null);
  // Something chosen in the picture: the Artifacts tab narrowed to it (the prototype's choose()), and the
  // list brought into view when its first rows are below the window (the picture stays as much in view as fits).
  const choose = (c: Chosen | null) => {
    replace({ ...route, tab: c ? 'artifacts' : route.tab, folder: c?.kind === 'folder' ? c.path : null, pick: c?.kind === 'file' ? c.path : null });
    if (!c) return;
    requestAnimationFrame(() => {
      const tabs = tabsRef.current; if (!tabs) return;
      const top = tabs.getBoundingClientRect().top;
      if (top > innerHeight - 180) window.scrollTo({ top: window.scrollY + top - Math.max(16, innerHeight - 420), behavior: reduced() ? 'auto' : 'smooth' });
    });
  };

  const toTab = (k: ProjectTab) => {
    if (k === route.tab) return;
    replace({ ...route, tab: k });
    // The prototype's go(): a tab opened from further down starts at the tabs.
    requestAnimationFrame(() => {
      const el = tabsRef.current; if (!el) return;
      const top = el.getBoundingClientRect().top + window.scrollY - 16;
      if (window.scrollY > top) window.scrollTo(0, top);
    });
  };

  const n: Partial<Record<ProjectTab, number>> = ready ? { artifacts: ready.artifacts.length, sessions: ready.sessions.length } : {};
  const filter = (route.tab === 'artifacts' || route.tab === 'sessions') && ready
    ? <AgentToggles agents={here} show={show} setShow={setShow}
        tip={agents.length > 2 ? (a) => `${agentName(a)} · ${fmtN(ready.by_agent[a]?.sessions ?? 0)}` : undefined} />
    : null;
  const chip = route.tab === 'artifacts' && chosen ? (
    <span className="chip" title={chosen.path || p.name} data-testid="folder-chip">
      <span>{chosen.path || p.name}</span>
      <button type="button" aria-label={t('project.showAll')} onClick={() => choose(null)}>
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true"><path d="M7 7l10 10M17 7 7 17" /></svg>
      </button>
    </span>
  ) : null;

  const onSaved = useCallback((save: FileSave) => {
    if (!save.undoId) { toast({ body: t('project.toast.saved') }); return; }
    toast({
      body: t('project.toast.saved'),
      undo: () => void undoSave(save).then((r) => toast({ body: t(r.ok ? 'project.toast.undone' : 'project.toast.cantUndo') })),
    });
  }, [toast, t]);

  const waiting = (
    <div className="blank" data-testid="tab-scanning">
      <div className="waiting"><Loader2 size={16} aria-hidden="true" /></div><span>{t('shell.scanning')}</span>
    </div>
  );

  let mid;
  if (route.tab === 'files') {
    mid = (
      <div className="pfiles" data-testid="project-files">
        <ProjectFiles projectId={p.id} initialPath={route.pick ?? undefined} onSaved={onSaved} />
      </div>
    );
  } else if (!ready || scanning) {
    mid = waiting;
  } else if (route.tab === 'artifacts') {
    mid = <ArtifactsTab projectId={p.id} artifacts={ready.artifacts} agents={here} show={show} chosen={chosen} home={home} now={now}
      initialN={entry().artN as number | undefined} />;
  } else {
    mid = <SessionsTab projectId={p.id} sessions={ready.sessions} show={show} now={now} initialN={entry().sesN as number | undefined} />;
  }

  return (
    <div data-testid="project-page">
      <section className="hero">
        <div className="stage" data-view={view}>
          <ProjectPicture view={view} data={data} chosen={chosen} onChoose={choose} />
          <ViewSwitch />
        </div>
        <Facts data={data} memory={memory} agents={agents} here={here} home={home} />
      </section>
      <MemoryRows projectId={p.id} projectName={p.name} memory={memory} now={now} />
      <div className="tabs" ref={tabsRef} data-testid="project-tabs">
        <span className="tabl" role="tablist" aria-label={p.name}>
          {TABS.map(([k, label]) => (
            <button key={k} type="button" role="tab" aria-selected={route.tab === k} data-tab={k} onClick={() => toTab(k)}>
              {t(label)}{n[k] != null && <span className="n">{fmtN(n[k]!)}</span>}
            </button>
          ))}
        </span>
        {(chip || filter) && <span className="tabr">{chip}{filter}</span>}
      </div>
      <section className="mid" data-testid="project-tab" data-tab={route.tab}>{mid}</section>
    </div>
  );
}

// ---------------------------------------------------------------- the top's facts

function Facts({ data, memory, agents, here, home }: { data: ProjectResponse; memory: Memory; agents: string[]; here: string[]; home: string }) {
  const t = useText();
  const toast = useToast();
  const p = data.project;
  const ready = isReady(data) ? data : null;
  const files = memory.files;
  const learn = files.filter((f) => f.key === 'decisions' || f.key === 'lessons').reduce((s, f) => s + f.entries.length, 0);
  const tokens = ready ? ready.sessions.reduce((s, x) => s + (x.tokens ?? 0), 0) : 0;
  const ss = (k: number) => t(k === 1 ? 'project.sessions.one' : 'project.sessions.other');
  const total = ready ? ready.sessions.length : 0;

  // Record: the project's switch (no undo: switching back is the undo).
  const [record, setRecord] = useState<boolean | null>(null);
  useEffect(() => {
    let live = true;
    client.settings(p.id).then((s) => { if (live) setRecord(s.record); }).catch(() => { /* stays as it is */ });
    return () => { live = false; };
  }, [p.id]);
  const flip = async () => {
    if (record == null) return;
    const want = !record;
    setRecord(want);
    try { setRecord((await client.saveSettings(p.id, { record: want })).record); }
    catch (err) {
      setRecord(!want);
      toast({ body: t('project.toast.failed', { detail: err instanceof client.ApiError ? err.detail : String(err) }) });
    }
  };

  // Start: each agent that can be started; past four, the three this project uses most and the rest behind ···.
  const startable = startableOf(agents, p.agents_info);
  const used = startable.slice().sort((x, y) => (ready?.by_agent[y]?.sessions ?? 0) - (ready?.by_agent[x]?.sessions ?? 0)).slice(0, 3);
  const inline = startable.length <= 4 ? startable : startable.filter((a) => used.includes(a));
  const rest = startable.filter((a) => !inline.includes(a));
  const [more, setMore] = useState(false);
  const [asking, setAsking] = useState<string | null>(null);
  const closeBox = useCallback(() => setAsking(null), []);
  // the "…" closes as Continue in's does (session/ContinueIn.tsx): Escape, or a press outside it; with a start box open
  // in it, Escape closes the box first
  const moreWrap = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!more) return;
    const away = (e: Event) => { if (!moreWrap.current?.contains(e.target as Node)) setMore(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape' && !asking) setMore(false); };
    document.addEventListener('pointerdown', away);
    document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', esc); };
  }, [more, asking]);
  const started =(a: string) => (r: StartAnswer | null, error?: string) => {
    setAsking(null);
    setMore(false);
    if (!r) { toast({ body: error ?? '' }); return; }
    toast({ body: <><Mark a={a} sm tt={false} /><span>{t('project.terminal')}</span>{r.folder && <code>{shortPath(r.folder, home)}</code>}{r.argv && <code>{shownCommand(r.argv)}</code>}</> });
  };
  const btn = (a: string) => (
    <span key={a} className="sbat">
      <button type="button" data-start={a} data-tt={agentName(a)} aria-label={t('project.startWith', { agent: agentName(a) })}
        aria-expanded={asking === a} onClick={() => setAsking(asking === a ? null : a)}><Mark a={a} tt={false} /></button>
      {asking === a && <StartBox project={p.id} agent={a} onClose={closeBox} onDone={started(a)} />}
    </span>
  );

  return (
    <div className="facts pfacts">
      <h1 data-testid="page-title" title={p.name}>{p.name}</h1>
      <div className="path" title={p.workspace} data-testid="project-path"><span>{shortPath(p.workspace, home)}</span></div>
      {ready
        ? <div className="big" data-testid="project-tokens">{fmtTok(tokens)}</div>
        : <div className="big wait" data-testid="project-tokens-wait"><Loader2 size={22} aria-hidden="true" /></div>}
      <div className="big-label">{t('front.tokens')}<Hint tip={t('front.tokens.hint')} side="left" /></div>
      <div className="trio" data-testid="page-counts">
        {ready && (here.length <= 3
          ? here.map((a) => {
            const k = ready.by_agent[a]?.sessions ?? 0;
            return <div key={a} data-testid="sessions-of" data-a={a}><b>{fmtN(k)}</b><span><Mark a={a} sm />{ss(k)}</span></div>;
          })
          : (
            <div><b>{fmtN(total)}</b><span><span className="grp">{here.map((a) => (
              <Mark key={a} a={a} sm tt={`${agentName(a)} · ${fmtN(ready.by_agent[a]?.sessions ?? 0)}`} />))}</span>{ss(total)}</span></div>
          ))}
        <div data-testid="learnings"><b>{fmtN(learn)}</b><span>{t(learn === 1 ? 'project.learnings.one' : 'project.learnings.other')}</span></div>
        <div data-tt={t('project.loads.tt')} data-testid="loads"><b className="ap">≈ {fmtN(memory.loads)}</b><span>{t('project.loads')}</span></div>
      </div>
      <div className="pp-acts">
        {startable.length > 0 && (
          <div className="start" data-testid="start"><span>{t('project.start')}</span>
            {inline.map(btn)}
            {rest.length > 0 && (
              <span className="agmore" ref={moreWrap}>
                <button type="button" aria-label={t('project.moreAgents')} aria-expanded={more} aria-haspopup="true" onClick={() => setMore(!more)}><Dots /></button>
                <span className="agpop" hidden={!more}>{rest.map(btn)}</span>
              </span>
            )}
          </div>
        )}
        <span className="record">{t('project.record')}<Hint tip={t('project.record.hint')} />
          <button type="button" className="switch" role="switch" aria-checked={record ?? true} aria-label={t('project.record')}
            disabled={record == null} data-testid="record" onClick={() => void flip()} />
        </span>
      </div>
    </div>
  );
}
