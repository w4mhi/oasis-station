// The kiosk's TRAFFIC view (plugins/kiosk/web/views/traffic/model.js).
import test from 'node:test';
import assert from 'node:assert/strict';

import { counts, heard, nextWindow, toggleSource } from '../../src/oasis/plugins/kiosk/web/views/traffic/model.js';

const rows = new Map([
  ['adsb.a', { type: 'aircraft', via: 'adsb', heard_at: 990 }],
  ['aprs.b', { type: 'station', via: 'rf', heard_at: 995 }],
  ['aprs.c', { type: 'station', via: 'is', heard_at: 900 }],
  ['nwr.x', { type: 'alert', via: 'nwr', heard_at: 999 }],          // WEATHER's, not a station
  ['aprs.old', { type: 'station', via: 'rf', heard_at: 1000 - 90000 }],
]);

test('TRAFFIC: the stations of the last day, newest first, no alert', () => {
  assert.deepEqual(heard(rows, 1000, 10).map((r) => r.heard_at), [995, 990, 900]);
  assert.equal(heard(rows, 1000, 2).length, 2);
  assert.deepEqual(counts(rows, 1000), { all: 3, rf: 1, is: 1, adsb: 1 });
});

test('TRAFFIC filters: the window steps round, the chips narrow, all three is none', () => {
  assert.deepEqual([1440, 15, 30, 60, 0].map(nextWindow), [15, 30, 60, 0, 1440]);
  assert.deepEqual(toggleSource([], 'rf'), ['rf']);
  assert.deepEqual(toggleSource(['rf', 'is'], 'adsb'), []);
  assert.deepEqual(toggleSource(['rf'], 'rf'), []);
  assert.deepEqual(heard(rows, 1000, 10, 86400, ['rf']).map((r) => r.via), ['rf']);
  assert.equal(heard(rows, 1000, 10, 0).length, 4);                    // All: the old one too
});
