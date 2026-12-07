// SPDX-License-Identifier: GPL-3.0-or-later
//
// The "You" page's words. Chinese first; the English beside it is derived
// from it. Keys start with "you." (merged in shared/useText.ts).

import type { StringEntry } from '@vendor/i18n/strings';

export const YOU_STRINGS = {
  'you.title': { zh: '你', en: 'You' },
  'you.preferences': { zh: '偏好', en: 'Preferences' },
  'you.skills': { zh: '技能', en: 'Skills' },
  'you.connectors': { zh: '连接器', en: 'Connectors' },
  'you.instructions': { zh: '全局指令', en: 'Instructions' },

  'you.n.preferences.one': { zh: '{n} 条偏好', en: '{n} preference' },
  'you.n.preferences.other': { zh: '{n} 条偏好', en: '{n} preferences' },
  'you.n.skills.one': { zh: '{n} 个技能', en: '{n} skill' },
  'you.n.skills.other': { zh: '{n} 个技能', en: '{n} skills' },
  'you.n.connectors.one': { zh: '{n} 个连接器', en: '{n} connector' },
  'you.n.connectors.other': { zh: '{n} 个连接器', en: '{n} connectors' },
  'you.perSession': { zh: '每个会话 ≈ {n} token', en: '≈ {n} tokens per session' },
  'you.perSession.tt': {
    zh: '每个项目的每个会话都会加载\n估算：字符数 ÷ 4',
    en: 'Loaded into every session, in every project\nEstimate: characters ÷ 4',
  },
  'you.budget.tt': {
    zh: '{chars} / {maxChars} 字符 · {lines} / {maxLines} 行\n估算：字符数 ÷ 4',
    en: '{chars} of {maxChars} characters · {lines} of {maxLines} lines\nEstimate: characters ÷ 4',
  },
  'you.tokens': { zh: '≈ {n} token', en: '≈ {n} tokens' },
  'you.tokens.tt': { zh: '估算：字符数 ÷ 4', en: 'Estimate: characters ÷ 4' },
  'you.off': { zh: '已关闭', en: 'Off' },
  'you.off.hint': {
    zh: '已在 Orbital 设置中关闭：不加载到会话，也不能保存',
    en: 'Turned off in Orbital’s settings: not loaded into sessions, and cannot be saved',
  },

  'you.add': { zh: '添加', en: 'Add' },
  'you.edit': { zh: '编辑', en: 'Edit' },
  'you.remove': { zh: '移除', en: 'Remove' },
  'you.save': { zh: '保存', en: 'Save' },
  'you.cancel': { zh: '取消', en: 'Cancel' },
  'you.new': { zh: '新偏好', en: 'New preference' },
  'you.byYou': { zh: '你添加的', en: 'Added by you' },
  'you.added': { zh: '已添加', en: 'Added' },
  'you.saved': { zh: '已保存', en: 'Saved' },
  'you.removed': { zh: '已移除', en: 'Removed' },
  'you.undo': { zh: '撤销', en: 'Undo' },
  'you.undone': { zh: '已撤销', en: 'Undone' },
  'you.undo.conflict': { zh: '之后又有改动，没有撤销', en: 'Changed since; not undone' },
  'you.conflict': { zh: '文件刚被改动，请再保存一次', en: 'The file just changed. Save again.' },
  'you.failed': { zh: '没有保存', en: 'Not saved' },

  'you.copy': { zh: '复制', en: 'Copy' },
  'you.copied': { zh: '已复制', en: 'Copied' },
  'you.notCreated': { zh: '尚未创建', en: 'Not created yet' },
} satisfies Record<string, StringEntry>;
