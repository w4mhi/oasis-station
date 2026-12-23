// The masthead's LED meters and CORE's count (layout/leds.js, layout/core-model.js).
import test from 'node:test';
import assert from 'node:assert/strict';

import { classes, lit, peakHold } from '../../src/oasis/web/layout/leds.js';
import { coreCount } from '../../src/oasis/web/layout/core-model.js';

test('a level lights its share of ten segments; none lights nothing', () => {
  assert.equal(lit(null), 0);
  assert.equal(lit(0), 0);
  assert.equal(lit(0.36), 4);
  assert.equal(lit(1.4), 10);
  assert.equal(lit(-1), 0);
});

test('lit in the tile colour, the peak outlined above them', () => {
  assert.deepEqual(classes(0.3, { tone: 's', peak: 0.4 }), ['s', 's', 's', 'pk', '', '', '', '', '', '']);
  assert.deepEqual(classes(0.4, { tone: 's', peak: 0.4 }), ['s', 's', 's', 's', '', '', '', '', '', '']);   // the peak is lit
  assert.deepEqual(classes(null, { peak: 0.2 }), ['', 'pk', '', '', '', '', '', '', '', '']);
});

test('the CPU load by band: green, amber from 70 %, red from 90 %', () => {
  assert.deepEqual(classes(0.95, { warnAt: 7, hotAt: 9 }), ['g', 'g', 'g', 'g', 'g', 'g', 'g', 'a', 'a', 'r']);
  assert.deepEqual(classes(0.5, { warnAt: 7, hotAt: 9 }).filter(Boolean), ['g', 'g', 'g', 'g', 'g']);
});

test('the peak holds a minute, then follows the level down', () => {
  const peak = peakHold(60000);
  assert.equal(peak(0.8, 0), 0.8);
  assert.equal(peak(0.2, 30000), 0.8);
  assert.equal(peak(0.3, 61000), 0.3);
  assert.equal(peak(null, 200000), null);
});

test('CORE counts its live rows: not installed and stopped by the operator do not count', () => {
  assert.deepEqual(coreCount({ a: { state: 'ACTIVE' }, b: { state: 'ACTIVE' }, c: { state: 'NOT INSTALLED' }, d: { state: 'OFF' } }),
    { n: 2, of: 2 });
  assert.deepEqual(coreCount({ a: { state: 'ACTIVE' }, b: { state: 'STOPPED' } }), { n: 1, of: 2 });
});

test('the CPU line names the first reading out of range: CPU, then TEMP, RAM, POWER', async () => {
  const { cpuFlag } = await import('../../src/oasis/web/layout/cpu-model.js');
  const s = { cpu_pct: 20, cpu_temp_c: 50, ram: { pct: 30 } };
  assert.deepEqual(cpuFlag(s, 'ok'), { what: null, level: 'ok' });
  assert.deepEqual(cpuFlag(s, 'warn'), { what: 'power', level: 'warn' });
  assert.deepEqual(cpuFlag({ ...s, ram: { pct: 75 } }, 'crit'), { what: 'ram', level: 'warn' });   // RAM before POWER
  assert.deepEqual(cpuFlag({ ...s, cpu_temp_c: 82, ram: { pct: 95 } }, 'ok'), { what: 'temp', level: 'crit' });
  assert.deepEqual(cpuFlag({ ...s, cpu_pct: 75, cpu_temp_c: 82 }, 'ok'), { what: 'cpu', level: 'warn' });   // CPU first
  assert.equal(cpuFlag({}, ''), null);
});
