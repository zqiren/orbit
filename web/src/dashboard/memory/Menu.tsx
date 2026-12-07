// SPDX-License-Identifier: GPL-3.0-or-later
//
// A small list that opens under its button: the slim top's sections, and the
// section a new entry goes to. Closes on a choice, Escape, or a click
// outside; the arrow keys move between the items; the current item is marked.

import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';

export interface MenuItem { key: string; label: ReactNode; aside?: ReactNode; current?: boolean; testid?: string; data?: Record<string, string> }

export default function Menu({ button, items, onPick, className = '', label, align = 'left', testid }: {
  button: (open: boolean) => ReactNode;
  items: MenuItem[];
  onPick: (key: string) => void;
  className?: string;
  label: string;
  align?: 'left' | 'right';
  testid?: string;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!root.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('pointerdown', away, true);
    const cur = list.current?.querySelector<HTMLButtonElement>('[aria-current="true"]') ?? list.current?.querySelector<HTMLButtonElement>('button');
    cur?.focus({ preventScroll: true });
    cur?.scrollIntoView({ block: 'nearest' });
    return () => document.removeEventListener('pointerdown', away, true);
  }, [open]);

  const keys = (e: KeyboardEvent) => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); setOpen(false); root.current?.querySelector<HTMLButtonElement>('.mb')?.focus(); return; }
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const bs = [...(list.current?.querySelectorAll<HTMLButtonElement>('button') ?? [])];
    const i = bs.indexOf(document.activeElement as HTMLButtonElement);
    bs[(i + (e.key === 'ArrowDown' ? 1 : bs.length - 1)) % bs.length]?.focus();
  };

  return (
    <div className={`mnu ${className}`} ref={root} onKeyDown={keys}>
      <button type="button" className="mb" aria-haspopup="menu" aria-expanded={open} aria-label={label} data-testid={testid}
        onClick={(e) => { e.stopPropagation(); setOpen((o) => !o); }}>{button(open)}</button>
      {open && (
        <div className="mlist" role="menu" ref={list} data-align={align}>
          {items.map((it) => (
            <button key={it.key} type="button" role="menuitem" aria-current={it.current ? 'true' : undefined} data-testid={it.testid}
              {...Object.fromEntries(Object.entries(it.data ?? {}).map(([k, v]) => [`data-${k}`, v]))}
              onClick={(e) => { e.stopPropagation(); setOpen(false); onPick(it.key); }}>
              <span className="ml">{it.label}</span>{it.aside != null && <span className="ma">{it.aside}</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
