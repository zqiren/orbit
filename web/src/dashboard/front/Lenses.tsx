// SPDX-License-Identifier: GPL-3.0-or-later
//
// The four lenses under the portrait (Projects, Sessions, Artifacts,
// Agents): a quiet text switch where the section's name was, the agent
// filter on the right, and the rows. A project row opens the project, a
// session row its session, an artifact row its file; an agent's row shows
// its sessions.

import type { CSSProperties } from 'react';
import { FolderPlus } from 'lucide-react';
import { agentName, slotOf, tapAgent } from '../../shared/agents';
import { AgentFilter, Mark, Mini } from '../../shared/bits';
import { useFront } from '../../shared/frontData';
import { ago, fmtIsoDate, fmtN, fmtTok, shortPath, toTime, whenF, whenG } from '../../shared/format';
import { artifactAddress, ArtifactRow, ByDay, SessionRow, sessionsOf } from '../../shared/rows';
import { fileAt, open, projectAt, sessionAt, type Lens } from '../../shared/router';
import type { FrontSession } from '../../shared/types';

export type { Lens };
export const LENSES: Array<[Lens, 'front.lens.projects' | 'front.lens.sessions' | 'front.lens.artifacts' | 'front.lens.agents']> = [
  ['projects', 'front.lens.projects'], ['sessions', 'front.lens.sessions'],
  ['artifacts', 'front.lens.artifacts'], ['agents', 'front.lens.agents'],
];
export const LENS_N = 40;
const TOP = 10;

export interface LensState {
  lens: Lens;
  show: Record<string, boolean>;
  n: number;
  all: boolean;   // the projects list shown whole
}

function Projects({ all, onAll, onImport }: { all: boolean; onAll: () => void; onImport: () => void }) {
  const f = useFront();
  const { projects, since } = f.data;
  if (!projects.length) {
    return (
      <div className="empty" data-testid="front-empty">
        <div>{f.t('plugin.projects.empty')}</div>
        <button type="button" className="addp" onClick={onImport}><FolderPlus size={15} strokeWidth={1.8} />{f.t('importProjects.entry')}</button>
      </div>
    );
  }
  const total = (p: (typeof projects)[number]) => Object.values(p.tokens).reduce((s, x) => s + x, 0);
  const grow = (p: (typeof projects)[number]) => p.new_sessions ?? 0;
  const list = projects.slice().sort((a, b) => grow(b) - grow(a) || b.recent - a.recent
    || (toTime(b.last_at) || 0) - (toTime(a.last_at) || 0) || total(b) - total(a) || a.name.localeCompare(b.name));
  const shown = all ? list : list.slice(0, TOP);
  const withNew = !!since;
  const withLearn = projects.some((p) => p.decisions + p.lessons > 0);
  // The columns that hold real figures: New only with a visit to compare, Learnings only when any exist.
  const wide = ['34px', 'minmax(0, 1fr)', withNew && '52px', withLearn && '78px', '96px', '60px', '64px'].filter(Boolean).join(' ');
  const narrow = ['34px', 'minmax(0, 1fr)', withNew && '40px', '56px'].filter(Boolean).join(' ');
  const style = { '--pc': wide, '--pcn': narrow } as CSSProperties;
  const sinceDate = since ? f.t('front.since', { date: fmtIsoDate(since.date, f.now, f.locale) }) : '';
  return (
    <div className="plist" style={style} data-testid="projects-list">
      <div className="phead"><span /><span />
        {withNew && <span data-tt={sinceDate}>{f.t('front.col.new')}</span>}
        {withLearn && <span className="c-l">{f.t('front.col.learnings')}</span>}
        <span className="c-c">{f.t('front.col.sessions')}</span><span className="c-t">{f.t('front.col.tokens')}</span>
        <span className="c-w">{f.t('front.col.last')}</span>
      </div>
      {shown.map((p) => {
        const tok = total(p), n = sessionsOf(p), at = toTime(p.last_at);
        const g = p.growth ? Object.values(p.growth).reduce((s, x) => s + x, 0) : 0;
        return (
          <button type="button" key={p.id} className="prow" title={p.name} data-testid={`project-${p.id}`} onClick={() => open(projectAt(p.id))}>
            <Mini id={p.id} size={34} />
            <span className="nm">{p.name}<small>{shortPath(p.workspace, f.data.home)}</small></span>
            {withNew && <span className="n gw">{p.new_sessions ? '+' + p.new_sessions : ''}</span>}
            {withLearn && <span className="n c-l">{p.decisions + p.lessons || ''}</span>}
            <span className="n c-c">{n ? fmtN(n) : ''}</span>
            <span className="n c-t" data-tt={tok ? fmtN(tok) + (g ? ` · +${fmtN(g)}` : '') : undefined}>{tok ? fmtTok(tok, f.locale) : ''}</span>
            <span className="n when c-w">{Number.isNaN(at) ? '' : ago(at, f.now, f.locale)}</span>
          </button>
        );
      })}
      {!all && list.length > TOP && (
        <button type="button" className="more" onClick={onAll}>{f.t('front.showAll', { n: list.length })}</button>
      )}
    </div>
  );
}

function Sessions({ st, onMore }: { st: LensState; onMore: () => void }) {
  const f = useFront();
  const list = f.data.sessions.filter((s) => st.show[s.agent]), shown = list.slice(0, st.n);
  if (!shown.length) return <div className="empty">{f.t('front.noSessions')}</div>;
  // The server's order: the person's sessions, each with those it started under it (its day), then the
  // other sessions an agent started, last, in a group of their own.
  const ids = new Set(shown.map((s) => s.id));
  const sub = (s: FrontSession) => !!s.sub && !!s.parent && ids.has(s.parent);
  const dayAt = new Map<string, string | null>();
  let head: string | null = null;
  for (const s of shown) { if (!sub(s)) head = s.at; dayAt.set(s.id, sub(s) ? head : s.at); }
  const mine = shown.filter((s) => !s.by_agent || sub(s)), theirs = shown.filter((s) => s.by_agent && !sub(s));
  const row = (s: FrontSession) => {
    const t = toTime(s.at);
    return <SessionRow key={s.id} s={s} sub={sub(s)} when={Number.isNaN(t) ? '' : whenG(t, f.now, f.locale)} onOpen={() => open(sessionAt(s.project, s.id))} />;
  };
  return (
    <>
      <ByDay list={mine} at={(s) => dayAt.get(s.id) ?? s.at} row={row} />
      {theirs.length > 0 && <><div className="group" data-testid="by-agents">{f.t('front.byAgents')}</div>{theirs.map(row)}</>}
      {list.length > shown.length && <button type="button" className="more" onClick={onMore}>{f.t('front.showMore')}</button>}
    </>
  );
}

function Artifacts({ st, onMore }: { st: LensState; onMore: () => void }) {
  const f = useFront();
  const list = f.data.artifacts.filter((a) => Object.keys(a.agents).some((x) => st.show[x])), shown = list.slice(0, st.n);
  if (!shown.length) return <div className="empty">{f.t('front.noArtifacts')}</div>;
  return (
    <>
      <ByDay list={shown} at={(a) => a.at} row={(a) => {
        const t = toTime(a.at);
        return <ArtifactRow key={a.path} a={a} when={Number.isNaN(t) ? '' : whenG(t, f.now, f.locale)} onOpen={() => open(fileAt(a.project, artifactAddress(a)))} />;
      }} />
      {list.length > shown.length && <button type="button" className="more" onClick={onMore}>{f.t('front.showMore')}</button>}
    </>
  );
}

function Agents({ onAgent }: { onAgent: (a: string) => void }) {
  const f = useFront();
  const { data } = f;
  const rows = f.agents.map((a) => {
    const ses = data.sessions.filter((s) => s.agent === a);
    return {
      a, n: data.totals.sessions[a] ?? 0,
      arts: data.artifacts.filter((x) => x.agents[a]).length,
      projects: data.projects.filter((p) => (p.sessions[a] ?? 0) > 0).length,
      tok: data.totals.tokens[a] ?? 0,
      last: Math.max(0, ...ses.map((s) => toTime(s.at)).filter((t) => !Number.isNaN(t))),
    };
  }).sort((x, y) => y.n - x.n || slotOf(x.a) - slotOf(y.a));
  return (
    <>
      <div className="ahead"><span /><span /><span>{f.t('front.col.sessions')}</span><span className="c-a">{f.t('front.col.artifacts')}</span>
        <span className="c-p">{f.t('front.col.projects')}</span><span className="c-t">{f.t('front.col.tokens')}</span><span>{f.t('front.col.last')}</span></div>
      {rows.map((r) => (
        <button key={r.a} type="button" className="arow" data-testid={`agent-${r.a}`} onClick={() => onAgent(r.a)}>
          <Mark a={r.a} tt={false} /><span className="nm">{agentName(r.a)}</span>
          <span className="n">{fmtN(r.n)}</span><span className="n c-a">{fmtN(r.arts)}</span><span className="n c-p">{fmtN(r.projects)}</span>
          <span className="n c-t" data-tt={r.tok ? fmtN(r.tok) : undefined}>{r.tok ? fmtTok(r.tok, f.locale) : ''}</span>
          <span className="n when">{r.last ? whenF(r.last, f.now, f.locale) : '—'}</span>
        </button>
      ))}
    </>
  );
}

export default function Lenses({ st, set, onImport }: {
  st: LensState; set: (patch: Partial<LensState>) => void; onImport: () => void;
}) {
  const f = useFront();
  const toggle = (a: string) => set({ show: tapAgent(f.listed, st.show, a), n: LENS_N });
  const filter = st.lens === 'sessions' || st.lens === 'artifacts';
  // Nothing imported yet: no lenses to switch between, only the way to import.
  if (!f.data.projects.length) return <Projects all={false} onAll={() => {}} onImport={onImport} />;
  return (
    <>
      <div className="label lhead">
        <span className="lens" role="tablist" aria-label={f.t('front.browse')}>
          {LENSES.map(([k, label]) => (
            <button key={k} type="button" role="tab" data-lens={k} aria-selected={st.lens === k}
              onClick={() => set({ lens: k, n: LENS_N })}>{f.t(label)}</button>
          ))}
        </span>
        {filter && <AgentFilter show={st.show} onToggle={toggle} attr="data-lagent" />}
      </div>
      {st.lens === 'projects' && <Projects all={st.all} onAll={() => set({ all: true })} onImport={onImport} />}
      {st.lens === 'sessions' && <div className="lbody"><Sessions st={st} onMore={() => set({ n: st.n + 60 })} /></div>}
      {st.lens === 'artifacts' && <div className="lbody"><Artifacts st={st} onMore={() => set({ n: st.n + 60 })} /></div>}
      {st.lens === 'agents' && (
        <Agents onAgent={(a) => set({ lens: 'sessions', n: LENS_N, show: Object.fromEntries(f.agents.map((x) => [x, x === a])) })} />
      )}
    </>
  );
}
