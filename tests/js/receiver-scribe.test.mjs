// MONITOR's SCRIBE card (plugins/receiver/web/panel/scribe-model.js, decided 2026-10-22).
// Callsigns are found by oasis-scribe (tests/plugins/receiver/test_scribe.py).
import test from 'node:test';
import assert from 'node:assert/strict';

const S = await import('../../src/oasis/plugins/receiver/web/panel/scribe-model.js');
test('words keep their marks: unsure, corrected, plain', () => {
  assert.deepEqual(S.words('Roger, ~fife~ ^five^ nine.').map((w) => [w.word, w.unsure, w.fixed]),
    [['Roger,', false, false], ['fife', true, false], ['five', false, true], ['nine.', false, false]]);
  assert.equal(S.plain('~a~ ^b^ c'), 'a b c');
});

// As oasis-scribe sends them (scribe_words.for_pages), a few.
const WORDS = { phonetics: ['Papa', 'Tango', 'Whiskey', 'X-ray'], heard_as: { pupple: 'Papa', rectangle: 'Tango' } };

test("a heard word suggests the phonetics it may have been, from the station's words", () => {
  assert.equal(S.suggest('rectangle', WORDS)[0], 'Tango');
  assert.equal(S.suggest('pupple', WORDS)[0], 'Papa');
  assert.ok(S.suggest('Whisky', WORDS).includes('Whiskey'));
  assert.deepEqual(S.suggest('...', WORDS), []);
  assert.deepEqual(S.suggest('Tango', null), []);                     // no words yet: nothing offered
});

test('lengths, the state word, a growing line in place', () => {
  assert.equal(S.dur(12.44), '12.4 s');
  assert.equal(S.dur(134), '2:14');
  assert.equal(S.state(false, false, false), 'off');
  assert.equal(S.state(true, false, false), 'paused');
  assert.equal(S.state(true, true, true), 'hearing');
  assert.equal(S.state(true, true, false, true), 'writing');           // the over ended, Whistle at work
  assert.equal(S.state(true, true, true, true), 'hearing');            // the next one on: the ear first
  assert.equal(S.state(true, true, false), 'listening');
  const lines = [{ id: '2026-10-22-190000-1' }, { id: '2026-10-22-191000-2' }];
  const got = S.merged(lines, [{ id: '2026-10-22-192000-3', text: 'N0CALL for the net' }]);
  assert.deepEqual(got.map((l) => l.id), ['2026-10-22-192000-3', '2026-10-22-191000-2', '2026-10-22-190000-1']);
  assert.equal(got[0].more, true);
});

test("a glossary word shows the term and keeps what was heard (scribe_glossary.py's =Term|heard=)", () => {
  const w = S.words('from =North_Ridge|Nor_rich=, over.');
  assert.deepEqual([w[1].word, w[1].heard, w[1].unsure], ['North Ridge,', 'Nor rich', false]);
  assert.equal(w[0].heard, undefined);
  assert.equal(S.plain('from =North_Ridge|Nor_rich=, ~over.~'), 'from North Ridge, over.');
});

test('a typed call is checked in the licence database; no database says so', () => {
  assert.equal(S.callOf(' n0abc '), 'N0ABC');
  assert.equal(S.callOf('Lakeview'), '');
  const found = S.licence('N0ABC', 200, { ok: true, found: true, source: 'FCC', result: { name: 'PAT EXAMPLE', city: 'ANYTOWN', state: 'WA' } });
  assert.deepEqual(found, { key: 'receiver.scribe.licence_found', vars: { call: 'N0ABC', who: 'PAT EXAMPLE · ANYTOWN, WA', src: 'FCC' } });
  assert.equal(S.licence('N0ABC', 200, { ok: true, found: false }).key, 'receiver.scribe.licence_none');
  assert.equal(S.licence('N0ABC', 404, null).key, 'receiver.scribe.licence_nodb');           // no country pack
  assert.equal(S.licence('N0ABC', 503, { ok: false }).key, 'receiver.scribe.licence_nodb');  // pack, no FCC file
});
