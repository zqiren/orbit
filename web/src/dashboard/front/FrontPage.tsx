// SPDX-License-Identifier: GPL-3.0-or-later
//
// The dashboard's front page (prototypes/dashboard/concepts/orbit-switch):
// every project a sphere in orbit around the user; beside it the tokens with
// the split by agent, the first date and the counts; under it the last three
// sessions with their newest files (Latest.tsx; the "since the last visit"
// line stays behind SHOW_LATEST), then the four lenses. Everything named opens: a
// sphere, a speck of dust and a project row open the project, a session row
// its session, an artifact row its file, the centre "You". The picture is
// the Orbit or, by the switch at its top right, the Tree (the pictures
// builder's slot, ../pictures/FrontTree.tsx).
//
// The page shows at once; the picture fills in when the data arrives
// (shared/frontData.tsx), growing to its size while the numbers count up,
// the first time in a window only, and only in Orbit. While the first read
// runs, the server sends the page as far as it is read: the picture is built
// from it as it comes (Orbit: orbit.ts ``setLive``; Tree: FrontTree ``live``)
// and the numbers climb toward it, eased, never down; when the complete data
// arrives the same easing carries them to it and the intro does not play.
// The lists under the picture wait for the complete data. Coming back (Back,
// the Orbit mark) finds the lens, the rows shown, the scroll and the
// search as they were. Changing the lens replaces the history entry, so
// Back leaves the page.
//
// Review hooks, as the prototype's: ?intro=0 (no intro), ?frame=0.5 (the
// intro frozen there), ?motion=0 (no orbiting), ?hover=<project name>|you,
// ?focus=<agent>, ?q=<text> (the search open); the lens is in the address.

import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { FolderPlus, Loader2 } from 'lucide-react';
import { useLocale } from '@vendor/i18n/LocaleContext';
import { AGENT_INFO } from '../../shared/agents';
import { Mark, markHtml, OrbitIcon } from '../../shared/bits';
import { FrontCtx, useFrontData, useFrontModel, wantFrontFiles } from '../../shared/frontData';
import { agoLong, fmtDay, fmtIsoDate, fmtN, fmtTok, toTime } from '../../shared/format';
import { navigate } from '../../shared/navigate';
import { inSlotOrder } from '../../shared/agents';
import { orbitProjectOf } from '../../shared/sphere';
import type { FrontReady } from '../../shared/types';
import QuickTips from '../../shared/QuickTips';
import {
  currentRoute, entry, front as frontRoute, open, projectAt, remember, replace, setHereLabel, useRestoreScroll,
  useRoute, youAt, type FrontRoute, type Lens,
} from '../../shared/router';
import TopBar from '../../shared/TopBar';
import { useText } from '../../shared/useText';
import ViewSwitch from '../../shared/ViewSwitch';
import FrontTree from '../pictures/FrontTree';
import Latest from './Latest';
import Lenses, { LENS_N, type LensState } from './Lenses';
import { ease, Orbit, type OrbitProject } from './orbit';
import '../../shared/dashboard.css';

const DUR = 2400;
// Under the portrait: the last three sessions (Latest). false brings back the "since your last visit" line.
const SHOW_LATEST = true;
// The numbers' easing toward what is read (seconds to cover most of the way).
const COUNT_TAU = 0.4;
// …and the last move to the complete figures, ms.
const SETTLE_MS = 900;
// The intro plays once in a window, and only when the window opened on this page.
const OPENED_HERE = currentRoute().page === 'front';
let introPlayed = false;

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));
const sumOf = (o: Record<string, number> | null | undefined) => Object.values(o ?? {}).reduce((s, x) => s + x, 0);
const plural = (n: number) => (n === 1 ? 'one' : 'other');

export default function FrontPage() {
  const t = useText();
  const { route: anyRoute, view } = useRoute();
  const route = (anyRoute.page === 'front' ? anyRoute : frontRoute()) as FrontRoute;
  const params = useMemo(() => {
    const Q = new URLSearchParams(location.search);
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const frame = Q.has('frame') ? Math.max(0, Math.min(1, parseFloat(Q.get('frame') || '0') || 0)) : null;
    const intro = frame === null && Q.get('intro') !== '0' && !reduced && OPENED_HERE && !introPlayed && view === 'orbit';
    introPlayed = true;
    return { frame, reduced, intro, motion: !reduced && Q.get('motion') !== '0', hover: Q.get('hover'), focus: Q.get('focus') };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const { data, failed, retry, partial, read } = useFrontData({ fresh: true });
  const front = useFrontModel(data);
  const { locale: uiLocale } = useLocale();
  // the picture was built live, from the first read as it ran (no intro then)
  const liveSeen = useRef(false);
  const live = !data && !!partial;
  if (live) liveSeen.current = true;
  // what the facts show: the complete data, or the page as far as it is read
  const shownData: FrontReady | null = data ?? (partial ? ({ ...partial, status: 'ready' } as FrontReady) : null);
  // the Tree draws the files: asked for from the very first answer when it is the picture
  wantFrontFiles(view === 'tree');
  const locale = front?.locale ?? uiLocale;
  const [wait, setWait] = useState(params.intro);       // what sits below the picture, until the intro is far enough along
  const [more, setMore] = useState(() => ({ n: entry().front?.n ?? LENS_N, all: !!entry().front?.all }));

  const rootRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const hintRef = useRef<HTMLSpanElement>(null);
  const factsRef = useRef<HTMLDivElement>(null);
  const sectionRef = useRef<HTMLElement>(null);
  const orbitRef = useRef<Orbit | null>(null);
  const tipHtml = useRef<(p: OrbitProject | null) => string>(() => '');
  const openKey = useRef<(key: string | null) => void>(() => {});
  const introRan = useRef(false);

  useEffect(() => { document.title = 'Orbit'; setHereLabel('Orbit'); }, []);

  // -- the lens: in the address; how many rows: in this history entry ----------------
  const show = useMemo(() => {
    const ag = front?.agents ?? data?.agents ?? [];
    return Object.fromEntries(ag.map((a) => [a, !route.agents.length || route.agents.includes(a)]));
  }, [front, data, route.agents]);
  const st: LensState = { lens: route.lens, show, n: more.n, all: more.all };

  const setLens = useCallback((patch: Partial<LensState>, scroll = false) => {
    const lens = patch.lens ?? route.lens;
    const nextShow = patch.show ?? show;
    const ag = Object.keys(nextShow);
    const on = ag.filter((a) => nextShow[a]);
    const next = frontRoute(lens, on.length === ag.length ? [] : on);
    const m = { n: patch.n ?? (patch.lens && patch.lens !== route.lens ? LENS_N : more.n), all: patch.all ?? more.all };
    setMore(m);
    // the lens is the page's state, not a step: Back leaves the page (the address keeps the lens for coming back)
    replace(next, { ...entry(), front: m });
    if (scroll) requestAnimationFrame(() => sectionRef.current?.scrollIntoView({ behavior: params.reduced ? 'auto' : 'smooth', block: 'start' }));
  }, [route.lens, show, more, params.reduced]);

  // Back or Forward to another entry of this page: its own rows shown.
  useEffect(() => { setMore({ n: entry().front?.n ?? LENS_N, all: !!entry().front?.all }); }, [anyRoute]);

  // "Show all" from another page's search: the lens, scrolled to.
  useEffect(() => {
    if (!data || !entry().front?.scroll) return;
    remember({ front: { ...entry().front, scroll: false } });
    requestAnimationFrame(() => sectionRef.current?.scrollIntoView({ block: 'start' }));
  }, [data]);

  useRestoreScroll(!!data);

  // -- the sphere's tooltip, and what a click opens ----------------------------------
  tipHtml.current = (p: OrbitProject | null) => {
    if (!front) return '';
    if (!p) return `<div class="d">${esc(t('front.tip.you'))}</div>`;
    const fp = front.data.projects.find((x) => x.key === p.key);
    const since = front.data.since;
    const who = front.agents.filter((a) => p.tok[a]);
    const last = toTime(fp?.last_at);
    let h = `<div class="d">${esc(p.name)}</div>`;
    if (p.tokT) {
      h += `<div class="r"><span>${esc(t('front.tokensN', { n: fmtTok(p.tokT, locale) }))}</span>`
        + (p.tokNewT && since ? `<span>${esc(t('front.tip.since', { n: fmtTok(p.tokNewT, locale), date: fmtIsoDate(since.date, front.now, locale) }))}</span>` : '')
        + '</div>';
      h += `<div class="r">${who.map((a) => `<span>${markHtml(a)}${fmtTok(p.tok[a], locale)}</span>`).join('')}</div>`;
    }
    if (!Number.isNaN(last)) h += `<div class="r mut"><span>${esc(agoLong(last, front.now, locale))}</span></div>`;
    return h;
  };
  openKey.current = (key: string | null) => {
    if (key === null) { open(youAt()); return; }
    const p = front?.data.projects.find((x) => x.key === key);
    if (p) open(projectAt(p.id));
  };

  // -- the picture -----------------------------------------------------------
  useEffect(() => {
    const orbit = new Orbit({
      root: rootRef.current!, stage: stageRef.current!, canvas: canvasRef.current!, tip: tipRef.current!,
      hint: hintRef.current!, motion: params.motion, frame: params.frame, tipHtml: (p) => tipHtml.current(p),
      onOpen: (key) => openKey.current(key),
    });
    orbit.centreShown = true;   // the centre is there before the data
    orbit.build(); orbit.draw();
    orbitRef.current = orbit;
    // For the stills script (tools/page_shots.mjs, clickSphere): where each sphere, speck and the centre are now.
    Object.assign(canvasRef.current!, { __spheres: () => [
      ...orbit.bodies.map((b) => ({ name: b.p.name, x: b.x, y: b.y })),
      ...orbit.dust.map((d) => ({ name: d.p.name, x: d.x, y: d.y, dust: true })),
      { name: 'you', x: orbit.cx, y: orbit.cy },
    ] });
    return () => { orbit.dispose(); orbitRef.current = null; };
  }, [params]);

  // Orbit or Tree: the Orbit rests while the Tree is shown.
  useEffect(() => {
    const orbit = orbitRef.current; if (!orbit) return;
    orbit.paused = view === 'tree';
    if (view === 'tree') { orbit.hoverOut(); setWait(false); return; }
    if (orbit.projects) { orbit.progress = Math.max(orbit.progress, params.frame === null ? 1 : orbit.progress); orbit.build(); orbit.draw(); orbit.run(); }
  }, [view, params.frame]);

  const localeRef = useRef(locale);
  localeRef.current = locale;
  const frontRef = useRef(front);
  frontRef.current = front;
  const setCounters = useCallback((p: number) => {
    factsRef.current?.querySelectorAll<HTMLElement>('[data-count]').forEach((el) => {
      const v = Math.round(+(el.dataset.count || 0) * p);
      el.textContent = el.dataset.fmt === 'tok' ? fmtTok(v, localeRef.current) : fmtN(v);
    });
  }, []);

  // Live: each number climbs toward what is read, eased, never down; then to the complete figure, and stops there.
  const counted = useRef(new Map<string, number>());
  const countRaf = useRef(0);
  const fmtCount = (el: HTMLElement, v: number) => (el.dataset.fmt === 'tok' ? fmtTok(v, localeRef.current) : fmtN(v));
  const easeCounters = useCallback((settle = false) => {
    // live: each number follows what is read; settling: one short move to the complete figure, then exactly it
    const from = new Map(counted.current), t0 = performance.now();
    cancelAnimationFrame(countRaf.current);
    let last = 0;
    const step = (now: number) => {
      const dt = last ? Math.min(0.1, (now - last) / 1000) : 0.016; last = now;
      const k = 1 - Math.exp(-dt / COUNT_TAU), f = Math.min(1, (now - t0) / SETTLE_MS), e = 1 - Math.pow(1 - f, 3);
      let moving = false;
      factsRef.current?.querySelectorAll<HTMLElement>('[data-count]').forEach((el) => {
        const key = el.dataset.key || '', want = +(el.dataset.count || 0), cur = counted.current.get(key) ?? 0;
        let v: number;
        if (settle) { const a = Math.min(want, from.get(key) ?? 0); v = f >= 1 ? want : a + (want - a) * e; }
        else { v = want > cur ? cur + (want - cur) * k : cur; if (want - v < Math.max(1, want * 2e-4)) v = want; }
        if (v !== want) moving = true;
        counted.current.set(key, v);
        el.textContent = fmtCount(el, Math.round(v));
      });
      countRaf.current = moving ? requestAnimationFrame(step) : 0;
    };
    countRaf.current = requestAnimationFrame(step);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => () => cancelAnimationFrame(countRaf.current), []);
  /** a number as it stands now while it climbs (the complete figure otherwise) */
  const now0 = (key: string, want: number) => (liveSeen.current ? Math.round(Math.min(want, counted.current.get(key) ?? 0)) : want);

  // The first read as far as it has read: the picture grows from it, the numbers climb.
  useEffect(() => {
    const orbit = orbitRef.current;
    if (!orbit || !partial || data) return;
    // a project appears once its first session is read
    const seen = partial.projects.filter((p) => sumOf(p.sessions) > 0);
    // nearness to the centre is how recent a project is, measured while reading from the newest session read so far
    // (oldest sessions are read first): the picture keeps its spread and drifts to today's as the read comes up to now
    const lasts = seen.map((p) => toTime(p.last_at)).filter(Number.isFinite);
    const at = Math.min(toTime(partial.now) || Date.now(), lasts.length ? Math.max(...lasts) : Infinity);
    const projects = seen.map((p) => orbitProjectOf(p, Number.isFinite(at) ? at : Date.now()));
    // sizes against the largest project's tokens as they will be: what is counted, over the share of tokens read,
    // with room to spare early (an early guess too small would leave a sphere bigger than it ends)
    const top = Math.max(0, ...projects.map((p) => p.tokT)), t = Math.min(1, read?.t ?? 0);
    const scale = t > 0 ? Math.max(top, top / Math.max(t, 0.01) * (1 + 0.5 * (1 - t))) * 1.04 : 0;
    introRan.current = true;
    orbit.setLive(projects, inSlotOrder(partial.agents), scale);
    if (!(view === 'tree')) orbit.draw();
    setWait(false);
    easeCounters();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [partial]);

  // The data arrived: the picture grows to its size while the numbers count up (the first time only).
  useEffect(() => {
    const orbit = orbitRef.current, f = frontRef.current;
    if (!data || !orbit || !f) return;
    orbit.setData([...f.orbitOf.values()], f.agents);
    const after = () => {
      if (params.hover) orbit.hoverName(params.hover);
      if (params.focus) orbit.setFocus(params.focus);
    };
    if (liveSeen.current) {
      // built live: the same picture eased to the complete data, the numbers carried to theirs; no intro
      orbit.endLive(); orbit.setData([...f.orbitOf.values()], f.agents);
      orbit.progress = 1; orbit.draw(); orbit.run(); setWait(false); easeCounters(true); after();
      return;
    }
    if (params.frame !== null) {
      orbit.progress = ease(params.frame); setCounters(orbit.progress); orbit.draw(); setWait(true);
      return;
    }
    if (!params.intro || introRan.current) {
      orbit.progress = 1; setCounters(1); orbit.draw(); orbit.run(); setWait(false); after(); return;
    }
    introRan.current = true;
    orbit.progress = 0; setCounters(0); setWait(true);
    const t0 = performance.now();
    let done = false, raf = 0;
    const settle = () => {
      if (done) return; done = true; cancelAnimationFrame(raf);
      orbit.progress = 1; setCounters(1); orbit.draw(); setWait(false); orbit.run(); after();
    };
    const step = (now: number) => {
      const x = (now - t0) / DUR; orbit.progress = ease(Math.min(1, x));
      setCounters(orbit.progress); orbit.draw();
      if (x > 0.7) setWait(false);
      if (x < 1 && !done) raf = requestAnimationFrame(step); else settle();
    };
    raf = requestAnimationFrame(step);
    const timer = setTimeout(settle, DUR + 600);   // if frames stall (hidden window), land on the settled state
    return () => { clearTimeout(timer); settle(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, params, setCounters]);

  // The language changed: the counters show the settled numbers in it.
  useEffect(() => {
    if (!orbitRef.current || orbitRef.current.progress < 1) return;
    if (liveSeen.current) factsRef.current?.querySelectorAll<HTMLElement>('[data-count]').forEach((el) => {
      el.textContent = fmtCount(el, Math.round(counted.current.get(el.dataset.key || '') ?? +(el.dataset.count || 0)));
    });
    else setCounters(1);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [locale, setCounters]);

  // -- theme ---------------------------------------------------------------------
  useEffect(() => { orbitRef.current?.recolour(); }, [front?.theme]);

  const openSetup = () => navigate('/setup');

  // -- render ---------------------------------------------------------------------
  const totals = shownData?.totals;
  const tokAll = sumOf(totals?.tokens);
  const sesAll = sumOf(totals?.sessions);
  const learn = (totals?.decisions ?? 0) + (totals?.lessons ?? 0);
  const since = data?.since ?? null;
  const sinceTok = sumOf(since?.tokens);
  const sinceAny = !!since && (sinceTok > 0 || since.sessions > 0 || since.learnings > 0 || since.projects > 0);
  const now = front?.now ?? (partial ? toTime(partial.now) || Date.now() : Date.now());
  const sinceDate = since ? fmtIsoDate(since.date, now, locale) : '';
  const agents = front?.agents ?? (shownData ? inSlotOrder(shownData.agents) : []);
  // the agents with a token figure (an agent with no token reader has none, never zero)
  const tokAgents = totals ? agents.filter((a) => (totals.tokens[a] ?? 0) > 0) : [];

  return (
    <FrontCtx.Provider value={front}>
      <div className="of" ref={rootRef} data-testid="front">
        <div className="page">
          <TopBar home onShowAll={(lens: Lens, sh) => setLens({ lens, show: sh, n: LENS_N }, true)}
            acts={<button type="button" className="ib" onClick={openSetup} data-tt={t('importProjects.entry')} aria-label={t('importProjects.entry')}
              data-testid="front-import"><FolderPlus size={16} strokeWidth={1.7} /></button>} />

          <section className="hero">
            <div className="stage" ref={stageRef} data-view={view} data-testid="front-stage">
              <canvas className="disc" ref={canvasRef} role="img" aria-label={t('front.disc.label')} data-testid="front-disc" />
              <div className="tip" ref={tipRef} />
              <span className="hint up disc-hint" ref={hintRef} tabIndex={0} hidden
                data-tip={since ? t('front.disc.hint', { date: sinceDate }) : t('front.disc.hintNoSince')}>?</span>
              <div className="frame tree">
                {view === 'tree' && shownData && <FrontTree data={shownData} live={live || (liveSeen.current && !data)} onProject={(id) => open(projectAt(id))} />}
              </div>
              <ViewSwitch />
            </div>
            <div className="facts" ref={factsRef} data-testid="facts"
              onMouseOver={(e) => { const el = (e.target as Element).closest('[data-focus]') as HTMLElement | null; orbitRef.current?.setFocus(el?.dataset.focus ?? null); }}
              onMouseLeave={() => orbitRef.current?.setFocus(null)}>
              {failed ? (
                <div className="waiting" role="alert">{t('plugin.loadFailed')}&nbsp;
                  <button type="button" style={{ textDecoration: 'underline' }} onClick={retry}>{t('importProjects.retry')}</button></div>
              ) : !shownData ? (
                <div className="waiting" data-testid="front-loading"><Loader2 size={16} aria-hidden="true" /></div>
              ) : shownData.projects.length > 0 && (
                <>
                  <div className="first">{shownData.first_at ? t('front.since', { date: fmtDay(toTime(shownData.first_at), now, locale, true) }) : live ? '\u00a0' : ''}</div>
                  {(tokAll > 0 || live) && (
                    // while the read runs the figure keeps its place before its first token is counted
                    <div style={tokAll > 0 ? undefined : { visibility: 'hidden' }}>
                      <div className="big" data-count={tokAll} data-key="tok" data-fmt="tok" data-testid="tokens-total">{fmtTok(now0('tok', tokAll), locale)}</div>
                      <div className="big-label">{t('front.tokens')}<span className="hint left" tabIndex={0} data-tip={t('front.tokens.hint')}>?</span></div>
                      <div className={`split${tokAgents.length > 2 ? ' many' : ''}`}>
                        {tokAgents.map((a) => (
                          <span key={a} data-focus={a} style={tokAgents.length > 2 ? { '--sw': `var(${AGENT_INFO[a]?.paint ?? '--other'})` } as CSSProperties : undefined}>
                            <Mark a={a} tt={false} />
                            <span data-count={totals!.tokens[a]} data-key={'tok:' + a} data-fmt="tok" data-tt={fmtN(totals!.tokens[a])}>{fmtTok(now0('tok:' + a, totals!.tokens[a]), locale)}</span></span>
                        ))}
                      </div>
                    </div>
                  )}
                  <div className="trio" style={{ '--n': (sesAll > 0 || live ? 1 : 0) + (learn > 0 ? 1 : 0) + 1 } as CSSProperties}>
                    {(sesAll > 0 || live) && (
                      <div data-tolens="sessions" onClick={() => !live && setLens({ lens: 'sessions', n: LENS_N }, true)}
                        style={sesAll > 0 ? undefined : { visibility: 'hidden' }}>
                        <b data-count={sesAll} data-key="ses">{fmtN(now0('ses', sesAll))}</b><span>{t(sesAll === 1 ? 'front.sessions.one' : 'front.sessions')}</span></div>
                    )}
                    {learn > 0 && (
                      <div><b data-count={learn} data-key="learn">{fmtN(now0('learn', learn))}</b><span>{t(learn === 1 ? 'front.learnings.one' : 'front.learnings')}
                        <span className="hint" tabIndex={0} data-tip={t('front.learnings.hint', { d: totals!.decisions, l: totals!.lessons })}>?</span></span></div>
                    )}
                    <div data-tolens="projects" onClick={() => !live && setLens({ lens: 'projects' }, true)}>
                      <b data-count={totals!.projects} data-key="proj">{fmtN(now0('proj', totals!.projects))}</b><span>{t(totals!.projects === 1 ? 'front.projects.one' : 'front.projects')}</span></div>
                  </div>
                </>
              )}
            </div>
          </section>

          <div className="below" data-wait={wait && !!data ? 'true' : 'false'} style={!data ? { visibility: 'hidden' } : undefined}>
            {SHOW_LATEST && front && <Latest rows={data?.latest ?? []} />}
            {!SHOW_LATEST && sinceAny && since && (
              <div className="since" data-testid="since">
                <span className="lbl"><OrbitIcon />{t('front.since', { date: sinceDate })}</span>
                {sinceTok > 0 && (
                  <span className="tok">{t('front.since.tokens', { n: fmtTok(sinceTok, locale) })}
                    <em>{agents.filter((a) => (since.tokens[a] ?? 0) > 0).map((a) => (
                      <i key={a} style={{ fontStyle: 'normal', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                        <Mark a={a} sm />{fmtTok(since.tokens[a], locale)}</i>
                    ))}</em></span>
                )}
                {since.sessions > 0 && <span>{t('front.since.sessions', { n: fmtN(since.sessions) })}</span>}
                {since.learnings > 0 && <span>{t('front.since.learnings', { n: fmtN(since.learnings) })}</span>}
                {since.projects > 0 && <span>{t(`front.since.projects.${plural(since.projects)}`, { n: since.projects })}</span>}
              </div>
            )}
            <section className="section" ref={sectionRef} id="projects">
              {front && <Lenses st={st} set={(p) => setLens(p)} onImport={openSetup} />}
            </section>
          </div>
        </div>
        <QuickTips />
      </div>
    </FrontCtx.Provider>
  );
}
