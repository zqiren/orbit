// SPDX-License-Identifier: GPL-3.0-or-later
//
// The words of setup and of the frame every dashboard page shares (top bar,
// loading, not found), for what the app has no string for. Everything else
// comes from the app's catalog (vendor/web/src/i18n/strings.ts). Chinese
// first, as in the app; the English beside it is derived from it. Keys start
// with "plugin." (setup) or "shell." (the frame). Each page folder has its
// own file; shared/useText.ts merges them.

import type { StringEntry } from '@vendor/i18n/strings';

export const SHARED_STRINGS = {
  'plugin.agents.sessions.one': { zh: '{n} 个会话', en: '{n} session' },
  'plugin.agents.sessions.other': { zh: '{n} 个会话', en: '{n} sessions' },
  'plugin.agents.none': { zh: '这台电脑上没有 Claude Code 或 Codex', en: 'No Claude Code or Codex on this computer' },
  'plugin.addFolder': { zh: '添加文件夹', en: 'Add a folder' },
  'plugin.projects.empty': { zh: '还没有项目', en: 'No projects yet' },
  'plugin.loadFailed': { zh: '无法读取项目。', en: "Couldn't read your projects." },

  // The frame (shared/PageFrame.tsx, TopBar.tsx, ViewSwitch.tsx).
  'shell.home': { zh: '返回 Orbit', en: 'Back to Orbit' },
  'shell.openInOrbital': { zh: '在 Orbital 中打开', en: 'Open in Orbital' },
  'shell.back': { zh: '返回', en: 'Back' },
  'shell.backTo': { zh: '返回{to}', en: 'Back to {to}' },
  'shell.scanning': { zh: '还在读取你的会话', en: 'Still reading your sessions' },
  'shell.notFound': { zh: '没有找到', en: 'Not found' },
  'shell.failed': { zh: '无法读取。', en: "Couldn't load this." },
  'shell.retry': { zh: '重试', en: 'Retry' },
  'shell.view': { zh: '视图', en: 'View' },
  'shell.view.orbit': { zh: '轨道', en: 'Orbit' },
  'shell.view.tree': { zh: '树', en: 'Tree' },

  // The start box under an agent's mark (shared/StartBox.tsx).
  'shell.start.message': { zh: '消息', en: 'Message' },
  'shell.start.new': { zh: '要做什么', en: 'What to do' },
  'shell.start.level': { zh: '权限', en: 'Permission' },
  'shell.start.ask': { zh: '先问', en: 'Ask' },
  'shell.start.edits': { zh: '可改文件', en: 'Edit files' },
  'shell.start.full': { zh: '全权', en: 'Full' },
  'shell.start.ask.tt': { zh: '改动前先问你', en: 'Asks you before changing anything' },
  'shell.start.edits.tt': { zh: '直接改本项目的文件，其他先问你', en: "Edits this project's files, asks you for anything else" },
  'shell.start.full.tt': { zh: '什么都不问', en: 'Asks nothing' },
  'shell.search.everywhere': { zh: '搜索全部', en: 'Search everywhere' },
  'shell.search.label': { zh: '搜索结果', en: 'Results' },
  'shell.from.search': { zh: '搜索', en: 'Search' },
  'shell.from.home': { zh: 'Orbit', en: 'Orbit' },
} satisfies Record<string, StringEntry>;
