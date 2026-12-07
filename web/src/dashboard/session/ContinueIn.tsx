// SPDX-License-Identifier: GPL-3.0-or-later
//
// "Continue in": one mark per agent that opens this session with one click
// (the server's `continue_in`: the session's own agent when it reopens it,
// every agent Orbit lands a session in). A click launches it, the same as
// the launcher's continue (POST …/start with no message and no level:
// core/handover.py): its own agent reopens it, another agent opens on the
// landed short session, where the person works with that agent, nothing
// typed or sent. From a file page the file goes with it (`artifacts`): the
// landed copy's opening names it. The prototype's rule for many agents (its
// agentButtons): all of them up to four; past that, the three this project
// uses most, the rest behind "…". The session page and each row of a file's
// lineage use it.

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Mark } from '../../shared/bits';
import { agentName, slotOf } from '../../shared/agents';
import * as client from '../../shared/client';
import { shortPath } from '../../shared/format';
import { shownCommand } from '../../shared/StartBox';
import { useFrontMaybe } from '../../shared/frontData';
import { useText } from '../../shared/useText';
import './session.css';

const DOTS = (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <circle cx="5.5" cy="12" r="1.7" /><circle cx="12" cy="12" r="1.7" /><circle cx="18.5" cy="12" r="1.7" />
  </svg>
);

/** The agents in the order they are drawn, and which of them sit behind "…". */
export function splitAgents(agents: string[], used: Record<string, number> | null): [string[], string[]] {
  if (agents.length <= 4) return [agents, []];
  const top = agents.slice().sort((x, y) => (used?.[y] ?? 0) - (used?.[x] ?? 0) || slotOf(x) - slotOf(y)).slice(0, 3);
  return [agents.filter((a) => top.includes(a)), agents.filter((a) => !top.includes(a))];
}

export function ContinueIn({ project, session, agents, show, file, label = true }: {
  project: string;
  /** The session's ref. */
  session: string;
  /** The agents that open it with one click (the server's `continue_in`). */
  agents: string[];
  /** The page's toast. */
  show: (body: ReactNode) => void;
  /** A file page's file (its absolute path): it goes with the session. */
  file?: string;
  /** The words before the marks (the session page; a lineage row draws its own). */
  label?: boolean;
}) {
  const t = useText();
  const f = useFrontMaybe();
  const [busy, setBusy] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLSpanElement>(null);
  const used = f?.data.projects.find((p) => p.id === project)?.sessions ?? null;
  const [inline, rest] = splitAgents(agents, used);

  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('pointerdown', away);
    document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', esc); };
  }, [open]);

  const go = async (a: string) => {
    if (busy) return;
    setBusy(a);
    setOpen(false);
    try {
      const r = await client.start(project, { agent: a, session, ...(file ? { artifacts: [file] } : {}) });
      const home = f?.data.home ?? '';
      const cmd = r.argv ? shownCommand(r.argv) : '';
      show(<><Mark a={a} sm tt={false} /><span>{t(r.place === 'app' ? 'session.inApp' : 'session.terminal')}</span>
        {r.folder && <code>{shortPath(r.folder, home)}</code>}{cmd && <code>{cmd}</code>}</>);
    } catch (err) {
      const words = err instanceof client.ApiError ? err.detail : err instanceof Error ? err.message : String(err);
      show(<><Mark a={a} sm tt={false} /><span>{words}</span></>);
    } finally {
      setBusy(null);
    }
  };

  const btn = (a: string) => (
    <button key={a} type="button" data-go={a} data-tt={agentName(a)} aria-label={t('session.continueWith', { agent: agentName(a) })}
      aria-busy={busy === a} disabled={busy !== null && busy !== a} onClick={() => { void go(a); }}>
      <Mark a={a} tt={false} />
    </button>
  );

  if (!agents.length) return null;
  return (
    <>
      {label && <span className="lgl">{t('session.continueIn')}</span>}
      {inline.map(btn)}
      {rest.length > 0 && (
        <span className="agmore" ref={wrap}>
          <button type="button" aria-label={t('session.moreAgents')} aria-expanded={open} aria-haspopup="true"
            data-testid="agents-more" onClick={() => setOpen((o) => !o)}>{DOTS}</button>
          {open && <span className="agpop">{rest.map(btn)}</span>}
        </span>
      )}
    </>
  );
}
