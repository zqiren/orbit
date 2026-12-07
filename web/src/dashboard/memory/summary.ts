// SPDX-License-Identifier: GPL-3.0-or-later
//
// What helps choose a memory file, for the project page's four rows and the
// reader's top: how many entries, its size against its budget, when it last
// changed (the entries' dates), and who wrote in it.

import { inSlotOrder } from '../../shared/agents';
import { fmtN } from '../../shared/format';
import type { MemoryFile } from '../../shared/types';

export interface FileSummary {
  /** Entries (Now, Decisions, Lessons); null for Goals, which is one text. */
  count: number | null;
  /** "≈ 496 / 7,000", "≈ 50", or "" when the file is empty or absent. */
  size: string;
  /** The latest date an entry carries (YYYY-MM-DD), or null. */
  last: string | null;
  /** The agents that added entries, in slot order. */
  agents: string[];
  /** Some entry was written or edited by the user. */
  you: boolean;
}

export function summaryOf(f: MemoryFile): FileSummary {
  const tok = f.budget ? f.budget_tokens ?? f.tokens : f.tokens;
  const size = tok ? `≈ ${fmtN(tok)}${f.budget ? ` / ${fmtN(f.budget.soft)}` : ''}` : '';
  let last: string | null = null;
  const by = new Set<string>();
  let you = false;
  for (const e of f.entries) {
    for (const d of [e.edited, e.touched, e.created]) {
      const day = d ? d.slice(0, 10) : null;
      if (day && /^\d{4}-\d\d-\d\d$/.test(day) && (!last || day > last)) last = day;
    }
    if (e.by) by.add(e.by);
    if (e.edited) you = true;
  }
  return {
    count: f.key === 'goals' ? null : f.entries.length,
    size, last, agents: inSlotOrder(by), you,
  };
}
