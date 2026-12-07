// SPDX-License-Identifier: GPL-3.0-or-later
//
// An agent's status in the launcher's picker (the owner's option A, 27 Nov 2026), the rules with no drawing
// (web/src/launcher/logic.ts): which lines are shown, which can be picked, where the cursor starts and how the arrow
// keys step. Run by node as they are (tests/test_launcher_panel.py runs every web/tests/*.test.ts).

import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  ddCursor, ddStep, defaultLine, lineStatus, pickable, pickerCur, pickerItems, startCur,
  type DDItem, type FAgent, type FRoom,
} from '../src/launcher/logic.ts';

const NOW = '2026-11-27T11:05:00Z';
const now = Date.parse(NOW);
const ago = (min: number) => new Date(now - min * 60000).toISOString();
const outRoom = (back: string | null = new Date(now + 3 * 3600_000).toISOString()): FRoom => ({
  windows: [{ kind: 'five_hour', used_pct: 100, left_pct: 0, resets_at: back, reset_passed: false, observed_at: ago(30) }],
  left_pct: 0, out: true, back_at: back, observed_at: ago(30),
});
const ok = (slug: string, x: Partial<FAgent> = {}): FAgent =>
  ({ slug, name: slug, reads: true, starts: true, receives: true, room: null, places: ['cli'], place: 'cli', ...x });
const fault = (slug: string, kind: string, x: Partial<FAgent> = {}) => ok(slug, { fault: { kind, at: ago(180) }, ...x });
const off = (slug: string, missing: FAgent['missing'] = { command: slug }): FAgent =>
  ({ slug, name: slug, reads: true, starts: false, receives: false, room: null, missing });
const names = (xs: DDItem[]) => xs.map((x) => ('ag' in x ? x.ag + (x.off ? '!' : '') : '+'));

test('a line\'s status: cannot start here, its last session needs a fix, out until a time, else healthy', () => {
  assert.deepEqual(lineStatus(ok('a'), now), { s: 'ok' });
  assert.deepEqual(lineStatus(off('pi'), now), { s: 'off', command: 'pi', app: false });
  assert.deepEqual(lineStatus(off('k', { app: true }), now), { s: 'off', command: null, app: true });
  assert.deepEqual(lineStatus(fault('c', 'signed_out'), now), { s: 'fault', kind: 'signed_out', at: ago(180) });
  assert.deepEqual(lineStatus(ok('o', { room: outRoom() }), now), { s: 'out' });
  // a usage limit the room already says is out until a time: the room's form, no second sign
  assert.deepEqual(lineStatus(fault('o', 'usage_limit', { room: outRoom() }), now), { s: 'out' });
  // another kind on an agent that is out too: its own sign
  assert.deepEqual(lineStatus(fault('o', 'no_balance', { room: outRoom() }), now).s, 'fault');
  // a kind this page has no words for (a newer host): nothing shown
  assert.deepEqual(lineStatus(fault('n', 'something_new'), now), { s: 'ok' });
});

test('the New session picker shows an agent that cannot start here in its place; a continue never offers it', () => {
  const list = [ok('cx'), off('pi'), fault('cu', 'signed_out'), ok('km'), off('zz', {})];
  const order = list.map((a) => a.slug);
  // in the feed's order; one that cannot start and says no reason is left out, as today
  assert.deepEqual(names(pickerItems(list, order, false)), ['cx', 'pi!', 'cu', 'km']);
  assert.deepEqual(names(pickerItems(list, order, true, { agent: 'cx', reopens: true })), ['cx', 'cu', 'km', '+']);
  const items = pickerItems(list, order, false);
  assert.deepEqual(items.map(pickable), [true, false, true, true]);
});

test('the cursor starts on the first healthy line, never an out or a failed one while one is healthy', () => {
  const list = [ok('cx', { room: outRoom() }), fault('cc', 'signed_out'), off('pi'), ok('km'), ok('hm')];
  const order = list.map((a) => a.slug);
  const items = pickerItems(list, order, false);
  // the agent used last is out, the next failed: the first healthy one
  assert.equal(names(items)[startCur(items, list, ['cx', ...order], now)], 'km');
  // the project's own last agent, failed: still the first healthy one
  assert.equal(names(items)[startCur(items, list, ['cc', ...order], now)], 'km');
  // the project's own last agent, healthy: that one
  assert.equal(names(items)[startCur(items, list, ['hm', ...order], now)], 'hm');
  // a new session with no project: the agent it starts on is the first healthy line too
  assert.deepEqual(defaultLine(items, list, now), { ag: 'km', place: 'cli' });
});

test('with no healthy line, today\'s rule among the lines that can be picked', () => {
  const list = [ok('cx', { room: outRoom() }), fault('cc', 'plan'), off('pi'), fault('cu', 'model')];
  const order = list.map((a) => a.slug);
  const items = pickerItems(list, order, false);
  // today's rule: the agent used there last when it has room (a failed one may be fixed by now), else the first with room
  assert.equal(names(items)[startCur(items, list, ['cu', ...order], now)], 'cu');
  assert.equal(names(items)[startCur(items, list, ['cx', ...order], now)], 'cc');
  assert.deepEqual(defaultLine(items, list, now), { ag: 'cc', place: 'cli' });
  // nothing with room: nothing preselected (never the line that cannot start)
  const none = [ok('cx', { room: outRoom() }), off('pi')];
  const ni = pickerItems(none, ['cx', 'pi'], false);
  assert.equal(startCur(ni, none, ['cx', 'pi'], now), -1);
  assert.deepEqual(defaultLine(ni, none, now), { ag: 'cx', place: 'cli' });
  assert.equal(defaultLine(pickerItems([off('pi')], ['pi'], false), [off('pi')], now), null);
  // pickerCur alone: as before (has room), and never a line that cannot start
  assert.equal(pickerCur(items, list, 'cc', now), 1);
  assert.equal(pickerCur(items, list, 'pi', now), -1);
});

test('a continue starts on its own agent only when it is healthy; failed with a healthy line to pick, on none', () => {
  const s = { agent: 'cx', reopens: true };
  const failed = [fault('cx', 'signed_out'), ok('cc')];
  const fi = pickerItems(failed, ['cx', 'cc'], true, s);
  assert.equal(startCur(fi, failed, ['cx'], now), -1);
  const alone = [fault('cx', 'signed_out')];
  const ai = pickerItems(alone, ['cx'], true, s);
  assert.equal(startCur(ai, alone, ['cx'], now), 0);              // no healthy line: today's rule
  const fine = [ok('cx'), fault('cc', 'model')];
  assert.equal(startCur(pickerItems(fine, ['cx', 'cc'], true, s), fine, ['cx'], now), 0);
});

test('the arrow keys skip a line that cannot be picked, both ways, round the ends', () => {
  const list = [off('a'), ok('b'), off('c'), ok('d'), off('e')];
  const items = pickerItems(list, list.map((x) => x.slug), false);
  assert.deepEqual(names(items), ['a!', 'b', 'c!', 'd', 'e!']);
  assert.equal(ddStep(items, -1, false), 1);
  assert.equal(ddStep(items, -1, true), 3);
  assert.equal(ddStep(items, 1, false), 3);
  assert.equal(ddStep(items, 3, false), 1);
  assert.equal(ddStep(items, 1, true), 3);
  // a continue's last line, a new session here, can be picked
  const cont = pickerItems([ok('b'), ok('d')], ['b', 'd'], true, { agent: 'b', reopens: true });
  assert.equal(ddStep(cont, 1, false), 2);
  // nothing to pick: on none
  assert.equal(ddStep(pickerItems([off('a')], ['a'], false), -1, false), -1);
});

test('an update under an open picker: the cursor stays on its line; a line that cannot be picked now holds none', () => {
  const before = pickerItems([ok('a'), ok('b'), ok('c')], ['a', 'b', 'c'], false);
  assert.equal(ddCursor(before, 'b'), 1);
  // b's last session failed meanwhile: still its line (it can be picked)
  const failed = pickerItems([ok('a'), fault('b', 'no_balance'), ok('c')], ['a', 'b', 'c'], false);
  assert.equal(ddCursor(failed, 'b'), 1);
  // b's command gone meanwhile: its line stays in place, the cursor on none (Enter starts nothing)
  const gone = pickerItems([ok('a'), off('b'), ok('c')], ['a', 'b', 'c'], false);
  assert.deepEqual(names(gone), ['a', 'b!', 'c']);
  assert.equal(ddCursor(gone, 'b'), -1);
});
