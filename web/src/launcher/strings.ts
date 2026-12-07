// SPDX-License-Identifier: GPL-3.0-or-later
//
// The launcher's words (the prototype's T table, prototypes/launcher/index.html). Chinese is the source; the
// English beside it is derived from it. The language is the system's, given by the launcher in the address
// (?lang=zh|en), else the browser's; the panel never switches it.

import type { StringEntry } from '@vendor/i18n/strings';

export const LAUNCHER_STRINGS = {
  'launcher.tab.s': { zh: '会话', en: 'Sessions' },
  'launcher.tab.a': { zh: '产物', en: 'Artifacts' },
  'launcher.tab.p': { zh: '项目', en: 'Projects' },
  'launcher.find.s': { zh: '在会话中查找', en: 'Find in sessions' },
  'launcher.find.a': { zh: '在产物中查找', en: 'Find in artifacts' },
  'launcher.find.p': { zh: '在项目中查找', en: 'Find in projects' },
  'launcher.find': { zh: '查找', en: 'Find' },
  'launcher.open': { zh: '打开', en: 'Open' },
  'launcher.onlyProj': { zh: '只看这个项目', en: 'Show only this project' },
  'launcher.inFinder': { zh: '在访达中显示', en: 'Show in Finder' },
  'launcher.allProj': { zh: '显示全部项目', en: 'Show all projects' },
  'launcher.empty.s': { zh: '没有匹配的会话', en: 'No sessions match' },
  'launcher.empty.a': { zh: '没有匹配的产物', en: 'No artifacts match' },
  'launcher.empty.p': { zh: '没有匹配的项目', en: 'No projects match' },
  'launcher.cont': { zh: '继续', en: 'Continue' },
  'launcher.newS': { zh: '新会话', en: 'New session' },
  'launcher.dash': { zh: '面板', en: 'Dashboard' },
  'launcher.ddCont': { zh: '继续于', en: 'Continue in' },
  'launcher.inApp': { zh: '在{app}应用中打开', en: 'Open in the {app} app' },
  'launcher.inTerm': { zh: '在{t}中打开', en: 'Open in {t}' },
  'launcher.terminal': { zh: '终端', en: 'Terminal' },
  'launcher.appOnly': { zh: '仅打开应用', en: 'opens the app' },
  'launcher.lim5h': { zh: '5 小时', en: '5h' },
  'launcher.limWk': { zh: '周', en: 'week' },
  'launcher.left': { zh: '剩 {n}%', en: '{n}% left' },
  'launcher.ddNew': { zh: '新建会话于 {p}', en: 'New session in {p}' },
  'launcher.ddNewHere': { zh: '在此项目新建会话', en: 'New session in this project' },
  'launcher.ddNewHereFolder': { zh: '在此文件夹新建会话', en: 'New session in this folder' },
  'launcher.fresh': { zh: '新会话', en: 'New session' },
  // Read (docs/architecture.md §40): the names of the row's check sign and the top bar's double check, shown only in
  // their tooltips beside their keys.
  'launcher.read': { zh: '标为已读', en: 'Mark read' },
  'launcher.allRead': { zh: '全部已读', en: 'All read' },
  // The Sessions tab's text area (docs/architecture.md §35): its Enter hint with words, the project list's last line,
  // and the reason on a picker line that cannot take the typed words.
  'launcher.send': { zh: '发送', en: 'Send' },
  'launcher.noProj': { zh: '不选项目', en: 'No project' },
  'launcher.taskOff': { zh: '只能打开，不能接收任务', en: "Opens only; can't take a task" },
  'launcher.now': { zh: '刚刚', en: 'now' },
  'launcher.m': { zh: '{n} 分钟', en: '{n}m' },
  'launcher.h': { zh: '{n} 小时', en: '{n}h' },
  'launcher.d': { zh: '{n} 天', en: '{n}d' },
  'launcher.w': { zh: '{n} 周', en: '{n}w' },
  'launcher.yest': { zh: '昨天', en: '1d' },
  'launcher.st.unread': { zh: '已完成', en: 'Done' },
  'launcher.st.running': { zh: '运行中', en: 'Running' },
  'launcher.st.needs': { zh: '等你处理', en: 'Needs you' },
  'launcher.st.error': { zh: '出错了', en: 'Error' },
  'launcher.day.0': { zh: '周日', en: 'Sun' },
  'launcher.day.1': { zh: '周一', en: 'Mon' },
  'launcher.day.2': { zh: '周二', en: 'Tue' },
  'launcher.day.3': { zh: '周三', en: 'Wed' },
  'launcher.day.4': { zh: '周四', en: 'Thu' },
  'launcher.day.5': { zh: '周五', en: 'Fri' },
  'launcher.day.6': { zh: '周六', en: 'Sat' },
  // An agent's status in the picker, behind hover on its line (logic.ts lineStatus): why its last session needs a fix
  // (each with how long ago, launcher.m/h/d…), or why it cannot be started here ({c}: its command's name).
  'launcher.why.signed_out': { zh: '未登录', en: 'Not signed in' },
  'launcher.why.no_balance': { zh: '余额不足', en: 'No balance' },
  'launcher.why.plan': { zh: '套餐不可用', en: 'Plan unavailable' },
  'launcher.why.usage_limit': { zh: '已达用量上限', en: 'Usage limit reached' },
  'launcher.why.model': { zh: '模型不可用', en: 'Model unavailable' },
  'launcher.why.command': { zh: '未找到命令{c}', en: 'Command {c} not found' },
  'launcher.why.app': { zh: '未找到应用', en: 'App not found' },
  // The one quiet line at the panel's foot (Panel.tsx): the host away, or why a start was refused, by the refusal's
  // kind (logic.ts REFUSALS). {a}: the agent's name, from the page's own agents list.
  'launcher.away': { zh: 'Orbit 正在重新启动…', en: 'Orbit is starting again…' },
  'launcher.no.not_installed': { zh: '未安装{a}', en: '{a} is not installed' },
  'launcher.no.cannot_open': { zh: '无法从这里打开{a}', en: '{a} cannot be opened from here' },
  'launcher.no.cannot_reopen': { zh: '{a}无法打开这个会话', en: '{a} cannot open this session' },
  'launcher.no.cannot_take': { zh: '{a}无法接收这个会话', en: '{a} cannot take this session' },
  'launcher.no.cannot_continue': { zh: '无法在{a}中继续', en: 'Cannot continue in {a}' },
  'launcher.no.needs_words': { zh: '{a}要输入文字才能继续', en: '{a} continues only from typed words' },
  'launcher.no.opens_bare': { zh: '{a}只能打开，不能接收任务', en: "{a} opens only; can't take a task" },
  'launcher.no.session_file_gone': { zh: '会话文件已不存在', en: 'The session file no longer exists' },
  'launcher.no.land_failed': { zh: '{a}未能接收这个会话', en: '{a} could not take this session' },
  'launcher.no.not_built': { zh: '这台电脑还不能启动智能体', en: 'This computer cannot start agents yet' },
  'launcher.no.terminal_failed': { zh: '终端未能打开', en: 'The terminal did not open' },
  'launcher.no.project_gone': { zh: '项目已不存在', en: 'This project no longer exists' },
  'launcher.no.folder_gone': { zh: '文件夹已不存在', en: 'This folder no longer exists' },
  'launcher.no.folder_unknown': { zh: '这个文件夹已没有会话', en: 'This folder has no sessions now' },
  'launcher.no.session_gone': { zh: '找不到这个会话', en: 'This session is not found' },
  'launcher.no.reading': { zh: 'Orbit 仍在读取会话', en: 'Orbit is still reading sessions' },
  'launcher.no.unknown_agent': { zh: 'Orbit 不认识这个智能体', en: 'Orbit does not know this agent' },
  'launcher.no.hidden': { zh: '{a}已在设置中隐藏', en: '{a} is hidden in setup' },
  'launcher.no.cannot_start': { zh: '{a}不能从 Orbit 启动', en: '{a} cannot be started from Orbit' },
  'launcher.no.other': { zh: '未能打开', en: 'Could not open' },
} satisfies Record<string, StringEntry>;

export type LKey = keyof typeof LAUNCHER_STRINGS;
export type Lang = 'zh' | 'en';

/** The panel's language: the launcher's (?lang=), else the browser's. */
export function pickLang(search: string, navLang: string | undefined): Lang {
  const q = new URLSearchParams(search).get('lang');
  if (q === 'zh' || q === 'en') return q;
  return (navLang ?? '').startsWith('zh') ? 'zh' : 'en';
}

export type LText = (key: LKey, vars?: Record<string, string | number>) => string;

const CJK = /[⺀-鿿豈-﫿＀-￯]/;
const LATIN = /[A-Za-z0-9]/;

/** The words for `key`, each `{name}` given its value; in Chinese a Latin value next to a Chinese character gets a
 *  space on that side ("在 Ghostty 中打开", but "在终端中打开"). */
export const textFor = (lang: Lang): LText => (key, vars) => {
  let s: string = LAUNCHER_STRINGS[key][lang];
  for (const [k, raw] of Object.entries(vars ?? {})) {
    const v = String(raw), parts = s.split('{' + k + '}');
    s = parts.reduce((out, part, i) => {
      if (i === 0) return part;
      const before = out.slice(-1), after = part.slice(0, 1);
      const l = lang === 'zh' && CJK.test(before) && LATIN.test(v.slice(0, 1)) ? ' ' : '';
      const r = lang === 'zh' && CJK.test(after) && LATIN.test(v.slice(-1)) ? ' ' : '';
      return out + l + v + r + part;
    }, '');
  }
  return s;
};
