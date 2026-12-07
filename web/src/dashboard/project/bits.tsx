// SPDX-License-Identifier: GPL-3.0-or-later
//
// Small pieces of the project page and the memory reader: the prototype's
// icons the shared set lacks (pencil, trash, plus, list, the three dots), the
// toast with its Undo, and
// the agent filter of the Artifacts and Sessions tabs (the prototype's
// projFilter; the tap rule is shared/agents.ts's tapAgent).

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Mark } from '../../shared/bits';
import { agentName, tapAgent } from '../../shared/agents';
import { useText } from '../../shared/useText';
import './toast.css';

const PATHS = {
  pencil: <path d="M4 20h4L19 9l-4-4L4 16v4z" />,
  trash: <path d="M4.5 7h15M10 11v6M14 11v6M6.5 7l.8 11.2A2 2 0 0 0 9.3 20h5.4a2 2 0 0 0 2-1.8L17.5 7M9.5 7V4.5h5V7" />,
  plus: <path d="M12 6v12M6 12h12" />,
  list: <path d="M9 6.5h11M9 12h11M9 17.5h11M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01" />,
  chevD: <path d="m7 10 5 5 5-5" />,
  toc: <path d="M4 6.5h16M4 12h11M4 17.5h13" />,
};

export function PIc({ n, s = 14, w = 1.7 }: { n: keyof typeof PATHS; s?: number; w?: number }) {
  return (
    <svg className="ic" width={s} height={s} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={w}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{PATHS[n]}</svg>
  );
}

export const Dots = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <circle cx="5.5" cy="12" r="1.7" /><circle cx="12" cy="12" r="1.7" /><circle cx="18.5" cy="12" r="1.7" />
  </svg>
);

// ---------------------------------------------------------------- the toast

export interface ToastMsg { body: ReactNode; undo?: () => void }
const ToastCtx = createContext<(m: ToastMsg) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

/** One toast at the bottom of the window; with Undo it stays 6 s, otherwise about 3. */
export function ToastHost({ children }: { children: ReactNode }) {
  const t = useText();
  const [msg, setMsg] = useState<ToastMsg | null>(null);
  const [show, setShow] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const say = useCallback((m: ToastMsg) => {
    setMsg(m); setShow(true);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setShow(false), m.undo ? 6000 : 3200);
  }, []);
  useEffect(() => () => clearTimeout(timer.current), []);
  // The page column (.pp) keeps a translate from its entry animation, which would make a fixed toast
  // sit at the column's bottom instead of the window's: the toast is drawn in the page's root (.of).
  const anchor = useRef<HTMLSpanElement>(null);
  const [host, setHost] = useState<Element | null>(null);
  useEffect(() => { setHost(anchor.current?.closest('.of') ?? null); }, []);
  const undo = () => {
    const f = msg?.undo; if (!f) return;
    clearTimeout(timer.current); setShow(false); setMsg({ body: msg.body }); f();
  };
  return (
    <ToastCtx.Provider value={say}>
      {children}
      <span ref={anchor} hidden />
      {host && createPortal(
        <div className="pj-toast" role="status" data-testid="toast" data-show={show ? 'true' : 'false'} data-undo={show && msg?.undo ? 'true' : 'false'}>
          {msg && (msg.undo
            ? <><span>{msg.body}</span><button type="button" data-testid="toast-undo" onClick={undo}>{t('project.toast.undo')}</button></>
            : msg.body)}
        </div>, host)}
    </ToastCtx.Provider>
  );
}

// ---------------------------------------------------------------- the agent filter

export function AgentToggles({ agents, show, setShow, tip }: {
  agents: string[]; show: Record<string, boolean>; setShow: (s: Record<string, boolean>) => void; tip?: (a: string) => string;
}) {
  if (agents.length < 2) return null;
  const tap = (a: string) => setShow(tapAgent(agents, show, a));
  return (
    <div className={`afilter${agents.length > 3 ? ' many' : ''}`} data-testid="agent-filter">
      {agents.map((a) => (
        <button key={a} type="button" data-agent={a} aria-pressed={!!show[a]} data-tt={tip ? tip(a) : agentName(a)}
          aria-label={agentName(a)} onClick={() => tap(a)}><Mark a={a} tt={false} /></button>
      ))}
    </div>
  );
}
