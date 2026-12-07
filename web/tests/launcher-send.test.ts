// SPDX-License-Identifier: GPL-3.0-or-later
//
// The Sessions tab's text area (web/src/launcher/logic.ts, docs/architecture.md §35): which agent a task goes to,
// which lines the picker offers with words typed, the project in the foot line, the text area's height and its keys.
//   node --test web/tests/launcher-send.test.ts      (tests/test_launcher_panel.py runs it)

import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  footAgent, footSpot, pickerItems, refusalOf, takesTask, taskHeight, taskItems, taskKey, taskOff, type FAgent,
} from '../src/launcher/logic.ts';
import { LAUNCHER_STRINGS, textFor } from '../src/launcher/strings.ts';

const NOW = Date.parse('2026-11-29T11:05:00Z');
const ag = (slug: string, more: Partial<FAgent> = {}): FAgent =>
  ({ slug, name: slug, reads: true, starts: true, receives: true, room: null, places: ['cli'], place: 'cli', takes_message: false, ...more });
// the feed's order: used last first
const AGENTS: FAgent[] = [
  ag('kimi'),                                                                                       // used last, opens bare
  ag('cc', { takes_message: true, places: ['cli', 'app'], place: 'app', app: { name: 'C', opens: 'folder', sessions: true } }),
  ag('cx', { takes_message: true }),
  { slug: 'pi', name: 'pi', reads: true, starts: false, room: null, missing: { command: 'pi' } },
  ag('only', { places: ['app'], place: 'app', app: { name: 'Only', opens: 'only', sessions: false } }),
];
const ORDER = AGENTS.map((a) => a.slug);

test('an agent takes a task when it starts here and the feed says its first message can carry one', () => {
  assert.equal(takesTask(AGENTS[1]), true);
  assert.equal(takesTask(AGENTS[0]), false);
  assert.equal(takesTask({ ...AGENTS[1], starts: false }), false);
  assert.equal(takesTask({ ...AGENTS[1], takes_message: undefined }), false);     // an older host: none
  assert.equal(takesTask(undefined), false);
});

test('with words typed, an agent that cannot take them cannot be picked; one that can opens at its command line', () => {
  const items = taskItems(pickerItems(AGENTS, ORDER, false), AGENTS);
  assert.deepEqual(items, [
    { ag: 'kimi', place: 'cli', off: true },
    { ag: 'cc', place: 'cli' },                       // learned at its app; words go to the command line, no other place
    { ag: 'cx', place: 'cli' },
    { ag: 'pi', place: 'cli', off: true },            // cannot start here, as built
    { ag: 'only', place: 'app', off: true },
  ]);
  // the reason "can't take a task" is only for a line that can start; one that cannot start keeps its own
  assert.deepEqual(items.map((x) => taskOff(x, AGENTS)), [true, false, false, false, true]);
});

test('the foot line: nothing typed, the agent used last that is healthy, opened where it lands, as built', () => {
  assert.deepEqual(footAgent(null, false, AGENTS, ORDER, NOW), { ag: 'kimi', place: 'cli' });
  // the person's pick, at the place they picked (→), or where it lands
  assert.deepEqual(footAgent({ agent: 'cc' }, false, AGENTS, ORDER, NOW), { ag: 'cc', place: 'app' });
  assert.deepEqual(footAgent({ agent: 'cc', place: 'cli' }, false, AGENTS, ORDER, NOW), { ag: 'cc', place: 'cli' });
  // a pick that cannot be started here any more: the default again
  assert.deepEqual(footAgent({ agent: 'pi' }, false, AGENTS, ORDER, NOW), { ag: 'kimi', place: 'cli' });
});

test('the foot line with words: an agent that cannot take them gives way to the one used last that can, and comes back', () => {
  assert.deepEqual(footAgent(null, true, AGENTS, ORDER, NOW), { ag: 'cc', place: 'cli' });
  assert.deepEqual(footAgent({ agent: 'kimi' }, true, AGENTS, ORDER, NOW), { ag: 'cc', place: 'cli' });
  assert.deepEqual(footAgent({ agent: 'kimi' }, false, AGENTS, ORDER, NOW), { ag: 'kimi', place: 'cli' });
  // its app picked (→): words still go to its command line
  assert.deepEqual(footAgent({ agent: 'cc', place: 'app' }, true, AGENTS, ORDER, NOW), { ag: 'cc', place: 'cli' });
  assert.deepEqual(footAgent({ agent: 'cx' }, true, AGENTS, ORDER, NOW), { ag: 'cx', place: 'cli' });
  // none can take a task (an older host says nothing): none
  const old = AGENTS.map((a) => ({ ...a, takes_message: undefined }));
  assert.equal(footAgent(null, true, old, ORDER, NOW), null);
  assert.deepEqual(footAgent(null, false, old, ORDER, NOW), { ag: 'kimi', place: 'cli' });
});

test('the foot line\'s project: the pick, else the filter, else the newest session\'s; a folder takes no task', () => {
  const top = { project: 'p1', name: 'atlas' };
  const pf = { kind: 'project' as const, id: 'p2', name: 'orders', folder: null };
  const ff = { kind: 'folder' as const, folder: '/w/loose', name: 'loose' };
  assert.deepEqual(footSpot(undefined, null, top, false), top);
  assert.equal(footSpot(undefined, null, null, true), null);
  assert.deepEqual(footSpot(undefined, pf, top, true), { project: 'p2', name: 'orders' });
  assert.equal(footSpot(null, pf, top, false), null);                                  // "No project" picked
  assert.deepEqual(footSpot({ project: 'p3', name: 'x' }, pf, top, true), { project: 'p3', name: 'x' });
  assert.deepEqual(footSpot(undefined, ff, top, false), { folder: '/w/loose', name: 'loose' });
  assert.equal(footSpot(undefined, ff, top, true), null);
});

test('the text area is one line empty, grows to six, then scrolls inside itself', () => {
  assert.deepEqual(taskHeight(0), { h: 18, scroll: false });
  assert.deepEqual(taskHeight(18), { h: 18, scroll: false });
  assert.deepEqual(taskHeight(54), { h: 54, scroll: false });
  assert.deepEqual(taskHeight(108), { h: 108, scroll: false });
  assert.deepEqual(taskHeight(162), { h: 108, scroll: true });
});

const S = (cur: number, words = false, lastLine = true, rows = 5) => ({ cur, words, rows, lastLine });
test('the keys with nothing typed are the panel\'s as built', () => {
  assert.deepEqual(taskKey({ key: 'Enter' }, S(0)), { do: 'enter' });              // the first session row continues
  assert.deepEqual(taskKey({ key: 'ArrowDown' }, S(0)), { do: 'move', to: 1 });
  assert.deepEqual(taskKey({ key: 'ArrowUp' }, S(0)), { do: 'move', to: -1 });     // up to the text area
  assert.deepEqual(taskKey({ key: 'ArrowUp' }, S(-1)), { do: 'text' });
  assert.deepEqual(taskKey({ key: 'ArrowDown' }, S(-1)), { do: 'move', to: 0 });
  assert.deepEqual(taskKey({ key: 'ArrowDown' }, S(4)), { do: 'move', to: 4 });    // the last row stays
  assert.deepEqual(taskKey({ key: 'Enter' }, S(-1)), { do: 'enter' });             // the text area: launch
  assert.deepEqual(taskKey({ key: 'ArrowRight' }, S(0)), { do: 'tab', dir: 1 });
  assert.deepEqual(taskKey({ key: 'ArrowLeft' }, S(0)), { do: 'tab', dir: -1 });
  assert.deepEqual(taskKey({ key: 'Tab' }, S(2)), { do: 'cont' });
  assert.deepEqual(taskKey({ key: 'Escape' }, S(0)), { do: 'esc' });
  assert.deepEqual(taskKey({ key: 'a' }, S(0)), { do: 'text' });
});

test('the keys with words: Enter sends, ↓ from the last line selects a session, Shift+Enter is a new line', () => {
  assert.deepEqual(taskKey({ key: 'Enter' }, S(-1, true)), { do: 'enter' });
  assert.deepEqual(taskKey({ key: 'Enter', shift: true }, S(-1, true)), { do: 'text' });
  assert.deepEqual(taskKey({ key: 'ArrowDown' }, S(-1, true, false)), { do: 'text' });    // the caret moves in the text
  assert.deepEqual(taskKey({ key: 'ArrowDown' }, S(-1, true, true)), { do: 'move', to: 0 });
  assert.deepEqual(taskKey({ key: 'ArrowDown' }, S(-1, true, true, 0)), { do: 'text' });   // no session: stays
  assert.deepEqual(taskKey({ key: 'ArrowUp' }, S(1, true)), { do: 'move', to: 0 });
  assert.deepEqual(taskKey({ key: 'Enter' }, S(0, true)), { do: 'enter' });               // continues, the words kept
  assert.deepEqual(taskKey({ key: 'ArrowLeft' }, S(-1, true)), { do: 'text' });           // the caret, not the tab
  assert.deepEqual(taskKey({ key: 'ArrowDown', shift: true }, S(0, true)), { do: 'text' });
});

test('an input method composing owns every key; ⌘F searches and ⌘N is a new session', () => {
  for (const key of ['Enter', 'ArrowDown', 'ArrowUp', 'Escape', 'Tab', 'ArrowLeft']) {
    assert.deepEqual(taskKey({ key, composing: true }, S(-1, true)), { do: 'ime' });
  }
  assert.deepEqual(taskKey({ key: 'f', meta: true }, S(-1)), { do: 'find' });
  assert.deepEqual(taskKey({ key: 'F', ctrl: true }, S(0)), { do: 'find' });
  assert.deepEqual(taskKey({ key: 'f', meta: true, shift: true }, S(0)), { do: 'text' });
  assert.deepEqual(taskKey({ key: 'n', meta: true }, S(3)), { do: 'new' });
});

test('the words the text area adds: Chinese the source, the refusal of an agent that opens bare its own line', () => {
  const zh = textFor('zh'), en = textFor('en');
  assert.equal(zh('launcher.send'), '发送');
  assert.equal(en('launcher.send'), 'Send');
  assert.equal(zh('launcher.noProj'), '不选项目');
  assert.equal(en('launcher.noProj'), 'No project');
  assert.equal(zh('launcher.taskOff'), '只能打开，不能接收任务');
  assert.equal(en('launcher.taskOff'), "Opens only; can't take a task");
  assert.equal(refusalOf('opens_bare'), 'opens_bare');
  assert.equal(zh('launcher.no.opens_bare', { a: 'Kimi Code' }), 'Kimi Code 只能打开，不能接收任务');
  assert.ok(LAUNCHER_STRINGS['launcher.no.opens_bare'].en.includes('{a}'));
});
