// SPDX-License-Identifier: GPL-3.0-or-later
//
// A session's conversation: the user's own turns in a bubble on the right,
// the agent's replies as reading text (Markdown, see Markdown.tsx) with the
// tools it used as one quiet line above, what other sessions and background
// tasks sent as one quiet line that opens (kinds.ts), what the Orbital app put
// before the user's words (or in place of them) as one quiet line that opens
// to its original text (appTexts.ts), and at the end why it stopped, when it
// did not end in an answer.
//
// Where it opens:
//   - at its last message, the place the work stopped;
//   - from a search hit (&at=<message>&hl=<words>), at the message that
//     matched, marked, the words highlighted; a hit the index places outside
//     what the page can load lands on the nearest message holding the words,
//     else on the message itself, else at the end;
//   - on Back or a reload, where the reader was (the loaded part and the
//     message at the top, kept in the history entry).
// Older messages load as the reader nears the top (and newer ones, when it
// opened in the middle, near the bottom); the message on screen stays where
// it is when they arrive.

import { memo, type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Ic, Mark } from '../../shared/bits';
import { agentName } from '../../shared/agents';
import * as client from '../../shared/client';
import { hhmm, dayOf, dayShort, toTime } from '../../shared/format';
import { entry, remember } from '../../shared/router';
import type { Conversation as Conv, Message, Stop } from '../../shared/types';
import { useText, type Text, type TextKey } from '../../shared/useText';
import type { Locale } from '@vendor/i18n/locales';
import { appText, splitApp, type AppPart, type Split } from './appTexts';
import { firstLine, kindOf, wordsOf, type Kind } from './kinds';
import Markdown from './Markdown';

const plural = (n: number) => (n === 1 ? 'one' : 'other');
const PAGE = 40;
const BIG = 200;
/** A user's own turn longer than this (or than 12 lines) folds, with "Show more" under it. */
const FOLD_CHARS = 700;

/** "(tools: Edit ×3, Bash ×1)" → 4; null when there is no note. */
export function stepsOf(tools: string | null): number | null {
  if (!tools) return null;
  const inner = tools.replace(/^\s*\(\s*tools?\s*:\s*/i, '').replace(/\)\s*$/, '');
  const parts = inner.split(',').map((s) => s.trim()).filter(Boolean);
  if (!parts.length) return null;
  return parts.reduce((n, p) => { const m = /[×x]\s*(\d+)\s*$/.exec(p); return n + (m ? Number(m[1]) : 1); }, 0);
}

/** 10pm · 9:30am (English), 22:00 (Chinese); with the day when it is not today. */
function resetTime(t: number, now: number, locale: Locale): string {
  const d = new Date(t);
  let time: string;
  if (locale === 'zh') time = hhmm(t);
  else {
    const h = d.getHours() % 12 || 12, m = d.getMinutes();
    time = `${h}${m ? ':' + String(m).padStart(2, '0') : ''}${d.getHours() < 12 ? 'am' : 'pm'}`;
  }
  return dayOf(t, now) === 'today' || t < now ? time : `${dayShort(t, now, locale)} ${time}`;
}

export function stopLine(stop: Stop | null, t: Text, now: number, locale: Locale): string | null {
  if (!stop) return null;
  switch (stop.cause) {
    case 'usage_limit': {
      const at = toTime(stop.resets_at);
      return Number.isNaN(at) ? t('session.stop.usageLimit') : t('session.stop.usageLimitAt', { time: resetTime(at, now, locale) });
    }
    case 'model_unavailable': return t('leftOff.cause.modelUnavailable');
    case 'network_auth': return t('leftOff.cause.networkAuth');
    case 'interrupted': return t('leftOff.cause.interrupted');
    case 'no_reply': return t('leftOff.cause.noReply');
    default: return null;
  }
}

/** How many of the words a text holds. */
const scoreOf = (text: string, words: string[]) => {
  const lo = text.toLowerCase();
  return words.reduce((n, w) => n + (lo.includes(w) ? 1 : 0), 0);
};

/** The sticky bar's bottom edge on screen (what covers the top of the conversation). */
export const barBottom = () => Math.max(0, document.querySelector('.ses .sbar')?.getBoundingClientRect().bottom ?? 0);

// ---------------------------------------------------------------- loading

type Win = { msgs: Message[]; start: number; end: number };
type LoadState = 'idle' | 'loading' | 'failed';
/** Where the reader was, in the history entry: the session, the hit it was opened at (`key`), what was loaded, the message at the top. */
interface Saved { id: string; key: string; start: number; end: number; i: number; top: number; mark?: number | null }

export interface Talk {
  win: Win;
  total: number;
  truncated: boolean;
  earlier: LoadState;
  later: LoadState;
  loadEarlier: (limit?: number) => Promise<void>;
  loadLater: () => Promise<void>;
  /** Every message of the session loaded (for the list of the user's turns). */
  loadAll: () => Promise<void>;
  /** Scroll so this message sits under the bar, loading what is missing first. */
  jumpTo: (i: number) => Promise<void>;
  /** Replace what is loaded with the page around one message. */
  around: (i: number) => Promise<void>;
  /** What is loaded right now (before the next render). */
  now: () => Win;
}

const contiguous = (c: Conv): Win => ({ msgs: c.messages, start: c.start, end: c.start + c.messages.length });

export function useTalk(project: string, session: string, conv: Conv): Talk {
  const [win, setWin] = useState<Win>(() => contiguous(conv));
  const [earlier, setEarlier] = useState<LoadState>('idle');
  const [later, setLater] = useState<LoadState>('idle');
  const winRef = useRef(win);
  /** Every change goes through here, so a loop of loads sees each page at once. */
  const put = useCallback((w: Win) => { winRef.current = w; setWin(w); }, []);
  const busy = useRef<{ e: Promise<void> | null; l: Promise<void> | null }>({ e: null, l: null });
  const total = conv.total;

  const fetchPage = useCallback(async (before: number, limit = PAGE) => {
    const r = await client.session(project, session, { before, limit });
    return r.status === 'ready' && r.conversation ? r.conversation : null;
  }, [project, session]);

  /** The first message drawn, and where: it stays there when older ones arrive above it. */
  const keepPlace = () => {
    const el = document.querySelector<HTMLElement>('.ses .talk [data-i]');
    if (el) pendingAnchor.current = { i: Number(el.dataset.i), top: el.getBoundingClientRect().top };
  };
  const pendingAnchor = useRef<{ i: number; top: number } | null>(null);
  useLayoutEffect(() => {
    const a = pendingAnchor.current;
    if (!a) return;
    pendingAnchor.current = null;
    const el = document.querySelector<HTMLElement>(`.ses .talk [data-i="${a.i}"]`);
    if (el) window.scrollBy(0, el.getBoundingClientRect().top - a.top);
  }, [win]);

  const loadEarlier = useCallback(async (limit = PAGE): Promise<void> => {
    if (busy.current.e) return busy.current.e;      // one at a time: wait for the one running
    if (winRef.current.start <= 0) return;
    const run = (async () => {
      setEarlier('loading');
      try {
        const c = await fetchPage(winRef.current.start, limit);
        if (!c) { setEarlier('failed'); return; }
        const w = winRef.current;
        keepPlace();
        put({ msgs: [...c.messages.filter((m) => m.index < w.start), ...w.msgs], start: Math.min(c.start, w.start), end: w.end });
        setEarlier('idle');
      } catch { setEarlier('failed'); }
    })();
    busy.current.e = run;
    try { await run; } finally { busy.current.e = null; }
  }, [fetchPage, put]);

  const loadLater = useCallback(async (): Promise<void> => {
    if (busy.current.l) return busy.current.l;
    if (winRef.current.end >= total) return;
    const run = (async () => {
      setLater('loading');
      try {
        const end = winRef.current.end;
        let hi = end + PAGE;
        let got: Message[] = [];
        // A page ends just before `before` and may stop short of `end` (its size cap): fill the gap.
        for (let k = 0; k < 50; k++) {
          const c = await fetchPage(hi, PAGE);
          if (!c) { setLater('failed'); return; }
          got = [...c.messages, ...got];
          if (c.start <= end || !c.messages.length) break;
          hi = c.start;
        }
        const w = winRef.current;
        const add = got.filter((m) => m.index >= w.end);
        put({ msgs: [...w.msgs, ...add], start: w.start, end: Math.max(w.end, ...add.map((m) => m.index + 1)) });
        setLater('idle');
      } catch { setLater('failed'); }
    })();
    busy.current.l = run;
    try { await run; } finally { busy.current.l = null; }
  }, [fetchPage, total, put]);

  const loadAll = useCallback(async () => {
    for (let k = 0; k < 200 && winRef.current.start > 0; k++) {
      const before = winRef.current.start;
      await loadEarlier(BIG);
      if (winRef.current.start === before) break;
      await new Promise((r) => requestAnimationFrame(() => r(null)));
    }
    for (let k = 0; k < 200 && winRef.current.end < total; k++) {
      const before = winRef.current.end;
      await loadLater();
      if (winRef.current.end === before) break;
    }
  }, [loadEarlier, loadLater, total]);

  const around = useCallback(async (i: number) => {
    const c = await fetchPage(Math.min(total, i + PAGE / 2), PAGE);
    if (c) put(contiguous(c));
  }, [fetchPage, total, put]);

  const jumpTo = useCallback(async (i: number) => {
    const w = winRef.current;
    if (i < w.start || i >= w.end) await loadAll();
    await new Promise((r) => requestAnimationFrame(() => r(null)));
    const el = document.querySelector<HTMLElement>(`.ses .talk [data-i="${i}"]`);
    if (!el) return;
    window.scrollBy(0, el.getBoundingClientRect().top - barBottom() - 14);
    // From the page's top the bar is not stuck yet: once it is, its bottom moves up; measure again and correct.
    await new Promise((r) => requestAnimationFrame(() => r(null)));
    const d = el.getBoundingClientRect().top - barBottom() - 14;
    if (Math.abs(d) > 2) window.scrollBy(0, d);
  }, [loadAll]);

  const now = useCallback(() => winRef.current, []);
  return { win, total, truncated: conv.truncated, earlier, later, loadEarlier, loadLater, loadAll, jumpTo, around, now };
}

// ---------------------------------------------------------------- one message

const ARROW = (
  <svg className="ic" width={13} height={13} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.9}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 4v7a4 4 0 0 0 4 4h10" /><path d="m15 11 4 4-4 4" /></svg>
);
const CHEV = (
  <svg className="ic cv" width={11} height={11} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.4}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 18 6-6-6-6" /></svg>
);

/** What another session or a background task sent: one quiet line, the words when opened. */
function Note({ m, k, open, onToggle, marked, bare, agent }: {
  m: Message; k: Exclude<Kind, { kind: 'own' }>; open: boolean; onToggle: (i: number) => void; marked: boolean; bare?: boolean;
  /** The session's agent: a teammate is one of its own. */
  agent: string;
}) {
  const line = k.summary || firstLine(k.body);
  return (
    <div className={`note${marked ? ' marked' : ''}`} data-i={bare ? undefined : m.index} data-kind={k.kind} data-mark={(!bare && marked) || undefined}>
      <button type="button" className="nh" aria-expanded={open} onClick={() => onToggle(m.index)}>
        {k.kind === 'teammate' ? <Mark a={agent} sm tt={false} /> : ARROW}
        {k.kind === 'teammate' && k.from && <span className="nf">{k.from}</span>}
        <span className="ns">{line}</span>
        {CHEV}
      </button>
      {open && k.body && <div className="nb"><Markdown text={k.body} /></div>}
    </div>
  );
}

/** The user's own words; a long turn folds, "Show more" under it. With `pre` (what the app put before the words), the turn's
 *  index and mark sit on the whole turn, so a search hit in either part lands and is marked there. */
function Own({ m, text, open, onToggle, marked, t, pre, turnMarked }: {
  m: Message; text: string; open: boolean; onToggle: (i: number) => void; marked: boolean; t: Text; pre?: ReactNode; turnMarked?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const long = text.length > FOLD_CHARS || text.split('\n').length > 12;
  const [over, setOver] = useState(long);
  useLayoutEffect(() => {
    if (!long || open || !ref.current) return;
    setOver(ref.current.scrollHeight > ref.current.clientHeight + 4);
  }, [long, open]);
  const folded = long && !open && over;
  return (
    <div className={`own${pre ? ' wa' : ''}`} data-i={pre ? m.index : undefined} data-mark={(pre && turnMarked) || undefined}>
      {pre}
      <div ref={ref} className={`msg user${folded ? ' fold' : ''}${long && !open ? ' clamp' : ''}${marked ? ' marked' : ''}`}
        data-i={pre ? undefined : m.index} data-mark={(!pre && marked) || undefined}>{text}</div>
      {long && (over || open) && (
        <div className="acts">
          <button type="button" className="more" aria-expanded={open} onClick={() => onToggle(m.index)}>
            {t(open ? 'session.less' : 'session.more')}
          </button>
        </div>
      )}
    </div>
  );
}

const APP_ONE: Partial<Record<AppPart['kind'], TextKey>> = {
  jobs: 'session.app.jobs', agents: 'session.app.agents', noDispatch: 'session.app.noDispatch', connectors: 'session.app.connectors',
  recap: 'session.app.recap', logs: 'session.app.logs', record: 'session.app.record', jobsReport: 'session.app.jobsReport',
};

/** What one of the app's blocks is, in a few words. */
function partLabel(p: AppPart, t: Text): string {
  const key = APP_ONE[p.kind];
  if (key) return t(key);
  switch (p.kind) {
    case 'skills': return t(`session.app.skills.${plural(p.n ?? 0)}`, { n: p.n ?? 0 });
    case 'files': return (p.n ?? 1) > 1 ? t('session.app.filesMore', { name: p.name || '…', more: (p.n ?? 1) - 1 }) : t('session.app.files', { name: p.name || '…' });
    case 'skill': return t('session.app.skill', { name: p.name || '…' });
    case 'ask': return t('session.app.ask', { q: (p.name ?? '').replace(/\s+/g, ' ').trim() });
    case 'workerDone': return t('session.app.workerDone', { agent: agentName(p.name ?? '') });
    case 'workerFailed': return t('session.app.workerFailed', { agent: agentName(p.name ?? '') });
    case 'trigger': return t(p.how === 'file_watch' ? 'session.app.fileWatch' : 'session.app.schedule', { name: p.name ?? '' });
    default: return '';
  }
}

/** What the Orbital app put in this message: one quiet line, its original text when opened. On the user's side when the
 *  user's words follow it, on the agent's side when the whole message is the app's. */
function AppLine({ sp, i, open, onToggle, marked, t, side }: {
  sp: Split; i: number; open: boolean; onToggle: (i: number) => void; marked: boolean; t: Text; side: 'own' | 'agent';
}) {
  const label = sp.app.map((p) => partLabel(p, t)).filter(Boolean).join(' · ');
  return (
    <>
      <button type="button" className={`appl at-${side}`} aria-expanded={open} onClick={() => onToggle(-1 - i)} data-tt={open ? undefined : t('session.app')}>
        <Ic n="orbit" s={13} w={1.8} />
        <span className="ns">{label}</span>
        {CHEV}
      </button>
      {open && <div className={`ab at-${side}${marked ? ' marked' : ''}`} data-testid="app-text">{appText(sp)}</div>}
    </>
  );
}

const NONE: string[] = [];

const Msg = memo(function Msg({ m, t, open, openApp, onToggle, marked, words, agent }: {
  m: Message; t: Text; open: boolean; openApp: boolean; onToggle: (i: number) => void; marked: boolean; words: string[]; agent: string;
}) {
  if (m.role === 'user') {
    if (!m.text.trim()) return null;
    const sp = splitApp(m.text);
    if (!sp.app.length) {
      const k = kindOf(m.text);
      if (k.kind !== 'own') return <Note m={m} k={k} open={open} onToggle={onToggle} marked={marked} agent={agent} />;
      return <Own m={m} text={m.text} open={open} onToggle={onToggle} marked={marked} t={t} />;
    }
    // What the app put in: a hit in it is marked there (the line opened), else on the user's words.
    const inApp = marked && openApp && words.length > 0 && scoreOf(appText(sp), words) > 0;
    // What the user did themselves (attached files, picked a skill, answered an ask) stays on their side even with no words.
    const users = !!sp.own || sp.app.every((p) => p.kind === 'files' || p.kind === 'skill' || p.kind === 'ask');
    const line = <AppLine sp={sp} i={m.index} open={openApp} onToggle={onToggle} marked={inApp} t={t} side={users ? 'own' : 'agent'} />;
    if (!sp.own) {
      if (users) return <div className="own wa" data-i={m.index} data-kind="app" data-mark={marked || undefined}>{line}</div>;
      return <div className={`note app${marked ? ' marked' : ''}`} data-i={m.index} data-kind="app" data-mark={marked || undefined}>{line}</div>;
    }
    const k = kindOf(sp.own);
    if (k.kind !== 'own') {
      return <div className="appwrap" data-i={m.index} data-mark={marked || undefined}>{line}<Note m={m} k={k} open={open} onToggle={onToggle} marked={marked && !inApp} bare agent={agent} /></div>;
    }
    return <Own m={m} text={sp.own} open={open} onToggle={onToggle} marked={marked && !inApp} turnMarked={marked} t={t} pre={line} />;
  }
  const steps = stepsOf(m.tools);
  const text = m.text.trim();
  if (!text && !steps) return null;
  return (
    <div className="ag">
      {steps ? <div className="steps" data-i={text ? undefined : m.index}>{t(`session.steps.${plural(steps)}`, { n: steps })}</div> : null}
      {text && <div className={`msg agent${marked ? ' marked' : ''}`} data-i={m.index} data-mark={marked || undefined}><Markdown text={m.text} /></div>}
    </div>
  );
});

// ---------------------------------------------------------------- the words marked

type HighlightCtor = new (...r: Range[]) => unknown;
const highlights = (): { set: (k: string, v: unknown) => void; delete: (k: string) => void } | null => {
  const c = (globalThis as { CSS?: { highlights?: unknown } }).CSS;
  return c && c.highlights && 'Highlight' in globalThis ? c.highlights as never : null;
};

/** Ranges of the words in an element's text (each text node on its own). */
function rangesOf(el: HTMLElement, words: string[]): Range[] {
  const out: Range[] = [];
  const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const lo = (n.nodeValue ?? '').toLowerCase();
    for (const w of words) {
      for (let i = lo.indexOf(w); i >= 0; i = lo.indexOf(w, i + w.length)) {
        const r = document.createRange();
        r.setStart(n, i);
        r.setEnd(n, i + w.length);
        out.push(r);
      }
    }
  }
  return out;
}

// ---------------------------------------------------------------- the conversation

type Pin = { to: 'bottom' } | { to: 'mark'; i: number } | null;

export default function Conversation({ talk, session, at, hl, stop }: {
  talk: Talk; session: string; at: number | null; hl: string | null; stop: string | null;
}) {
  const agentOf = session.slice(0, Math.max(0, session.indexOf(':')));
  const t = useText();
  const { win, total, truncated } = talk;
  const ref = useRef<HTMLDivElement>(null);
  const top = useRef<HTMLDivElement>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const words = useMemo(() => wordsOf(hl), [hl]);
  const [mark, setMark] = useState<number | null>(null);
  const markRef = useRef(mark);
  markRef.current = mark;
  const [opened, setOpened] = useState<Set<number>>(() => new Set());
  const [landed, setLanded] = useState(false);
  const pin = useRef<Pin>(null);
  /** A landing is under way: where the reader is is not worth keeping yet. */
  const landing = useRef(false);
  const talkRef = useRef(talk);
  talkRef.current = talk;

  /** Open a message the reader lands on: its fold, and what the app put in it when the words are there. */
  const openAt = useCallback((i: number) => setOpened((o) => {
    const n = new Set(o).add(i);
    const msg = talkRef.current.now().msgs.find((x) => x.index === i);
    if (msg && msg.role === 'user' && words.length) {
      const sp = splitApp(msg.text);
      if (sp.app.length && scoreOf(appText(sp), words) > 0) n.add(-1 - i);
    }
    return n;
  }), [words]);

  const toggle = useCallback((i: number) => setOpened((s) => {
    const n = new Set(s);
    if (n.has(i)) n.delete(i); else n.add(i);
    return n;
  }), []);

  // -- where it opens ---------------------------------------------------------------
  const applyPin = useCallback(() => {
    const p = pin.current;
    if (!p) return;
    if (p.to === 'bottom') { window.scrollTo(0, document.documentElement.scrollHeight); return; }
    const el = document.querySelector<HTMLElement>(`.ses .talk [data-i="${p.i}"]`);
    if (!el) return;
    const bar = barBottom();
    const r = el.getBoundingClientRect();
    const room = window.innerHeight - bar;
    // A turn that fits sits a third of the way down; a taller one shows its first marked words.
    let y = r.top - bar - Math.max(16, (room - r.height) / 3);
    if (r.height > room * 0.9) {
      const hit = words.length ? rangesOf(el, words)[0]?.getBoundingClientRect() : null;
      y = hit && hit.top - r.top > room * 0.5 ? hit.top - bar - room / 3 : r.top - bar - 16;
    }
    window.scrollBy(0, y);
  }, [words]);

  const land = useCallback(async (mode: 'restore' | 'hit' | 'bottom', saved?: Saved) => {
    const tk = () => talkRef.current;
    const frame = () => new Promise((r) => requestAnimationFrame(() => r(null)));
    if (mode === 'restore' && saved) {
      for (let k = 0; k < 100 && tk().now().start > saved.start; k++) {
        const s = tk().now().start;
        await tk().loadEarlier(BIG);
        if (tk().now().start === s) break;
        await frame();
      }
      for (let k = 0; k < 100 && tk().now().end < saved.end; k++) {
        const e = tk().now().end;
        await tk().loadLater();
        if (tk().now().end === e) break;
        await frame();
      }
      await frame(); await frame();
      const el = document.querySelector<HTMLElement>(`.ses .talk [data-i="${saved.i}"]`);
      if (el) window.scrollBy(0, el.getBoundingClientRect().top - saved.top);
      if (saved.mark != null) { setMark(saved.mark); openAt(saved.mark); }
      landing.current = false;
      setLanded(true);
      return;
    }
    // Nothing to fetch: land before the first paint (an async function runs synchronously until it awaits).
    let fetched = false;
    if (mode === 'hit') {
      let target: number | null = null;
      let near: number | null = null;
      if (at != null) {
        const w = tk().now();
        if (at < w.start || at >= w.end) { fetched = true; await tk().around(at); await frame(); }
        const ms = tk().now().msgs;
        const named = ms.find((m) => m.index === at);
        near = named?.index ?? null;
        if (!words.length) target = near;
        else {
          // The message the index names, if it holds the words; else the nearest that does.
          let best: Message | null = null, bs = 0;
          for (const m of ms) {
            const sc = scoreOf(m.text, words);
            if (sc > bs || (sc === bs && sc > 0 && best && Math.abs(m.index - at) < Math.abs(best.index - at))) { best = m; bs = sc; }
          }
          target = named && bs > 0 && scoreOf(named.text, words) >= bs ? named.index : best?.index ?? null;
        }
      }
      if (target == null && words.length) {
        // Not named (an index from before it kept the message), or not where it said: the newest that holds the words, reading back.
        for (let k = 0; k < 40 && target == null; k++) {
          const ms = tk().now().msgs;
          for (let j = ms.length - 1; j >= 0; j--) if (scoreOf(ms[j].text, words) > 0) { target = ms[j].index; break; }
          if (target != null || tk().now().start <= 0) break;
          const st = tk().now().start;
          fetched = true;
          await tk().loadEarlier(BIG);
          if (tk().now().start === st) break;
        }
        if (fetched) await frame();
      }
      if (target != null) {
        setMark(target);
        openAt(target);
        pin.current = { to: 'mark', i: target };
      } else if (near != null) pin.current = { to: 'mark', i: near };   // the words are not in it: there, unmarked
      else pin.current = { to: 'bottom' };
    } else pin.current = { to: 'bottom' };
    if (fetched) await frame();
    applyPin();
    landing.current = false;
    setLanded(true);
    // Keep it there while late layout settles (the Markdown renderer arriving), until the reader moves.
    setTimeout(() => { pin.current = null; }, 2500);
  }, [at, words, applyPin, openAt]);

  const first = useRef(true);
  const key = `${at ?? ''}|${hl ?? ''}`;
  useLayoutEffect(() => {
    const saved = first.current ? entry().ses as Saved | undefined : undefined;
    first.current = false;
    landing.current = true;
    setLanded(false);
    setMark(null);
    // A hit's address always shows its mark: a kept place without one lands on the hit again.
    if (saved && saved.id === session && saved.key === key && (saved.mark != null || key === '|')) void land('restore', saved);
    else if (at != null || words.length) void land('hit');
    else {
      // The common case, at once: the end of the conversation, before the first paint.
      pin.current = { to: 'bottom' };
      window.scrollTo(0, document.documentElement.scrollHeight);
      landing.current = false;
      setLanded(true);
      setTimeout(() => { pin.current = null; }, 2500);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, session]);

  // the reader moves: stop holding the landing place
  useEffect(() => {
    const off = () => { pin.current = null; };
    const keys = (e: KeyboardEvent) => { if (['ArrowUp', 'ArrowDown', 'PageUp', 'PageDown', 'Home', 'End', ' '].includes(e.key)) off(); };
    window.addEventListener('wheel', off, { passive: true });
    window.addEventListener('touchstart', off, { passive: true });
    window.addEventListener('pointerdown', off);
    window.addEventListener('keydown', keys);
    return () => {
      window.removeEventListener('wheel', off); window.removeEventListener('touchstart', off);
      window.removeEventListener('pointerdown', off); window.removeEventListener('keydown', keys);
    };
  }, []);
  useEffect(() => {
    if (!ref.current || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => { if (pin.current) applyPin(); });
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, [applyPin]);

  // -- more as the reader nears either end ----------------------------------------
  const check = useCallback(() => {
    if (!landed || pin.current) return;
    const tk = talkRef.current;
    const margin = window.innerHeight;
    if (tk.earlier === 'idle' && tk.win.start > 0 && top.current && top.current.getBoundingClientRect().bottom > -margin) void tk.loadEarlier();
    if (tk.later === 'idle' && tk.win.end < tk.total && bottom.current && bottom.current.getBoundingClientRect().top < window.innerHeight + margin) void tk.loadLater();
  }, [landed]);
  useEffect(() => {
    if (!landed) return;
    let raf = 0;
    const on = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; check(); }); };
    window.addEventListener('scroll', on, { passive: true });
    const timer = setTimeout(check, 2600);
    return () => { window.removeEventListener('scroll', on); cancelAnimationFrame(raf); clearTimeout(timer); };
  }, [landed, check]);
  useEffect(() => { if (landed) requestAnimationFrame(check); }, [win, landed, check]);

  // -- where the reader is, kept in the history entry (Back and reload land there) --
  useEffect(() => {
    if (!landed) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const save = () => {
      if (landing.current) return;
      const bar = barBottom();
      const els = ref.current?.querySelectorAll<HTMLElement>('[data-i]') ?? [];
      for (const el of els) {
        const r = el.getBoundingClientRect();
        if (r.bottom > bar) {
          const w = talkRef.current.win;
          try { remember({ ses: { id: session, key, start: w.start, end: w.end, i: Number(el.dataset.i), top: r.top, mark: markRef.current } satisfies Saved }); } catch { /* too many writes */ }
          return;
        }
      }
    };
    const on = () => { clearTimeout(timer); timer = setTimeout(save, 300); };
    window.addEventListener('scroll', on, { passive: true });
    save();
    return () => { window.removeEventListener('scroll', on); clearTimeout(timer); };
  }, [landed, session, win, key]);

  // -- the words, highlighted in the marked turn ----------------------------------
  useEffect(() => {
    const hs = highlights();
    if (!hs || mark == null || !words.length) return;
    const el = ref.current?.querySelector<HTMLElement>(`[data-i="${mark}"]`);
    if (!el) return;
    const paint = () => {
      const Ctor = (globalThis as unknown as { Highlight: HighlightCtor }).Highlight;
      hs.set('orbital-hit', new Ctor(...rangesOf(el, words)));
    };
    paint();
    const mo = new MutationObserver(paint);
    mo.observe(el, { subtree: true, childList: true, characterData: true });
    return () => { mo.disconnect(); hs.delete('orbital-hit'); };
  }, [mark, words, win, opened]);

  const atEnd = win.end >= total;
  return (
    <div className="talk" ref={ref} data-testid="talk" data-landed={landed || undefined}>
      <div ref={top} className="edge">
        {win.start > 0 ? (
          <button type="button" className="earlier" data-testid="earlier" disabled={talk.earlier === 'loading'}
            aria-busy={talk.earlier === 'loading'} onClick={() => void talk.loadEarlier()}>
            {talk.earlier === 'failed' ? t('session.earlierFailed') : t('session.earlier')}
          </button>
        ) : truncated ? (
          <div className="steps" data-testid="not-shown">{t('session.notShown')}</div>
        ) : null}
      </div>
      {win.msgs.map((m) => (
        <Msg key={m.index} m={m} t={t} open={opened.has(m.index)} openApp={opened.has(-1 - m.index)} onToggle={toggle}
          marked={mark === m.index} words={mark === m.index ? words : NONE} agent={agentOf} />
      ))}
      <div ref={bottom} className="edge">
        {!atEnd && (
          <button type="button" className="earlier" data-testid="later" disabled={talk.later === 'loading'}
            aria-busy={talk.later === 'loading'} onClick={() => void talk.loadLater()}>
            {talk.later === 'failed' ? t('session.earlierFailed') : t('session.later')}
          </button>
        )}
      </div>
      {atEnd && stop && <div className="msg stop" data-testid="stop">{stop}</div>}
    </div>
  );
}
