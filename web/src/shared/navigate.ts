// SPDX-License-Identifier: GPL-3.0-or-later
//
// Two documents, one history: /setup and / (the dashboard, whose pages are
// addressed by the hash: shared/router.ts).

import { useEffect, useState } from 'react';
import { notify } from './router';

export type Page = '/' | '/setup';

const EVENT = 'orbital:navigate';

const current = (): Page => (window.location.pathname.replace(/\/+$/, '') === '/setup' ? '/setup' : '/');

export function navigate(page: Page): void {
  if (current() !== page) window.history.pushState(null, '', page);
  window.dispatchEvent(new Event(EVENT));
  if (page === '/') notify();
}

export function usePage(): Page {
  const [page, setPage] = useState<Page>(current);
  useEffect(() => {
    const update = () => setPage(current());
    window.addEventListener('popstate', update);
    window.addEventListener(EVENT, update);
    return () => {
      window.removeEventListener('popstate', update);
      window.removeEventListener(EVENT, update);
    };
  }, []);
  return page;
}
