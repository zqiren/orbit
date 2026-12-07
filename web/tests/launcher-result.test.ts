// SPDX-License-Identifier: GPL-3.0-or-later
//
// The selected row opening to its result in the launcher's panel (web/src/launcher/logic.ts, docs/architecture.md §41;
// prototypes/launcher/result, option C, "Opening + ending"): which rows open, the row's own line as the opening's first,
// what shows of a long result, and where the opened row sits.
//   node --test web/tests/launcher-result.test.ts      (tests/test_launcher_panel.py runs it)

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { CAP, END_L, OPEN_L, REST_MS, compose, fitPrefix, mayOpen, openFit, splitFirst, type RBlock } from '../src/launcher/logic.ts';

const P = (t: string, extra: Partial<RBlock> = {}): RBlock => ({ t, ...extra });

test('the rest and the caps are the prototype’s', () => {
  assert.equal(REST_MS, 500);
  assert.deepEqual([CAP, OPEN_L, END_L], [6, 3, 3]);
});

test('a row opens only when its line holds less than its result, and never on a found sentence', () => {
  assert.equal(mayOpen({ reply: 'Done.', more: false }, { said: false, overflow: false }), false);   // all in sight
  assert.equal(mayOpen({ reply: 'Done.', more: true }, { said: false, overflow: false }), true);     // cut at 160
  assert.equal(mayOpen({ reply: 'A long line', more: false }, { said: false, overflow: true }), true); // cut by its row
  assert.equal(mayOpen({ reply: 'Done.', more: true }, { said: true, overflow: true }), false);      // a search's sentence
  assert.equal(mayOpen({ reply: null, more: false }, { said: false, overflow: false }), false);       // no reply
  assert.equal(mayOpen(undefined, { said: false, overflow: true }), false);
});

test('the row’s own line is the first block’s start; the rest goes on beneath it', () => {
  const blocks = [P('The gate holds: 42 tests pass.'), P('Signed.', { m: '1.' })];
  assert.deepEqual(splitFirst(blocks, 9), { line: 'The gate', rest: [P('holds: 42 tests pass.', { cont: true }), blocks[1]] });
  assert.deepEqual(splitFirst(blocks, 100), { line: 'The gate holds: 42 tests pass.', rest: [blocks[1]] });
  assert.deepEqual(splitFirst([], 10), { line: '', rest: [] });
});

test('the line is cut where a word ends, and a closing mark never starts the next line', () => {
  const s = 'Reviewed against the spec, ready.';
  assert.equal(fitPrefix(s, (n) => n <= 12), 9);           // "Reviewed " : not inside "against"
  assert.equal(fitPrefix(s, () => true), s.length);
  const zh = '整理好了，共 214 条条款。';
  assert.equal(fitPrefix(zh, (n) => n <= 4), 3);           // "，" would start the next line: one back
  assert.equal(fitPrefix(zh, (n) => n <= 3), 3);
});

test('within the budget everything shows', () => {
  const blocks = [P('a', { cont: true }), P('b', { m: '•' }), P('c')];
  assert.deepEqual(compose(blocks, [1, 1, 2], CAP - 1, OPEN_L - 1, END_L),
    [{ t: 'a', cont: true }, { t: 'b', m: '•' }, { t: 'c' }]);
});

test('past it: the opening, a quiet ⋯, and the last paragraph from its start', () => {
  // the review with its verdict at the end
  const blocks = [P('frame', { cont: true }), P('finding 1', { m: '1.' }), P('finding 2', { m: '2.' }), P('finding 3', { m: '3.' }),
    P('Verdict: ready once 1 and 2 are fixed.')];
  assert.deepEqual(compose(blocks, [1, 1, 2, 2, 2], CAP - 1, OPEN_L - 1, END_L), [
    { t: 'frame', cont: true }, { t: 'finding 1', m: '1.' }, { sep: true }, { t: 'Verdict: ready once 1 and 2 are fixed.' }]);
  // an opening block cut to the lines left, an ending longer than 3 lines cut from its start
  assert.deepEqual(compose([P('one', { cont: true }), P('two'), P('three')], [1, 3, 5], 5, 2, 3), [
    { t: 'one', cont: true }, { t: 'two', clamp: 1 }, { sep: true }, { t: 'three', clamp: 3 }]);
  // whole paragraphs from the end, up to 3 lines
  assert.deepEqual(compose([P('a'), P('b'), P('c'), P('d'), P('e')], [2, 2, 2, 1, 1], 5, 2, 3), [
    { t: 'a' }, { sep: true }, { t: 'd' }, { t: 'e' }]);
});

test('one long paragraph ends on its last sentence', () => {
  const t = 'First sentence here. A middle one. And the last sentence.';
  assert.deepEqual(compose([P(t, { cont: true })], [9], 5, 2, 3), [
    { t, cont: true, clamp: 2 }, { sep: true }, { t: 'And the last sentence.', clamp: 3 }]);
});

test('the host’s gap is never drawn and always past the budget', () => {
  const blocks = [P('start'), { gap: true }, P('end')];
  assert.deepEqual(compose(blocks, [1, 1, 1], 5, 2, 3), [{ t: 'start' }, { sep: true }, { t: 'end' }]);
});

test('the opened row rises by what is missing below it, and a short list grows', () => {
  // room below in sight: nothing moves
  assert.deepEqual(openFit(100, 150, 52, { scroll: 0, height: 416 }, 70), { lift: 0, grow: 0 });
  // near the bottom of a long list: it rises (by all its extra height at the very bottom), the list does not grow
  assert.deepEqual(openFit(364, 150, 52, { scroll: 0, height: 416 }, 70), { lift: 98, grow: 0 });
  assert.deepEqual(openFit(300, 150, 52, { scroll: 0, height: 416 }, 70), { lift: 36, grow: 0 });
  // never above the "New session" row's bottom (or the list's view): a list of three rows grows the rest
  assert.deepEqual(openFit(174, 160, 52, { scroll: 0, height: 226 }, 70), { lift: 104, grow: 6 });
  // the first row of a one-row list cannot rise at all: the list grows by all that is missing
  assert.deepEqual(openFit(70, 160, 52, { scroll: 0, height: 122 }, 70), { lift: 0, grow: 110 });
});
