// SPDX-License-Identifier: GPL-3.0-or-later
//
// The front page's data, fetched once per window and shared: the front page
// draws it, and the search in every page's top bar searches it (with the
// server's index for the words inside sessions). Polled while the server
// says "scanning", as the front page always was; fetched again in the
// background when the front page opens and the copy is over a minute old.
//
// `useFront()` is the model the rows and the search read: the data with the
// language, the clock, the agents in slot order and each project's sphere.

import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import type { Locale } from '@vendor/i18n/locales';
import { useLocale } from '@vendor/i18n/LocaleContext';
import { agentsHere, inSlotOrder, learnAgents } from './agents';
import { front as fetchFront } from './client';
import { toTime } from './format';
import { orbitProjectOf, type OrbitProject } from './sphere';
import type { FrontPartial, FrontProject, FrontReady } from './types';
import { useText, type Text } from './useText';

const POLL_MS = 1000;
// While the first read sends the page as far as it is read: often, so the picture grows smoothly.
const POLL_PARTIAL_MS = 400;
const POLL_MAX_MS = 300000;
const STALE_MS = 60000;

interface Store { data: FrontReady | null; at: number; failed: boolean; running: boolean; partial: FrontPartial | null; read: { h: number; t: number } | null; files: boolean }
const store: Store = { data: null, at: 0, failed: false, running: false, partial: null, read: null, files: false };
const subs = new Set<() => void>();
const tell = () => subs.forEach((f) => f());

async function run(): Promise<void> {
  if (store.running) return;
  store.running = true; store.failed = false; tell();
  const started = Date.now();
  try {
    for (;;) {
      const body = await fetchFront({ artifacts: store.files && !store.data });
      if (body.status === 'ready') { learnAgents(body.agents_info); store.data = body; store.at = Date.now(); store.partial = null; return; }
      if (body.partial && !store.data) { learnAgents(body.partial.agents_info); store.partial = body.partial; store.read = body.read ?? null; tell(); }
      if (Date.now() - started > POLL_MAX_MS) { if (!store.data) store.failed = true; return; }
      await new Promise((r) => setTimeout(r, body.partial ? POLL_PARTIAL_MS : POLL_MS));
    }
  } catch {
    if (!store.data) store.failed = true;
  } finally {
    store.running = false; tell();
  }
}

/** Ask for the data (again when `fresh` and the copy is old). */
export function loadFront(fresh = false): void {
  if (!store.data || (fresh && Date.now() - store.at > STALE_MS)) void run();
}

/** Ask for the files too while the first read runs (the Tree draws them). */
export function wantFrontFiles(on: boolean): void { store.files = on; }

export function useFrontData(o: { fresh?: boolean } = {}): { data: FrontReady | null; failed: boolean; retry: () => void; partial: FrontPartial | null; read: { h: number; t: number } | null } {
  const [, bump] = useState(0);
  useEffect(() => {
    const f = () => bump((n) => n + 1);
    subs.add(f);
    loadFront(!!o.fresh);
    return () => { subs.delete(f); };
  }, [o.fresh]);
  return { data: store.data, failed: store.failed, retry: () => void run(), partial: store.data ? null : store.partial, read: store.data ? null : store.read };
}

// ---------------------------------------------------------------- the theme

/** "light" | "dark", following the app's theme stamp on <html>. */
export function useTheme(): string {
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme ?? 'light');
  useEffect(() => {
    const mo = new MutationObserver(() => setTheme(document.documentElement.dataset.theme ?? 'light'));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    return () => mo.disconnect();
  }, []);
  return theme;
}

// ---------------------------------------------------------------- the model

export interface Front {
  data: FrontReady;
  t: Text;
  locale: Locale;
  /** The server's clock. */
  now: number;
  /** The agents shown, in slot order. */
  agents: string[];
  /** Those a list's filter offers: with more than two, the ones with sessions (shared/agents.ts agentsHere). */
  listed: string[];
  projects: Map<string, FrontProject>;
  orbitOf: Map<string, OrbitProject>;
  tokMax: number;
  /** Where the colour variables are read (the page's `.of`). */
  root: () => Element | null;
  /** Changes when the theme does, so the small spheres repaint. */
  theme: string;
}

export const FrontCtx = createContext<Front | null>(null);
/** The model; only inside a FrontProvider that has data. */
export const useFront = (): Front => useContext(FrontCtx)!;
/** The model, or null before the data. */
export const useFrontMaybe = (): Front | null => useContext(FrontCtx);

export function useFrontModel(data: FrontReady | null): Front | null {
  const t = useText();
  const { locale } = useLocale();
  const theme = useTheme();
  return useMemo(() => {
    if (!data) return null;
    const now = toTime(data.now) || Date.now();
    const orbitOf = new Map<string, OrbitProject>(data.projects.map((p) => [p.id, orbitProjectOf(p, now)]));
    return {
      data, t, locale, now, agents: inSlotOrder(data.agents), orbitOf,
      listed: agentsHere(inSlotOrder(data.agents), (a) => data.totals.sessions[a] ?? 0),
      projects: new Map(data.projects.map((p) => [p.id, p])),
      tokMax: Math.max(0, ...[...orbitOf.values()].map((p) => p.tokT)),
      root: () => document.querySelector('.of'), theme,
    };
  }, [data, t, locale, theme]);
}

/** The model for everything inside (null until the data is there). */
export function FrontProvider({ children, fresh }: { children: ReactNode; fresh?: boolean }) {
  const { data } = useFrontData({ fresh });
  const model = useFrontModel(data);
  return <FrontCtx.Provider value={model}>{children}</FrontCtx.Provider>;
}
