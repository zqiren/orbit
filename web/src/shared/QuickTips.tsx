// SPDX-License-Identifier: GPL-3.0-or-later
//
// The quick tooltip (the prototype's .tt): any element with `data-tt` shows
// it under itself on hover, above when there is no room. One per page, inside
// the page's `.of` root; PageFrame and the front page each mount it.

import { useEffect, useRef } from 'react';

export default function QuickTips() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let cur: Element | null = null;
    const over = (e: MouseEvent) => {
      const el = (e.target as Element).closest?.('[data-tt]') ?? null;
      if (el === cur) return;
      cur = el; const tt = ref.current; if (!tt) return;
      if (!el) { tt.dataset.show = 'false'; return; }
      tt.textContent = (el as HTMLElement).dataset.tt ?? ''; tt.dataset.show = 'true';
      const r = el.getBoundingClientRect(), w = tt.offsetWidth, h = tt.offsetHeight;
      const x = r.left + r.width / 2 - w / 2; let y = r.bottom + 8;
      if (y + h > window.innerHeight - 8) y = r.top - h - 8;
      tt.style.transform = `translate(${Math.round(Math.max(8, Math.min(window.innerWidth - w - 8, x)))}px, ${Math.round(y)}px)`;
    };
    const hide = () => { cur = null; if (ref.current) ref.current.dataset.show = 'false'; };
    document.addEventListener('mouseover', over);
    document.addEventListener('click', hide, true);
    window.addEventListener('scroll', hide, { passive: true });
    return () => {
      document.removeEventListener('mouseover', over);
      document.removeEventListener('click', hide, true);
      window.removeEventListener('scroll', hide);
    };
  }, []);
  return <div className="tt" ref={ref} role="tooltip" />;
}
