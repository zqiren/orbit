// SPDX-License-Identifier: GPL-3.0-or-later
//
// The launcher's one quiet line (a start refused, the host away) and the picker's cursor while the agents change
// under it (web/src/launcher/logic.ts, strings.ts), run by node as they are:
//   node --test web/tests/quiet-line.test.ts      (tests/test_launcher_panel.py runs it)

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { agentsChanged, ddCursor, ddKey, hostAway, quietLine, refusalOf, REFUSALS, type DDItem, type FAgent } from '../src/launcher/logic.ts';
import { LAUNCHER_STRINGS, textFor, type LKey } from '../src/launcher/strings.ts';

const zh = textFor('zh'), en = textFor('en');
const key = (kind: string) => `launcher.no.${refusalOf(kind)}` as LKey;

test('a refusal is known by its kind; one the page has no words for, or none, gets the plain line', () => {
  for (const k of REFUSALS) assert.equal(refusalOf(k), k);
  assert.equal(refusalOf('bad_request'), 'other');
  assert.equal(refusalOf('something new'), 'other');
  assert.equal(refusalOf(null), 'other');
  assert.equal(refusalOf(undefined), 'other');
  assert.equal(refusalOf('__proto__'), 'other');
});

test('every kind has one short line in both languages, the same names in each, never "resume"', () => {
  for (const k of [...REFUSALS, 'other']) {
    const e = LAUNCHER_STRINGS[`launcher.no.${k}` as LKey];
    assert.ok(e && e.zh && e.en, k);
    assert.deepEqual(e.zh.match(/\{\w+\}/g) ?? [], e.en.match(/\{\w+\}/g) ?? [], k);
    assert.ok(!/resume|恢复/i.test(e.zh + e.en), k);
    assert.ok([...e.zh].length <= 16 && e.en.length <= 40, k);    // a fact, not a sentence of explanation
    assert.ok(!/[.。]$/.test(e.zh) && !/\.$/.test(e.en), k);
  }
  // the owner's own examples
  assert.equal(zh(key('not_installed'), { a: 'Codex' }), '未安装 Codex');
  assert.equal(en(key('not_installed'), { a: 'Codex' }), 'Codex is not installed');
  assert.equal(zh(key('folder_gone')), '文件夹已不存在');
  assert.equal(en(key('folder_gone')), 'This folder no longer exists');
  assert.equal(zh('launcher.away'), 'Orbit 正在重新启动…');
  assert.equal(en('launcher.away'), 'Orbit is starting again…');
  // an agent's name the host never sent in its words: the page's own, from its agents list
  assert.equal(zh(key('hidden'), { a: '一个很长很长的智能体名字' }), '一个很长很长的智能体名字已在设置中隐藏');
});

test('one line, one place: the host away comes before a refusal, and either alone is shown', () => {
  assert.equal(quietLine(false, null), null);
  assert.equal(quietLine(false, 'Codex is not installed'), 'Codex is not installed');
  assert.equal(quietLine(true, null, 'away'), 'away');
  assert.equal(quietLine(true, 'Codex is not installed', 'away'), 'away');
});

test('the host is away only when it did not answer: an answer with an error, or a read given up, is not', () => {
  assert.equal(hostAway(new TypeError('Failed to fetch')), true);
  assert.equal(hostAway(new TypeError('Load failed')), true);
  const api = Object.assign(new Error('boom'), { name: 'ApiError', status: 500 });
  assert.equal(hostAway(api), false);
  assert.equal(hostAway(new DOMException('aborted', 'AbortError')), false);
  assert.equal(hostAway(null), false);
});

test('the picker\'s cursor is held on its agent\'s line while the agents change under it; its line gone, on none', () => {
  const items = (...ags: string[]): DDItem[] => [...ags.map((ag) => ({ ag, place: 'cli' as const })), { nw: true }];
  const was = items('claude-code', 'codex', 'cursor');
  const k = ddKey(was[1]);
  assert.equal(ddCursor(was, k), 1);
  // an agent before it found since: the cursor stays on its own line
  assert.equal(ddCursor(items('opencode', 'claude-code', 'codex', 'cursor'), k), 2);
  // an agent before it gone
  assert.equal(ddCursor(items('codex', 'cursor'), k), 0);
  // its own agent gone: on no line (Enter starts nothing until the person moves), never on the next agent
  assert.equal(ddCursor(items('claude-code', 'cursor'), k), -1);
  assert.equal(ddCursor(was, null), -1);
  assert.equal(ddCursor(was, ddKey({ nw: true })), 3);
});

test('the fresh agents answer replaces the shown one only when it says something else', () => {
  const a = (starts: boolean): FAgent[] => [{ slug: 'codex', name: 'Codex', reads: true, starts, room: null }];
  assert.equal(agentsChanged(a(true), a(true)), false);
  assert.equal(agentsChanged(a(true), a(false)), true);
  assert.equal(agentsChanged([], a(true)), true);
});
