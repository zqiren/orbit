// SPDX-License-Identifier: GPL-3.0-or-later
//
// The file page's words. Chinese first; the English beside it is derived
// from it. Keys start with "file." (merged in shared/useText.ts).

import type { StringEntry } from '@vendor/i18n/strings';

export const FILE_STRINGS = {
  'file.created': { zh: '创建', en: 'created' },
  'file.edited': { zh: '编辑', en: 'edited' },
  'file.editedN': { zh: '编辑 {n}×', en: 'edited {n}×' },
  'file.sessions.one': { zh: '{n} 个会话', en: '{n} session' },
  'file.sessions.other': { zh: '{n} 个会话', en: '{n} sessions' },
  'file.gone': { zh: '文件已不存在', en: 'This file no longer exists' },
  'file.saved': { zh: '已保存', en: 'Saved' },
  'file.undone': { zh: '已撤销', en: 'Undone' },
  // an HTML file (dashboard/files/HtmlLayer.tsx)
  'file.html.sandbox': { zh: '单独运行：碰不到 Orbit，只看得到它自己的文件夹', en: "Runs on its own: it can't reach Orbit and sees only its own folder" },
  'file.html.browser': { zh: '在浏览器中打开', en: 'Open in browser' },
  'file.html.devServer': { zh: '这个页面要在开发服务器里运行', en: 'This page runs on a dev server' },
  'file.html.server': { zh: '这个页面要在它自己的服务器上运行', en: 'This page runs on its own server' },
  'file.html.source': { zh: '看源代码', en: 'View source' },
  'file.html.openFailed': { zh: '没能打开浏览器', en: "Couldn't open the browser" },
} satisfies Record<string, StringEntry>;
