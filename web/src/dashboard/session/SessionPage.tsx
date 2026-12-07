// SPDX-License-Identifier: GPL-3.0-or-later
//
// One session, #project=<id>&session=<ref>[&expand=artifacts,memory][&at=<message>&hl=<words>]:
// a reading page. A slim bar stays at the top while reading: the way back
// (once the crumb above has scrolled away), the agent's mark and the title,
// when, the turns, the tokens the agent recorded, what it made and what it
// added to memory (each a list opened over the conversation), the user's
// own turns to jump between (Jump.tsx), and "Continue in". The conversation
// gets the rest of the window and opens at its last message, or at the
// search hit it was opened from (Conversation.tsx).

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Ic, Mark } from '../../shared/bits';
import { agentName } from '../../shared/agents';
import * as client from '../../shared/client';
import { dayOf, fmtDay, fmtN, fmtTok, hhmm, shortPath, toTime } from '../../shared/format';
import { useFrontMaybe } from '../../shared/frontData';
import PageFrame, { Crumb } from '../../shared/PageFrame';
import { fileAt, goBack, open, projectAt, replace, type SessionRoute } from '../../shared/router';
import type { Conversation as ConvT, EntryFile, SessionArtifact, SessionEntry, SessionReady, SessionResponse } from '../../shared/types';
import { useText, type Text } from '../../shared/useText';
import { useLocale } from '@vendor/i18n/LocaleContext';
import type { Locale } from '@vendor/i18n/locales';
import Conversation, { stopLine, useTalk } from './Conversation';
import Jump from './Jump';
import { ContinueIn } from './ContinueIn';
import { useToast } from './Toast';
import './session.css';

const plural = (n: number) => (n === 1 ? 'one' : 'other');
const EMPTY: ConvT = { total: 0, truncated: false, header: null, start: 0, earlier: false, messages: [] };

export default function SessionPage({ route }: { route: SessionRoute }) {
  // From a search hit, the first page is the one around the message that matched.
  const page = route.at != null ? { before: route.at + 20, limit: 40 } : {};
  return (
    <PageFrame<SessionResponse> project={route.project} wide load={() => client.session(route.project, route.session, page)}
      deps={[route.project, route.session]} title={(d) => (d as SessionReady).session.title} here={(d) => (d as SessionReady).session.title}>
      {(d) => <Body route={route} data={d as SessionReady} />}
    </PageFrame>
  );
}

/** Today · 14:02 · Yesterday · 14:02 · Nov 4 (the prototype's session header). */
export function whenLong(t: number, now: number, locale: Locale, tx: Text): string {
  const g = dayOf(t, now);
  if (g === 'today') return tx('session.today', { time: hhmm(t) });
  if (g === 'yesterday') return tx('session.yesterday', { time: hhmm(t) });
  return fmtDay(t, now, locale);
}

/** A file's folder as the rows show it: `src/app/` inside the project, `~/…/` outside. */
export function folderOf(a: { path: string; rel: string | null }, home: string): string {
  const p = a.rel ?? shortPath(a.path, home);
  const i = p.lastIndexOf('/');
  return i > 0 ? p.slice(0, i + 1) : '';
}

/** The icon of a memory file (the prototype's IC.state, .decisions, .lessons). */
export function MemIc({ k }: { k: EntryFile }) {
  const d: Record<EntryFile, ReactNode> = {
    state: <><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></>,
    decisions: <path d="M12 3v18M12 5.5h6l2.2 2.5L18 10.5h-6M12 12.5H6l-2.2 2.5L6 17.5h6" />,
    lessons: <path d="M9.5 18h5M10.5 21h3M12 3a6 6 0 0 0-3.8 10.6c.8.7 1.3 1.6 1.3 2.4h5c0-.8.5-1.7 1.3-2.4A6 6 0 0 0 12 3z" />,
  };
  return (
    <svg className="ic" width={15} height={15} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{d[k]}</svg>
  );
}

const Plus = () => (
  <svg className="ic" width={11} height={11} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.4}
    strokeLinecap="round" aria-hidden="true"><path d="M12 6v12M6 12h12" /></svg>
);

function Body({ route, data }: { route: SessionRoute; data: SessionReady }) {
  const t = useText();
  const { locale } = useLocale();
  const f = useFrontMaybe();
  const [toast, show] = useToast();
  const s = data.session;
  const now = f?.now ?? Date.now();
  const home = f?.data.home ?? '';
  const at = toTime(s.ended_at ?? s.started_at);
  const arts = data.artifacts, other = data.touched ?? [], mem = data.memory;
  // One list open at a time, over the conversation; the address keeps it (Back returns with it open).
  const xp = route.expand.find((k) => (k === 'artifacts' && arts.length + other.length) || (k === 'memory' && mem.length)) ?? null;
  const setXp = (k: 'artifacts' | 'memory' | null) => replace({ ...route, expand: k ? [k] : [] });
  const stop = stopLine(s.stop, t, now, locale);
  const fallback = projectAt(route.project, { tab: 'sessions' });

  // The bar's own way back shows once the crumb above it has scrolled away.
  const mark = useRef<HTMLDivElement>(null);
  const [stuck, setStuck] = useState(false);
  useEffect(() => {
    const el = mark.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const io = new IntersectionObserver(([e]) => setStuck(!e.isIntersecting && e.boundingClientRect.top < 0));
    io.observe(el);
    return () => io.disconnect();
  }, []);

  const xw = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!xp) return;
    const away = (e: Event) => { if (!xw.current?.contains(e.target as Node)) setXp(null); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setXp(null); };
    document.addEventListener('pointerdown', away);
    document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', esc); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [xp]);

  const tog = (k: 'artifacts' | 'memory', label: string) => (
    <button type="button" className="xt" aria-expanded={xp === k} aria-haspopup="true" data-xp={k} onClick={() => setXp(xp === k ? null : k)}>
      {label}<Ic n="chevR" s={10} w={2.4} />
    </button>
  );

  const talk = useTalk(route.project, s.id, data.conversation ?? EMPTY);

  const meta = (
    <div className="p-meta" data-testid="page-counts" ref={xw}>
      {!Number.isNaN(at) && <span data-tt={s.branch ?? undefined}>{whenLong(at, now, locale, t)}</span>}
      {s.branch && <code className="br">{s.branch}</code>}
      <span>{t(`session.turns.${plural(s.turns)}`, { n: fmtN(s.turns) })}</span>
      {s.tokens != null && (
        <span data-tt={t('session.tokensExact', { n: fmtN(s.tokens), agent: agentName(s.agent) })}>
          {t('session.tokens', { n: fmtTok(s.tokens) })}
        </span>
      )}
      {arts.length > 0 && tog('artifacts', t(`session.artifacts.${plural(arts.length)}`, { n: arts.length }))}
      {!arts.length && other.length > 0 && tog('artifacts', t(`session.files.${plural(other.length)}`, { n: other.length }))}
      {mem.length > 0 && tog('memory', t('session.memory', { n: mem.length }))}
      {xp === 'artifacts' && (
        <div className="xp" data-testid="xp-artifacts">
          {arts.map((a) => <ArtRow key={a.path} a={a} home={home} project={route.project} t={t} />)}
          {/* the session's other files: after its artifacts, quieter */}
          {other.length > 0 && arts.length > 0 && <div className="xsep" />}
          {other.map((a) => <ArtRow key={a.path} a={a} home={home} project={route.project} t={t} other />)}
        </div>
      )}
      {xp === 'memory' && (
        <div className="xp" data-testid="xp-memory">
          {mem.map((e, i) => <MemRow key={(e.id ?? e.ref) + i} e={e} project={route.project} t={t} />)}
        </div>
      )}
    </div>
  );

  return (
    <section className="mid ses" data-testid="session-page">
      <Crumb project={{ id: data.project.id, name: data.project.name }} fallback={fallback} fallbackLabel={t('project.tab.sessions')} />
      <div ref={mark} className="sbar-mark" />
      <div className="sbar" data-stuck={stuck ? 'true' : 'false'} data-testid="session-bar">
        <button type="button" className="ib sb-back" aria-label={t('shell.back')} data-tt={t('shell.back')} tabIndex={stuck ? 0 : -1}
          onClick={() => goBack(fallback)} data-testid="bar-back"><Ic n="chevL" s={16} w={2} /></button>
        <Mark a={s.agent} />
        <h1 data-testid="page-title" title={s.title}>{s.title || '—'}</h1>
        {meta}
        <div className="sb-r">
          {data.conversation && <Jump talk={talk} />}
          {data.continue_in.length > 0 && (
            <div className="go" data-testid="continue-in">
              <ContinueIn project={route.project} session={s.id} agents={data.continue_in} show={show} />
            </div>
          )}
        </div>
      </div>
      {data.conversation
        ? <Conversation talk={talk} session={s.id} at={route.at ?? null} hl={route.hl ?? null} stop={stop} />
        : stop && <div className="talk"><div className="msg stop" data-testid="stop">{stop}</div></div>}
      {toast}
    </section>
  );
}

function ArtRow({ a, home, project, t, other }: { a: SessionArtifact; home: string; project: string; t: Text; other?: boolean }) {
  const dir = folderOf(a, home);
  return (
    <button type="button" className={`xr${other ? ' other' : ''}`} data-xfile={a.rel ?? a.path} title={a.rel ?? a.path}
      onClick={() => open(fileAt(project, a.rel ?? a.path))}>
      <Ic n="file" s={15} />
      <span className="n">{a.name}{dir && <small>{dir}</small>}</span>
      <span className="by">{a.created && <span data-tt={t('session.created')}><Plus /></span>}{a.edits}×</span>
    </button>
  );
}

function MemRow({ e, project, t }: { e: SessionEntry; project: string; t: Text }) {
  return (
    <button type="button" className="xr" data-xentry={`${e.file}/${e.id ?? e.ref}`}
      onClick={() => open(projectAt(project, { tab: 'memory', memory: e.file, entry: e.id ?? e.ref }))}>
      <span className="mi" data-tt={t(`session.mem.${e.file}`)}><MemIc k={e.file} /></span>
      <span className="n two">{e.text}</span><span />
    </button>
  );
}
