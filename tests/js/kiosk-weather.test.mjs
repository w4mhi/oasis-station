// The kiosk's WEATHER view (plugins/kiosk/web/views/weather/model.js).
import test from 'node:test';
import assert from 'node:assert/strict';

import { CHANNELS, ends, levels, ordered } from '../../src/oasis/plugins/kiosk/web/views/weather/model.js';

test('the channels WX1 to WX7, 162.550 the first', () => {
  assert.deepEqual(CHANNELS.map((c) => c[1]), ['WX1', 'WX2', 'WX3', 'WX4', 'WX5', 'WX6', 'WX7']);
  assert.equal(CHANNELS[0][0], 162550000);
});

test('alerts: in force first, then the newest heard; a suspect clock holds six hours', () => {
  const a = { id: 'a', heard_at: 100, expires: 200 };
  const b = { id: 'b', heard_at: 300, expires: 250 };
  const c = { id: 'c', heard_at: 50, expires: 9999 };
  assert.deepEqual(ordered([a, b, c], 260).map((x) => x.id), ['c', 'b', 'a']);
  assert.equal(ends({ heard_at: 10, clock_suspect: true, expires: 20 }), 10 + 6 * 3600);
});

test('a channel\'s bar: its level over the band\'s median, full at 20 dB', () => {
  const lv = levels({ 162550000: -40, 162400000: -60, 162475000: -60, 162425000: -70 });
  assert.equal(lv[162550000], 1);
  assert.equal(lv[162400000], 0);
  assert.equal(lv[162500000], null);
  assert.equal(levels(null)[162550000], null);
});
