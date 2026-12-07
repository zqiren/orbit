// SPDX-License-Identifier: GPL-3.0-or-later
//
// The launcher's panel (prototypes/launcher/index.html, the panel): three tabs, each one flat list newest first,
// narrowed by typing; a project (or a folder) is a filter and a place to start; an agent is a mark on a row and a
// choice at the moment of starting. A continue, or a new session with nothing typed, opens the agent in its own
// interface and sends no typed text. The Sessions tab's first row is a text area, always open (prototypes/launcher/
// send, option O; docs/architecture.md §35): the caret is in it as the panel opens, a task typed there is sent to the
// agent of its foot line as a new session's first message, in the foot line's project, opened behind the person; its
// search is the magnifier or ⌘F. The rows, the picker and the tooltips are the prototype's markup and classes
// (launcher.css); the data is the launcher's feed (feed.ts), paged as the list scrolls. Read (prototypes/launcher/read,
// row A and all read 1; docs/architecture.md §40): a check sign on the selected row that can be read, a double check in
// the top bar while one can, ⇧⌘U and ⌥⇧⌘U.
//
// The selected row is the one the pointer moved onto, or the one the arrow keys moved to (from wherever it is): it
// has the full highlight and its action hint, in all three tabs. Only real movement selects (pointerMoved): a
// pointer at rest does not take the selection while the list scrolls under it or the arrow keys move it. A press on
// the top bar's empty part drags the panel and the mark together (the window does it: {do: 'drag'}).

import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { inSlotOrder } from '../shared/agents';
import { fileAt, formatHash } from '../shared/router';
import { inShell, log, send } from './bridge';
import * as feed from './feed';
import {
  addPage, agentsChanged, ago, appOnly, cursorAt, ddCursor, ddKey as lineKey, ddStep, hostAway, quietLine, refusalOf, rowKey, DOT, filterOf,
  fitPicker, inFilter, kindOf, limits, lineAsk, lineStatus, markState, marked, ownReady, pickable,
  pickerCur, pickerItems, placeTip, pointerMoved, quota, relDir, routeWords, saidCut, saidShown, startCur, toMs, twins, whenShort,
  fitFolderLine, folderLine, words, footAgent, footSpot, taskHeight, taskItems, taskKey, taskOff, readable, readKey, readRow,
  CAP, END_L, OPEN_L, REST_MS, compose, fitPrefix, mayOpen, openFit, splitFirst, keyWaits, settled, typing, TYPED0,
  type Box, type Cur, type DDItem, type FAgent, type FArtifact, type FProject, type FSession, type Filter, type Limit, type Place,
  type Opened, type RBlock, type Shown, type Spot, type Tab, type Typing, type TypingEvent,
} from './logic';
import { amark, appMark, esc, folderTile, ICON, kindMark, LOGO, newHead, plainTile, projHead, trimIcon } from './marks';
import type { LKey, LText } from './strings';

const PAGE = 50;
/** The other-place control's tile (the row's own mark is 22). */
const OP_PX = 18;
const POLL_MS = 1500;
/** Read's keys, shown in its signs' tooltips (logic.ts readKey). */
const KEY_ONE = '⇧⌘U', KEY_ALL = '⌥⇧⌘U';
const Q = new URLSearchParams(location.search);
/** Outside the launcher's window every start and reveal is a dry run; inside it, only with ?dry=1. */
const DRY = !inShell() || Q.get('dry') === '1';
const HOME = Q.get('home');
/** Whether an input event is part of a composition: its isComposing, or a composition's own kind of input. False
 *  only for an ordinary edit (typed, deleted, pasted) outside one; not known (no kind) for anything else. */
const composingInput = (ev: Event): boolean | undefined => {
  const ie = ev as InputEvent;
  return typeof ie.inputType === 'string' && ie.inputType ? ie.isComposing || /composition/i.test(ie.inputType) : undefined;
};
/** A key as the panel acts on it: pressed, or waiting for the answer to the words typed (logic.ts keyWaits). */
type Key = { key: string; shiftKey: boolean; preventDefault: () => void };

/** Where a new session starts: a project, a folder in none, or no project at all (`plain`: the agent opened plainly,
 *  feed.startPlain). */
type Target = { project: string; folder: string | null; name: string } | { folder: string; name: string }
  | { plain: true; name: string };
const PLAIN: Target = { plain: true, name: '' };
/** The Sessions tab's first row, "New session": index -1 of the selection, above the first session (where the cursor
 *  starts, so Enter on opening the panel still continues the newest session); not one of the list's rows, so never
 *  counted or paged. Its tile anchors its picker, as a project's does. */
const NEW_I = -1;
/** The text area's foot line: its agent's tile and its project's, which their short lists hang off. */
const AG_SEL = '.ft .c-ag .mk';
const PJ_SEL = '.ft .c-pr .mk';
/** The cursor at an index, put there by the panel (not held on a row). */
const AT = (i: number): Cur => ({ i, key: null });
/** The picker: `sp` is where the continued session ran (its own agent's line opens there, ticked); `pref` the agent a
 *  new session is preselected in (the project's last). `ck`: the line the cursor is on, by what it is (logic.ts ddKey),
 *  so the agents read again under an open picker move neither the cursor nor what Enter starts to another agent.
 *  `pick`: the foot line's agent, chosen (nothing starts); `proj`: the foot line's project list (`ck`: spotKey). */
interface DD { anchor: string; mode: 'cont' | 'fresh' | 'pick' | 'proj'; s?: FSession; target?: Target; ck: string | null; sp?: Place | null; pref?: string }
/** A foot-line project by what it is (the project list's cursor). */
const spotKey = (s: Spot): string => (!s ? '-' : 'project' in s ? 'p:' + s.project : 'f:' + s.folder);
/** Where a launch with nothing typed starts, for the foot line's project. */
const spotTarget = (s: Spot): Target => (!s ? PLAIN : 'project' in s ? { project: s.project, folder: null, name: s.name }
  : { folder: s.folder, name: s.name });
/** The text area's line height, for the caret's last line (launcher.css .cmp > textarea). */
const TA_LH = 18;
/** Whether the host answered a read: `null`, it did; else what the read threw. */
type Heard = { current: (err: unknown) => void };
interface ListState {
  key: string; rows: (FSession | FArtifact | FProject)[]; total: number; complete: boolean; fetched: number; done: boolean; now: string;
}
const EMPTY = (key: string): ListState => ({ key, rows: [], total: 0, complete: false, fetched: 0, done: false, now: new Date().toISOString() });
/** The selected session row opened to its result (docs/architecture.md §41, option C): its session, the line it was
 *  opened on (`reply`: a new line closes it), the row's own line now (the opening's first line), what shows beneath,
 *  who opened it (the pointer's rest or the keys'), whether it opened with motion, and whether its check sign was there
 *  (a read takes it away, and the line's room changes: it opens again in place). */
interface Open { ref: string; reply: string; line: string; shown: Opened; by: 'ptr' | 'key'; anim: boolean; rd: boolean }
/** The opened words' line height (launcher.css .xb), and what sits left and right of them in the row (.item > .xp). */
const XB_LH = 18, XP_SIDES = 64, XP_TOP = 44;
const blockHtml = (b: RBlock | Shown): string => (b.m
  ? `<div class="xbl"><i class="xm">${esc(b.m)}</i><span class="xt">${esc(b.t ?? '')}</span></div>`
  : `<div class="xbp"><span class="xt">${esc(b.t ?? '')}</span></div>`);

function useTheme(): 'light' | 'dark' {
  const [t, setT] = useState<'light' | 'dark'>(() => (document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'));
  useEffect(() => {
    const mo = new MutationObserver(() => setT(document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => mo.disconnect();
  }, []);
  return t;
}

/** The caret is on the text's last line as drawn (wrapped lines counted): a mirror of the text area, the same width,
 *  font and wrapping, a mark at the caret (the prototype's caretOnLastLine). */
function caretOnLastLine(el: HTMLTextAreaElement): boolean {
  const v = el.value, pos = el.selectionEnd;
  if (v.indexOf('\n', pos) >= 0) return false;
  const cs = getComputedStyle(el), m = document.createElement('div');
  for (const k of ['fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing', 'whiteSpace', 'overflowWrap', 'wordBreak'] as const) m.style[k] = cs[k];
  Object.assign(m.style, { position: 'absolute', visibility: 'hidden', left: '-9999px', top: '0', width: el.clientWidth + 'px', padding: '0', border: '0' });
  const mk = document.createElement('span');
  mk.textContent = '​';
  m.append(document.createTextNode(v.slice(0, pos)), mk, document.createTextNode(v.slice(pos)));
  document.body.appendChild(m);
  const last = mk.offsetTop + TA_LH >= m.scrollHeight - 1;
  m.remove();
  return last;
}

/** The match marked in a text. */
function Hl({ text, ws }: { text: string; ws: string[] }) {
  return <>{marked(text, ws).map((s, i) => (s.hit ? <mark className="hit" key={i}>{s.t}</mark> : <Fragment key={i}>{s.t}</Fragment>))}</>;
}

const Raw = ({ html, cls, tag = 'span', ...rest }: { html: string; cls?: string; tag?: 'span' | 'button' } & Record<string, unknown>) => {
  const T = tag;
  return <T className={cls} dangerouslySetInnerHTML={{ __html: html }} {...rest} />;
};

// ---------------------------------------------------------------- one tab's list, paged

/** `open`: the panel is open. Closed, it reads its list again for nothing: neither while the index fills nor after a
 *  failed read (opening it reads the list afresh). */
function useList(tab: Tab, q: string, filter: Filter | null, stamp: number, heard: Heard, open: boolean) {
  const routeQ = routeWords(q, filter);
  const key = `${tab}|${routeQ}|${filter ? filter.kind + ':' + ('id' in filter ? filter.id : filter.folder) : ''}|${stamp}`;
  const [st, setSt] = useState<ListState>(() => EMPTY(key));
  const busy = useRef(false);
  const live = useRef(key);
  live.current = key;
  const openNow = useRef(open);
  openNow.current = open;

  // Pages from `from` (the server's offset) until `want` rows in the filter are added or the list ends.
  const fetchFrom = useCallback(async (base: ListState, want: number, signal?: AbortSignal): Promise<ListState> => {
    let s = base;
    for (let n = 0; n < 6 && !s.done; n++) {
      const got = await feed.list(tab, routeQ, s.fetched, PAGE, signal);
      const keep = got.rows.filter((r) => inFilter(r as never, filter));
      const fetched = s.fetched + got.rows.length;
      s = { ...s, rows: addPage(s.rows, keep), total: got.total, complete: got.complete, fetched,
        done: fetched >= got.total || got.rows.length < PAGE, now: got.now };
      if (s.rows.length - base.rows.length >= want) break;
    }
    return s;
  }, [tab, routeQ, filter]);

  // A new list: from the top (a short wait while typing, so each word is one request). A failed read leaves the list
  // as it was and is made again every POLL_MS while this list is the one wanted and the panel is open (the host gone,
  // or restarting, as the panel opened: the list catches up once it is back).
  useEffect(() => {
    const ctl = new AbortController();
    let t: ReturnType<typeof setTimeout>;
    const again = () => { if (openNow.current) read(); };
    const read = () => {
      busy.current = true;
      fetchFrom(EMPTY(key), PAGE, ctl.signal)
        .then((s) => { heard.current(null); if (live.current === key) setSt(s); })
        .catch((err) => { if (!ctl.signal.aborted) { heard.current(err); if (openNow.current) t = setTimeout(again, POLL_MS); } })
        .finally(() => { busy.current = false; });
    };
    t = setTimeout(read, q ? 60 : 0);
    return () => { clearTimeout(t); ctl.abort(); };
  }, [key, fetchFrom, q]);

  // While the index is still being built the list simply fills in: read the shown part again until complete, while
  // the panel is open.
  useEffect(() => {
    if (!open || st.key !== key || st.complete) return;
    const t = setTimeout(() => {
      if (busy.current) return;
      busy.current = true;
      fetchFrom(EMPTY(key), Math.max(PAGE, st.rows.length))
        .then((s) => {
          heard.current(null);
          if (live.current === key) setSt(s.rows.length >= st.rows.length || s.complete ? s : { ...st, now: s.now, complete: false });
        })
        .catch((err) => { heard.current(err); setSt((x) => ({ ...x })); })
        .finally(() => { busy.current = false; });
    }, POLL_MS);
    return () => clearTimeout(t);
  }, [st, key, fetchFrom, open]);

  const more = useCallback(() => {
    if (busy.current || st.key !== key || st.done) return;
    busy.current = true;
    fetchFrom(st, PAGE)
      .then((s) => { heard.current(null); if (live.current === key) setSt(s); })
      .catch((err) => { heard.current(err); /* try again on the next scroll */ })
      .finally(() => { busy.current = false; });
  }, [st, key, fetchFrom]);

  const shown = st.key === key ? st : null;
  // While a new list loads, the last one stays (no flash of an empty panel).
  const last = useRef<ListState>(st);
  if (shown) last.current = shown;
  const same = last.current.key.split('|')[0] === tab;
  return { st: shown ?? (same ? last.current : EMPTY(key)), ready: !!shown, more, setSt, key };
}

// ---------------------------------------------------------------- the panel

export default function Panel({ t, days }: { t: LText; days: string[] }) {
  const shell = inShell();
  const theme = useTheme();
  const [open, setOpen] = useState(!shell);
  const [stamp, setStamp] = useState(0);
  const [tab, setTabS] = useState<Tab>(() => (({ sessions: 's', artifacts: 'a', projects: 'p' } as Record<string, Tab>)[Q.get('tab') ?? ''] ?? 's'));
  // The search field's text (`q`, what it shows) and the text the list is for (`sq`): the same, except while an input
  // method composes, when the list stays the one for the text before the composition began (logic.ts `typing`).
  const [qTyping, setQTyping] = useState<Typing>(TYPED0);
  const q = qTyping.box, sq = settled(qTyping), composing = qTyping.held != null;
  /** The panel sets the search field itself (cleared, emptied as it opens): the caller puts the cursor where it wants. */
  const qSet = useRef(false);
  const sqNow = useRef(sq);
  sqNow.current = sq;
  const setQ = (v: string) => { if (sqNow.current !== v) qSet.current = true; setQTyping((x) => typing(x, { e: 'set', value: v })); };
  const qType = (ev: TypingEvent) => setQTyping((x) => typing(x, ev));
  const [find, setFind] = useState(false);
  const [filter, setFilterS] = useState<Filter | null>(null);
  const [cur, setCurS] = useState<Cur>(AT(0));
  const [agentsList, setAgents] = useState<FAgent[]>([]);
  const [agentsNow, setAgentsNow] = useState<string>(new Date().toISOString());
  /** The terminal a command line opens in, by its name (the other-place control's tooltip). */
  const [termName, setTermName] = useState<string | null>(null);
  const [dd, setDd] = useState<DD | null>(null);
  /** The height the launcher's window can take under the panel's top (it tells it as the panel opens or lands). */
  const winRoom = useRef<number | null>(null);
  // ---- the one quiet line at the panel's foot. `away`: the host did not answer the last read (gone, or starting
  // again); any read it answers takes it away. `refused`: why the last start was refused, in the page's own words for
  // its kind; the person's next action takes it away (a key, a press in the panel, a tab, the panel opening again),
  // never a timer.
  const [away, setAway] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  const heard = useRef<(err: unknown) => void>(() => {});
  heard.current = (err) => { if (err == null) setAway(false); else if (hostAway(err)) setAway(true); };
  const { st, ready, more, setSt, key: listKey } = useList(tab, sq, filter, stamp, heard, open);
  const rows = st.rows;
  const nowMs = toMs(st.now) || toMs(agentsNow) || Date.now();
  const ws = words(sq);

  // ---- the text area (Sessions' first row): what is typed, the agent the person chose in its foot line (a line of
  // its picker: the agent, and its other place when → picked it; null: the default, logic.ts footAgent), and the
  // project they picked in its list (undefined: none picked, logic.ts footSpot). `top`: the newest session's project
  // as the panel opened (the default). The words stay when the panel closes without sending them (Esc, a continue).
  // As the search field: `task` is what the text area shows; the words typed (`typed`, what the foot line, the hint and
  // the send act on) leave out letters an input method is still composing (logic.ts `typing`).
  const [taTyping, setTaTyping] = useState<Typing>(TYPED0);
  const task = taTyping.box;
  const typed = settled(taTyping).trim().length > 0;
  const setTask = (v: string) => setTaTyping((x) => typing(x, { e: 'set', value: v }));
  const taType = (ev: TypingEvent) => setTaTyping((x) => typing(x, ev));
  const taskRef = useRef('');
  taskRef.current = task;
  const [chosen, setChosen] = useState<{ agent: string; place?: Place } | null>(null);
  const [spotPick, setSpotPick] = useState<Spot | undefined>(undefined);
  const [top, setTop] = useState<Spot>(null);
  const topSet = useRef(false);
  /** The projects used last (the project list's lines, before "No project"). */
  const [recent, setRecent] = useState<FProject[]>([]);
  const taComposing = useRef(false);
  const taEl = useRef<HTMLTextAreaElement>(null);

  const root = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const listEl = useRef<HTMLDivElement>(null);
  const qi = useRef<HTMLInputElement>(null);
  const ddEl = useRef<HTMLDivElement>(null);
  const tt = useRef<HTMLDivElement>(null);
  const lastPt = useRef<{ x: number; y: number } | null>(null);

  // ---- the agents (for the picker and the marks' room left). As the panel opens: what the host knows, at once, then
  // its fresh look at what is on the machine (an agent installed or removed since, room left), drawn in place when it
  // says something else. Nothing is read while the panel is closed. A failed read (the host gone or restarting) is
  // made again with the list's next answer, so Enter continues in the session's own agent once the host is back.
  const agentsFailed = useRef(false);
  const agentsShown = useRef<FAgent[]>([]);
  const loadAgents = useCallback((fresh = false) => {
    agentsFailed.current = false;
    const got = (a: Awaited<ReturnType<typeof feed.agents>>) => {
      heard.current(null);
      if (agentsChanged(agentsShown.current, a.agents)) { agentsShown.current = a.agents; setAgents(a.agents); }
      setAgentsNow(a.now); setTermName(a.terminal ?? null);
    };
    feed.agents().then((a) => { got(a); return fresh ? feed.agents(true).then(got) : undefined; })
      .catch((err) => { agentsFailed.current = true; heard.current(err); /* until then, the last ones (none: the marks show nothing) */ });
  }, []);
  useEffect(() => { loadAgents(true); }, [loadAgents, stamp]);
  useEffect(() => { if (agentsFailed.current) loadAgents(true); }, [st, loadAgents]);
  // While the host is away and the panel open, it is asked again every POLL_MS (the line goes once it answers); not
  // while the panel is closed.
  useEffect(() => {
    if (!away || !open) return;
    const t = setInterval(() => loadAgents(), POLL_MS);
    return () => clearInterval(t);
  }, [away, open, loadAgents]);
  const room = useCallback((slug: string) => agentsList.find((a) => a.slug === slug)?.room ?? null, [agentsList]);
  // The desktop apps' own icons, once each has loaded, cut to their own shape (until then, or when an app has none:
  // the window glyph on a plain tile, or the agent's own mark for an agent that is only its app).
  const [icons, setIcons] = useState<Record<string, string>>({});
  const tried = useRef(new Set<string>());
  useEffect(() => {
    for (const a of agentsList) {
      if (!a.places?.includes('app') || tried.current.has(a.slug)) continue;
      tried.current.add(a.slug);
      const im = new Image();
      im.onload = () => setIcons((x) => ({ ...x, [a.slug]: trimIcon(im) }));
      im.onerror = () => tried.current.delete(a.slug);    // asked again with the next list of agents
      im.src = feed.appIconUrl(a.slug);
    }
  }, [agentsList]);
  const mstate = useCallback((slug: string) => markState(room(slug), nowMs), [room, nowMs]);

  // ---- the window opens and closes the panel
  useEffect(() => {
    (window as unknown as { orbitPanel: object }).orbitPanel = {
      opened: () => {
        lastPt.current = null;
        starting.current = false;   // a start that never answered does not hold the next one
        // the words kept (Esc, a continue): the text area is the selected row, with what was chosen for them;
        // none: the newest session selected, the foot line at its defaults
        const kept = taskRef.current.trim().length > 0;
        if (!kept) { setChosen(null); setSpotPick(undefined); }
        topSet.current = false;
        setOpen(true); setQ(''); setFind(false); setTabS('s'); setCurS(AT(kept ? NEW_I : 0)); setDd(null); setRefused(null); setStamp((x) => x + 1);
        if (listEl.current) listEl.current.scrollTop = 0;
        setTimeout(() => focusTask(), 0);
      },
      // a composition the closing ended, or that never says it ended, is over: the panel acts on what each field shows
      closed: () => {
        setOpen(false); setDd(null); setRefused(null); hideTip(); pend.current = null;
        const v = qi.current?.value, w = taEl.current?.value;
        setQTyping((x) => typing(x, { e: 'end', value: v ?? x.box }));
        setTaTyping((x) => typing(x, { e: 'end', value: w ?? x.box }));
        taComposing.current = false;
      },
      room: (h: number) => { winRoom.current = Number.isFinite(+h) && +h > 0 ? +h : null; },
    };
    send({ do: 'ready' });
  }, []);  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const set = () => { document.documentElement.dataset.live = String(open && !document.hidden); };
    set();
    document.addEventListener('visibilitychange', set);
    return () => document.removeEventListener('visibilitychange', set);
  }, [open]);
  // Where typing goes: in Sessions the text area (the caret at the end of what is typed), unless the search is open;
  // in the other tabs the search field, as built. Put there whenever the panel opens, the tab changes or the search
  // opens or closes.
  const findOn = find || !!q;
  useEffect(() => {
    if (!open) return;
    if (tab === 's' && !findOn) focusTask(); else qi.current?.focus();
  }, [open, tab, findOn]);  // eslint-disable-line react-hooks/exhaustive-deps
  // The newest session's project, the foot line's default, as the list first arrives once the panel opened (a list
  // read again later, a search or a filter never move it).
  useEffect(() => {
    // (read: a page arrived, or the list ended with none; a list not read yet is empty and says nothing)
    if (topSet.current || tab !== 's' || sq || filter || !ready || !(st.fetched > 0 || st.done)) return;
    topSet.current = true;
    const r = rows[0] as FSession | undefined;
    setTop(r?.project ? { project: r.project, name: r.place ?? r.project } : null);
  }, [ready, rows, tab, sq, filter, st.fetched, st.done]);
  // The project list's lines: the projects used last, read as the panel opens.
  useEffect(() => {
    if (!open) return;
    feed.list('p', '', 0, 6).then((g) => setRecent(g.rows as FProject[])).catch(() => { /* none: only "No project" */ });
  }, [open, stamp]);
  // One line tall when empty, growing to six lines, then it scrolls inside itself (logic.ts taskHeight).
  useLayoutEffect(() => {
    const el = taEl.current;
    if (!el) return;
    el.style.height = '0px';
    const g = taskHeight(el.scrollHeight, TA_LH);
    el.style.height = g.h + 'px';
    el.style.overflowY = g.scroll ? 'auto' : 'hidden';
  }, [task, tab]);

  /** The caret in the text area, at the end of what is typed (only where it is not already). */
  function focusTask() {
    const el = taEl.current;
    if (!el || document.activeElement === el) return;
    el.focus();
    el.setSelectionRange(el.value.length, el.value.length);
  }
  /** The caret where typing goes now: the text area in Sessions while its search is closed, else the search field. */
  function focusWhere() {
    if (tab === 's' && !findOn) focusTask(); else qi.current?.focus();
  }

  // ---- the panel's height, for the window
  const lastH = useRef(0);
  useLayoutEffect(() => {
    const el = panel.current;
    if (!el || !shell) return;
    const ro = new ResizeObserver(() => {
      const h = Math.ceil(el.getBoundingClientRect().height);
      if (h !== lastH.current) { lastH.current = h; send({ do: 'size', h: String(h) }); }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [shell]);

  // ---- new words for the list, typed in the search field (or a composition there ended): the picker closes, the
  // cursor goes to the newest row and the list to its top. Not while an input method composes: the list is unchanged
  // then. When the panel set the field itself (Escape, opening, ⌘N) it put the cursor where it wanted.
  const sqWas = useRef(sq);
  useLayoutEffect(() => {
    if (sqWas.current === sq) return;
    sqWas.current = sq;
    if (qSet.current) { qSet.current = false; return; }
    setDd(null); setCurS(AT(0));
    if (listEl.current) listEl.current.scrollTop = 0;
  }, [sq]);

  // ---- selection: the arrow keys, or the pointer moving onto a row
  /** The first index the cursor can take: the "New session" row in Sessions, else the first row. */
  const lo = tab === 's' ? NEW_I : 0;
  // The cursor is held on the row the person put it on, so a list read again under it (a new session on top, the
  // index filling, the panel's fresh read as it opens) moves neither the highlight nor what Enter acts on to another
  // row (logic.ts cursorAt). Put there by the panel itself, it stays on the newest row.
  const keys = useMemo(() => rows.map(rowKey), [rows]);
  const curOk = cursorAt(keys, cur, lo);
  /** The cursor on row `i`, held on that row. */
  const pinCur = (i: number) => setCurS({ i, key: keys[i] ?? null });
  const onListMove = (e: React.PointerEvent) => {
    const at = { x: e.screenX, y: e.screenY }, moved = pointerMoved(lastPt.current, at);
    lastPt.current = at;
    if (!moved || dd) return;
    const item = (e.target as Element).closest('.item') as HTMLElement | null;
    moveBy.current = 'ptr';
    if (item && +item.dataset.i! !== curOk) pinCur(+item.dataset.i!);
    // the pointer moving at all starts the rest again; a rest on the row's own controls is theirs (their tips)
    if (item && item.classList.contains('s') && !(e.target as Element).closest('.am, .pj, .rd')) restart('ptr');
    else clearTimeout(restT.current);
  };
  const setCur = (i: number, scroll = false) => {
    const n = Math.max(lo, Math.min(i, rows.length - 1));
    moveBy.current = 'key';
    pinCur(n);
    if (scroll) requestAnimationFrame(() => listEl.current?.querySelector(`.item[data-i="${n}"]`)?.scrollIntoView({ block: 'nearest' }));
  };
  const setTab = (k: Tab) => {
    if (k === tab) return;
    setDd(null); setRefused(null); setTabS(k); setCurS(AT(k === 's' && typed ? NEW_I : 0));
    if (listEl.current) listEl.current.scrollTop = 0;
  };
  const setFilter = (f: Filter | null) => {
    setDd(null); setFilterS(f); setCurS(AT(tab === 's' && typed ? NEW_I : 0));
    if (listEl.current) listEl.current.scrollTop = 0;
    focusWhere();
  };

  // ---- the selected row opens to its result (docs/architecture.md §41; prototypes/launcher/result, option C "over
  // the row", "Opening + ending"). Once the selection has rested REST_MS on a session row (the pointer still on it, or
  // the keys put it there), the row's surface grows down over the rows beneath and shows up to CAP lines of the agent's
  // final message, read from the host as it opens (feed.result; the list's pages carry only the line). Any move closes
  // it at once. Never: a row whose whole line is in sight, a row whose line is a search's found sentence, a row its
  // picker holds (a click on its tile, until the selection moves), the other tabs.
  const [opened, setOpened] = useState<Open | null>(null);
  const [grown, setGrown] = useState(false);
  const restT = useRef<number | undefined>(undefined);
  const held = useRef(false);
  /** What moved the selection last: the pointer, the keys, or (null) the panel itself (opening, a list read again). */
  const moveBy = useRef<'ptr' | 'key' | null>(null);
  /** Each session's result as last read (by the line it was made from). */
  const results = useRef(new Map<string, { reply: string | null; blocks: RBlock[] }>());
  const now = useRef({ tab, rows, curOk, ws, dd, open, opened });
  now.current = { tab, rows, curOk, ws, dd, open, opened };
  const closeOpen = useCallback(() => { clearTimeout(restT.current); setOpened(null); setGrown(false); }, []);
  /** What the row shows opened, measured at its width: its own line (as much of the result's first block as fits),
   *  and the blocks beneath (logic.ts compose). Null when nothing is left to show. */
  const planFor = (ref: string, blocks: RBlock[]): { line: string; shown: Opened } | null => {
    const item = listEl.current?.querySelector<HTMLElement>(`.item.s[data-key="${CSS.escape(ref)}"]`);
    const t2 = item?.querySelector<HTMLElement>('.row .t2'), p = panel.current;
    if (!item || !t2 || !p || !blocks.length) return null;
    const ln = document.createElement('span');
    ln.className = 'xprobe ln';
    const cs = getComputedStyle(t2);
    ln.style.font = cs.font;
    ln.style.letterSpacing = cs.letterSpacing;
    p.appendChild(ln);
    const first = Array.from(blocks[0].t ?? ''), w = t2.clientWidth;
    const k = fitPrefix(first.join(''), (n) => { ln.textContent = first.slice(0, n).join(''); return ln.getBoundingClientRect().width <= w + 0.5; });
    ln.remove();
    const { line, rest } = splitFirst(blocks, k);
    if (!rest.length) return null;
    const box = document.createElement('div');
    box.className = 'xb xprobe';
    box.style.width = item.clientWidth - XP_SIDES + 'px';
    box.innerHTML = rest.map(blockHtml).join('');
    p.appendChild(box);
    const lines = [...box.children].map((e) => Math.max(1, Math.round((e.querySelector('.xt')?.getBoundingClientRect().height ?? XB_LH) / XB_LH)));
    box.remove();
    const shown = compose(rest, lines, CAP - 1, OPEN_L - 1, END_L);
    return shown.length ? { line, shown } : null;
  };
  /** The rest elapsed: the selected row opens, if it may (looked at now, not when the rest began). */
  const tryOpen = (by: 'ptr' | 'key') => {
    const L = now.current;
    if (L.tab !== 's' || L.dd || !L.open || held.current || L.curOk < 0) return;
    const s = L.rows[L.curOk] as FSession | undefined;
    if (!s || !s.reply || L.opened?.ref === s.ref) return;
    const t2 = listEl.current?.querySelector<HTMLElement>(`.item.s[data-key="${CSS.escape(s.ref)}"] .row .t2`);
    if (!t2 || !mayOpen(s, { said: saidShown(s.title, s.said, L.ws), overflow: t2.scrollWidth > t2.clientWidth + 1 })) return;
    const go = (got: { reply: string | null; blocks: RBlock[] }) => {
      const M = now.current, x = M.rows[M.curOk] as FSession | undefined;
      // still the selected row, as it was, and nothing else holds it
      if (!x || x.ref !== s.ref || x.reply !== s.reply || got.reply !== s.reply || M.dd || held.current || M.tab !== 's' || !M.open) return;
      const plan = planFor(s.ref, got.blocks);
      if (plan) setOpened({ ref: s.ref, reply: s.reply as string, ...plan, by, anim: true, rd: readable(s) });
    };
    const have = results.current.get(s.ref);
    if (have && have.reply === s.reply) { go(have); return; }
    feed.result(s.ref).then((got) => { results.current.set(s.ref, got); go(got); })
      .catch(() => { /* not answered: the row stays as it is */ });
  };
  /** The rest starts again (every selection move, the pointer moving at all). */
  const restart = (by: 'ptr' | 'key') => {
    clearTimeout(restT.current);
    restT.current = window.setTimeout(() => tryOpen(by), REST_MS);
  };
  // The selection moved: what was open closes at once (and a row the picker held is free again); a move by the keys
  // starts the rest on the new row (the pointer's own move starts it, onListMove). Where the panel itself puts the
  // selection (the newest row as it opens) nothing opens until the person moves it.
  const selRef = tab === 's' && curOk >= 0 ? keys[curOk] ?? null : null;
  useEffect(() => {
    const by = moveBy.current;
    moveBy.current = null;
    held.current = false;
    if (now.current.opened && now.current.opened.ref !== selRef) closeOpen();
    if (by === 'key' && selRef) restart('key'); else if (by !== 'ptr') clearTimeout(restT.current);
  }, [selRef]);  // eslint-disable-line react-hooks/exhaustive-deps
  // A search typed, another tab or filter, the panel closing: closed.
  useEffect(() => { closeOpen(); }, [sq, tab, filter, open, closeOpen]);
  // A picker opening closes it; one opened on a session row (its tile, Tab) holds that row closed until the selection
  // moves.
  useEffect(() => {
    if (!dd) return;
    closeOpen();
    if (dd.mode === 'cont') held.current = true;
  }, [dd, closeOpen]);
  // The list read again under it: a new line for the row (or the row gone) closes it; a read that took its check sign
  // away gives its line more room, and it opens again in place, with no motion (it stays open and selected).
  useLayoutEffect(() => {
    if (!opened) return;
    const s = rows.find((r) => (r as FSession).ref === opened.ref) as FSession | undefined;
    if (!s || s.reply !== opened.reply) { closeOpen(); return; }
    if (readable(s) === opened.rd) return;
    const got = results.current.get(s.ref), plan = got ? planFor(s.ref, got.blocks) : null;
    if (plan) setOpened({ ...opened, ...plan, rd: readable(s), anim: false });
    else closeOpen();
  }, [rows]);  // eslint-disable-line react-hooks/exhaustive-deps
  // Its surface grows after it is drawn closed (the motion), or at once when it opens again in place.
  useEffect(() => {
    if (!opened) return;
    if (!opened.anim) { setGrown(true); return; }
    let r2 = 0;
    const r1 = requestAnimationFrame(() => { r2 = requestAnimationFrame(() => setGrown(true)); });
    return () => { cancelAnimationFrame(r1); cancelAnimationFrame(r2); };
  }, [opened?.ref, opened?.anim]);  // eslint-disable-line react-hooks/exhaustive-deps
  // Where it sits: as tall as its words; with no room beneath it in sight, it rises by what is missing (never above
  // the "New session" row); in a short list, where even that is not enough, the list grows beneath it, and the
  // launcher's window takes the panel's height as it does for the picker. Nothing is cut off.
  useLayoutEffect(() => {
    const l = listEl.current;
    if (!l) return;
    if (!opened) { if (l.style.minHeight) l.style.minHeight = ''; return; }
    const item = l.querySelector<HTMLElement>(`.item.s[data-key="${CSS.escape(opened.ref)}"]`);
    const xp = item?.querySelector<HTMLElement>(':scope > .xp');
    if (!item || !xp) return;
    l.style.minHeight = '';
    const h = XP_TOP + xp.scrollHeight, nw = l.querySelector<HTMLElement>('.item.nw');
    const fit = openFit(item.offsetTop, h, item.offsetHeight, { scroll: l.scrollTop, height: l.clientHeight },
      nw ? nw.offsetTop + nw.offsetHeight : 0);
    item.style.setProperty('--h', h + 'px');
    item.style.setProperty('--lift', fit.lift + 'px');
    let grow = fit.grow;
    if (grow && shell && winRoom.current && panel.current) {
      grow = Math.min(grow, Math.max(0, Math.floor(winRoom.current - panel.current.getBoundingClientRect().height)));
    }
    if (grow > 0) l.style.minHeight = l.clientHeight + grow + 'px';
  });
  const shownEl = (b: Shown | { sep: true }, k: number): ReactNode => {
    if ('sep' in b) return <div className="xsep" aria-hidden="true" key={k}>⋯</div>;
    const xt = <span className={`xt${b.clamp ? ' cl' : ''}`} style={b.clamp ? { WebkitLineClamp: b.clamp } : undefined}>{b.t}</span>;
    return b.m
      ? <div className={`xbl${b.cont ? ' cont' : ''}`} key={k}><i className="xm">{b.m}</i>{xt}</div>
      : <div className={`xbp${b.cont ? ' cont' : ''}`} key={k}>{xt}</div>;
  };

  // ---- a project's folder line, cut to its row by characters (fitFolderLine): its middle gives way, never its last
  // part. Measured again whenever a line's room changes (the row selected, the window's width, the fonts arriving).
  const [fits, setFits] = useState<Record<string, { head: string; tail: string }>>({});
  useLayoutEffect(() => {
    const el = listEl.current;
    if (!el || tab !== 'p') return;
    const cx = document.createElement('canvas').getContext('2d');
    if (!cx) return;
    const fit = () => {
      const next: Record<string, { head: string; tail: string }> = {};
      el.querySelectorAll<HTMLElement>('.item.p .fo[data-full]').forEach((fo) => {
        const box = fo.parentElement, id = fo.dataset.id;
        if (!box || !id) return;
        const cs = getComputedStyle(fo);
        cx.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
        next[id] = fitFolderLine(fo.dataset.full!, HOME, box.getBoundingClientRect().width - 1, (x) => cx.measureText(x).width);
      });
      setFits((was) => (JSON.stringify(was) === JSON.stringify(next) ? was : next));
    };
    fit();
    const ro = new ResizeObserver(fit);
    el.querySelectorAll('.item.p .t2').forEach((x) => ro.observe(x));
    let live = true;
    void document.fonts?.ready.then(() => { if (live) fit(); });
    return () => { live = false; ro.disconnect(); };
  }, [rows, tab]);

  // ---- the time column: as wide as its widest label, and what replaces it on the selected row (fitTime)
  const timeOf = useCallback((r: FSession | FArtifact | FProject) => ago(r.at, st.now, {
    now: t('launcher.now'), m: (n) => t('launcher.m', { n }), h: (n) => t('launcher.h', { n }), yest: t('launcher.yest'),
    d: (n) => t('launcher.d', { n }), w: (n) => t('launcher.w', { n }),
  }), [st.now, t]);
  const enterWord = tab === 'a' ? t('launcher.open') : tab === 'p' ? t('launcher.newS') : t('launcher.cont');
  useLayoutEffect(() => {
    const el = panel.current;
    if (!el) return;
    const pr = document.createElement('span');
    pr.className = 'probe';
    el.appendChild(pr);
    pr.innerHTML = `<span class="ew">${esc(enterWord)}</span>${ICON.enter}`;
    const e = pr.getBoundingClientRect().width;
    pr.innerHTML = `<span class="ew">${esc(t('launcher.newS'))}</span>${ICON.enter}`;
    const en = pr.getBoundingClientRect().width;
    let w = 0;
    for (const l of new Set(rows.map(timeOf))) { pr.textContent = l; w = Math.max(w, pr.getBoundingClientRect().width); }
    pr.remove();
    el.style.setProperty('--tcw', Math.ceil(w) + 'px');
    el.style.setProperty('--tce', Math.ceil(e) + 'px');
    el.style.setProperty('--tcn', Math.ceil(en) + 'px');
  }, [rows, timeOf, enterWord, t]);

  // ---- tooltips (an agent's room, the project filter, the door, the finder)
  const ttTimer = useRef<number | undefined>(undefined);
  const tipOn = useRef<Element | null>(null);
  /** What the picker's tip is over (a control, a meter, an abnormal line's sign or figure). */
  const ddTipOn = useRef<Element | null>(null);
  const hideTip = () => {
    clearTimeout(ttTimer.current); ddTipOn.current = null;
    if (tt.current) tt.current.dataset.show = 'false';
  };
  const rel = (r: DOMRect): Box => {
    const o = root.current!.getBoundingClientRect();
    return { left: r.left - o.left, top: r.top - o.top, right: r.right - o.left, bottom: r.bottom - o.top, width: r.width, height: r.height };
  };
  const showTip = (el: Element, html: string, where: 'up' | 'down' = 'up', delay = 380) => {
    clearTimeout(ttTimer.current);
    ttTimer.current = window.setTimeout(() => {
      const box = tt.current, p = panel.current;
      if (!box || !p) return;
      box.innerHTML = html;
      box.dataset.show = 'true';
      const at = placeTip(rel(el.getBoundingClientRect()), box.offsetWidth, box.offsetHeight, rel(p.getBoundingClientRect()), where);
      box.style.left = at.x + 'px';
      box.style.top = at.y + 'px';
    }, delay);
  };
  const limitTip = (slug: string) => {
    const qq = quota(room(slug), nowMs);
    const name = agentsList.find((a) => a.slug === slug)?.name ?? slug;
    if (!qq) return esc(name);
    if (qq.state === 'out') return `<i class="tl">${ICON.rot}${esc(qq.back != null ? whenShort(qq.back, nowMs, days) : '')}</i>`;
    return `<i class="tl">${esc(t('launcher.left', { n: qq.room }))}${qq.reset != null ? ` · ${ICON.rot}${esc(whenShort(qq.reset, nowMs, days))}` : ''}</i>`;
  };
  const onPanelOver = (e: React.MouseEvent) => {
    const x = e.target as Element;
    const am = x.closest('.am'), d = x.closest('.door, .dash'), pj = x.closest('.pj'), mg = x.closest('.mg'),
      cx = x.closest('.pchip .x'), fo = x.closest('.fo, .ph'), rd = x.closest('.rd, .allr');
    const on = am ?? rd ?? pj ?? fo ?? mg ?? cx ?? d ?? null;
    if (on === tipOn.current) return;
    tipOn.current = on;
    if (dd) { hideTip(); return; }
    if (am) {
      const s = rows[+(am.closest('.item') as HTMLElement).dataset.i!] as FSession;
      const w = s?.state ? t(`launcher.st.${s.state}` as never) : '';
      const ag = (am as HTMLElement).dataset.ag!;
      showTip(am, w ? `<b>${esc(w)}</b><span>${limitTip(ag)}</span>` : limitTip(ag), 'up', 300);
    } else if (rd) {
      // read's signs: their name and their key, as the other-place control's tooltip
      const all = rd.classList.contains('allr');
      showTip(rd, `${esc(t(all ? 'launcher.allRead' : 'launcher.read'))}<i class="kb">${all ? KEY_ALL : KEY_ONE}</i>`);
    } else if (pj) showTip(pj, esc(t('launcher.onlyProj')));
    else if (fo) {
      // the tile: what it does; the folder line: the whole path, which the row may have cut
      const full = (fo as HTMLElement).dataset.full;
      showTip(fo, full ? `<i class="pa">${esc(full)}</i>` : esc(t('launcher.inFinder')), fo.classList.contains('ph') ? 'up' : 'down');
    }
    else if (mg && !q) showTip(mg, esc(t('launcher.find')));
    else if (cx) showTip(cx, esc(t('launcher.allProj')));
    else if (d) showTip(d, esc(t('launcher.dash')));
    else hideTip();
  };

  // ---- the picker
  // the agents that can be started here, and those that cannot and say why (a new session's picker shows them)
  const order = useMemo(() => inSlotOrder(agentsList.filter((a) => a.starts || a.missing).map((a) => a.slug)), [agentsList]);
  // the foot line's own picker: with words typed, an agent that cannot take them cannot be picked (logic.ts taskItems)
  const itemsFor = useCallback((mode: DD['mode'], s?: FSession, sp?: Place | null): DDItem[] => {
    if (mode === 'proj') return [];
    const items = pickerItems(agentsList, order, mode === 'cont', s, sp);
    return mode === 'pick' && typed ? taskItems(items, agentsList) : items;
  }, [agentsList, order, typed]);
  const ddItems = useMemo(() => itemsFor(dd?.mode ?? 'fresh', dd?.s, dd?.sp), [itemsFor, dd?.mode, dd?.s, dd?.sp]);
  /** The foot line: the agent a launch or a send goes to (logic.ts footAgent), and the project (footSpot). */
  const foot = useMemo(() => footAgent(chosen, typed, agentsList, order, nowMs), [chosen, typed, agentsList, order, nowMs]);
  const spot = footSpot(spotPick, filter, top, typed);
  /** The project list's lines: the projects used last (the foot line's own first when it is not among them), then
   *  "No project". */
  const projItems = useMemo((): Spot[] => {
    const ps: Spot[] = recent.map((p) => ({ project: p.id, name: p.name }));
    if (spot && !ps.some((p) => spotKey(p) === spotKey(spot))) ps.unshift(spot);
    return [...ps, null];
  }, [recent, spot]);
  /** Where the cursor starts: a continue on its own agent; a new session on the agent last used there (else the first
   *  in the agents' order); each the first healthy one, never one out of room or whose last session needs a fix while
   *  a healthy line can be picked (logic.ts startCur). Each line opens where it says (`pickerItems`). */
  const firstCur = (mode: DD['mode'], s?: FSession, pref?: string): number =>
    startCur(itemsFor(mode, s), agentsList, mode === 'cont' ? [s?.agent] : [pref, ...order], nowMs);
  /** The line the cursor starts on (`firstCur`), by what it is; null: none. */
  const firstKey = (mode: DD['mode'], s?: FSession, pref?: string): string | null => {
    const items = itemsFor(mode, s), k = firstCur(mode, s, pref);
    return k >= 0 && items[k] ? lineKey(items[k]) : null;
  };
  const openDD = (anchor: string, o: Omit<DD, 'anchor' | 'ck'>) => {
    hideTip();
    if (o.mode === 'proj') { setDd({ anchor, ...o, ck: spotKey(spot) }); return; }
    if (o.mode === 'pick') {
      // the cursor on the foot line's agent when it has room; else as the built picker starts (never an agent that
      // is out)
      const items = itemsFor('pick'), k = pickerCur(items, agentsList, foot?.ag, nowMs);
      setDd({ anchor, ...o, ck: k >= 0 ? lineKey(items[k]) : firstKey('pick', undefined, foot?.ag) });
      return;
    }
    setDd({ anchor, ...o, ck: firstKey(o.mode, o.s, o.pref) });
    const s = o.mode === 'cont' ? o.s : undefined;
    if (!s) return;
    // where the session ran: its own agent's line opens there (the lines stay where they are)
    feed.placeOf(s.ref).then((got) => setDd((x) => (x && x.mode === 'cont' && x.s?.ref === s.ref ? { ...x, sp: got.place } : x)))
      .catch(() => { /* not known: the line opens where the person works with that agent */ });
  };
  /** The picker's cursor, held on its line (logic.ts ddCursor): -1 when that line is gone. */
  const ddCur = !dd ? -1 : dd.mode === 'proj' ? projItems.findIndex((s) => spotKey(s) === dd.ck) : ddCursor(ddItems, dd.ck);
  const setDDCur = (k: number) => setDd((x) => {
    if (x?.mode === 'proj') {
      const n = projItems.length;
      return n ? { ...x, ck: spotKey(projItems[((k % n) + n) % n]) } : x;
    }
    const n = ddItems.length;
    const it = n ? ddItems[((k % n) + n) % n] : undefined;
    return x && it && pickable(it) ? { ...x, ck: lineKey(it) } : x;
  });
  // The picker where the prototype puts it; in a panel too short for it, the panel grows under it while it is open
  // (the window takes the page's height, `size`) and takes its own height again when it closes.
  useLayoutEffect(() => {
    const el = ddEl.current, p = panel.current;
    if (!p) return;
    if (!dd || !el) { if (p.style.minHeight) p.style.minHeight = ''; return; }
    const a = root.current!.querySelector(dd.anchor);
    if (!a) { setDd(null); return; }
    p.style.minHeight = '';
    const lst = el.querySelector('.dds') as HTMLElement;
    const kept = lst.scrollTop;     // measured whole, then put back where it was scrolled to
    lst.style.maxHeight = '';
    const pr = p.getBoundingClientRect(), B = rel(pr);
    const space = shell ? winRoom.current ?? B.height : Math.max(B.height, window.innerHeight - pr.top - 16);
    const at = fitPicker(rel(a.getBoundingClientRect()), el.offsetWidth, el.offsetHeight, lst.offsetHeight, B, space,
      a.matches('.am, .pk, .ft .mk'));
    if (at.listMax != null) { lst.style.maxHeight = at.listMax + 'px'; lst.scrollTop = kept; }
    if (at.grow != null) p.style.minHeight = at.grow + 'px';
    el.style.left = at.x + 'px';
    el.style.top = at.y + 'px';
  });
  // the line the cursor is on stays in view (a preselected one may be below the fold): the picker's own list scrolls,
  // never the page (scrollIntoView would scroll the page too while the window is still growing to the panel's height)
  // (again whenever the list's height changes under it, as it does while the picker finds its place)
  const curSeen = useRef('');
  useLayoutEffect(() => {
    const lst = ddEl.current?.querySelector('.dds') as HTMLElement | null;
    const line = dd && ddCur >= 0 ? lst?.querySelector<HTMLElement>(`.ddi[data-k="${ddCur}"]`) : null;
    if (!dd || !lst || !line) { curSeen.current = ''; return; }
    const key = `${dd.anchor}|${dd.mode}|${ddCur}|${lst.clientHeight}|${lst.scrollHeight}`;
    if (key === curSeen.current) return;
    curSeen.current = key;
    // in the list's own content: both are placed against the picker (.dd)
    const top = line.offsetTop - lst.offsetTop, bottom = top + line.offsetHeight;
    if (top < lst.scrollTop) lst.scrollTop = top;
    else if (bottom > lst.scrollTop + lst.clientHeight) lst.scrollTop = Math.ceil(bottom - lst.clientHeight);
  });
  // In the launcher's window the page never scrolls: the window takes the panel's height.
  useEffect(() => {
    if (!shell) return;
    const back = () => { if (window.scrollY || window.scrollX) window.scrollTo(0, 0); };
    window.addEventListener('scroll', back);
    return () => window.removeEventListener('scroll', back);
  }, [shell]);
  useEffect(() => {
    if (!dd) return;
    const down = (e: PointerEvent) => {
      if (!(e.target as Element).closest('.dd, .am, .newb, .item.p, .item.nw')) setDd(null);
    };
    document.addEventListener('pointerdown', down);
    return () => document.removeEventListener('pointerdown', down);
  }, [dd]);

  // ---- the verbs
  /** `pulse`: something was started; `front`: the application it opened, which the launcher brings to the front
   *  once the panel has closed (the host, a background program, cannot). */
  const closePanel = (pulse = false, front?: string | null) => {
    setDd(null); hideTip();
    send(pulse ? { do: 'close', pulse: '1', ...(front ? { front } : {}) } : { do: 'close' });
  };
  const starting = useRef(false);
  const targetOf = (s: FSession): Target | null =>
    s.project ? { project: s.project, folder: s.folder, name: s.place ?? '' } : s.folder ? { folder: s.folder, name: s.place ?? '' } : null;

  /** The same agent: the session itself opens there. Another agent: a new session there carrying this one over.
   *  Fresh: a new session in the project's or the folder's folder, nothing sent. One at a time: while the host is
   *  starting one (the panel closes once it answers), a second Enter or the second click of a double click starts
   *  nothing more. */
  const launch = async (job: { kind: 'continue'; s: FSession } | { kind: 'fresh'; target: Target }, agent: string, place?: Place) => {
    const target = job.kind === 'continue' ? targetOf(job.s) : job.target;
    if (!target || starting.current) return;
    const where = 'plain' in target ? null : 'project' in target ? { project: target.project } : { folder: target.folder };
    const body: feed.StartBody = { agent, ...(job.kind === 'continue' ? { session: job.s.ref } : {}), ...(place ? { place } : {}),
      ...(DRY ? { dry_run: true } : {}) };
    starting.current = true;
    try {
      const answer = where ? await feed.startIn(where, body) : await feed.startPlain(body);
      log.actions.push({ do: 'start', where, body, answer });
      if (job.kind === 'continue') {
        // the person has acted on it: its dot goes
        setSt((x) => ({ ...x, rows: x.rows.map((r) => ((r as FSession).ref === job.s.ref ? { ...(r as FSession), state: null } : r)) }));
      }
      closePanel(true, answer.front);
    } catch (err) {
      log.actions.push({ do: 'start', where, body, error: String(err) });
      refusedBy(err, agent);
    } finally {
      starting.current = false;
    }
  };
  /** The panel stays open and says why, in its own words for the refusal's kind; the host not answering at all is
   *  the host away. The agents are read again: one the host found it cannot start is no longer offered. */
  const refusedBy = (err: unknown, agent: string) => {
    setDd(null);
    if (hostAway(err)) heard.current(err);
    else {
      const name = agentsList.find((a) => a.slug === agent)?.name ?? agent;
      setRefused(t(`launcher.no.${refusalOf(err instanceof feed.Refused ? err.kind : null)}` as LKey, { a: name }));
      loadAgents();
    }
  };
  /** The typed task sent (docs/architecture.md §35): a new session of the foot line's agent, the words its first
   *  message, in the foot line's project (or none), on the command line, opened behind the person (no `front`, so
   *  nothing is brought forward). The panel closes and the words go; the launch is noted by the host as launches are,
   *  so the session shows in the list with its dots. Refused: the panel stays open with the words and says why. */
  const sendTask = async () => {
    if (!foot || starting.current) return;
    const body = { agent: foot.ag, message: task, ...(spot && 'project' in spot ? { project: spot.project } : {}),
      ...(DRY ? { dry_run: true } : {}) };
    starting.current = true;
    try {
      const answer = await feed.startPlain(body);
      log.actions.push({ do: 'send', body, answer });
      setTask(''); setChosen(null); setSpotPick(undefined); setCurS(AT(0));
      closePanel(true);
    } catch (err) {
      log.actions.push({ do: 'send', body, error: String(err) });
      refusedBy(err, foot.ag);
    } finally {
      starting.current = false;
    }
  };
  /** Enter on the text area (or a click on its hint): with words, the send; with none, the foot line's agent opened
   *  in its project with nothing typed, in front, as the "New session" row's picker line did. */
  const submit = () => {
    if (typed) { void sendTask(); return; }
    if (!foot) return;
    const asked = chosen && chosen.agent === foot.ag ? chosen.place : undefined;
    void launch({ kind: 'fresh', target: spotTarget(spot) }, foot.ag, asked);
  };
  /** Read (docs/architecture.md §40): the selected row's check sign, or ⇧⌘U, marks that row read; the top bar's double
   *  check, or ⌥⇧⌘U, every session reading would change, which the host decides (the list holds only a page). Once the
   *  host has it the rows shown take it, each where it is (logic.ts readRow), and the launcher reads its mark's count
   *  again at once ({do: 'count'}). Not answered: nothing changes, and the host away says so. */
  const reading = useRef(false);
  const markRead = async (refs: string[] | 'all') => {
    if (reading.current) return;
    reading.current = true;
    hideTip(); tipOn.current = null;
    try {
      const answer = await feed.markRead(refs === 'all' ? { all: true } : { refs });
      heard.current(null);
      log.actions.push({ do: 'read', refs, answer });
      const only = refs === 'all' ? null : new Set(refs);
      setSt((x) => ({ ...x, rows: x.rows.map((r) => (only && !only.has((r as FSession).ref) ? r : readRow(r as FSession))) }));
      send({ do: 'count' });
    } catch (err) {
      log.actions.push({ do: 'read', refs, error: String(err) });
      heard.current(err);
    } finally {
      reading.current = false;
    }
  };
  /** Something in the list shown can be read: the top bar's double check is there. */
  const canAll = tab === 's' && rows.some((r) => readable(r as FSession));
  const readOne = () => {
    const s = tab === 's' ? rows[curOk] as FSession | undefined : undefined;
    if (s && readable(s)) void markRead([s.ref]);
  };
  /** ⇧⌘U and ⌥⇧⌘U, from wherever typing goes (logic.ts readKey); in Sessions only, as the signs. The key itself asks
   *  the host even when no row shown can be read: one further down the list may. */
  const onReadKey = (e: KeyboardEvent | React.KeyboardEvent): boolean => {
    const k = readKey({ code: e.code, shift: e.shiftKey, alt: e.altKey, meta: e.metaKey, ctrl: e.ctrlKey });
    if (!k) return false;
    e.preventDefault();
    if (tab === 's') { if (k === 'all') void markRead('all'); else readOne(); }
    return true;
  };
  const revealFolder = async (target: Target) => {
    if ('plain' in target) return;
    closePanel();
    const where = 'project' in target ? { project: target.project, folder: target.folder ?? '' } : { folder: target.folder };
    try {
      log.actions.push({ do: 'reveal', where, answer: await feed.reveal(where, DRY) });
    } catch (err) {
      log.actions.push({ do: 'reveal', where, error: String(err) });
    }
  };
  /** Its file page in the dashboard: in a project, the project's (relative to the folder, or absolute outside it);
   *  in no project, by its absolute path (#file=…). Gone from disk, the page says so. */
  const openFile = (a: FArtifact) => {
    closePanel();
    const page = '/' + formatHash(a.project ? fileAt(a.project, relOf(a)) : fileAt('', a.path));
    log.actions.push({ do: 'open', path: a.path, page });
    send({ do: 'dashboard', page });
  };
  const relOf = (a: FArtifact) => {
    const f = (a.folder ?? '').replace(/\/+$/, '');
    return f && a.path.startsWith(f + '/') ? a.path.slice(f.length + 1) : a.path;
  };
  const projTarget = (p: FProject): Target => ({ project: p.id, folder: p.folder, name: p.name });
  /** A line chosen: Enter or a click opens it where it says; `other` (→, or its small control) at its other place, the
   *  person's own pick. */
  const pick = (k: number, other = false) => {
    if (dd?.mode === 'proj') {
      if (other || k < 0 || k >= projItems.length) return;
      setSpotPick(projItems[k]); setDd(null); focusTask();
      return;
    }
    const x = ddItems[k];
    if (!x || !dd || !pickable(x)) return;      // a line that cannot be started here takes no click
    if (dd.mode === 'pick') {
      // the foot line takes it; nothing starts; the caret back in the text
      const ask = lineAsk(x, other);
      if (!ask) return;
      setChosen(ask); setDd(null); focusTask();
      return;
    }
    if ('nw' in x) {
      if (other) return;
      const target = dd.s ? targetOf(dd.s) : null;
      if (target) setDd({ ...dd, mode: 'fresh', target, s: undefined, sp: undefined, pref: dd.s?.agent,
        ck: firstKey('fresh', undefined, dd.s?.agent) });
      return;
    }
    const ask = lineAsk(x, other);
    if (!ask) return;
    if (dd.mode === 'cont' && dd.s) void launch({ kind: 'continue', s: dd.s }, ask.agent, ask.place);
    else if (dd.target) void launch({ kind: 'fresh', target: dd.target }, ask.agent, ask.place);
  };
  // A picker hangs off its row's tile by what the row is (its session, its project), not by where the row is: a list
  // read again while it is open moves it with its row, and the row it acts on is the one it is drawn at.
  const rowSel = (k: string) => `.item[data-key="${CSS.escape(k)}"]`;
  const amSel = (k: string) => `${rowSel(k)} .am`;
  const pkSel = (k: string) => `${rowSel(k)} .pk`;
  /** Enter: a file opens; a project's agents open; a session continues in its own agent when it has room, else its
   *  agents open. */
  const primary = (i: number) => {
    if (tab === 's' && i === NEW_I) { submit(); return; }
    const r = rows[i];
    if (!r) return;
    if (tab === 'a') { openFile(r as FArtifact); return; }
    if (tab === 'p') { setCur(i); openDD(pkSel(keys[i]), { mode: 'fresh', target: projTarget(r as FProject), pref: (r as FProject).agents[0] }); return; }
    const s = r as FSession;
    if (ownReady(s, agentsList, nowMs)) void launch({ kind: 'continue', s }, s.agent);
    else { pinCur(i); openDD(amSel(s.ref), { mode: 'cont', s }); }
  };
  const toggleDD = (anchor: string, o: Omit<DD, 'anchor' | 'ck'>) => { if (dd && dd.anchor === anchor) setDd(null); else openDD(anchor, o); };

  // ---- the keys
  const ddKey = (e: Key): boolean => {
    if (!dd) return false;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Tab') {
      e.preventDefault();
      const up = e.key === 'ArrowUp' || (e.key === 'Tab' && e.shiftKey);
      if (dd.mode === 'proj') { setDDCur(ddCur < 0 ? (up ? -1 : 0) : ddCur + (up ? -1 : 1)); return true; }
      // a line that cannot be picked is skipped (logic.ts ddStep)
      const k = ddStep(ddItems, ddCur, up);
      if (k >= 0) setDDCur(k);
      return true;
    }
    if (e.key === 'Enter') { e.preventDefault(); if (ddCur >= 0) pick(ddCur); return true; }
    // →: the line's other place, when it has one (otherwise the key does what it did)
    if (e.key === 'ArrowRight' && dd.mode !== 'proj' && lineAsk(ddItems[ddCur], true)) { e.preventDefault(); pick(ddCur, true); return true; }
    if (e.key === 'Escape') { e.preventDefault(); setDd(null); return true; }
    return false;
  };
  // Enter or Tab pressed in the search field after typing, before the answer to the words in it has arrived (the list
  // on screen is the one before them): it waits for that answer and acts on it, as if pressed once it had arrived; the
  // keys after it (↑↓, → on a picker line it reached, Enter, Tab) wait behind it, in order (logic.ts keyWaits). The
  // words changing (more typed, Escape), another tab or filter, a click, or the panel closing drops them.
  const pend = useRef<{ key: string; keys: Key[] } | null>(null);
  const [, kick] = useState(0);
  const onKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    setRefused(null);      // the person's next action: the refusal's line goes
    // an input method's keys are its own: the Enter that confirms a candidate acts on no row
    if (e.nativeEvent.isComposing || e.keyCode === 229) return;
    if (onReadKey(e)) return;
    if (e.key.toLowerCase() === 'n' && (e.metaKey || e.ctrlKey) && !e.altKey) { e.preventDefault(); newSession(); return; }
    // ⌘F in the search field: it is already there (never the browser's own find)
    if (e.key.toLowerCase() === 'f' && (e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey) { e.preventDefault(); setFind(true); return; }
    if (pend.current && pend.current.key !== listKey) pend.current = null;
    if (!e.metaKey && !e.ctrlKey && !e.altKey
      && keyWaits(e.key, { waiting: !!pend.current, words: !!sq.trim(), ready, picker: !!dd })) {
      e.preventDefault();
      (pend.current ??= { key: listKey, keys: [] }).keys.push({ key: e.key, shiftKey: e.shiftKey, preventDefault: () => {} });
      return;
    }
    act(e);
  };
  // the waiting keys, once the answer they wait for is on screen: one per render, so each acts on what the one before
  // it changed
  useEffect(() => {
    const p = pend.current;
    if (!p) return;
    if (p.key !== listKey || !open) { pend.current = null; return; }
    if (!ready) return;
    const k = p.keys.shift()!;
    if (!p.keys.length) pend.current = null;
    act(k);
    if (pend.current) kick((x) => x + 1);
  });
  const act = (e: Key) => {
    if (ddKey(e)) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); setCur(curOk + (e.key === 'ArrowDown' ? 1 : -1), true); }
    else if (e.key === 'Enter') { e.preventDefault(); primary(curOk); }
    else if (e.key === 'Tab') {
      e.preventDefault();
      const r = rows[curOk];
      if (r && tab === 's') { pinCur(curOk); openDD(amSel(keys[curOk]), { mode: 'cont', s: r as FSession }); }
      else if (r && tab === 'p') void revealFolder(projTarget(r as FProject));
    } else if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && !q) {
      e.preventDefault();
      const o: Tab[] = ['s', 'a', 'p'], k = o.indexOf(tab) + (e.key === 'ArrowLeft' ? -1 : 1);
      if (o[k]) setTab(o[k]);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      escRef.current();
    }
  };

  /** ⌘F or the magnifier: the search field opens with the caret in it. */
  const openFind = () => { setDd(null); hideTip(); setFind(true); qi.current?.focus(); };
  /** A key in the text area (logic.ts taskKey): with nothing typed the keys are the panel's as built; with words the
   *  text area is the selected row, Enter sends, ↓ from the last line selects a session (Enter then continues it and
   *  the words stay), Shift+Enter is a new line. An input method's keys are its own. */
  const onTaskKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    setRefused(null);
    if (e.nativeEvent.isComposing || e.keyCode === 229 || taComposing.current) return;
    if (onReadKey(e)) return;
    if (dd && ddKey(e)) return;
    const el = e.currentTarget;
    const a = taskKey({ key: e.key, shift: e.shiftKey, alt: e.altKey, meta: e.metaKey, ctrl: e.ctrlKey },
      { cur: curOk, words: typed, rows: rows.length, lastLine: e.key === 'ArrowDown' && curOk === NEW_I && caretOnLastLine(el) });
    if (a.do === 'text' || a.do === 'ime') return;
    e.preventDefault();
    if (a.do === 'find') openFind();
    else if (a.do === 'new') newSession();
    else if (a.do === 'move') setCur(a.to, true);
    else if (a.do === 'enter') primary(curOk);
    else if (a.do === 'tab') { const o: Tab[] = ['s', 'a', 'p'], k = o.indexOf(tab) + a.dir; if (o[k]) setTab(o[k]); }
    else if (a.do === 'cont') { const r = rows[curOk]; if (r) { pinCur(curOk); openDD(amSel(keys[curOk]), { mode: 'cont', s: r as FSession }); } }
    else if (a.do === 'esc') escRef.current();
  };
  /** What is typed: with words the text area is the selected row (each keystroke brings the selection back to it),
   *  and in view. */
  const onTaskChange = (v: string, composingNow?: boolean) => {
    taType({ e: 'input', value: v, composing: composingNow });
    if (v.trim() && curOk !== NEW_I) setCurS(AT(NEW_I));
    const l = listEl.current, it = l?.querySelector('.item.nw');
    if (l && it) {
      const a = it.getBoundingClientRect(), b = l.getBoundingClientRect();
      if (a.top < b.top) { quietScroll.current = true; l.scrollTop -= b.top - a.top; }
    }
  };

  // Esc in the search field or the text area, or with the focus elsewhere (a click that took it): an open list,
  // else the search (its words cleared, the caret back where typing goes), else the filter, else the panel closes
  // (the text area's words kept).
  const escRef = useRef<() => void>(() => {});
  escRef.current = () => {
    if (dd) { setDd(null); return; }
    if (q || find) { setQ(''); setFind(false); setCurS(AT(tab === 's' && typed ? NEW_I : 0)); return; }
    if (filter) { setFilter(null); return; }
    closePanel();
  };
  // A key with the focus elsewhere goes where typing goes (the text area in Sessions, else the search field); ⌘F
  // opens the search, ⌘N is a new session.
  const elseKey = useRef<(e: KeyboardEvent) => void>(() => {});
  elseKey.current = (e) => {
    if (e.target === qi.current || e.target === taEl.current) return;
    setRefused(null);
    if (!e.isComposing && onReadKey(e)) return;
    const cmd = (e.metaKey || e.ctrlKey) && !e.altKey, k = e.key.toLowerCase();
    if (cmd && k === 'f' && !e.shiftKey) { e.preventDefault(); openFind(); return; }
    if (cmd && k === 'n') { e.preventDefault(); newSession(); return; }
    if (tab === 's' && !findOn) focusTask(); else qi.current?.focus();
    if (e.key === 'Escape') { e.preventDefault(); escRef.current(); }
  };
  useEffect(() => {
    const k = (e: KeyboardEvent) => elseKey.current(e);
    window.addEventListener('keydown', k);
    return () => window.removeEventListener('keydown', k);
  }, []);

  // ---- clicks
  const keepFocus = (e: React.MouseEvent) => { if (e.target !== qi.current && e.target !== taEl.current) e.preventDefault(); };
  const onListClick = (e: React.MouseEvent) => {
    const x = e.target as Element;
    const item = x.closest('.item') as HTMLElement | null;
    if (!item) return;
    const i = +item.dataset.i!, r = rows[i];
    if (i === NEW_I && tab === 's') {
      // the text area: its agent's list, its project's list, its hint (Enter's: send or launch), else the caret in it
      const c = (x.closest('[data-c]') as HTMLElement | null)?.dataset.c;
      if (c === 'ag') { if (dd?.anchor === AG_SEL) setDd(null); else openDD(AG_SEL, { mode: 'pick' }); focusTask(); return; }
      if (c === 'pj') { if (dd?.anchor === PJ_SEL) setDd(null); else openDD(PJ_SEL, { mode: 'proj' }); focusTask(); return; }
      if (c === 'go') { setDd(null); submit(); return; }
      if (dd) setDd(null);
      if (curOk !== NEW_I) setCurS(AT(NEW_I));
      focusTask();
      return;
    }
    if (!r) return;
    if (!dd) pinCur(i);
    if (x.closest('.rd')) {
      // the check sign: drawn only on the selected row, the one clicked
      setDd(null);
      if (tab === 's' && readable(r as FSession)) void markRead([(r as FSession).ref]);
      focusWhere();
      return;
    }
    if (x.closest('.fo, .ph')) {
      hideTip(); setDd(null);
      void revealFolder(projTarget(r as FProject));
      return;
    }
    if (x.closest('.pj')) { hideTip(); setFilter(filterOf(r as FSession | FArtifact)); return; }
    if (tab === 'p') { if (dd && dd.anchor === pkSel(keys[i])) setDd(null); else primary(i); return; }
    if (x.closest('.am')) { toggleDD(amSel(keys[i]), { mode: 'cont', s: r as FSession }); focusWhere(); return; }
    if (dd) { setDd(null); return; }
    primary(i);
  };
  /** A scroll the page made itself (to show the "New session" row its picker opens at) closes nothing. */
  const quietScroll = useRef(false);
  const onScroll = () => {
    if (quietScroll.current) quietScroll.current = false;
    else if (dd) setDd(null);
    const el = listEl.current;
    if (el && el.scrollTop + el.clientHeight > el.scrollHeight - 3 * 52) more();
  };
  /** ⌘N: the text area, selected, the caret in it (from any tab: it goes to Sessions; its search closed). Outside
   *  Sessions with a filter on, the filter's own "New session" button's picker, as before. */
  const newSession = () => {
    if (filter && tab !== 's') { toggleDD('.newb', { mode: 'fresh', target: filterTarget(filter) }); return; }
    // the list back at its top before the tab changes (which puts it there too), so that scroll closes nothing
    const el = listEl.current;
    if (el && el.scrollTop) { quietScroll.current = true; el.scrollTop = 0; }
    setDd(null);
    if (tab !== 's') setTab('s');
    if (q || find) { setQ(''); setFind(false); }
    setCurS(AT(NEW_I));
    focusTask();
  };
  const filterTarget = (f: Filter): Target => (f.kind === 'project' ? { project: f.id, folder: f.folder, name: f.name } : { folder: f.folder, name: f.name });

  // ---- drawing
  const tw = useMemo(() => (tab === 'a' ? twins(rows as FArtifact[]) : new Set<string>()), [rows, tab]);
  const enterHtml = `<span class="ew">${esc(enterWord)}</span>${ICON.enter}`;
  const pjBtn = (row: FSession | FArtifact): ReactNode => (row.place && !filter
    ? <button className="pj" data-full={row.place}><Hl text={row.place} ws={ws} /></button> : null);

  /** "New session", built as a session row: the plus on the tile a project's folder sits on, one line, its hint. */
  /** "New session" as a text area, always open (option O): the row's tile; the text, one line with the row's label as
   *  its placeholder, growing to six; under it the foot line: the agent (its mark, its name, a chevron: its picker),
   *  the project (the folder tile, its name, a chevron: its list ending in "No project"), and at the right Enter's
   *  hint, the row's label with nothing typed and "Send" with words, muted and without ↵ while a session row is the
   *  selected one. Selected (the row's highlight) only while it is the selected row. */
  const newRow = () => {
    const a = foot ? agentsList.find((x) => x.slug === foot.ag) : undefined;
    const idle = curOk !== NEW_I;
    return (
      <div className="item nw open" key="nw" data-i={NEW_I} data-cur={String(!idle)}>
        <div className="cmp">
          <Raw cls="mc pk" html={newHead()} />
          <textarea id="task" ref={taEl} rows={1} spellCheck={false} autoComplete="off" placeholder={t('launcher.newS')}
            value={task} onChange={(e) => onTaskChange(e.target.value, composingInput(e.nativeEvent))} onKeyDown={onTaskKey}
            onCompositionStart={() => { taComposing.current = true; taType({ e: 'start' }); }}
            onCompositionEnd={(e) => { taComposing.current = false; taType({ e: 'end', value: e.currentTarget.value }); }} />
          <div className="ft">
            <button className={`ch c-ag${dd?.anchor === AG_SEL ? ' on' : ''}`} data-c="ag">
              <Raw cls="cmk" html={foot ? footMark(foot.ag, foot.place) : ''} />
              <span className="tx">{a?.name ?? ''}</span><Raw cls="cvw" html={ICON.chev} />
            </button>
            <button className={`ch c-pr${dd?.anchor === PJ_SEL ? ' on' : ''}${spot ? '' : ' none'}`} data-c="pj">
              <Raw cls="cmk" html={folderTile(16)} />
              <span className="tx">{spot ? spot.name : t('launcher.noProj')}</span><Raw cls="cvw" html={ICON.chev} />
            </button>
            <span className="sp" />
            <Raw tag="button" cls={`hint${idle || !foot ? ' idle' : ''}`} data-c="go"
              html={`<span class="ew">${esc(typed ? t('launcher.send') : t('launcher.newS'))}</span>${ICON.enter}`} />
          </div>
        </div>
      </div>
    );
  };

  /** A project's folder line: its own folder (what a click opens), cut to its row (`fits`; until measured, the CSS
   *  cuts the path before the folder at its end). */
  const folderBtn = (p: FProject): ReactNode => {
    const { head, tail } = fits[p.id] ?? folderLine(p.folder, HOME);
    return (
      <button className="fo" data-full={p.folder} data-id={p.id}>
        {head ? <span className="hd"><Hl text={head} ws={ws} /></span> : null}
        <span className="tl"><bdi dir="ltr"><Hl text={tail} ws={ws} /></bdi></span>
      </button>
    );
  };

  const item = (r: FSession | FArtifact | FProject, i: number) => {
    /** `rd`: read's check sign, before the time column (drawn only on the selected row, launcher.css .row .rd). */
    const meta = (pc: ReactNode, time: string, rd = false) => (
      <span className="meta"><span className="pc">{pc}</span>{rd ? <Raw tag="button" cls="rd" html={ICON.check} /> : null}
        <span className="tc"><span className="tm">{time}</span><Raw cls="enter" html={enterHtml} /></span></span>
    );
    if (tab === 's') {
      const s = r as FSession, dot = s.state ? DOT[s.state] : '';
      const on = dd?.anchor === amSel(s.ref);
      // opened (§41): its surface, its own line as the opening's first, the words beneath
      const op = opened && opened.ref === s.ref ? opened : null;
      return (
        <div className={`item s${op ? ' open' : ''}${op && grown ? ' grown' : ''}${op && !op.anim ? ' now' : ''}`} key={s.ref}
          data-i={i} data-key={s.ref} data-cur={String(i === curOk)}>
          {op ? <div className="sf" /> : null}
          <div className="row">
            <Raw tag="button" cls={`am mc${dot ? ' cut' : ''}${on ? ' on' : ''}`} data-a="dd" data-ag={s.agent}
              html={amark(s.agent, 28, mstate(s.agent)) + (dot ? `<i class="bdg"><i class="sd ${dot}"></i></i>` : '')} />
            <span className="tx">
              <span className="t1">{s.title ? <Hl text={s.title} ws={ws} /> : t('launcher.fresh')}</span>
              <span className="t2">{op ? <Hl text={op.line} ws={ws} /> : saidShown(s.title, s.said, ws)
                ? <Hl text={saidCut(s.said as string, ws)} ws={ws} /> : <Hl text={s.reply ?? ''} ws={ws} />}</span>
            </span>
            {meta(pjBtn(s), timeOf(s), readable(s))}
          </div>
          {op ? <div className="xp"><div className="xb">{op.shown.map(shownEl)}</div></div> : null}
        </div>
      );
    }
    if (tab === 'a') {
      const a = r as FArtifact, dir = relDir(a.path, a.folder);
      return (
        <div className="item f" key={a.path} data-i={i} data-key={a.path} data-cur={String(i === curOk)}>
          <div className="row">
            <Raw cls="fk mc" html={kindMark(kindOf(a.name))} />
            <span className="tx"><span className="t1"><span className="nm"><Hl text={a.name} ws={ws} /></span>
              {tw.has(a.path) && dir ? <span className="aux"><Hl text={dir} ws={ws} /></span> : null}
              {ws.length && a.said ? <span className="aux"><Hl text={saidCut(a.said, ws)} ws={ws} /></span> : null}</span></span>
            {meta(pjBtn(a), timeOf(a))}
          </div>
        </div>
      );
    }
    const p = r as FProject;
    const pam = p.agents.length
      ? <Raw cls="pam" html={p.agents.slice(0, 3).reverse().map((a) => amark(a, 18, { s: 'none' })).join('')} /> : null;
    return (
      <div className="item p" key={p.id} data-i={i} data-key={p.id} data-cur={String(i === curOk)}>
        <div className="row">
          <span className="mc pk"><Raw tag="button" cls="ph" html={projHead()} /></span>
          <span className="tx"><span className="t1"><Hl text={p.name} ws={ws} /></span>
            <span className="t2">{folderBtn(p)}</span></span>
          {meta(pam, p.at ? timeOf(p) : '')}
        </div>
      </div>
    );
  };

  const meter = (x: Limit | null) => {
    if (!x) return '<span class="mtw"><span class="mtn"></span></span>';
    if (x.out) return `<span class="mtw"><span class="mtb">${ICON.rot}${esc(x.back != null ? whenShort(x.back, nowMs, days) : '')}</span></span>`;
    return `<span class="mtw" data-left="${x.left}"><span class="mt${x.left <= 20 && !x.old ? ' low' : ''}${x.old ? ' old' : ''}" style="--v:${((100 - x.left) / 100).toFixed(3)}"><i></i></span></span>`;
  };
  /** The app's own icon, once loaded; until then (or when it has none) the window glyph on a plain tile, or for an
   *  agent that is only its app, its own mark. */
  const appTile = (ag: string, px: number): string => {
    if (icons[ag]) return appMark(icons[ag], px);
    const a = agentsList.find((y) => y.slug === ag);
    return a?.places?.includes('cli') ? plainTile(px >= 22 ? ICON.appWin : ICON.appWinS, px) : amark(ag, px, { s: 'none' });
  };
  /** A line's mark says where it opens: at the command line the agent's own tile (with the room left in it), at the
   *  desktop app the app's own icon. */
  const rowMark = (ag: string, place: Place): string => (place === 'app' ? appTile(ag, 22) : amark(ag, 22, mstate(ag)));
  /** The foot line's agent, the same mark at 16. */
  const footMark = (ag: string, place: Place): string => (place === 'app' ? appTile(ag, 16) : amark(ag, 16, mstate(ag)));
  /** The other-place control's mark: the app's icon, or the terminal glyph on a plain tile. */
  const opMark = (ag: string, place: Place): string => (place === 'app' ? appTile(ag, OP_PX) : plainTile(ICON.term, OP_PX));
  /** The other-place control's tooltip: the place it opens, by its name, and its key. */
  const opTip = (x: DDItem | undefined): string => {
    if (!x || !('ag' in x) || !x.other) return '';
    const a = agentsList.find((y) => y.slug === x.ag);
    const words = x.other === 'app' ? t('launcher.inApp', { app: a?.app?.name ?? a?.name ?? x.ag })
      : t('launcher.inTerm', { t: termName ?? t('launcher.terminal') });
    return `${esc(words)}<i class="kb">→</i>`;
  };
  /** An abnormal line's reason, shown on hover anywhere on it (the picker's tooltip, its timing): the fact, then how
   *  long ago its last session ended; why it cannot be started here; out of room, today's ↻ form; with words typed,
   *  that it cannot take them (`task`). Null: healthy. */
  const statusTip = (slug: string, task = false): string | null => {
    if (task) return esc(t('launcher.taskOff'));
    const st = lineStatus(agentsList.find((a) => a.slug === slug), nowMs);
    if (st.s === 'fault') {
      return esc(`${t(`launcher.why.${st.kind}` as LKey)} · ${ago(st.at, new Date(nowMs).toISOString(), {
        now: t('launcher.now'), m: (n) => t('launcher.m', { n }), h: (n) => t('launcher.h', { n }), yest: t('launcher.yest'),
        d: (n) => t('launcher.d', { n }), w: (n) => t('launcher.w', { n }) })}`);
    }
    if (st.s === 'off') return esc(st.command ? t('launcher.why.command', { c: st.command }) : t('launcher.why.app'));
    if (st.s === 'out') return quota(room(slug), nowMs)?.back != null ? limitTip(slug) : esc(t('launcher.why.usage_limit'));
    return null;
  };
  /** The element a line's reason sits over: its sign, else its ↻ figure, else its name; so the tip never covers the
   *  sign. */
  const statusAnchor = (b: Element): Element | null => b.querySelector('.sg') ?? b.querySelector('.mtb') ?? b.querySelector('.nm > span');
  const wide = ddItems.some((x) => 'ag' in x && !!x.other);
  /** The foot line's project list (drawn as the picker is): the projects used last, then "No project", the foot
   *  line's own ticked. */
  const projView = () => (
    <div className="dd pl" ref={ddEl} onMouseDown={(e) => e.preventDefault()}
      onMouseMove={(e) => {
        const b = (e.target as Element).closest('.ddi') as HTMLElement | null;
        if (b && +b.dataset.k! !== ddCur) setDDCur(+b.dataset.k!);
      }}
      onClick={(e) => {
        const b = (e.target as Element).closest('.ddi') as HTMLElement | null;
        if (b) pick(+b.dataset.k!);
      }}>
      <div className="dds">
        {projItems.map((p, k) => {
          const on = spotKey(p) === spotKey(spot) ? ICON.checkS : '';
          return p == null
            ? <Raw tag="button" key="-" cls="ddi nw" data-k={k} aria-current={String(k === ddCur)}
              html={`<span class="mc"></span><span class="nm"><span>${esc(t('launcher.noProj'))}</span>${on}</span>`} />
            : <Raw tag="button" key={spotKey(p)} cls="ddi" data-k={k} aria-current={String(k === ddCur)}
              html={`<span class="mc">${folderTile(22)}</span><span class="nm"><span>${esc(p.name)}</span>${on}</span>`} />;
        })}
      </div>
    </div>
  );
  const ddView = dd && (dd.mode === 'proj' ? projView() : (() => {
    const own = dd.mode === 'cont' ? dd.s?.agent : dd.mode === 'pick' ? foot?.ag : null;
    const place = dd.mode === 'fresh' ? dd.target?.name : dd.mode === 'pick' ? spot?.name : '';
    const hint = dd.mode === 'cont' ? t('launcher.ddCont') : place ? t('launcher.ddNew', { p: place }) : t('launcher.newS');
    const here = dd.s && !dd.s.project ? t('launcher.ddNewHereFolder') : t('launcher.ddNewHere');
    return (
      <div className={`dd${wide ? ' wide' : ''}`} ref={ddEl} onMouseDown={(e) => e.preventDefault()}
        onMouseMove={(e) => {
          // a line that cannot be started here never takes the cursor
          const b = (e.target as Element).closest('.ddi') as HTMLElement | null;
          if (b && b.dataset.x !== 'no' && +b.dataset.k! !== ddCur) setDDCur(+b.dataset.k!);
        }}
        onClick={(e) => {
          const x = e.target as Element, b = x.closest('.ddi') as HTMLElement | null;
          if (b) pick(+b.dataset.k!, !!x.closest('.op'));
        }}
        onMouseOver={(e) => {
          const x = e.target as Element, op = x.closest('.op') as HTMLElement | null;
          const m = x.closest('.mtw[data-left]') as HTMLElement | null, b = x.closest('.ddi[data-ag]') as HTMLElement | null;
          const why = !op && !m && b ? statusTip(b.dataset.ag!, b.dataset.st === 'task') : null;
          const on = op ?? m ?? (why && b ? statusAnchor(b) : null);
          if (on === ddTipOn.current) return;          // the same line's reason as the pointer moves over it
          ddTipOn.current = on;
          if (op) showTip(op, opTip(ddItems[+(op.closest('.ddi') as HTMLElement).dataset.k!]), 'up', 250);
          else if (m) showTip(m, esc(t('launcher.left', { n: m.dataset.left! })), 'up', 250);
          else if (why && on) showTip(on, why, 'up', 250);
          else hideTip();
        }}
        onMouseLeave={() => { ddTipOn.current = null; hideTip(); }}>
        <div className="ddh"><span>{hint}</span><span>{t('launcher.lim5h')}</span><span>{t('launcher.limWk')}</span></div>
        <div className="dds">
          {ddItems.map((x, k) => {
            if ('nw' in x) {
              return (
                <button className="ddi nw" key="nw" data-k={k} aria-current={String(k === ddCur) as 'true' | 'false'}>
                  <Raw cls="mc" html={ICON.plusS} /><span className="nm"><span>{here}</span></span>
                </button>
              );
            }
            // the tick: the continued session's own agent
            const ck = x.ag === own ? ICON.checkS : '';
            const a = agentsList.find((y) => y.slug === x.ag)!, st = lineStatus(a, nowMs);
            // a line that cannot be started here: no room figures, its mark as it is (not dimmed)
            const ms = x.off ? { s: 'none' as const } : mstate(x.ag), l = x.off ? { h5: null, wk: null } : limits(a.room, nowMs);
            // the line's mark says where it opens: the app's own icon at its desktop app, the agent's tile at its
            // command line; the small control at its end, the other place
            const only = appOnly(x, agentsList);
            // its status sign (option A): its last session needs a fix, or it cannot be started here, or (words typed,
            // the foot line's picker) it cannot take them: the treatment of one that cannot start
            const task = dd.mode === 'pick' && taskOff(x, agentsList);
            const sg = st.s === 'fault' && !task ? `<i class="sg">${ICON.alert}</i>` : st.s === 'off' || task ? `<i class="sg">${ICON.ban}</i>` : '';
            return (
              <Raw tag="button" key={x.ag} cls={`ddi${x.place === 'app' ? ' at-app' : ''}${!l.h5 && !l.wk ? ' nl' : ''}`} data-k={k} data-s={ms.s}
                data-ag={x.ag} data-place={x.place} data-st={task ? 'task' : st.s} {...(x.off ? { 'data-x': 'no' } : {})} aria-current={String(k === ddCur)}
                html={`<span class="mc">${x.off ? amark(x.ag, 22, ms) : rowMark(x.ag, x.place)}</span>`
                  + `<span class="nm"><span>${esc(a.name)}</span>${only ? `<i class="aux">${esc(t('launcher.appOnly'))}</i>` : ''}${ck}${sg}</span>`
                  + (!l.h5 && !l.wk ? '' : meter(l.h5) + meter(l.wk))
                  + (x.other ? `<span class="op" data-place="${x.other}">${opMark(x.ag, x.other)}</span>` : '')} />
            );
          })}
        </div>
      </div>
    );
  })());

  const showList = rows.length > 0 || (ready && st.complete);
  const line = quietLine(away, refused, t('launcher.away'));
  return (
    // a press anywhere in the panel or its picker is the person's next action: the refusal's line goes (the press that
    // starts something comes before its answer)
    <div className="lp" ref={root} style={shell ? undefined : { width: Math.min(580, +(Q.get('w') ?? 580)) }}
      onPointerDownCapture={() => setRefused(null)}
      onClickCapture={(e) => {
        // the second click of a double click (and a third) is the first one's intent again: it does nothing, so a
        // picker the first click opened stays open and nothing starts or is sent twice
        if (e.detail > 1) { e.stopPropagation(); return; }
        // a click acts on what is on screen: keys waiting for the answer to the words typed are dropped
        pend.current = null;
        setRefused(null);
      }}>
      <div className={`panel${tab === 'a' ? ' arts' : ''}${line ? ' noted' : ''}`} ref={panel} onMouseOver={onPanelOver}
        onMouseLeave={() => {
          tipOn.current = null; hideTip();
          // the pointer gone from the panel: what its rest opened closes; what the keys opened stays
          clearTimeout(restT.current);
          if (opened?.by === 'ptr') closeOpen();
        }}>
        <div className="top" onMouseDown={keepFocus}
          onPointerDown={(e) => {
            // the bar's empty part (not a tab, a button or the finder): the window drags the panel and the mark
            if (shell && e.button === 0 && !(e.target as Element).closest('button, input, .find')) {
              send({ do: 'drag', x: String(e.screenX), y: String(e.screenY) });
            }
          }}
          onClick={(e) => {
            setDd(null);
            const x = e.target as Element, tb = x.closest('[data-tab]') as HTMLElement | null;
            if (tb) {
              const k = tb.dataset.tab as Tab;
              setTab(k);
              if (k === 's' && !findOn) focusTask(); else qi.current?.focus();
              return;
            }
            if (x.closest('.mg')) { openFind(); return; }
            if (x.closest('.allr')) { void markRead('all'); focusWhere(); return; }
            if (x.closest('.door, .dash')) { closePanel(); log.actions.push({ do: 'dashboard' }); send({ do: 'dashboard', page: '/' }); }
          }}>
          <button className="door"><img alt="" src={LOGO[theme]} /></button>
          <div className="tabs" role="tablist">
            {(['s', 'a', 'p'] as Tab[]).map((k) => (
              <button key={k} data-tab={k} data-l={t(`launcher.tab.${k}`)} aria-selected={k === tab}>{t(`launcher.tab.${k}`)}</button>
            ))}
          </div>
          <span className="sp" />
          {/* all read: only while a row shown can be read */}
          {canAll ? <Raw tag="button" cls="allr" html={ICON.checks} /> : null}
          <Raw tag="button" cls="dash" html={ICON.dash} />
          <div className={`find${q || find || composing ? ' on' : ''}`}>
            <Raw tag="button" cls="mg" html={ICON.mg} />
            <input id="q" ref={qi} autoComplete="off" spellCheck={false} value={q} placeholder={t(`launcher.find.${tab}`)}
              onChange={(e) => qType({ e: 'input', value: e.target.value, composing: composingInput(e.nativeEvent) })}
              onCompositionStart={() => qType({ e: 'start' })}
              onCompositionEnd={(e) => qType({ e: 'end', value: e.currentTarget.value })} onKeyDown={onKey} />
          </div>
        </div>
        {filter ? (
          <div className="ctx" onMouseDown={keepFocus} onClick={(e) => {
            const x = e.target as Element;
            hideTip();
            if (x.closest('.x')) setFilter(null);
            else if (x.closest('.newb')) { toggleDD('.newb', { mode: 'fresh', target: filterTarget(filter) }); qi.current?.focus(); }
          }}>
            <Raw cls="pchip" html={`${ICON.folder}<span>${esc(filter.name)}</span><button class="x">${ICON.x}</button>`} />
            {/* in Sessions the list's first row is "New session" */}
            {tab !== 's' ? <Raw tag="button" cls={`newb${dd?.anchor === '.newb' ? ' on' : ''}`} html={ICON.plusS + esc(t('launcher.newS'))} /> : null}
          </div>
        ) : null}
        <div className="list" ref={listEl} onMouseDown={keepFocus} onClick={onListClick} onScroll={onScroll}
          onPointerMove={onListMove}>
          {/* Sessions: "New session" first, always (before the list arrives, and when typing finds nothing) */}
          {tab === 's' ? newRow() : null}
          {showList ? (rows.length ? rows.map(item) : <div className="empty">{t(`launcher.empty.${tab}`)}</div>) : null}
        </div>
        {/* the one quiet line: the host away, or why the last start was refused (launcher.css .note) */}
        {line ? <div className="note" role="status">{line}</div> : null}
      </div>
      {ddView}
      <div className="tt" ref={tt} />
    </div>
  );
}

