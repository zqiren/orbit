// SPDX-License-Identifier: GPL-3.0-or-later
//
// The front page's words (prototypes/dashboard/concepts/orbit-switch), as
// few as there. Chinese first; the English beside it is derived from it.
// Keys start with "front." (shared/useText.ts merges every page's file).
// The search and the rows in shared/ use some of these too.

import type { StringEntry } from '@vendor/i18n/strings';

export const FRONT_STRINGS = {
  'front.since': { zh: '{date}以来', en: 'Since {date}' },
  'front.tokens': { zh: 'token', en: 'tokens' },
  'front.tokens.hint': { zh: '各 Agent 自己记录的用量，含重读的缓存', en: 'As the agents report them, re-reading included.' },
  'front.sessions': { zh: '会话', en: 'sessions' },
  'front.sessions.one': { zh: '会话', en: 'session' },
  'front.learnings': { zh: '经验', en: 'learnings' },
  'front.learnings.hint': { zh: '{d} 条决策\n{l} 条教训', en: '{d} decisions\n{l} lessons' },
  'front.projects': { zh: '项目', en: 'projects' },
  'front.projects.one': { zh: '项目', en: 'project' },
  'front.learnings.one': { zh: '经验', en: 'learning' },
  'front.disc.hint': {
    zh: '大小：token\n越靠近中心：越近活跃\n外层：{date}以来新增\n中心：你',
    en: 'Size: tokens.\nNearer the centre: active more recently.\nOuter layer: added since {date}.\nCentre: you.',
  },
  'front.disc.hintNoSince': {
    zh: '大小：token\n越靠近中心：越近活跃\n中心：你',
    en: 'Size: tokens.\nNearer the centre: active more recently.\nCentre: you.',
  },
  'front.disc.label': { zh: '你的项目在轨道上，大小是 token', en: 'Your projects in orbit, sized by tokens' },
  'front.since.tokens': { zh: '+{n} token', en: '+{n} tokens' },
  'front.since.sessions': { zh: '+{n} 会话', en: '+{n} sessions' },
  'front.since.learnings': { zh: '+{n} 经验', en: '+{n} learnings' },
  'front.since.projects.one': { zh: '{n} 个项目', en: '{n} project' },
  'front.since.projects.other': { zh: '{n} 个项目', en: '{n} projects' },
  'front.tip.since': { zh: '{date}以来 +{n}', en: '+{n} since {date}' },
  'front.lens.projects': { zh: '项目', en: 'Projects' },
  'front.lens.sessions': { zh: '会话', en: 'Sessions' },
  'front.lens.artifacts': { zh: '产出', en: 'Artifacts' },
  'front.lens.agents': { zh: 'Agent', en: 'Agents' },
  'front.col.new': { zh: '新增', en: 'New' },
  'front.col.learnings': { zh: '经验', en: 'Learnings' },
  'front.col.sessions': { zh: '会话', en: 'Sessions' },
  'front.col.artifacts': { zh: '产出', en: 'Artifacts' },
  'front.col.projects': { zh: '项目', en: 'Projects' },
  'front.col.tokens': { zh: 'Token', en: 'Tokens' },
  'front.col.last': { zh: '最近', en: 'Last' },
  'front.day.today': { zh: '今天', en: 'Today' },
  'front.day.yesterday': { zh: '昨天', en: 'Yesterday' },
  'front.day.earlier': { zh: '更早', en: 'Earlier' },
  'front.showAll': { zh: '全部 {n} 个', en: 'Show all {n}' },
  'front.showAllPlain': { zh: '全部', en: 'Show all' },
  'front.showMore': { zh: '更多', en: 'Show more' },
  'front.nothingFound': { zh: '没有找到', en: 'Nothing found' },
  'front.noSessions': { zh: '没有会话', en: 'No sessions' },
  'front.byAgents': { zh: '智能体启动的', en: 'Started by agents' },
  'front.noArtifacts': { zh: '没有产出', en: 'No artifacts' },
  'front.search': { zh: '搜索', en: 'Search' },
  'front.artifacts.one': { zh: '{n} 个产出', en: '{n} artifact' },
  'front.artifacts.other': { zh: '{n} 个产出', en: '{n} artifacts' },
  'front.sessionsN.one': { zh: '{n} 个会话', en: '{n} session' },
  'front.sessionsN.other': { zh: '{n} 个会话', en: '{n} sessions' },
  'front.tokensN': { zh: '{n} token', en: '{n} tokens' },
  'front.browse': { zh: '浏览', en: 'Browse' },
  'front.view': { zh: '视图', en: 'View' },
  'front.tip.you': { zh: '你', en: 'You' },
} satisfies Record<string, StringEntry>;
