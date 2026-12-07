// SPDX-License-Identifier: GPL-3.0-or-later
//
// The You page's small pieces: the prototype's icons the shared set does not
// have (pencil, trash, plus, copy), the toast with Undo, the agents' marks
// lit where something is set up, and the helpers the sections share.

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { inSlotOrder } from '../../shared/agents';
import { Mark } from '../../shared/bits';

const IC = {
  pencil: <path d="M4 20h4L19 9l-4-4L4 16v4z" />,
  trash: <path d="M4.5 7h15M10 11v6M14 11v6M6.5 7l.8 11.2A2 2 0 0 0 9.3 20h5.4a2 2 0 0 0 2-1.8L17.5 7M9.5 7V4.5h5V7" />,
  plus: <path d="M12 6v12M6 12h12" />,
  copy: <><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V6a2 2 0 0 1 2-2h8" /></>,
} satisfies Record<string, ReactNode>;

export function YIc({ n, s = 14, w = 1.7 }: { n: keyof typeof IC; s?: number; w?: number }) {
  return (
    <svg className="ic" width={s} height={s} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={w}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{IC[n]}</svg>
  );
}

/** The agents in slot order; any agent the slots do not know, after them. */
export const agentOrder = (slugs: string[]): string[] => inSlotOrder(slugs);

/** Every agent's mark, lit where the thing is set up (the prototype's litMarks). */
export function LitMarks({ agents, has }: { agents: string[]; has: string[] }) {
  return (
    <span className="sa">
      {agents.map((a) => {
        const on = has.includes(a);
        return <Mark key={a} a={a} tt={false} cls={on ? '' : 'off'} />;
      })}
    </span>
  );
}

export const fmtSize = (b: number): string =>
  (b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(1)} KB` : `${(b / 1048576).toFixed(1)} MB`);

/** A local YYYY-MM-DD. */
export function isoDay(t: number): string {
  const d = new Date(t);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export const dirOf = (p: string): string => p.slice(0, p.lastIndexOf('/') + 1);
export const baseOf = (p: string): string => p.slice(p.lastIndexOf('/') + 1);

// ---------------------------------------------------------------- the toast

interface ToastState { text: string; undo?: () => void; show: boolean; n: number }

/** The prototype's toast: what was done, and Undo for six seconds. */
export function useToast(undoLabel: string): [ReactNode, (text: string, undo?: () => void) => void] {
  const [st, setSt] = useState<ToastState>({ text: '', show: false, n: 0 });
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const say = useCallback((text: string, undo?: () => void) => {
    clearTimeout(timer.current);
    setSt((s) => ({ text, undo, show: true, n: s.n + 1 }));
    timer.current = setTimeout(() => setSt((s) => ({ ...s, show: false, undo: undefined })), undo ? 6000 : 3200);
  }, []);
  useEffect(() => () => clearTimeout(timer.current), []);
  // Into the page's `.of` root: the frame's column keeps a translate from its entry
  // animation, which would make it the box a `position: fixed` toast is placed in.
  const [root, setRoot] = useState<Element | null>(null);
  useEffect(() => { setRoot(document.querySelector('.of')); }, []);
  const node = (
    <div className="toast" role="status" aria-live="polite" data-show={st.show} data-undo={!!st.undo && st.show} data-testid="you-toast">
      <span>{st.text}</span>
      {st.undo && (
        <button type="button" data-testid="you-undo" onClick={() => {
          const u = st.undo; clearTimeout(timer.current); setSt((s) => ({ ...s, show: false, undo: undefined })); u?.();
        }}>{undoLabel}</button>
      )}
    </div>
  );
  return [root ? createPortal(<div className="yp">{node}</div>, root) : null, say];
}
