// SPDX-License-Identifier: GPL-3.0-or-later
//
// The prototype's toast (its `toast(html, undo)`): one dark line at the
// bottom of the window, gone after a few seconds; with an Undo it stays
// longer and its button is live. The session page and the file page each
// keep one: `const [toast, show] = useToast();` then render `{toast}`.

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useText } from '../../shared/useText';
import './session.css';

interface Shown { body: ReactNode; undo: (() => void) | null; key: number }

export function useToast(): [ReactNode, (body: ReactNode, undo?: () => void) => void] {
  const t = useText();
  const [shown, setShown] = useState<Shown | null>(null);
  const [visible, setVisible] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const n = useRef(0);

  const show = useCallback((body: ReactNode, undo?: () => void) => {
    clearTimeout(timer.current);
    setShown({ body, undo: undo ?? null, key: ++n.current });
    setVisible(true);
    timer.current = setTimeout(() => setVisible(false), undo ? 6000 : 3200);
  }, []);
  useEffect(() => () => clearTimeout(timer.current), []);

  const node = (
    <div className="ses-toast" role="status" aria-live="polite" data-show={visible && !!shown ? 'true' : 'false'}
      data-undo={visible && !!shown?.undo ? 'true' : 'false'} data-testid="toast">
      {shown && <span key={shown.key} className="tb">{shown.body}</span>}
      {shown?.undo && (
        <button type="button" data-testid="toast-undo" onClick={() => {
          const u = shown.undo;
          clearTimeout(timer.current);
          setVisible(false);
          setShown((s) => (s ? { ...s, undo: null } : s));
          u?.();
        }}>{t('session.undo')}</button>
      )}
    </div>
  );
  // Into the page's root: the page column is animated in with a transform,
  // which would make `position: fixed` relative to the column, not the window.
  const root = typeof document !== 'undefined' ? document.querySelector('.of[data-testid=page]') : null;
  return [root ? createPortal(node, root) : node, show];
}
