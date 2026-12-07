// SPDX-License-Identifier: GPL-3.0-or-later
//
// The Artifacts and Sessions tabs (the prototype's tabArts, sessRow,
// tabSessions). Artifacts: the files the agents made or changed, the most
// edited first, narrowed to the folder chosen in the picture; each opens its
// file page. A file outside the project folder shows where it is; a file no
// longer on disk is struck through. Sessions: the unfinished first, then the
// rest, latest first; each opens its session page. Long lists show 200 rows
// and the rest one press away.

import { useState } from 'react';
import { useLocale } from '@vendor/i18n/LocaleContext';
import { fileIcon, Ic, Mark, Nf } from '../../shared/bits';
import { fmtTok, hhmm, shortPath, toTime, whenF } from '../../shared/format';
import { fileAt, open, remember, sessionAt } from '../../shared/router';
import { artifactAddress, ByAgents } from '../../shared/rows';
import type { Artifact, Session, StopCause } from '../../shared/types';
import { useText, type TextKey } from '../../shared/useText';
import type { Chosen } from '../pictures/ProjectPicture';

const PAGE = 200;
const plural = (n: number) => (n === 1 ? 'one' : 'other');

const parentOf = (p: string) => (p.includes('/') ? p.slice(0, p.lastIndexOf('/')) : '');
const inFolder = (rel: string, dir: string) => dir === '' || rel === dir || rel.startsWith(dir + '/');

/** How many rows are shown, kept in this history entry so Back lands on the same list. */
function usePaged(key: string, initial: number | undefined): [number, (n: number) => void] {
  const [n, setN] = useState(initial ?? PAGE);
  return [n, (x: number) => { setN(x); remember({ [key]: x }); }];
}

function More({ shown, total, onMore }: { shown: number; total: number; onMore: () => void }) {
  const t = useText();
  if (shown >= total) return null;
  return <button type="button" className="more" data-testid="list-more" onClick={onMore}>{t('project.showAll')} · {total.toLocaleString('en-US')}</button>;
}

export function ArtifactsTab({ projectId, artifacts, agents, show, chosen, home, now, initialN }: {
  projectId: string; artifacts: Artifact[]; agents: string[]; show: Record<string, boolean>;
  chosen: Chosen | null; home: string; now: number; initialN?: number;
}) {
  const t = useText();
  const { locale } = useLocale();
  const [n, setN] = usePaged('artN', initialN);
  const dir = chosen ? (chosen.kind === 'folder' ? chosen.path : parentOf(chosen.path)) : null;
  const list = artifacts
    .filter((a) => agents.some((g) => show[g] && a.agents[g]) || !agents.some((g) => a.agents[g]))
    .filter((a) => dir == null || (a.rel != null && inFolder(a.rel, dir)))
    .sort((x, y) => y.edits - x.edits || toTime(y.at) - toTime(x.at) || x.path.localeCompare(y.path));
  if (!list.length) return <div className="empty" data-testid="artifacts-empty">{t('project.noArtifacts')}</div>;
  return (
    <div data-testid="artifacts">
      {list.slice(0, n).map((a) => {
        const at = toTime(a.at);
        const outside = a.rel == null;
        const where = outside ? shortPath(parentOf(a.path), home) + '/' : a.dir ? a.dir + '/' : '';
        const cur = chosen?.kind === 'file' && a.rel === chosen.path;
        return (
          <button key={a.path} type="button" className="row pa" data-testid="artifact-row" data-art={artifactAddress(a)} title={a.path}
            aria-current={cur ? 'true' : undefined} data-gone={a.exists ? undefined : 'true'} data-outside={outside ? 'true' : undefined}
            onClick={() => open(fileAt(projectId, artifactAddress(a)))}>
            <Ic n={fileIcon(a.name)} s={15} />
            <span className="t x"><span className="l1">
              <span className="t1" data-tt={a.exists ? undefined : t('project.gone')}>{a.name}</span>
              {where && <small data-tt={outside ? t('project.outside') : undefined}><code>{where}</code></small>}
            </span></span>
            <span className="by"><ByAgents agents={agents} by={a.agents} /></span>
            <span className="when">{Number.isNaN(at) ? '' : whenF(at, now, locale)}</span>
          </button>
        );
      })}
      <More shown={n} total={list.length} onMore={() => setN(list.length)} />
    </div>
  );
}

const CAUSE: Record<StopCause, TextKey> = {
  usage_limit: 'leftOff.cause.usageLimit', model_unavailable: 'leftOff.cause.modelUnavailable',
  network_auth: 'leftOff.cause.networkAuth', interrupted: 'leftOff.cause.interrupted', no_reply: 'leftOff.cause.noReply',
};

export function SessionsTab({ projectId, sessions, show, now, initialN }: {
  projectId: string; sessions: Session[]; show: Record<string, boolean>; now: number; initialN?: number;
}) {
  const t = useText();
  const { locale } = useLocale();
  const [n, setN] = usePaged('sesN', initialN);
  const shown = sessions.filter((s) => show[s.agent] !== false);
  // the server's order (the person's sessions, each with those it started under it, then the others an
  // agent started); the person's unfinished ones first, each still with its own under it
  const heads: Session[][] = [];
  for (const s of shown) { if (s.sub && heads.length && heads[heads.length - 1][0].id === s.parent) heads[heads.length - 1].push(s); else heads.push([s]); }
  const under = new Set(heads.flatMap((g) => g.slice(1).map((s) => s.id)));
  const top = (g: Session[]) => g[0].unfinished && !g[0].by_agent;
  const list = heads.filter(top).concat(heads.filter((g) => !top(g))).flat();
  if (!list.length) return <div className="empty" data-testid="sessions-empty">{t('project.noSessions')}</div>;
  const why = (s: Session) => {
    if (!s.stop) return t('leftOff.unfinished');
    const at = toTime(s.stop.resets_at);
    const cause = s.stop.cause === 'usage_limit' && !Number.isNaN(at) ? t('leftOff.cause.usageLimitAt', { time: hhmm(at) }) : t(CAUSE[s.stop.cause]);
    return t('project.unfinished', { cause });
  };
  return (
    <div data-testid="sessions">
      {list.slice(0, n).map((s) => {
        const at = toTime(s.ended_at ?? s.started_at);
        return (
          <button key={s.id} type="button" className={`row ss${under.has(s.id) ? ' sub' : ''}`} data-testid="session-row" data-sid={s.id}
            onClick={() => open(sessionAt(projectId, s.id))}>
            <Mark a={s.agent} />
            <span className="t">{s.title || '—'}</span>
            <Nf icon="chat" n={s.turns} cls="m" tt={t(`project.turns.${plural(s.turns)}`, { n: s.turns })} />
            <Nf icon="file" n={s.artifacts} cls="f" tt={t(`front.artifacts.${plural(s.artifacts)}`, { n: s.artifacts })} />
            <span className="nf tk" data-tt={s.tokens ? t('front.tokensN', { n: s.tokens.toLocaleString('en-US') }) : undefined}>
              {s.tokens ? fmtTok(s.tokens, locale) : ''}
            </span>
            <span className="when">
              {s.unfinished && <i className="open" data-testid="unfinished" data-tt={why(s)} />}
              {Number.isNaN(at) ? '' : whenF(at, now, locale)}
            </span>
          </button>
        );
      })}
      <More shown={n} total={list.length} onMore={() => setN(list.length)} />
    </div>
  );
}
