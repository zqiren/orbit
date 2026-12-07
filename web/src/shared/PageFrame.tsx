// SPDX-License-Identifier: GPL-3.0-or-later
//
// The frame of every page below the front page: the `.of` root, the page
// column, the top bar, the quick tooltips, and the states every page has,
// handled once: loading, "still reading your sessions" (the server's
// `status: "scanning"`, polled as the front page polls), not found (a 404,
// or what `notFound` says) and any other error with Retry. A page writes
// only its body:
//
//   <PageFrame load={() => client.session(id, ref)} deps={[id, ref]} project={id}
//     title={(d) => d.session.title} here={(d) => d.session.title}>
//     {(d, { reload }) => <MyBody data={d} />}
//   </PageFrame>
//
// Back and Forward restore the page's scroll once its data is drawn.

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import { ApiError } from './client';
import { Ic } from './bits';
import { FrontProvider, useFrontMaybe } from './frontData';
import QuickTips from './QuickTips';
import { entry, goBack, open, projectAt, setHereLabel, useRestoreScroll, type Route } from './router';
import Search, { FROM_SEARCH } from './Search';
import TopBar from './TopBar';
import { useText } from './useText';
import './dashboard.css';

const POLL_MS = 1000;
const POLL_MAX_MS = 300000;

export type Load<T> =
  | { kind: 'loading' }
  | { kind: 'scanning'; data: T }
  | { kind: 'ready'; data: T }
  | { kind: 'notFound'; detail: string }
  | { kind: 'error'; detail: string };

const scanningOf = (d: unknown) => !!d && typeof d === 'object' && (d as { status?: unknown }).status === 'scanning';

/**
 * Fetch with the frame's rules: polled while the answer is `status:
 * "scanning"` (up to five minutes), a 404 as not found. `reload` fetches
 * again without showing the loading state.
 */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]): [Load<T>, () => void] {
  const [st, setSt] = useState<Load<T>>({ kind: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const started = Date.now();
    const tick = async () => {
      try {
        const data = await loadRef.current();
        if (cancelled) return;
        if (!scanningOf(data)) { setSt({ kind: 'ready', data }); return; }
        setSt({ kind: 'scanning', data });
        if (Date.now() - started < POLL_MAX_MS) timer = setTimeout(() => { void tick(); }, POLL_MS);
        else setSt({ kind: 'error', detail: 'scanning' });
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) setSt({ kind: 'notFound', detail: err.detail });
        else setSt({ kind: 'error', detail: err instanceof Error ? err.message : String(err) });
      }
    };
    void tick();
    return () => { cancelled = true; if (timer) clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, attempt]);
  const reload = useCallback(() => setAttempt((a) => a + 1), []);
  return [st, reload];
}

export interface PageFrameProps<T> {
  /** The page's data, through shared/client.ts. Called again on Retry and while scanning. */
  load: () => Promise<T>;
  /** Fetch again when these change. */
  deps: unknown[];
  /** A page inside a project: its id (the search keeps to it, as a chip). */
  project?: string | null;
  /** The project tabs' column (1200 px, as the front page's); otherwise 1040. */
  wide?: boolean;
  /** The window's title, "<title> · Orbit". */
  title?: (data: T) => string;
  /** What this page is called, for the crumb of the next page opened from it. */
  here?: (data: T) => string;
  /** Show the body with the partial answer while the server is still scanning (the project page's memory). */
  whileScanning?: boolean;
  /** An answer that means "not found" though it is not a 404 (a file that is neither on disk nor an artifact). */
  notFound?: (data: T) => boolean;
  /** The page draws its own one header (the file page): no top bar; the search stays, out of sight until `/` or
   *  ⌘K opens it over the page's header. The frame's own states (loading, not found) keep the top bar. */
  ownHeader?: boolean;
  /** The body. `scanning`: the answer is partial and is being polled. */
  children: (data: T, ctx: { reload: () => void; scanning: boolean }) => ReactNode;
}

export default function PageFrame<T>(props: PageFrameProps<T>) {
  return (
    <FrontProvider>
      <Frame {...props} />
    </FrontProvider>
  );
}

function Frame<T>({ load, deps, project, wide, title, here, whileScanning, notFound, ownHeader, children }: PageFrameProps<T>) {
  const t = useText();
  const f = useFrontMaybe();
  const [st, reload] = useLoad(load, deps);
  const data = st.kind === 'ready' || st.kind === 'scanning' ? st.data : null;
  const missing = st.kind === 'notFound' || (!!data && st.kind === 'ready' && !!notFound?.(data));
  const showBody = !!data && !missing && (st.kind === 'ready' || whileScanning);

  useRestoreScroll(st.kind !== 'loading' && st.kind !== 'scanning');

  const name = title && data && !missing ? title(data) : '';
  useEffect(() => { document.title = name ? `${name} · Orbit` : 'Orbit'; }, [name]);
  const label = here && data && !missing ? here(data) : '';
  useEffect(() => { setHereLabel(label); }, [label]);

  const scopeName = project ? f?.projects.get(project)?.name ?? null : null;
  const scope = project && scopeName ? { id: project, name: scopeName } : null;

  let body: ReactNode;
  if (showBody) body = children(data as T, { reload, scanning: st.kind === 'scanning' });
  else if (missing) {
    body = <div className="blank" data-testid="page-not-found"><Ic n="lessons" s={22} w={1.4} /><span>{t('shell.notFound')}</span></div>;
  } else if (st.kind === 'error') {
    body = (
      <div className="blank" role="alert" data-testid="page-error"><span>{t('shell.failed')}</span>
        <button type="button" className="retry" onClick={reload}>{t('shell.retry')}</button></div>
    );
  } else if (st.kind === 'scanning') {
    body = (
      <div className="blank" data-testid="page-scanning">
        <div className="waiting"><Loader2 size={16} aria-hidden="true" /></div><span>{t('shell.scanning')}</span></div>
    );
  } else {
    body = <div className="blank" data-testid="page-loading"><div className="waiting"><Loader2 size={16} aria-hidden="true" /></div></div>;
  }

  return (
    <div className="of" data-testid="page">
      <div className="pp" data-wide={wide ? 'true' : 'false'} data-own={ownHeader && showBody ? 'true' : undefined}>
        {ownHeader && showBody ? <div className="qq"><Search scope={scope} quiet /></div> : <TopBar scope={scope} />}
        {body}
      </div>
      <QuickTips />
    </div>
  );
}

/**
 * The way back from a file or a session (the prototype's crumb): where the
 * user came from, and the project. Opened directly, "back" is `fallback`
 * (the tab the page sits under), named `fallbackLabel`. Back to the
 * project's own page (`from` is its name): the name once.
 */
export function Crumb({ project, fallback, fallbackLabel }: { project: { id: string; name: string }; fallback: Route; fallbackLabel: string }) {
  const t = useText();
  const st = entry();
  const inside = !st.from || st.fromP === project.id;
  const raw = st.from || fallbackLabel;
  const from = raw === FROM_SEARCH ? t('shell.from.search') : raw;
  const proj = (
    <button type="button" className="cr" title={project.name} onClick={() => open(projectAt(project.id))}>{project.name}</button>
  );
  const back = <button type="button" className="cr" title={from} onClick={() => goBack(fallback)}>{from}</button>;
  const sl = <span className="sl">/</span>;
  return (
    <nav className="crumb" aria-label={t('shell.back')}>
      <button type="button" className="ib" aria-label={t('shell.backTo', { to: from })} data-tt={t('shell.back')}
        onClick={() => goBack(fallback)} data-testid="crumb-back"><Ic n="chevL" s={16} w={2} /></button>
      {inside && raw === project.name ? back : inside ? <>{proj}{sl}{back}</> : <>{back}{sl}{proj}</>}
    </nav>
  );
}
