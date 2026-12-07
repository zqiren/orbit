// SPDX-License-Identifier: GPL-3.0-or-later
//
// An agent's mark at list size: the app's vendor mark (utils/agentIcons) on
// the tile MessageAvatar uses, so black marks stay visible in dark mode.

import { getAgentIcon } from '@vendor/utils/agentIcons';

export default function AgentMark({ slug, size = 18 }: { slug: string; size?: number }) {
  const icon = getAgentIcon(slug);
  const box = { width: size, height: size };
  if (!icon.src) {
    return (
      <span
        style={{ ...box, backgroundColor: icon.color }}
        className="inline-flex shrink-0 items-center justify-center rounded-[4px] text-[8px] font-semibold text-white"
      >
        {icon.monogram}
      </span>
    );
  }
  return (
    <span
      style={box}
      className="inline-flex shrink-0 items-center justify-center overflow-hidden rounded-[4px] p-[2px] dark:bg-logo-tile"
    >
      <img src={icon.src} alt={slug} className="h-full w-full object-contain" />
    </span>
  );
}
