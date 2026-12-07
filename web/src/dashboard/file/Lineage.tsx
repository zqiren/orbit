// SPDX-License-Identifier: GPL-3.0-or-later
//
// A file's lineage: one row per session that created or edited it, newest
// first: the agent's mark, the title (opens the session), created or edited
// N×, the day, and "Continue in" for that row's session (always on the
// newest row, on the others on hover or focus; on a phone always): one click
// opens that session in the agent with this file going with it
// (session/ContinueIn.tsx), its agents the row's own (`continue_in`).
//
// Over the viewer it is one control in the file's line ("[mark] 3 sessions"),
// opening the rows over the content (the address keeps `&lineage` while
// open), with "Continue in" for the newest session beside it, one click
// away. Without a viewer (a file outside the folder, a file that is gone)
// the rows are the page's body.

import { useEffect, useRef, type ReactNode } from 'react';
import { Mark } from '../../shared/bits';
import { dayOf, dayShort, toTime } from '../../shared/format';
import { useFrontMaybe } from '../../shared/frontData';
import { open, sessionAt } from '../../shared/router';
import type { LineageRow } from '../../shared/types';
import { useText } from '../../shared/useText';
import { useLocale } from '@vendor/i18n/LocaleContext';
import { ContinueIn } from '../session/ContinueIn';

const plural = (n: number) => (n === 1 ? 'one' : 'other');

export function Rows({ project, rows, show, file }: {
  project: string; rows: LineageRow[]; show: (body: ReactNode) => void;
  /** The file's absolute path, which goes with a continue (none: the file is gone). */
  file?: string;
}) {
  const t = useText();
  const { locale } = useLocale();
  const f = useFrontMaybe();
  const now = f?.now ?? Date.now();
  const day = (iso: string | null) => {
    const at = toTime(iso);
    if (Number.isNaN(at)) return '';
    const g = dayOf(at, now);
    return g === 'today' ? t('front.day.today') : g === 'yesterday' ? t('front.day.yesterday') : dayShort(at, now, locale);
  };
  return (
    <div className="lineage" data-testid="lineage">
      {rows.map((r, i) => (
        <div key={r.session} className={`lr${i ? '' : ' lr0'}`} data-gsid={r.session}>
          <Mark a={r.agent} />
          <button type="button" className="lt" title={r.title} data-open-conv={r.session}
            onClick={() => open(sessionAt(project, r.session))}>{r.title || '—'}</button>
          <span className="lw">{r.created ? t('file.created') : r.edits > 1 ? t('file.editedN', { n: r.edits }) : t('file.edited')}</span>
          <span className="ld">{day(r.at)}</span>
          <span className="lg"><ContinueIn project={project} session={r.session} agents={r.continue_in ?? []} show={show} file={file} /></span>
        </div>
      ))}
    </div>
  );
}

const DOWN = (
  <svg className="ic" width={11} height={11} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.4}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
);

/** The folded lineage in the file's line, and Continue in for the newest session. */
export default function Lineage({ project, rows, open: isOpen, onOpen, show, file }: {
  project: string;
  rows: LineageRow[];
  /** The file's absolute path, which goes with a continue. */
  file?: string;
  /** The rows shown over the content (the address's `&lineage`). */
  open: boolean;
  onOpen: (open: boolean) => void;
  show: (body: ReactNode) => void;
}) {
  const t = useText();
  const wrap = useRef<HTMLDivElement>(null);
  const newest = rows[0];

  useEffect(() => {
    if (!isOpen) return;
    const away = (e: Event) => { if (!wrap.current?.contains(e.target as Node)) onOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') onOpen(false); };
    document.addEventListener('pointerdown', away);
    document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', esc); };
  }, [isOpen, onOpen]);

  if (!newest) return null;
  return (
    <div className="lin" ref={wrap}>
      <button type="button" className="lb" aria-expanded={isOpen} aria-haspopup="true" data-testid="lineage-toggle"
        title={newest.title} onClick={() => onOpen(!isOpen)}>
        <Mark a={newest.agent} sm tt={false} />
        <span>{t(`file.sessions.${plural(rows.length)}`, { n: rows.length })}</span>{DOWN}
      </button>
      <span className="lq" data-testid="lineage-continue">
        <ContinueIn project={project} session={newest.session} agents={newest.continue_in ?? []} show={show} file={file} />
      </span>
      {isOpen && <div className="lpop" data-testid="lineage-pop"><Rows project={project} rows={rows} show={show} file={file} /></div>}
    </div>
  );
}
