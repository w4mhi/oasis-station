// The WINLINK audio card's pure half (plugins/winlink/web/panel/audio-model.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import { band, dbfsFill, fill, kindOf, press, rxView } from '../../src/oasis/plugins/winlink/web/panel/audio-model.js';

test('Direwolf\'s level in old oasis\'s bands', () => {
  assert.deepEqual([null, 3, 24, 25, 60, 61, 90, 91].map((l) => band(l, null)),
    ['none', 'low', 'low', 'good', 'good', 'high', 'high', 'over']);
  assert.equal(band(41, 'low'), 'over');
  assert.equal(fill(190), 100);
  assert.equal(dbfsFill(-120), 0);
  assert.equal(dbfsFill(-60), 50);
  assert.equal(dbfsFill(3), 100);
});

test('a reading: its age, a warning only while fresh, stale after a trim', () => {
  const rx = { channels: { 0: { level: 3, mark: 0, space: 0, at: 1000, warning: 'low' } } };
  assert.deepEqual(rxView(rx, 0, 1012, {}), { level: 3, mark: 0, space: 0, band: 'over', warning: 'low', age: 12, stale: false });
  assert.equal(rxView(rx, 0, 1000 + 601, {}).warning, null);
  assert.equal(rxView(rx, 0, 1012, { 0: 1005 }).stale, true);
  assert.equal(rxView(rx, 1, 1012, {}).band, 'none');
  assert.equal(rxView(null, 0, 1012, {}).level, null);
});

test('the test frame: arm, then a second press 0.5 to 8 s later sends', () => {
  assert.deepEqual(press(null, 1000), { next: 'arm', state: 1000 });
  assert.deepEqual(press(1000, 1200), { next: 'wait', state: 1000 });       // a double-click is not a confirm
  assert.deepEqual(press(1000, 2000), { next: 'send', state: null });
  assert.deepEqual(press(1000, 9500), { next: 'arm', state: 9500 });       // too late: armed again
});

test('where the audio is', () => {
  assert.equal(kindOf(null), 'none');
  assert.equal(kindOf({ modem: 'radio' }), 'radio');
  assert.equal(kindOf({ channel: 0, pcm: 'draws_shared_in' }), 'ours');
});
