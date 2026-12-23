// The CPU tile's face (layout/cpu-model.js): the dashboard's tile and the kiosk say the same.
import test from 'node:test';
import assert from 'node:assert/strict';

import { cpuFace, powerLevel } from '../../src/oasis/web/layout/cpu-model.js';

const s = { cpu_pct: 32.3, cpu_cores: [34, 35, 27, 32], cpu_temp_c: 54, ram: { pct: 18.6 }, load: { avg1: 2.85 },
  throttle: { now_any: false, ever_any: false, now: {} } };

test('a calm Pi: green, each value ok, load per core, OK', () => {
  const f = cpuFace(s);
  assert.equal(f.state, 'up');
  assert.deepEqual([f.cpu.level, f.temp.level, f.ram.level], ['ok', 'ok', 'ok']);
  assert.equal(f.load, 2.85 / 4);
  assert.equal(f.loadavg, '2.85');
  assert.deepEqual(f.flag, { key: 'layout.cpu.power.ok_short', what: null, level: 'ok' });
});

test('the worst value colours the tile; the first out of range names the flag', () => {
  const f = cpuFace({ ...s, cpu_temp_c: 82, ram: { pct: 75 } });
  assert.equal(f.state, 'down');
  assert.deepEqual([f.temp.level, f.ram.level], ['hot', 'warn']);
  assert.deepEqual(f.flag, { key: 'layout.cpu.flag.hot', what: 'layout.cpu.what.temp', level: 'crit' });
});

test('the power line: undervoltage now is red, since boot amber', () => {
  assert.equal(powerLevel({ now_any: true, now: { under_voltage: true } }), 'crit');
  assert.equal(powerLevel({ now_any: false, ever_any: true, now: {} }), 'warn');
  assert.equal(powerLevel(null), '');
});
