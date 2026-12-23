/*
 * CALIBRATE's pure decisions (plugins/bench/web/panel/cal-model.js).
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { applyBody, calRows, CUSTOM, reference, refChoices, storedGain } from '../../src/oasis/plugins/bench/web/panel/cal-model.js';

const k = (key, vars) => (vars ? `${key}${JSON.stringify(vars)}` : key);
const REFS = [{ name: 'NWR WX1', hz: 162_550_000, bw_hz: 12000 }];

test('the references are the presets, then another frequency typed', () => {
  assert.deepEqual(refChoices(REFS, k), [{ label: 'NWR WX1 162.550', value: '162550000' }, { label: 'bench.cal.custom', value: CUSTOM }]);
  assert.deepEqual(refChoices([], k), [{ label: 'bench.cal.custom', value: CUSTOM }]);
});

test('a reference is a preset, or a typed frequency and width in range', () => {
  assert.deepEqual(reference('162550000', REFS, {}), { name: 'NWR WX1', hz: 162_550_000, bw_hz: 12000 });
  assert.deepEqual(reference(CUSTOM, REFS, { mhz: '145.8', khz: '1.5' }), { name: '', hz: 145_800_000, bw_hz: 1500 });
  assert.equal(reference(CUSTOM, REFS, { mhz: '', khz: '12' }), null);
  assert.equal(reference(CUSTOM, REFS, { mhz: '145.8', khz: '40' }), null);          // wider than 25 kHz
  assert.equal(reference(CUSTOM, REFS, { mhz: '7000', khz: '12' }), null);           // past 6 GHz
  assert.equal(reference('1', REFS, {}), null);
});

test('the readings, signed, once a measurement is in', () => {
  assert.deepEqual(calRows({ offset_hz: null }, k), []);
  const rows = calRows({ offset_hz: -487.5, error_ppm: -3.0, suggested_ppm: 3, current_ppm: 0, snr_db: 22.4 }, k);
  assert.deepEqual(rows.map((r) => r[1]), ['bench.cal.hz{"v":"-487.5"}', 'bench.cal.ppm{"v":"-3.00"}',
    'bench.cal.ppm{"v":"+3"}', 'bench.cal.ppm{"v":"0"}', 'bench.unit.db{"v":"22.4"}']);
});

test('APPLY keeps the gain as stored and writes the correction', () => {
  assert.equal(storedGain({ gain: '37.2' }), 37.2);
  assert.equal(storedGain({ gain: 'auto' }), 'auto');
  assert.equal(storedGain({}), 'auto');
  assert.deepEqual(applyBody('pluto', { gain: '45', ppm: 0 }, 3), { serial: 'pluto', gain: 45, ppm: 3 });
});
