// SPDX-License-Identifier: GPL-3.0-or-later
//
// One search, in the top bar of every page (the prototype's). / or ⌘K
// focuses it. Empty, it shows the latest sessions and artifacts; typed, it
// finds sessions (title, then the words inside them, with the matching line
// under the title, then the project's name), artifacts (name, path) and
// projects (name, folder). On a page inside a project the project is a chip
// in the box and keeps the search to it until the chip is removed (× or
// Backspace in the empty box).
//
// The words inside sessions come from the server's index
// (GET /api/plugin/search, src/orbital_plugin/core/search.py); titles,
// files and projects are matched here on what the front page holds, so the
// list is there at once and the index's answer joins it a moment later.
// Files: by name, then by path, then the files of the sessions whose words
// matched, each with the sentence that matched. Sessions an agent started
// come after the person's own (each under the session that started it).
//
// ↑ ↓ move the cursor over the results, Enter opens the one under it (the
// first when nothing is under it), Escape closes and clears. A result opens
// its page as a new history entry; the address it was opened from keeps the
// search (?q=…), so Back opens it again on the same words. A session that
// matched in its words opens at that message, the words marked (&at=, &hl=).

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { agentsHere, tapAgent } from './agents';
import { AgentFilter, Ic, SearchIcon } from './bits';
import { search as searchServer } from './client';
import { useFrontMaybe, type Front } from './frontData';
import { fmtN } from './format';
import {
  artifactAddress, artifactName, ArtifactRow, ProjectRow, SessionRow,
} from './rows';
import {
  currentRoute, fileAt, front as frontRoute, open, projectAt, replace, searchParams, sessionAt,
  setSearchParams, useRoute,
} from './router';
import type { FrontArtifact, FrontProject, FrontSession, SearchAnswer } from './types';
import { useText } from './useText';

type Group = 'convs' | 'arts' | 'projects';
const GROUPS: Group[] = ['convs', 'arts', 'projects'];
/** The label a result leaves for the crumb of the page it opens. */
export const FROM_SEARCH = 'Search';
const DEBOUNCE_MS = 140;

/** `hit`: the match is in the words, so the session opens at that message (`at`, when the index knows it) with `words` marked. */
export interface Found { s: FrontSession; rank: number; snip: string; hit?: { at: number | null; words: string }; sub?: boolean }

/** A file found: `snip` is the sentence of a session's words that found it. */
export interface FoundFile { a: FrontArtifact; snip: string }

/** The person's sessions first, each followed by those it started (`sub`), then the others an agent started; otherwise in order. */
export function personFirst(list: Found[]): Found[] {
  const mine = list.filter((x) => !x.s.by_agent), refs = new Set(mine.map((x) => x.s.id));
  const under = new Map<string, Found[]>(), rest: Found[] = [];
  for (const x of list) {
    if (!x.s.by_agent) continue;
    const p = x.s.parent;
    if (p && refs.has(p)) under.set(p, [...(under.get(p) ?? []), x]); else rest.push(x);
  }
  const out: Found[] = [];
  for (const x of mine) { out.push({ ...x, sub: false }); for (const c of under.get(x.s.id) ?? []) out.push({ ...c, sub: true }); }
  return out.concat(rest.map((x) => ({ ...x, sub: false })));
}

/** Matched on what the front page holds: sessions by title (0) or project name (2), artifacts by name then path, projects by name then folder. */
export function searchLocal(q: string, f: Front, show: (a: string) => boolean, scope: string | null) {
  const ql = q.toLowerCase(), has = (s: string) => s.toLowerCase().includes(ql);
  const projectName = (id: string) => f.projects.get(id)?.name ?? '';
  const convs: Found[] = [];
  for (const s of f.data.sessions) {
    if ((scope && s.project !== scope) || !show(s.agent)) continue;
    const rank = has(s.title) ? 0 : !scope && has(projectName(s.project)) ? 2 : -1;
    if (rank >= 0) convs.push({ s, rank, snip: '' });
  }
  convs.sort((a, b) => a.rank - b.rank || (b.s.at ?? '').localeCompare(a.s.at ?? ''));
  const arts = f.data.artifacts.filter((a) => (!scope || a.project === scope) && Object.keys(a.agents).some(show))
    .map((a): [FrontArtifact, number] => [a, has(artifactName(a)) ? 0 : has(a.path) ? 1 : -1])
    .filter((x) => x[1] >= 0).sort((a, b) => a[1] - b[1] || (b[0].at ?? '').localeCompare(a[0].at ?? '')).map((x) => x[0]);
  const projs = scope ? [] : f.data.projects
    .map((p): [FrontProject, number] => [p, has(p.name) ? 0 : has(p.workspace) ? 1 : -1])
    .filter((x) => x[1] >= 0).sort((a, b) => a[1] - b[1] || (b[0].last_at ?? '').localeCompare(a[0].last_at ?? '')).map((x) => x[0]);
  return { convs, arts, projs };
}

/** The matching line, starting a little before the match so it shows in a narrow row (the prototype's snipOf). */
export function snipFrom(text: string, q: string): string {
  const lo = text.toLowerCase();
  const words = [q, ...q.split(/\s+/)].map((w) => w.trim().toLowerCase()).filter(Boolean);
  const at = words.map((w) => lo.indexOf(w)).find((i) => i >= 0) ?? -1;
  // about 24 Latin characters of lead-in; a CJK character is as wide as two
  let a = at, w = 0;
  while (a > 0 && w < 24) { a--; w += /[\u2e80-\u9fff\uac00-\ud7af\uff00-\uffef]/.test(text[a]) ? 2 : 1; }
  if (a === 0) return text;
  const sp = text.indexOf(' ', a);
  if (sp >= 0 && sp < at) a = sp + 1;
  return '…' + text.slice(a).replace(/^…/, '');
}

/** The index's sessions first (title matches, then the words, best first), then the local project-name matches. */
function mergeSessions(q: string, local: Found[], answer: SearchAnswer, f: Front, show: (a: string) => boolean, scope: string | null): Found[] {
  const byId = new Map(f.data.sessions.map((s) => [s.id, s]));
  const out: Found[] = [];
  const seen = new Set<string>();
  for (const r of answer.sessions) {
    if (seen.has(r.ref) || !show(r.agent) || (scope && r.project !== scope)) continue;
    const s = byId.get(r.ref) ?? { id: r.ref, agent: r.agent, project: r.project, title: r.title, tokens: null, at: r.at, unfinished: false, files: 0,
      by_agent: !!r.by_agent, parent: r.parent ?? null };
    if (!f.projects.has(s.project)) continue;
    seen.add(r.ref);
    const inWords = r.where.in !== 'title';
    out.push({ s, rank: inWords ? 1 : 0, snip: inWords ? snipFrom(r.snippet, q) : '',
      hit: inWords ? { at: typeof r.message === 'number' ? r.message : null, words: q } : undefined });
  }
  for (const x of local) if (!seen.has(x.s.id) && x.rank === 0) { seen.add(x.s.id); out.push(x); }
  out.sort((a, b) => (a.rank === 0 ? 0 : 1) - (b.rank === 0 ? 0 : 1));
  for (const x of local) if (!seen.has(x.s.id)) { seen.add(x.s.id); out.push(x); }
  return personFirst(out);
}

/** The index's files (name, path, then by a session's words) with the local name and path matches it does not have yet. */
function mergeFiles(local: FrontArtifact[], answer: SearchAnswer | null, f: Front, show: (a: string) => boolean, scope: string | null): FoundFile[] {
  const byPath = new Map(f.data.artifacts.map((a) => [a.path, a]));
  const named: FoundFile[] = [], words: FoundFile[] = [];
  const seen = new Set<string>();
  for (const r of answer?.artifacts ?? []) {
    if (seen.has(r.path) || (scope && r.project !== scope) || !r.agents.some(show)) continue;
    const ws = f.projects.get(r.project)?.workspace;
    if (!ws) continue;
    seen.add(r.path);
    const a: FrontArtifact = byPath.get(r.path) ?? {
      path: r.path, rel: r.path.startsWith(ws + '/') ? r.path.slice(ws.length + 1) : null, project: r.project,
      agents: Object.fromEntries(r.agents.map((x) => [x, 1])), sessions: r.sessions.length, at: r.at, first_at: r.at,
    };
    (r.match === 'words' ? words : named).push({ a, snip: r.match === 'words' ? (r.snippet ?? '') : '' });
  }
  const loc = local.filter((a) => !seen.has(a.path)).map((a) => ({ a, snip: '' }));
  return [...named, ...loc, ...words];
}

export interface SearchProps {
  /** On a page inside a project: that project (the chip). */
  scope?: { id: string; name: string } | null;
  /** The front page: "Show all" opens its lens in place instead of navigating. */
  onShowAll?: (lens: 'sessions' | 'artifacts', show: Record<string, boolean>) => void;
  /** Out of sight until opened (`/`, ⌘K): a page with its own header (the file page). */
  quiet?: boolean;
}

export default function Search({ scope = null, onShowAll, quiet }: SearchProps) {
  const f = useFrontMaybe();
  const t = useText();
  if (!f) {
    return (
      <div className="qs" data-open="false" data-quiet={quiet || undefined}>
        <label className="qf"><SearchIcon />
          <input className="qi" type="text" placeholder={t('front.search')} aria-label={t('front.search')} disabled /></label>
      </div>
    );
  }
  return <SearchBox f={f} scope={scope} onShowAll={onShowAll} quiet={quiet} />;
}

function SearchBox({ f, scope, onShowAll, quiet }: SearchProps & { f: Front }) {
  const t = f.t;
  const initial = useMemo(() => searchParams(), []);
  const [q, setQ] = useState(() => initial.get('q') ?? '');
  const [open_, setOpen] = useState(() => initial.has('q'));
  const [more, setMore] = useState<Group | null>(() => (GROUPS as string[]).includes(initial.get('qx') ?? '') ? initial.get('qx') as Group : null);
  const [show, setShow] = useState<Record<string, boolean>>(() => {
    const qa = (initial.get('qa') ?? '').split(',').filter(Boolean);
    return Object.fromEntries(f.agents.map((a) => [a, !qa.length || qa.includes(a)]));
  });
  const [drop, setDrop] = useState(() => initial.get('scope') === 'all');
  const [cur, setCur] = useState(() => ((initial.get('q') ?? '').trim() ? 0 : -1));
  const [answer, setAnswer] = useState<{ key: string; a: SearchAnswer } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [top, setTop] = useState<number | undefined>(undefined);
  const { stamp, popped } = useRoute();

  const sp = scope && !drop ? scope : null;
  const qt = q.trim();
  const on = useCallback((a: string) => !!show[a], [show]);
  const agentsKey = f.agents.filter((a) => show[a]).join(',');
  const key = `${qt}|${sp?.id ?? ''}|${agentsKey}`;

  // the address keeps the search while it is open (replace only)
  const sync = useCallback((st: { open: boolean; q: string; show: Record<string, boolean>; drop: boolean; more: Group | null }) => {
    if (!st.open) { setSearchParams(null); return; }
    const p: Record<string, string> = { q: st.q };
    if (!f.agents.every((a) => st.show[a])) p.qa = f.agents.filter((a) => st.show[a]).join(',');
    if (scope && st.drop) p.scope = 'all';
    if (st.more) p.qx = st.more;
    setSearchParams(p);
  }, [f.agents, scope]);
  const stRef = useRef({ open: open_, q, show, drop, more });
  stRef.current = { open: open_, q, show, drop, more };
  useEffect(() => { sync(stRef.current); }, [open_, q, show, drop, more, sync]);

  const close = useCallback((clear: boolean) => {
    setOpen(false); setMore(null); if (clear) setQ('');
    if (input.current && document.activeElement === input.current) input.current.blur();
  }, []);
  const focus = useCallback(() => { input.current?.focus(); setOpen(true); }, []);

  useEffect(() => { if (initial.has('q')) input.current?.focus(); }, [initial]);

  // Back to a page that had the search open: it opens again, on the same words.
  useEffect(() => {
    if (!popped) return;
    const Q = searchParams();
    if (!Q.has('q')) { setOpen(false); setQ(''); return; }
    setQ(Q.get('q') ?? ''); setOpen(true); setCur((Q.get('q') ?? '').trim() ? 0 : -1);
    setDrop(Q.get('scope') === 'all');
    input.current?.focus();
  }, [stamp, popped]);

  // the index, a moment after the typing stops
  useEffect(() => {
    if (!open_ || !qt) return;
    const ctl = new AbortController();
    const timer = setTimeout(() => {
      searchServer(qt, { project: sp?.id, agents: agentsKey && agentsKey.split(',').length < f.agents.length ? agentsKey.split(',') : null, limit: 100 }, ctl.signal)
        .then((a) => setAnswer({ key, a }))
        .catch(() => { /* not indexed yet, or the project is not in it: the local matches stand */ });
    }, DEBOUNCE_MS);
    return () => { clearTimeout(timer); ctl.abort(); };
  }, [open_, qt, sp?.id, agentsKey, key, f.agents.length]);

  useEffect(() => {
    if (!open_) return;
    const place = () => setTop(matchMedia('(max-width: 860px)').matches && box.current
      ? Math.round(box.current.getBoundingClientRect().bottom + 8) : undefined);
    place();
    window.addEventListener('resize', place);
    return () => window.removeEventListener('resize', place);
  }, [open_]);

  // -- what opens ----------------------------------------------------------------
  const go = useCallback((what: 'c' | 'a' | 'p', x: FrontSession | FrontArtifact | FrontProject, hit?: Found['hit']) => {
    // the search closes, but the address it was opened at keeps it
    setOpen(false); setMore(null); setQ('');
    if (what === 'c') { const s = x as FrontSession; open(sessionAt(s.project, s.id, [], hit ? { at: hit.at, hl: hit.words } : {}), { from: FROM_SEARCH }); }
    else if (what === 'a') { const a = x as FrontArtifact; open(fileAt(a.project, artifactAddress(a)), { from: FROM_SEARCH }); }
    else open(projectAt((x as FrontProject).id), { from: FROM_SEARCH });
  }, []);

  const showAll = useCallback((lens: 'sessions' | 'artifacts') => {
    const keep = { ...show };
    close(true);
    if (sp) {
      const here = currentRoute();
      const tab = projectAt(sp.id, { tab: lens });
      if (here.page === 'project' && here.project === sp.id) replace(tab); else open(tab);
      return;
    }
    if (onShowAll) { onShowAll(lens, keep); return; }
    const agents = f.agents.every((a) => keep[a]) ? [] : f.agents.filter((a) => keep[a]);
    open(frontRoute(lens, agents), { state: { front: { scroll: true } } });
  }, [show, close, sp, onShowAll, f.agents]);

  // -- the groups ----------------------------------------------------------------
  const items: Array<() => void> = [];
  const item = (fn: () => void) => { items.push(fn); return items.length - 1; };
  const rowProps = (i: number) => ({ cls: 'qx', cur: i === cur, onHover: () => { if (i !== cur) setCur(i); } });
  const groups: Array<[string, number | null, ReactNode[], ReactNode]> = [];
  if (open_) {
    const moreBtn = (label: string, fn: () => void, k: string) => {
      const i = item(fn);
      return <button type="button" key={k} className="more qx" data-cur={i === cur ? 'true' : undefined}
        onMouseMove={() => { if (i !== cur) setCur(i); }} onClick={fn}>{label}</button>;
    };
    if (!qt) {   // the latest of each, one click from anywhere
      const cs = f.data.sessions.filter((s) => (!sp || s.project === sp.id) && on(s.agent) && !s.by_agent).slice(0, 5);
      const as = f.data.artifacts.filter((a) => (!sp || a.project === sp.id) && Object.keys(a.agents).some(on)).slice(0, 5);
      // files first: the user is usually looking for the thing
      groups.push([t('front.lens.artifacts'), null,
        as.map((a) => { const i = item(() => go('a', a)); return <ArtifactRow key={a.path} a={a} proj={!sp} onOpen={() => go('a', a)} {...rowProps(i)} />; }),
        moreBtn(t('front.showAllPlain'), () => showAll('artifacts'), 'all-a')]);
      groups.push([t('front.lens.sessions'), null,
        cs.map((s) => { const i = item(() => go('c', s)); return <SessionRow key={s.id} s={s} proj={!sp} tokens={false} sub={false} onOpen={() => go('c', s)} {...rowProps(i)} />; }),
        moreBtn(t('front.showAllPlain'), () => showAll('sessions'), 'all-c')]);
    } else {
      const local = searchLocal(qt, f, on, sp?.id ?? null);
      const now = answer && answer.key === key ? answer.a : null;
      const convs = now ? mergeSessions(qt, local.convs, now, f, on, sp?.id ?? null) : personFirst(local.convs);
      const files = mergeFiles(local.arts, now, f, on, sp?.id ?? null);
      // `total`: how many there are, the index's count beyond the rows it sent
      const grp = <T,>(k: Group, label: string, list: T[], row: (x: T, i: number) => ReactNode, openIt: (x: T) => void, total = list.length) => {
        const whole = more === k, top5 = list.slice(0, whole ? 200 : 5);
        const rows = top5.map((x) => row(x, item(() => openIt(x))));
        groups.push([label, total, rows, !whole && list.length > 5
          ? moreBtn(t('front.showAll', { n: fmtN(total) }), () => { setMore(k); setCur(-1); input.current?.focus(); }, 'more-' + k)
          : null]);
      };
      const beyond = (n: number | undefined, sent: number) => Math.max(0, (n ?? 0) - sent);
      // files first: the user is usually looking for the thing
      grp('arts', t('front.lens.artifacts'), files,
        (x, i) => <ArtifactRow key={x.a.path} a={x.a} q={qt} snip={x.snip ? snipFrom(x.snip, qt) : ''} proj={!sp}
          onOpen={() => go('a', x.a)} {...rowProps(i)} />, (x) => go('a', x.a),
        files.length + beyond(now?.artifacts_total, now?.artifacts.length ?? 0));
      grp('convs', t('front.lens.sessions'), convs,
        (x, i) => <SessionRow key={x.s.id} s={x.s} q={qt} snip={x.snip} byProject={x.rank === 2} proj={!sp} tokens={false} sub={!!x.sub}
          onOpen={() => go('c', x.s, x.hit)} {...rowProps(i)} />,
        (x) => go('c', x.s, x.hit), convs.length + beyond(now?.sessions_total, now?.sessions.length ?? 0));
      if (!sp) grp('projects', t('front.lens.projects'), local.projs,
        (p, i) => <ProjectRow key={p.id} p={p} q={qt} onOpen={() => go('p', p)} {...rowProps(i)} />, (p) => go('p', p));
    }
  }
  const itemsRef = useRef(items);
  itemsRef.current = items;
  const curRef = useRef(cur);
  curRef.current = cur;
  const shown = groups.filter((g) => g[2].length);

  // the cursor stays on the list
  useEffect(() => { if (cur >= items.length) setCur(items.length - 1); });
  useEffect(() => {
    box.current?.querySelector('.qp [data-cur="true"]')?.scrollIntoView({ block: 'nearest' });
  }, [cur]);

  // -- keys ------------------------------------------------------------------------
  useEffect(() => {
    const keyDown = (e: KeyboardEvent) => {
      const inQ = e.target === input.current;
      if ((e.metaKey || e.ctrlKey) && !e.altKey && (e.key === 'k' || e.key === 'K')) {
        e.preventDefault(); if (inQ) input.current?.select(); else focus(); return;
      }
      const el = e.target as HTMLElement;
      if (!inQ) {
        if (e.key === '/' && !e.metaKey && !e.ctrlKey && !e.altKey && !/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) && !el.isContentEditable) {
          e.preventDefault(); focus();
        }
        return;
      }
      if (e.isComposing) return;
      const it = itemsRef.current;
      if (e.key === 'Escape') { e.preventDefault(); close(true); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!stRef.current.open) { setOpen(true); return; }
        if (!it.length) return;
        setCur((c) => (e.key === 'ArrowDown' ? (c + 1) % it.length : c <= 0 ? it.length - 1 : c - 1));
      } else if (e.key === 'Enter') {
        e.preventDefault();
        const fn = it[curRef.current] ?? (stRef.current.q.trim() ? it[0] : undefined);
        if (fn) fn();
      } else if (e.key === 'Backspace' && !(e.target as HTMLInputElement).value && scope && !stRef.current.drop) {
        e.preventDefault(); setDrop(true); setMore(null);
      }
    };
    /* a press inside the panel keeps the focus in the field; a press anywhere else closes it */
    const down = (e: MouseEvent) => {
      const tg = e.target as Element;
      if (!box.current?.contains(tg)) { setOpen((o) => { if (o) setMore(null); return false; }); return; }
      if (tg.closest('.qp') || tg.closest('.chip')) e.preventDefault();
    };
    document.addEventListener('keydown', keyDown, true);
    document.addEventListener('mousedown', down, true);
    return () => { document.removeEventListener('keydown', keyDown, true); document.removeEventListener('mousedown', down, true); };
  }, [close, focus, scope]);

  // kept to a project: the agents with sessions there (the project page's rule)
  const spSessions = sp ? f.projects.get(sp.id)?.sessions : null;
  const ags = spSessions ? agentsHere(f.agents, (a) => spSessions[a] ?? 0) : f.listed;
  const toggle = (a: string) => {
    setShow((s) => tapAgent(ags, s, a));
    setCur(qt ? 0 : -1); input.current?.focus();
  };
  const filt = <AgentFilter show={show} attr="data-qagent" onToggle={toggle} agents={ags} />;

  return (
    <div className="qs" ref={box} data-open={open_} data-filled={!!q} data-quiet={quiet || undefined} data-testid="search">
      <label className="qf">
        <SearchIcon />
        {sp && (
          <span className="chip" title={sp.name} data-testid="search-chip"><span>{sp.name}</span>
            <button type="button" aria-label={t('shell.search.everywhere')} tabIndex={quiet && !open_ ? -1 : undefined}
              onClick={(e) => { e.preventDefault(); setDrop(true); setMore(null); focus(); }}><Ic n="x" s={12} w={2.2} /></button></span>
        )}
        <input ref={input} className="qi" type="text" placeholder={t('front.search')} autoComplete="off" spellCheck={false}
          aria-label={t('front.search')} aria-keyshortcuts="/ Meta+K Control+K" aria-autocomplete="list" aria-expanded={open_} value={q}
          data-testid="search-input"
          onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => { if (!box.current?.contains(document.activeElement)) { setOpen(false); setMore(null); } }, 0)}
          onChange={(e) => { setQ(e.target.value); setMore(null); setOpen(true); setCur(e.target.value.trim() ? 0 : -1); }} />
        <kbd aria-hidden="true">/</kbd>
      </label>
      <div className="qp" role="listbox" aria-label={t('shell.search.label')} hidden={!open_} style={top != null ? { top } : undefined}
        data-testid="search-panel">
        {shown.length ? shown.map(([label, n, rows, moreB], i) => (
          <div className="qg" key={label}>
            <div className="qg-h"><span>{label}</span>{n != null && <span className="n">{fmtN(n)}</span>}{i === 0 && filt}</div>
            {rows}{moreB}
          </div>
        )) : (
          <div className="qg"><div className="qg-h">{filt}</div><div className="empty">{t('front.nothingFound')}</div></div>
        )}
      </div>
    </div>
  );
}
