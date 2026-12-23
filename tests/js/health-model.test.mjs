// The System Health tile's face (layout/health-model.js): the dashboard's tile and the kiosk say the same.
import test from 'node:test';
import assert from 'node:assert/strict';

import { health } from '../../src/oasis/web/layout/health-model.js';
import { face } from '../../src/oasis/web/layout/battery-model.js';

const none = face(null);

test('before any report: no colour, nothing said', () => {
  assert.deepEqual([health(null, none).state, health(null, none).says, health(null, none).mark], [null, [], null]);
});

test('a clean report: Fully operational, green, no warnings counted', () => {
  const h = health({ mode: 'idle', warnings: [] }, none);
  assert.deepEqual([h.state, h.says, h.mark.key, h.mark.vars.n], ['up', [{ key: 'safety.ok' }], 'layout.health.mark', 0]);
});

test('a countdown: amber, the armed sentence with the seconds, CANCEL', () => {
  const h = health({ mode: 'armed', reason: 'cpu_pct', value: 99, seconds_left: 27 }, none, 20);
  assert.deepEqual([h.state, h.tone, h.cancel], ['warn', 'armed', true]);
  assert.deepEqual(h.says, [{ key: 'safety.armed', reason: 'cpu_pct', value: 99, n: 20 }]);
  assert.equal(health({ mode: 'armed', reason: 'battery', seconds_left: 50 }, none).says[0].key, 'safety.armed_poweroff');
});

test('tripped red; warnings amber; the battery LOW takes the word and its lamps the marker', () => {
  assert.equal(health({ mode: 'tripped', reason: 'temp_c', hard: true }, none).says[0].key, 'safety.tripped_hard');
  assert.equal(health({ mode: 'tripped', reason: 'temp_c' }, none).state, 'down');
  const w = health({ mode: 'idle', warnings: ['disk_pct'] }, none);
  assert.deepEqual([w.state, w.says], ['warn', [{ key: 'safety.warning', reason: 'disk_pct' }]]);
  const low = health({ mode: 'idle', warnings: [] }, face({ state: 'low', volts: 12.7, level: 0.36 }));
  assert.deepEqual([low.state, low.says[0].key, low.mark.key, low.mark.lamps],
    ['warn', 'layout.battery.low', 'layout.battery.volts', ['rd', 'a', 'gd']]);
});
