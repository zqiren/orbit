// SPDX-License-Identifier: GPL-3.0-or-later
//
// The launcher's rules (web/src/launcher/logic.ts), run by node as they are:
//   node --test web/tests/launcher-logic.test.ts      (tests/test_launcher_panel.py runs it)

import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  addPage, ago, appOnly, attention, cursorAt, defaultLine, rowKey, filterOf, pointerMoved, inFilter, kindOf, limits, lineAsk, markState, marked, ownReady,
  pickerCur, pickerItems,
  fitPicker, placePicker, placeTip, quota,
  fitFolderLine, folderLine, relDir, routeWords, saidCut, saidShown, shortPath, twins, whenShort, type FAgent, type FArtifact, type FRoom,
  keyWaits, settled, typing, TYPED0, type Typing, type TypingEvent,
} from '../src/launcher/logic.ts';

const NOW = '2026-11-22T14:32:00';
const W = { now: 'now', m: (n: number) => `${n}m`, h: (n: number) => `${n}h`, yest: '1d', d: (n: number) => `${n}d`, w: (n: number) => `${n}w` };
const at = (min: number) => new Date(Date.parse(NOW) - min * 60000).toISOString();

test('ago: minutes, hours, yesterday, days, weeks, as the prototype counts them', () => {
  assert.equal(ago(at(0), NOW, W), 'now');
  assert.equal(ago(at(12), NOW, W), '12m');
  assert.equal(ago(at(150), NOW, W), '3h');
  assert.equal(ago(at(26 * 60), NOW, W), '1d');
  assert.equal(ago(at(3 * 1440), NOW, W), '3d');
  assert.equal(ago(at(15 * 1440), NOW, W), '2w');
  assert.equal(ago(null, NOW, W), '');
});

test('the count on the mark: the rows the feed says count, not every red one', () => {
  assert.equal(attention([{ counts: true }, { counts: false }, { counts: true }, {}]), 2);
});

test('the row under the pointer is selected only when the pointer moves', () => {
  assert.equal(pointerMoved(null, { x: 10, y: 10 }), false);              // first sight: the panel opened under it
  assert.equal(pointerMoved({ x: 10, y: 10 }, { x: 10, y: 10 }), false);  // the list scrolled under a still pointer
  assert.equal(pointerMoved({ x: 10, y: 10 }, { x: 10, y: 13 }), true);
});

const win = (kind: string, used: number | null, resetsIn: number | null, obsAgo = 10, passed = false) => ({
  kind, used_pct: used, left_pct: used == null ? null : 100 - used, resets_at: resetsIn == null ? null : at(-resetsIn),
  reset_passed: passed, observed_at: at(obsAgo),
});
const room = (windows: ReturnType<typeof win>[], out = false, back: string | null = null): FRoom =>
  ({ windows, left_pct: null, out, back_at: back, observed_at: at(10) });
const now = Date.parse(NOW);

test('room left: the tighter limit; a fifth or less is low; a used-up one is out until it comes back', () => {
  assert.deepEqual(markState(null, now), { s: 'none' });
  assert.deepEqual(markState(room([win('five_hour', 34, 120), win('weekly', 41, 5000)]), now), { s: 'room', left: 59, old: false });
  assert.deepEqual(markState(room([win('five_hour', 88, 60)]), now), { s: 'low', left: 12, old: false });
  const out = room([win('five_hour', 100, 40), win('weekly', 30, 5000)], true);
  assert.deepEqual(markState(out, now), { s: 'out' });
  assert.equal(quota(out, now)!.back, Date.parse(at(-40)));
  // a reset that has passed is free; an old figure keeps its share, still
  assert.deepEqual(markState(room([win('five_hour', 100, -5, 10, true)]), now), { s: 'room', left: 100, old: false });
  assert.deepEqual(markState(room([win('weekly', 74, 5000, 8 * 60)]), now), { s: 'room', left: 26, old: true });
  // no share anywhere: nothing shown
  assert.deepEqual(markState(room([win('five_hour', null, 60)]), now), { s: 'none' });
});

test('the picker\'s two columns: the five-hour limit and the tighter weekly one', () => {
  const l = limits(room([win('five_hour', 100, 40), win('weekly', 30, 5000), win('weekly_opus', 70, 5000)]), now);
  assert.equal(l.h5!.out, true);
  assert.equal(l.wk!.left, 30);
  assert.deepEqual(limits(room([win('monthly', 20, 9000)]), now), { h5: null, wk: null });
});

test('a continue uses the session\'s own agent only when it can start here, reopens the session and is not out', () => {
  const ag = (slug: string, starts: boolean, r: FRoom | null = null, receives = starts): FAgent =>
    ({ slug, name: slug, reads: true, starts, receives, room: r });
  const s = (agent: string, reopens = true) => ({ agent, reopens });
  assert.equal(ownReady(s('a'), [ag('a', true)], now), true);
  assert.equal(ownReady(s('a'), [ag('a', false)], now), false);
  assert.equal(ownReady(s('a'), [ag('a', true, room([win('five_hour', 100, 40)], true))], now), false);
  assert.equal(ownReady(s('b'), [ag('a', true)], now), false);
  // its own agent reopens it even when it takes no other agent's session (Pi, Kimi Code, …)
  assert.equal(ownReady(s('a'), [ag('a', true, null, false)], now), true);
  // a session its agent cannot reopen (MiniMax Code before, a Cursor protocol session): the picker, never an empty
  // session under the name of a continue
  assert.equal(ownReady(s('a', false), [ag('a', true)], now), false);
  assert.equal(ownReady({ agent: 'a' }, [ag('a', true)], now), false);
});

test('a continue\'s picker: the session\'s own agent when it reopens it, the others when they take it unsaid', () => {
  const ag = (slug: string, receives: boolean): FAgent =>
    ({ slug, name: slug, reads: true, starts: true, receives, room: null, places: ['cli'], place: 'cli' });
  const list = [ag('cc', true), ag('mm', false), ag('pi', false)];
  const order = ['cc', 'mm', 'pi'];
  const names = (xs: ReturnType<typeof pickerItems>) => xs.map((x) => ('ag' in x ? x.ag : '+'));
  // MiniMax Code's own session: MiniMax Code reopens it; Claude Code lands it; Pi takes nothing
  assert.deepEqual(names(pickerItems(list, order, true, { agent: 'mm', reopens: true })), ['cc', 'mm', '+']);
  // Pi's own session: Pi reopens it
  assert.deepEqual(names(pickerItems(list, order, true, { agent: 'pi', reopens: true })), ['cc', 'pi', '+']);
  // Claude Code's session: never into MiniMax Code with nothing typed
  assert.deepEqual(names(pickerItems(list, order, true, { agent: 'cc', reopens: true })), ['cc', '+']);
  // a session its own agent cannot reopen: only the agents that take it
  assert.deepEqual(names(pickerItems(list, order, true, { agent: 'pi', reopens: false })), ['cc', '+']);
});

test('the picker: the feed\'s order, and a continue offers only the agents a session can be continued in', () => {
  const ag = (slug: string, receives: boolean): FAgent =>
    ({ slug, name: slug, reads: false, starts: true, receives, room: null, places: ['cli'], place: 'cli' });
  // the feed's order is the person's (used last first); the order given says only which
  const list = [ag('z', false), ag('b', true), ag('a', true), ag('y', false)];
  const order = ['a', 'b', 'y', 'z'];
  assert.deepEqual(pickerItems(list, order, false).map((x) => ('ag' in x ? x.ag : '+')), ['z', 'b', 'a', 'y']);
  assert.deepEqual(pickerItems(list, order, true).map((x) => ('ag' in x ? x.ag : '+')), ['b', 'a', '+']);
  // a new session preselects the agent last used there even when it takes no session
  const items = pickerItems(list, order, false);
  assert.equal(pickerCur(items, list, 'y', now), 3);
  // a long list keeps every agent, each once
  const many = Array.from({ length: 20 }, (_, i) => ag(`g${i}`, i < 3));
  const all = pickerItems(many, many.map((x) => x.slug), false);
  assert.equal(all.length, 20);
  assert.equal(pickerItems(many, many.map((x) => x.slug), true).length, 4);
});

test('the picker: one line per agent, opening where it is learned, its other place at its end', () => {
  const app = (opens: 'folder' | 'only' = 'folder', sessions = true) => ({ name: 'App', opens, sessions });
  const ag = (slug: string, places?: ('cli' | 'app')[], place?: 'cli' | 'app', r: FRoom | null = null, a = app()): FAgent =>
    ({ slug, name: slug, reads: true, starts: !!places, receives: !!places, room: r, places, place,
      ...(places?.includes('app') ? { app: a } : {}) });
  const list = [ag('a', ['cli', 'app'], 'app'), ag('b', ['cli'], 'cli'), ag('c'), ag('d', ['app'], 'app'),
    ag('o', ['cli', 'app'], 'cli', room([win('five_hour', 100, 40)], true)), ag('w', ['app'], 'app', null, app('only', false))];
  const items = pickerItems(list, ['a', 'b', 'c', 'd', 'o', 'w'], false);
  // one line each; the line opens where the person works with it, the other place at its end
  assert.deepEqual(items, [{ ag: 'a', place: 'app', other: 'cli' }, { ag: 'b', place: 'cli' }, { ag: 'd', place: 'app' },
    { ag: 'o', place: 'cli', other: 'app' }, { ag: 'w', place: 'app' }]);
  assert.equal(pickerCur(items, list, 'a', now), 0);
  assert.equal(pickerCur(items, list, 'b', now), 1);
  assert.equal(pickerCur(items, list, 'o', now), -1);          // out of room: nothing preselected
  assert.equal(pickerCur(items, list, 'c', now), -1);          // cannot start here
  assert.equal(pickerCur(items, list, undefined, now), -1);
  // an app with no way to the folder: its line says it opens the app only
  assert.deepEqual(items.map((x) => appOnly(x, list)), [false, false, false, false, true]);
  // a continue: its own agent's line opens where the session ran, the other place still at its end
  const s = { agent: 'a', reopens: true };
  assert.deepEqual(pickerItems(list, ['a'], true, s, 'cli'), [{ ag: 'a', place: 'cli', other: 'app' }, { nw: true }]);
  assert.deepEqual(pickerItems(list, ['a'], true, s, 'app'), [{ ag: 'a', place: 'app', other: 'cli' }, { nw: true }]);
  // not known where it ran: where the person works with it
  assert.deepEqual(pickerItems(list, ['a'], true, s, null), [{ ag: 'a', place: 'app', other: 'cli' }, { nw: true }]);
  // another agent's line where the person works with it, not where the session ran
  assert.deepEqual(pickerItems(list, ['a', 'o'], true, { agent: 'z', reopens: true }, 'cli'),
    [{ ag: 'a', place: 'app', other: 'cli' }, { ag: 'o', place: 'cli', other: 'app' }, { nw: true }]);
  // a desktop app that opens no session is not a place to continue in: no control, and the line opens the terminal
  const noSessions = [ag('k', ['cli', 'app'], 'app', null, app('folder', false))];
  assert.deepEqual(pickerItems(noSessions, ['k'], false), [{ ag: 'k', place: 'app', other: 'cli' }]);
  assert.deepEqual(pickerItems(noSessions, ['k'], true, { agent: 'k', reopens: true }, 'app'), [{ ag: 'k', place: 'cli' }, { nw: true }]);
});

test('Enter or a click asks no place (the host\'s rule, not a pick); → asks the other place, the person\'s pick', () => {
  const two = { ag: 'cc', place: 'cli' as const, other: 'app' as const }, one = { ag: 'pi', place: 'cli' as const };
  assert.deepEqual(lineAsk(two, false), { agent: 'cc' });
  assert.deepEqual(lineAsk(two, true), { agent: 'cc', place: 'app' });
  assert.deepEqual(lineAsk({ ag: 'cx', place: 'app', other: 'cli' }, true), { agent: 'cx', place: 'cli' });
  assert.deepEqual(lineAsk(one, false), { agent: 'pi' });
  assert.equal(lineAsk(one, true), null);              // no other place: → does nothing of the picker's
  assert.equal(lineAsk({ nw: true }, true), null);
  assert.equal(lineAsk(undefined, false), null);
});

test('a new session with no project: its picker starts on the agent used last with room', () => {
  const ag = (slug: string, r: FRoom | null = null, place: 'cli' | 'app' = 'cli'): FAgent =>
    ({ slug, name: slug, reads: true, starts: true, receives: true, room: r, places: ['cli', 'app'], place,
      app: { name: 'A', opens: 'folder', sessions: true } });
  const out = room([win('five_hour', 100, 40)], true);
  const list = [ag('x', out), ag('y', null, 'app'), ag('z')];
  const items = pickerItems(list, ['z', 'y', 'x'], false);     // the feed's order: x used last
  assert.deepEqual(defaultLine(items, list, now), { ag: 'y', place: 'app', other: 'cli' });
  assert.deepEqual(defaultLine(pickerItems([ag('x', out)], ['x'], false), [ag('x', out)], now), { ag: 'x', place: 'cli', other: 'app' });
  assert.equal(defaultLine([], [], now), null);
});

test('a filter asks the route for its name too, and keeps only its own rows', () => {
  const f = filterOf({ project: 'p1', place: 'Northwind API', folder: '/w/n' })!;
  assert.equal(routeWords('export  Tenants', f), 'export tenants northwind api');
  assert.equal(inFilter({ project: 'p1' }, f), true);
  assert.equal(inFilter({ project: 'p2' }, f), false);
  assert.equal(inFilter({ id: 'p1' }, f), true);
  const d = filterOf({ project: null, place: 'scratch', folder: '/w/scratch/' })!;
  assert.equal(d.kind, 'folder');
  assert.equal(inFilter({ project: null, folder: '/w/scratch' }, d), true);
  assert.equal(inFilter({ project: 'p1', folder: '/w/scratch' }, d), false);
  assert.equal(filterOf({ project: null, place: null, folder: null }), null);
  assert.equal(routeWords('a b c d e f g h i', null).split(' ').length, 8);
});

test('the match is marked, every occurrence, case aside', () => {
  assert.deepEqual(marked('Export the export', ['export']), [{ t: 'Export', hit: true }, { t: ' the ', hit: false }, { t: 'export', hit: true }]);
  assert.deepEqual(marked('无', []), [{ t: '无', hit: false }]);
});

test('paths: the home as ~, an artifact\'s folder in its place, the twins that need it', () => {
  assert.equal(shortPath('/Users/a/code/x', '/Users/a'), '~/code/x');
  assert.equal(shortPath('/opt/x', '/Users/a'), '/opt/x');
  assert.equal(shortPath('/Users/a/x', null), '/Users/a/x');
  assert.equal(relDir('/w/p/docs/a.md', '/w/p'), 'docs');
  assert.equal(relDir('/w/p/a.md', '/w/p'), '');
  const art = (path: string, project: string): FArtifact => ({ path, name: path.split('/').pop()!, kind: 'markdown', project, place: project,
    folder: '/w/' + project, at: NOW, agents: [], sessions: 1, session: 's', exists: true });
  assert.deepEqual([...twins([art('/w/p/a/index.html', 'p'), art('/w/p/b/index.html', 'p'), art('/w/q/index.html', 'q')])],
    ['/w/p/a/index.html', '/w/p/b/index.html']);
});

test('a project\'s folder line is its own folder, and a long one gives way before its last part, never at it', () => {
  // the folder itself, not its parent: what the click opens is on the line
  assert.deepEqual(folderLine('/Users/a/Desktop/Orbital-plugin', '/Users/a'), { head: '~/Desktop', tail: '/Orbital-plugin' });
  assert.deepEqual(folderLine('/Users/a/Desktop/Orbital-plugin/', '/Users/a'), { head: '~/Desktop', tail: '/Orbital-plugin' });
  // long: the row cuts only the head (at its end, so the middle of the path goes); the tail is the last part, whole
  const long = '/Users/a/Clients/Northwind Traders/Engineering/Platform Migration 2026/infrastructure/data-pipeline-nightly-exports';
  const l = folderLine(long, '/Users/a');
  assert.equal(l.tail, '/data-pipeline-nightly-exports');
  assert.equal(l.head + l.tail, '~/Clients/Northwind Traders/Engineering/Platform Migration 2026/infrastructure/data-pipeline-nightly-exports');
  assert.deepEqual(folderLine('/Users/a/文档/季度报告', '/Users/a'), { head: '~/文档', tail: '/季度报告' });
  assert.deepEqual(folderLine('/Volumes/Work/design', '/Users/a'), { head: '/Volumes/Work', tail: '/design' });
  assert.deepEqual(folderLine('/Volumes', '/Users/a'), { head: '', tail: '/Volumes' });
  assert.deepEqual(folderLine('/Users/a', '/Users/a'), { head: '', tail: '~' });
  assert.deepEqual(folderLine('/', null), { head: '', tail: '/' });
});

test('a long folder line is cut in its middle and keeps its last part; the last part is cut only at its start', () => {
  const n = (x: string) => [...x].length;                                   // one unit a character
  const line = (r: { head: string; tail: string }) => r.head + r.tail;
  const long = '/Users/a/Clients/Northwind Traders/Engineering/Platform Migration 2026/infrastructure/data-pipeline-nightly-exports';
  // room for all of it: as it is
  assert.deepEqual(fitFolderLine('/Users/a/Desktop/Orbital-plugin', '/Users/a', 40, n), { head: '~/Desktop', tail: '/Orbital-plugin' });
  // short of room: the start and the last part stay, the middle goes, and the line is exactly as wide as the room
  for (const room of [80, 60, 45, 32]) {
    const r = fitFolderLine(long, '/Users/a', room, n);
    assert.equal(r.tail, '/data-pipeline-nightly-exports');
    assert.ok(r.head.startsWith('~') && r.head.endsWith('…'), `${room}: ${line(r)}`);
    assert.equal(n(line(r)), room);
  }
  assert.equal(line(fitFolderLine(long, '/Users/a', 45, n)), '~/Clients/Nort…/data-pipeline-nightly-exports');
  // Chinese, by characters
  assert.equal(line(fitFolderLine('/Users/a/文档/工作资料/财务部/季度经营分析报告与预算', '/Users/a', 20, n)), '~/文档/工作…/季度经营分析报告与预算');
  // the last part alone is wider than the room: the head is gone and the last part loses its start, never its end
  const wide = fitFolderLine('/Users/a/Archive/an-extremely-long-folder-name-final', '/Users/a', 20, n);
  assert.deepEqual(wide, { head: '', tail: '…g-folder-name-final' });
  // the last part fits but not with "…" before it: the last part alone
  assert.deepEqual(fitFolderLine('/Users/a/x/abcdef', '/Users/a', 7, n), { head: '', tail: '/abcdef' });
});

test('what kind of file, by its extension', () => {
  assert.equal(kindOf('summary.md'), 'md');
  assert.equal(kindOf('report.HTML'), 'web');
  assert.equal(kindOf('deck.pptx'), 'slides');
  assert.equal(kindOf('a.pdf'), 'pdf');
  assert.equal(kindOf('a.csv'), 'sheet');
  assert.equal(kindOf('Makefile'), 'other');
});

test('when a limit comes back: the time today, the day after', () => {
  const days = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  assert.equal(whenShort(Date.parse('2026-11-22T15:12:00'), now, days), '15:12');
  assert.equal(whenShort(Date.parse('2026-11-26T09:00:00'), now, days), 'Thu');
});

const box = (left: number, top: number, width: number, height: number) => ({ left, top, width, height, right: left + width, bottom: top + height });

test('the picker hangs under its tile, inside the panel; above it when that is where it fits; scrolling when neither', () => {
  const B = box(0, 0, 580, 472);
  const under = placePicker(box(20, 56, 28, 28), 300, 200, 160, B, true);
  assert.deepEqual(under, { x: 11, y: 88, listMax: null });
  const above = placePicker(box(20, 420, 28, 28), 300, 200, 160, B, true);
  assert.equal(above.y, 420 - 4 - 200);
  const tight = placePicker(box(20, 200, 28, 28), 300, 400, 360, B, true);
  assert.ok(tight.listMax != null && tight.listMax < 360);
  assert.ok(placePicker(box(540, 56, 28, 28), 300, 200, 160, B, false).x + 300 <= 574);
});

test('a short panel grows under its picker; a panel the picker fits in does not (the prototype\'s rule there)', () => {
  // one row: the top bar and a 52 row; three agents' picker (header, three lines, new here): no side fits in 108
  const one = box(0, 0, 580, 108), tile = box(20, 60, 28, 28);
  const g = fitPicker(tile, 300, 160, 128, one, 480, true);
  assert.equal(g.listMax, null);                       // its whole height
  assert.equal(g.y, 92);                               // under the tile, as the prototype puts it
  assert.equal(g.grow, 92 + 160 + 6);                  // the panel holds it, 6 in from its edge
  // ten agents with their desktop apps: taller than the room: it opens down and its list scrolls in the room
  const ten = fitPicker(tile, 300, 460, 428, one, 480, true);
  assert.ok(ten.listMax != null && ten.listMax < 428 && ten.grow === 480);
  // a full panel: the picker fits under (or above) its tile there, nothing grows
  const full = box(0, 0, 580, 472);
  assert.deepEqual(fitPicker(tile, 300, 160, 128, full, 900, true), { x: 11, y: 92, listMax: null, grow: null });
  const low = fitPicker(box(20, 420, 28, 28), 300, 160, 128, full, 900, true);
  assert.equal(low.y, 420 - 4 - 160);
  assert.equal(low.grow, null);
  // no room told (an older window): as before, inside the panel
  assert.equal(fitPicker(tile, 300, 160, 128, one, 108, true).grow, null);
});

test('a tip sits over its element, below it at the top, never past the panel', () => {
  const B = box(0, 0, 580, 472);
  assert.deepEqual(placeTip(box(100, 200, 28, 28), 80, 30, B, 'up'), { x: 74, y: 162 });
  assert.deepEqual(placeTip(box(100, 10, 28, 28), 80, 30, B, 'up'), { x: 74, y: 46 });
  assert.equal(placeTip(box(560, 200, 20, 20), 80, 30, B, 'up').x, 580 - 80 - 6);
});

test('the sentence a search found a row by: the match in view, as the prototype\'s hlSaid cuts it', () => {
  assert.equal(saidCut('the uploader gives up', ['uploader']), 'the uploader gives up');
  const far = 'Now add a section on the retry budget for the uploader';
  assert.equal(saidCut(far, ['budget']), '…n the retry budget for the uploader');
  assert.equal(saidCut(far, ['uploader', 'budget']), '…n the retry budget for the uploader');   // the first match
  assert.equal(saidCut('nothing matches in this sentence at all, not one word', ['zz']), 'nothing matches in this sentence at all, not one word');
  assert.equal(saidCut('第二句里有鲸鱼', ['鲸鱼']), '第二句里有鲸鱼');
});

test('a session shows what was said only when its title lacks a typed word and the sentence holds one', () => {
  assert.equal(saidShown('Write the plan', 'the uploader gives up', ['uploader']), true);
  assert.equal(saidShown('Write the plan', 'the plan is written', ['plan']), false);          // a title hit
  assert.equal(saidShown('Write the plan', 'about the project only', ['plan', 'atlas']), false); // nothing typed in it
  assert.equal(saidShown(null, '采购清单加在最后一节。', ['采购清单']), true);
  assert.equal(saidShown('x', null, ['y']), false);
  assert.equal(saidShown('x', 'y', []), false);
});

// ---------------------------------------------------------------- the list read again under the person

const sess = (ref: string) => ({ ref }) as never;
const refs = (rows: unknown[]) => rows.map((r) => (r as { ref: string }).ref);

test('a row is known by its session, artifact or project, not by where it is in the list', () => {
  assert.equal(rowKey({ ref: 'codex:1', agent: 'codex' } as never), 'codex:1');
  assert.equal(rowKey({ path: '/w/a.md', name: 'a.md' } as never), '/w/a.md');
  assert.equal(rowKey({ id: 'p1', name: 'atlas', folder: '/w' } as never), 'p1');
});

test('the cursor the person put on a row stays on that row when the list is read again and moves under it', () => {
  const was = ['s0', 's1', 's2', 's3'], now = ['new', 's0', 's1', 's2', 's3'];
  // ↓↓↓ to s3 (index 3); a new session arrives on top: the cursor is on s3, now index 4
  assert.equal(cursorAt(was, { i: 3, key: 's3' }, -1), 3);
  assert.equal(cursorAt(now, { i: 3, key: 's3' }, -1), 4);
  // the row gone from the list: where it was, kept inside the list
  assert.equal(cursorAt(['s0', 's1'], { i: 3, key: 's3' }, -1), 1);
  // not put anywhere by the person (the panel just opened, words typed, a tab chosen): the newest row, whichever it is
  assert.equal(cursorAt(now, { i: 0, key: null }, -1), 0);
  // the Sessions tab's "New session" row, and an empty list
  assert.equal(cursorAt(now, { i: -1, key: null }, -1), -1);
  assert.equal(cursorAt([], { i: 2, key: 's2' }, -1), -1);
  assert.equal(cursorAt([], { i: 2, key: 's2' }, 0), 0);
  assert.equal(cursorAt(was, { i: -1, key: null }, 0), 0);
});

test('a page read after the list moved under it adds no row twice', () => {
  // a session further down had a new turn and moved to the top, so the next page starts with the last row again
  assert.deepEqual(refs(addPage(['s0', 's1', 's2'].map(sess), ['s2', 's3', 's4'].map(sess))), ['s0', 's1', 's2', 's3', 's4']);
  assert.deepEqual(refs(addPage([], ['s2', 's3', 's4'].map(sess))), ['s2', 's3', 's4']);
  // a page that repeats a row of its own
  assert.deepEqual(refs(addPage([], ['a', 'a', 'b'].map(sess))), ['a', 'b']);
});

test('while an input method composes the panel keeps the text before it; once it ends it acts on the field', () => {
  const run = (evs: TypingEvent[]) => evs.reduce(typing, TYPED0);
  // pinyin after English, confirmed: Chrome (the last update, then compositionend) and WebKit (compositionend with
  // the letters still in the field, then the input event with the candidate)
  const start: TypingEvent[] = [{ e: 'input', value: 'order ' }, { e: 'start' }, { e: 'input', value: 'order d' }, { e: 'input', value: 'order dingdan' }];
  assert.equal(settled(run(start)), 'order ');
  assert.equal(run(start).box, 'order dingdan');
  assert.deepEqual(run([...start, { e: 'input', value: 'order 订单' }, { e: 'end', value: 'order 订单' }]), { box: 'order 订单', held: null });
  assert.deepEqual(run([...start, { e: 'end', value: 'order dingdan' }, { e: 'input', value: 'order 订单' }]), { box: 'order 订单', held: null });
  // cancelled: the field goes back, and so does what the panel acts on (it never left)
  assert.equal(settled(run([...start, { e: 'end', value: 'order ' }])), 'order ');
  // the panel opening or a send clears it, composing or not
  assert.deepEqual(run([...start, { e: 'set', value: '' }]), { box: '', held: null });
  // from an empty text area: composing letters are no words typed until the candidate is confirmed
  const zh: TypingEvent[] = [{ e: 'start' }, { e: 'input', value: 'ni' }, { e: 'input', value: 'nihao' }];
  assert.equal(settled(run(zh)).trim(), '');
  assert.equal(settled(run([...zh, { e: 'end', value: '你好' }])), '你好');
  // an update that says it is part of the composition keeps the hold; an ordinary edit that says it is not ends a
  // composition never said to have ended
  assert.equal(settled(run([...start, { e: 'input', value: 'order di', composing: true }])), 'order ');
  assert.deepEqual(run([...start, { e: 'input', value: 'order x', composing: false }]), { box: 'order x', held: null });

  // Every sequence of up to six events: composing, the panel acts on the text the field held when the composition
  // began; not composing (after compositionend in either order, a set, or no composition at all), on the field.
  const alphabet: TypingEvent[] = [{ e: 'start' }, { e: 'input', value: 'a' }, { e: 'input', value: 'ab', composing: true }, { e: 'input', value: '' },
    { e: 'end', value: 'ab' }, { e: 'end', value: '' }, { e: 'set', value: '' }, { e: 'input', value: 'x', composing: false }];
  let n = 0;
  const walk = (s: Typing, began: string | null, depth: number) => {
    n++;
    if (began == null) { assert.equal(s.held, null); assert.equal(settled(s), s.box); }
    else assert.equal(settled(s), began);
    if (depth === 6) return;
    for (const ev of alphabet) {
      const next = typing(s, ev);
      walk(next, ev.e === 'start' ? (began ?? s.box) : ev.e === 'input' && ev.composing !== false ? began : null, depth + 1);
    }
  };
  walk(TYPED0, null, 0);
  assert.ok(n > 290000);
});

test('Enter or Tab right after typing waits for the answer to the words; the keys after it wait behind it', () => {
  const s = { waiting: false, words: true, ready: false, picker: false };
  assert.equal(keyWaits('Enter', s), true);
  assert.equal(keyWaits('Tab', s), true);
  // an arrow alone acts at once (it moves on the list on screen, which the answer then replaces)
  assert.equal(keyWaits('ArrowDown', s), false);
  // the answer is there, nothing is typed, or a picker is open: at once
  assert.equal(keyWaits('Enter', { ...s, ready: true }), false);
  assert.equal(keyWaits('Enter', { ...s, words: false }), false);
  assert.equal(keyWaits('Enter', { ...s, picker: true }), false);
  // behind a waiting key: the keys that act on the list or a picker; Escape and letters act (and drop the wait)
  const w = { ...s, waiting: true };
  for (const k of ['Enter', 'Tab', 'ArrowDown', 'ArrowUp', 'ArrowRight', 'ArrowLeft']) assert.equal(keyWaits(k, w), true, k);
  for (const k of ['Escape', 'a', 'Backspace']) assert.equal(keyWaits(k, w), false, k);
});
