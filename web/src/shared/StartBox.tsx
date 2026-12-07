// SPDX-License-Identifier: GPL-3.0-or-later
//
// What opens under an agent's mark on the project page's Start, the one
// place the person means to type: one line for the new task's message, the
// permission level inside it, the agent's mark to go (POST …/start). The
// level last used is remembered in this browser. "Continue in" has no box:
// one click opens the session, nothing typed (session/ContinueIn.tsx). An
// agent Orbit is only plugged into (no landing) is continued from here by
// typing "continue": its plugin picks up the folder's latest session.

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Mark } from './bits';
import { agentName } from './agents';
import * as client from './client';
import type { Permission, StartAnswer } from './types';
import { useText } from './useText';
import './startbox.css';

const LEVELS: Permission[] = ['ask', 'edits', 'full'];
const LEVEL_KEY = 'orbit.start.permission';

function readLevel(): Permission {
  try {
    const v = localStorage.getItem(LEVEL_KEY);
    return (LEVELS as string[]).includes(v ?? '') ? (v as Permission) : 'edits';
  } catch { return 'edits'; }
}

function saveLevel(v: Permission) {
  try { localStorage.setItem(LEVEL_KEY, v); } catch { /* private mode */ }
}

/** The command as a toast shows it: the program's name, then its words. */
export function shownCommand(argv: string[]): string {
  if (!argv.length) return '';
  const prog = argv[0].split(/[\\/]/).pop() ?? argv[0];
  const words = argv.slice(1).map((w) => (/[\s"']/.test(w) ? `"${w.length > 40 ? w.slice(0, 39) + '…' : w}"` : w));
  const line = ['$', prog, ...words].join(' ');
  return line.length > 110 ? line.slice(0, 109) + '…' : line;
}

export function StartBox({ project, agent, onClose, onDone }: {
  project: string;
  agent: string;
  onClose: () => void;
  /** The answer, or the error's words. */
  onDone: (answer: StartAnswer | null, error?: string) => void;
}) {
  const t = useText();
  const [msg, setMsg] = useState('');
  const [level, setLevel] = useState<Permission>(readLevel);
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLFormElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [shift, setShift] = useState(0);

  useEffect(() => { input.current?.focus(); }, []);
  useLayoutEffect(() => {
    const r = box.current?.getBoundingClientRect();
    if (r && r.right > window.innerWidth - 12) setShift(Math.min(r.left - 12, r.right - window.innerWidth + 12));
  }, []);
  useEffect(() => {
    const away = (e: Event) => { if (!busy && !box.current?.contains(e.target as Node)) onClose(); };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape' && !busy) onClose(); };
    document.addEventListener('pointerdown', away);
    document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', esc); };
  }, [busy, onClose]);

  const go = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (busy) return;
    setBusy(true);
    saveLevel(level);
    try {
      onDone(await client.start(project, { agent, message: msg.trim(), permission: level }));
    } catch (err) {
      onDone(null, err instanceof client.ApiError ? err.detail : err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="sbox" ref={box} onSubmit={go} style={shift ? { translate: `${-shift}px 0` } : undefined}
      data-testid="startbox" aria-busy={busy}>
      <input ref={input} value={msg} onChange={(e) => setMsg(e.target.value)} disabled={busy} maxLength={20000}
        placeholder={t('shell.start.new')} aria-label={t('shell.start.message')} />
      <span className="lv" role="radiogroup" aria-label={t('shell.start.level')}>
        {LEVELS.map((l) => (
          <button key={l} type="button" role="radio" aria-checked={level === l} disabled={busy}
            data-tt={t(`shell.start.${l}.tt`)} data-level={l} onClick={() => setLevel(l)}>{t(`shell.start.${l}`)}</button>
        ))}
      </span>
      <button type="submit" className="sgo" disabled={busy} aria-busy={busy} data-tt={agentName(agent)}
        aria-label={t('project.startWith', { agent: agentName(agent) })}>
        <Mark a={agent} sm tt={false} />
      </button>
    </form>
  );
}
