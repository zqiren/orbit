// SPDX-License-Identifier: GPL-3.0-or-later
//
// The pictures' words (the Tree, a project's Orbit). Chinese first; the
// English beside it is derived from it. Keys start with "pictures." (merged
// in shared/useText.ts). The pictures also use front.since ("{date}以来"),
// front.tip.since ("{date}以来 +{n}"), front.sessions and front.learnings.

import type { StringEntry } from '@vendor/i18n/strings';

export const PICTURES_STRINGS = {
  'pictures.tree.label': { zh: '你的项目，画成一片树林', en: 'Your projects as a forest' },
  'pictures.project.label': { zh: '这个项目的文件夹', en: "This project's folders" },
  'pictures.tree.project': { zh: '这个项目的文件，画成一棵树', en: "This project's files as a tree" },
  'pictures.files.one': { zh: '{n} 个文件', en: '{n} file' },
  'pictures.files.other': { zh: '{n} 个文件', en: '{n} files' },
  'pictures.files.word': { zh: '个文件', en: 'files' },
  'pictures.edits.one': { zh: '{n} 次编辑', en: '{n} edit' },
  'pictures.edits.other': { zh: '{n} 次编辑', en: '{n} edits' },
  'pictures.sessions.one': { zh: '{n} 个会话', en: '{n} session' },
  'pictures.sessions.other': { zh: '{n} 个会话', en: '{n} sessions' },
  'pictures.open': { zh: '打开', en: 'Open' },
  'pictures.save': { zh: '保存图片', en: 'Save image' },
  'pictures.save.wide': { zh: '保存横图', en: 'Save wide image' },
  'pictures.save.square': { zh: '保存方图', en: 'Save square image' },
  'pictures.names': { zh: '名称', en: 'Names' },
} satisfies Record<string, StringEntry>;
