// SPDX-License-Identifier: GPL-3.0-or-later
//
// Step 1: the agents the plugin reads that are on this machine, each with
// its mark, name and session count, all ticked. An unticked agent is
// hidden (the app's sub_agents_hidden): its sessions are left out of
// step 2 and the projects page. No sign-in, no locate card: the plugin does
// not run agents. Rows as the app's WizardAgentsStep draws them.

import { useState } from 'react';
import MessageAvatar from '@vendor/components/MessageAvatar';
import { conversationCount, type HistoryStatus } from '@vendor/utils/onboarding';
import { markSrc } from '../shared/agents';
import { useText } from '../shared/useText';
import type { SetupAgent } from './api';

/** The agent's mark in MessageAvatar's box, from the marks the build carries (shared/agents.ts `markSrc`): the
 *  app's public folder carries only Claude Code's and Codex's, so its own address for any other agent is not
 *  served. No mark, or one that fails: MessageAvatar's monogram, as before. */
function AgentAvatar({ slug }: { slug: string }) {
  const src = markSrc(slug);
  const [failed, setFailed] = useState(false);
  if (!src || failed) return <MessageAvatar variant="agent" agentHandle={slug} />;
  return (
    <div data-testid="message-avatar" data-variant="agent" data-agent-handle={slug}
      className="shrink-0 w-[26px] h-[26px] rounded-md flex items-center justify-center bg-card border border-border/60 p-[3px] overflow-hidden dark:bg-logo-tile dark:border-transparent">
      <img src={src} alt={slug} onError={() => setFailed(true)} className="w-full h-full object-contain" />
    </div>
  );
}

export default function AgentsStep({ agents, history, ticks, onToggle, locked }: {
  agents: SetupAgent[];
  history: HistoryStatus | null;
  ticks: Record<string, boolean>;
  onToggle: (slug: string, checked: boolean) => void;
  locked: boolean;
}) {
  const t = useText();
  if (agents.length === 0) {
    return <p className="text-sm text-secondary" data-testid="setup-agents-none">{t('plugin.agents.none')}</p>;
  }
  return (
    <ul className="space-y-2" data-testid="setup-agent-list">
      {agents.map((a) => {
        const n = conversationCount(history?.by_agent, a.slug);
        return (
          <li key={a.slug} data-testid={`setup-agent-${a.slug}`}>
            <label className="flex cursor-pointer items-center gap-3 surface-float-static surface-float-nested px-3 py-2.5 max-md:min-h-[44px]">
              <input
                type="checkbox"
                checked={ticks[a.slug] ?? true}
                onChange={(e) => onToggle(a.slug, e.target.checked)}
                disabled={locked}
                aria-label={a.name}
                data-testid={`setup-agent-check-${a.slug}`}
                className="h-4 w-4 shrink-0 cursor-pointer accent-accent disabled:cursor-default"
              />
              <AgentAvatar slug={a.slug} />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium text-primary">{a.name}</p>
                {n !== null && (
                  <p className="truncate text-xs text-secondary" data-testid={`setup-agent-count-${a.slug}`}>
                    {t(n === 1 ? 'plugin.agents.sessions.one' : 'plugin.agents.sessions.other', { n })}
                  </p>
                )}
              </div>
            </label>
          </li>
        );
      })}
    </ul>
  );
}
