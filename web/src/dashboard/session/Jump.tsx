// SPDX-License-Identifier: GPL-3.0-or-later
//
// The user's own turns as a short list, to move through a long session: a
// control in the session's bar that opens the list over the conversation
// (no panel that stays on). The turn being read is lit; a press scrolls to
// that turn. Opening it loads the rest of the session, so every turn is in
// the list; what other sessions and background tasks sent is left out, and so
// is a turn that is the Orbital app's alone (appTexts.ts). A turn the app put
// its blocks before is listed by the user's words.

import { useEffect, useMemo, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { dayOf, dayShort, hhmm, toTime } from '../../shared/format';
import { useFrontMaybe } from '../../shared/frontData';
import { useText } from '../../shared/useText';
import { useLocale } from '@vendor/i18n/LocaleContext';
import { barBottom, type Talk } from './Conversation';
import { splitApp } from './appTexts';
import { firstLine, kindOf } from './kinds';

/** The user's own words in a message, or "" when there are none (another session's, a task's, the app's). */
export function ownWords(text: string): string {
  if (!text.trim()) return '';
  const sp = splitApp(text);
  const words = sp.app.length ? sp.own : text;
  return words && kindOf(words).kind === 'own' ? words : '';
}

const LIST = (
  <svg width={16} height={16} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" aria-hidden="true">
    <path d="M9 6.5h11M9 12h11M9 17.5h11" /><circle cx="4.5" cy="6.5" r="1.1" fill="currentColor" stroke="none" />
    <circle cx="4.5" cy="12" r="1.1" fill="currentColor" stroke="none" /><circle cx="4.5" cy="17.5" r="1.1" fill="currentColor" stroke="none" />
  </svg>
);

export default function Jump({ talk }: { talk: Talk }) {
  const t = useText();
  const { locale } = useLocale();
  const f = useFrontMaybe();
  const now = f?.now ?? Date.now();
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [cur, setCur] = useState<number | null>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);

  const own = useMemo(() => talk.win.msgs.flatMap((m) => {
    const words = m.role === 'user' ? ownWords(m.text) : '';
    return words ? [{ m, words }] : [];
  }), [talk.win.msgs]);
  const all = talk.win.start <= 0 && talk.win.end >= talk.total;

  /** The user's turn being read: the last one whose top is above a third of the window. */
  const reading = () => {
    const line = barBottom() + (window.innerHeight - barBottom()) / 3;
    let at: number | null = null;
    for (const { m } of own) {
      const el = document.querySelector<HTMLElement>(`.ses .talk [data-i="${m.index}"]`);
      if (!el) continue;
      if (el.getBoundingClientRect().top <= line) at = m.index; else break;
    }
    return at ?? own[0]?.m.index ?? null;
  };

  const toggle = async () => {
    if (open) { setOpen(false); return; }
    setCur(reading());
    setOpen(true);
    if (!all) {
      setLoading(true);
      await talk.loadAll();
      setLoading(false);
      setCur(reading());
    }
  };

  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('pointerdown', away);
    document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', esc); };
  }, [open]);
  useEffect(() => {
    if (open) list.current?.querySelector<HTMLElement>('[data-current="true"]')?.scrollIntoView({ block: 'center' });
  }, [open, cur, loading]);

  const when = (iso: string | null) => {
    const at = toTime(iso);
    if (Number.isNaN(at)) return '';
    return dayOf(at, now) === 'today' ? hhmm(at) : `${dayShort(at, now, locale)} ${hhmm(at)}`;
  };

  if (own.length < 2 && all) return null;
  return (
    <div className="jump" ref={wrap}>
      <button type="button" className="ib" aria-expanded={open} aria-haspopup="true" data-testid="jump"
        aria-label={t('session.jump')} data-tt={open ? undefined : t('session.jump')} onClick={() => void toggle()}>{LIST}</button>
      {open && (
        <div className="jpop" ref={list} role="menu" data-testid="jump-list">
          {own.map(({ m, words }) => (
            <button key={m.index} type="button" role="menuitem" className="jr" data-jump={m.index}
              data-current={m.index === cur ? 'true' : undefined}
              onClick={() => { setOpen(false); void talk.jumpTo(m.index); }}>
              <span className="jt">{firstLine(words) || words.trim().slice(0, 80)}</span>
              <span className="jw">{when(m.at)}</span>
            </button>
          ))}
          {loading && <div className="jl"><Loader2 size={14} aria-hidden="true" /></div>}
        </div>
      )}
    </div>
  );
}
