// SPDX-License-Identifier: GPL-3.0-or-later
//
// The project page's words. Chinese first; the English beside it is derived
// from it. Keys start with "project." (shared/useText.ts merges every page's
// file and warns about a key without its folder's prefix). The memory files'
// names follow the session page's (session.mem.*): 现状, 决策, 经验.

import type { StringEntry } from '@vendor/i18n/strings';

export const PROJECT_STRINGS = {
  'project.tab.artifacts': { zh: '产出', en: 'Artifacts' },
  'project.tab.sessions': { zh: '会话', en: 'Sessions' },
  'project.tab.files': { zh: '文件', en: 'Files' },
  'project.sessions.one': { zh: '会话', en: 'session' },
  'project.sessions.other': { zh: '会话', en: 'sessions' },
  'project.learnings.one': { zh: '经验', en: 'learning' },
  'project.learnings.other': { zh: '经验', en: 'learnings' },
  'project.artifacts.other': { zh: '产出', en: 'artifacts' },
  'project.loads': { zh: '每个会话的 token', en: 'tokens per session' },
  'project.loads.tt': {
    zh: '任意 Agent 的新会话从这个项目读取的量\n估算：字符数 ÷ 4',
    en: 'What a new session of any agent loads from this project\nEstimate: characters ÷ 4',
  },

  // the top's actions
  'project.start': { zh: '开始', en: 'Start' },
  'project.startWith': { zh: '用 {agent} 开始', en: 'Start {agent}' },
  'project.moreAgents': { zh: '更多 Agent', en: 'More agents' },
  'project.terminal': { zh: '终端', en: 'Terminal' },
  'project.record': { zh: '记录', en: 'Record' },
  'project.record.hint': {
    zh: '一轮对话改了文件时，Agent 把学到的记进这个项目。关闭：不在这个文件夹里写任何东西。',
    en: 'When a round changes files, the agent adds what it learned to this project. Off: nothing is written in this folder.',
  },

  // memory
  'project.mem.goals': { zh: '目标', en: 'Goals' },
  'project.mem.state': { zh: '现状', en: 'Now' },
  'project.mem.decisions': { zh: '决策', en: 'Decisions' },
  'project.mem.lessons': { zh: '经验', en: 'Lessons' },
  'project.mem.estimate': { zh: '估算：字符数 ÷ 4', en: 'Estimate: characters ÷ 4' },
  'project.mem.budget': { zh: '预算 {n}', en: 'Budget {n}' },
  'project.mem.edited': { zh: '你编辑于 {date}', en: 'Edited by you · {date}' },
  'project.mem.byYou': { zh: '你', en: 'You' },
  'project.mem.add': { zh: '添加', en: 'Add' },
  'project.mem.edit': { zh: '编辑', en: 'Edit' },
  'project.mem.remove': { zh: '移除', en: 'Remove' },
  'project.mem.cancel': { zh: '取消', en: 'Cancel' },
  'project.mem.save': { zh: '保存', en: 'Save' },
  'project.mem.newEntry': { zh: '新条目', en: 'New entry' },
  'project.mem.editEntry': { zh: '编辑条目', en: 'Edit entry' },
  'project.mem.editDetail': { zh: '编辑细节', en: 'Edit detail' },
  'project.mem.entries.one': { zh: '{n} 条', en: '{n} entry' },
  'project.mem.entries.other': { zh: '{n} 条', en: '{n} entries' },
  'project.mem.changed': { zh: '最近改动 {date}', en: 'Changed {date}' },
  'project.mem.contents': { zh: '目录', en: 'Contents' },
  'project.mem.section': { zh: '放在', en: 'Goes in' },
  'project.mem.addTo': { zh: '添加到「{section}」', en: 'Add to “{section}”' },
  'project.mem.supersedes': { zh: '取代', en: 'Replaces' },

  // what a write says
  'project.toast.added': { zh: '已添加', en: 'Added' },
  'project.toast.saved': { zh: '已保存', en: 'Saved' },
  'project.toast.removed': { zh: '已移除', en: 'Removed' },
  'project.toast.undone': { zh: '已撤销', en: 'Undone' },
  'project.toast.undo': { zh: '撤销', en: 'Undo' },
  'project.toast.conflict': { zh: '文件刚被改过，已重新读取', en: 'The file changed meanwhile and was read again' },
  'project.toast.cantUndo': { zh: '之后又有改动，无法撤销', en: 'Changed since, so it can’t be undone' },
  'project.toast.failed': { zh: '没能保存：{detail}', en: 'Couldn’t save: {detail}' },

  // the lists
  'project.noArtifacts': { zh: '没有产出', en: 'No artifacts' },
  'project.noSessions': { zh: '没有会话', en: 'No sessions' },
  'project.showAll': { zh: '全部', en: 'Show all' },
  'project.gone': { zh: '已不在磁盘上', en: 'No longer on disk' },
  'project.outside': { zh: '在项目文件夹之外', en: 'Outside the project folder' },
  'project.turns.one': { zh: '{n} 轮', en: '{n} turn' },
  'project.turns.other': { zh: '{n} 轮', en: '{n} turns' },
  'project.unfinished': { zh: '未完成 · {cause}', en: 'Didn’t finish · {cause}' },
} satisfies Record<string, StringEntry>;
