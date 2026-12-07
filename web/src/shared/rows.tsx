// SPDX-License-Identifier: GPL-3.0-or-later
//
// The rows the front page's lenses and the search share (the prototype's
// cvRow, arRow, pjRow). Each opens what it names: a session its page, an
// artifact its file page, a project its page. `cur` marks the search's
// keyboard cursor; `snip` is the matching line under a session found by its
// words.

import { Fragment, type MouseEvent, type ReactNode } from 'react';
import { agentName } from './agents';
import { fileIcon, Hl, Ic, Mark, Mini, Nf } from './bits';
import { useFront } from './frontData';
import { ago, dayOf, fmtTok, shortPath, toTime, whenF, type DayGroup } from './format';
import type { FrontArtifact, FrontProject, FrontSession } from './types';

const plural = (n: number) => (n === 1 ? 'one' : 'other');

/** Who wrote a file and how often (the prototype's byCells): up to three agents, one column each, so the marks line up
 *  down a list; past three, their marks as one quiet group (each with its count in its tooltip) and the sum. */
export function ByAgents({ agents, by }: { agents: string[]; by: Record<string, number> }) {
  if (agents.length <= 3) return <>{agents.map((g) => (by[g] ? <span key={g}><Mark a={g} sm />{by[g]}</span> : <span key={g} />))}</>;
  const who = agents.filter((g) => by[g]);
  return (
    <span className="many">
      <span className="grp">{who.map((g) => <Mark key={g} a={g} sm tt={`${agentName(g)} · ${by[g]}`} />)}</span>
      {who.reduce((n, g) => n + by[g], 0)}
    </span>
  );
}

/** What every row takes besides its item. */
export interface RowProps {
  q?: string;
  when?: string;
  /** Show the project's name beside the title. */
  proj?: boolean;
  onOpen?: () => void;
  /** The search's cursor is here. */
  cur?: boolean;
  onHover?: () => void;
  /** The search's own class on a result (`qx`), so its cursor finds it. */
  cls?: string;
}

function Shell({ kind, testid, title, o, children }: { kind: string; testid: string; title?: string; o: RowProps; children: ReactNode }) {
  const cls = `row ${kind}${o.cls ? ' ' + o.cls : ''}`;
  if (!o.onOpen) return <div className={cls} title={title} data-testid={testid}>{children}</div>;
  const click = (e: MouseEvent) => { e.preventDefault(); o.onOpen!(); };
  return (
    <button type="button" className={cls} title={title} data-testid={testid} data-cur={o.cur ? 'true' : undefined}
      onClick={click} onMouseMove={o.onHover}>{children}</button>
  );
}

/** `tokens={false}`: no token count (the search's rows); `sub`: under the session that started it. */
export function SessionRow({ s, snip, byProject, tokens = true, sub, ...o }: RowProps & {
  s: FrontSession; snip?: string; byProject?: boolean; tokens?: boolean; sub?: boolean;
}) {
  const f = useFront();
  const p = f.projects.get(s.project);
  const at = toTime(s.at);
  const proj = o.proj ?? true;
  return (
    <Shell kind={`cv${tokens ? '' : ' nt'}${sub ?? s.sub ? ' sub' : ''}`} testid="session-row" o={o}>
      <Mark a={s.agent} />
      <span className="t x"><span className="l1"><span className="t1"><Hl text={s.title || '—'} q={o.q} /></span>
        {proj && p && <small><Hl text={p.name} q={byProject ? o.q : undefined} /></small>}</span>
        {snip && <span className="snip"><Hl text={snip} q={o.q} /></span>}</span>
      <Nf icon="file" n={s.files} cls="f" tt={f.t(`front.artifacts.${plural(s.files)}`, { n: s.files })} />
      {tokens && <span className="nf" data-tt={s.tokens ? f.t('front.tokensN', { n: s.tokens.toLocaleString('en-US') }) : undefined}>
        {s.tokens ? fmtTok(s.tokens, f.locale) : ''}
      </span>}
      <span className="when">
        {s.unfinished && <span className="open" data-tt={f.t('leftOff.unfinished')} />}
        {o.when ?? (Number.isNaN(at) ? '' : whenF(at, f.now, f.locale))}
      </span>
    </Shell>
  );
}

function artifactDir(a: FrontArtifact, home: string): string {
  if (a.rel != null) return a.rel.includes('/') ? a.rel.slice(0, a.rel.lastIndexOf('/') + 1) : '';
  const dir = a.path.slice(0, a.path.lastIndexOf('/') + 1);
  return shortPath(dir, home);
}

export const artifactName = (a: { path: string }) => a.path.slice(a.path.lastIndexOf('/') + 1) || a.path;

/** What a file page's address names an artifact by: its path in the project, else the absolute path. */
export const artifactAddress = (a: { path: string; rel: string | null }) => a.rel ?? a.path;

/** The folder cut at its start when it is too long, so the end that tells files apart shows. */
const LRM = '\u200e';

/** `snip`: the sentence of the session's words that found it (the search). */
export function ArtifactRow({ a, snip, ...o }: RowProps & { a: FrontArtifact; snip?: string }) {
  const f = useFront();
  const p = f.projects.get(a.project);
  const dir = artifactDir(a, f.data.home);
  const at = toTime(a.at);
  const proj = o.proj ?? true;
  return (
    <Shell kind="ar" testid="artifact-row" title={a.path} o={o}>
      <Ic n={fileIcon(a.path)} s={15} />
      <span className="t x"><span className="l1"><span className="t1"><Hl text={artifactName(a)} q={o.q} /></span>
        {(dir || (proj && p)) && (
          <small>{dir && <code className="dir" data-testid="artifact-dir">{LRM}<Hl text={dir} q={o.q} />{LRM}</code>}
            {proj && p && <span>{p.name}</span>}</small>
        )}</span>
        {snip && <span className="snip"><Hl text={snip} q={o.q} /></span>}</span>
      <span className="by"><ByAgents agents={f.listed} by={a.agents} /></span>
      <Nf icon="chat" n={a.sessions} tt={f.t(`front.sessionsN.${plural(a.sessions)}`, { n: a.sessions })} />
      <span className="when">{o.when ?? (Number.isNaN(at) ? '' : whenF(at, f.now, f.locale))}</span>
    </Shell>
  );
}

export const sessionsOf = (p: FrontProject) => Object.values(p.sessions).reduce((s, x) => s + x, 0);

export function ProjectRow({ p, ...o }: RowProps & { p: FrontProject }) {
  const f = useFront();
  const n = sessionsOf(p);
  const at = toTime(p.last_at);
  return (
    <Shell kind="pj" testid="project-row" o={o}>
      <Mini id={p.id} size={20} />
      <span className="t x"><span className="l1"><span className="t1"><Hl text={p.name} q={o.q} /></span>
        <small><code><Hl text={shortPath(p.workspace, f.data.home)} q={o.q} /></code></small></span></span>
      <Nf icon="chat" n={n} tt={f.t(`front.sessionsN.${plural(n)}`, { n })} />
      <span className="when">{Number.isNaN(at) ? '' : ago(at, f.now, f.locale)}</span>
    </Shell>
  );
}

const DAYS: Array<[DayGroup, 'front.day.today' | 'front.day.yesterday' | 'front.day.earlier']> = [
  ['today', 'front.day.today'], ['yesterday', 'front.day.yesterday'], ['earlier', 'front.day.earlier'],
];

/** Today, Yesterday, Earlier, each with its rows. */
export function ByDay<T>({ list, at, row }: { list: T[]; at: (x: T) => string | null; row: (x: T) => ReactNode }) {
  const f = useFront();
  return (
    <>
      {DAYS.map(([day, label]) => {
        const g = list.filter((x) => { const t = toTime(at(x)); return !Number.isNaN(t) ? dayOf(t, f.now) === day : day === 'earlier'; });
        return g.length ? (
          <Fragment key={day}>
            <div className="group">{f.t(label)}</div>
            {g.map(row)}
          </Fragment>
        ) : null;
      })}
    </>
  );
}
