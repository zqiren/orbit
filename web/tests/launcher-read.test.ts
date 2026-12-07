// SPDX-License-Identifier: GPL-3.0-or-later
//
// Read in the launcher's panel (web/src/launcher/logic.ts, docs/architecture.md §40): which rows reading changes, what
// it changes, the two keys, and the words in the tooltips.
//   node --test web/tests/launcher-read.test.ts      (tests/test_launcher_panel.py runs it)

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { attention, readable, readKey, readRow, type State } from '../src/launcher/logic.ts';
import { textFor } from '../src/launcher/strings.ts';

const row = (state: State, counts: boolean) => ({ ref: 'codex:' + state + counts, state, counts });

test('reading changes a done row and a failure that counts, nothing else', () => {
  assert.equal(readable(row('unread', true)), true);
  assert.equal(readable(row('error', true)), true);
  assert.equal(readable(row('error', false)), false);        // an old failure: red, never counted
  assert.equal(readable(row('needs', true)), false);         // needs you: never
  assert.equal(readable(row('running', false)), false);
  assert.equal(readable(row(null, false)), false);
});

test('a row read: the done dot goes, a failure keeps its red dot and stops counting, the others are untouched', () => {
  assert.deepEqual(readRow(row('unread', true)), { ref: 'codex:unreadtrue', state: null, counts: false });
  assert.deepEqual(readRow(row('error', true)), { ref: 'codex:errortrue', state: 'error', counts: false });
  for (const r of [row('needs', true), row('running', false), row('error', false), row(null, false)]) assert.equal(readRow(r), r);
  // all read: the count left is the needs-you rows
  const rows = [row('unread', true), row('needs', true), row('error', true), row('running', false), row('needs', true)];
  assert.equal(attention(rows), 4);
  assert.equal(attention(rows.map(readRow)), 2);
  assert.equal(rows.map(readRow).some(readable), false);
});

test('⇧⌘U is one row, ⌥⇧⌘U all, by the key not its character', () => {
  assert.equal(readKey({ code: 'KeyU', shift: true, meta: true }), 'one');
  assert.equal(readKey({ code: 'KeyU', shift: true, meta: true, alt: true }), 'all');
  assert.equal(readKey({ code: 'KeyU', shift: true, ctrl: true }), 'one');
  assert.equal(readKey({ code: 'KeyU', meta: true }), null);          // ⌘U alone: not read
  assert.equal(readKey({ code: 'KeyU', shift: true }), null);         // a capital U typed
  assert.equal(readKey({ code: 'KeyI', shift: true, meta: true }), null);
});

test('the words, Chinese first', () => {
  assert.equal(textFor('zh')('launcher.read'), '标为已读');
  assert.equal(textFor('en')('launcher.read'), 'Mark read');
  assert.equal(textFor('zh')('launcher.allRead'), '全部已读');
  assert.equal(textFor('en')('launcher.allRead'), 'All read');
});
