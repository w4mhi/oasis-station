// The battery on System Health (web/layout/battery-model.js, decided 2026-10-19):
// nothing without the feature; amber words for what is not a fault; LOW and
// CRITICAL take the tile's colour and big word; the lamps.
import test from 'node:test';
import assert from 'node:assert/strict';

const bm = await import('../../src/oasis/web/layout/battery-model.js');
const LFP = { name: 'LiFePO4', low: 12.8, critical: 12.4, floor: 12.0 };

test('no battery feature: System Health as it always was', () => {
  assert.deepEqual(bm.face({ state: 'none' }), { mark: null, word: null, card: null, line: null });
  assert.deepEqual(bm.face(null), { mark: null, word: null, card: null, line: null });
});

test('installed, not set up: SET UP BATTERY in amber, the colour kept', () => {
  const f = bm.face({ state: 'unset' });
  assert.equal(f.mark.key, 'layout.battery.set_up');
  assert.equal(f.mark.amber, true);
  assert.equal(f.card, null);
  assert.equal(f.word, null);
});

test('no signal: amber words and the three lamps dim, never one lit', () => {
  const f = bm.face({ state: 'no_signal' });
  assert.equal(f.mark.key, 'layout.battery.no_signal');
  assert.equal(f.mark.amber, true);
  assert.deepEqual(f.mark.lamps, ['rd', 'ad', 'gd']);
  assert.equal(f.card, null);
  assert.equal(bm.face({ state: 'no_signal', key_error: true }).mark.key, 'layout.battery.wrong_key');
});

test('good is green lamps and the volts; low and critical colour the tile and take its word', () => {
  const good = bm.face({ state: 'good', volts: 13.31, level: 0.94, battery: LFP });
  assert.equal(good.mark.vars.volts, '13.31');
  assert.deepEqual(good.mark.lamps, ['rd', 'ad', 'g']);
  assert.equal(good.card, null);
  const low = bm.face({ state: 'low', volts: 12.6, level: 0.43, battery: LFP });
  assert.equal(low.card, 'warn');
  assert.equal(low.word, 'layout.battery.low');
  const crit = bm.face({ state: 'critical', volts: 11.9, level: 0, battery: LFP });
  assert.equal(crit.card, 'down');
  assert.deepEqual(crit.mark.lamps, ['r', 'ad', 'gd']);
  assert.deepEqual(bm.lamps({ state: 'charging', level: 1 }), ['rd', 'ad', 'g']);   // charging is a good battery
});

test('the time on this battery, after the volts; none before a first reading', () => {
  const now = 1_800_000_000;
  const f = bm.face({ state: 'good', volts: 13.32, since: now - 200 * 60, battery: LFP }, now);
  assert.equal(f.mark.key, 'layout.battery.volts_time');
  assert.deepEqual(f.mark.time, { key: 'layout.battery.time_h', vars: { h: 3, m: 20 } });
  assert.equal(bm.face({ state: 'good', volts: 13.32, battery: LFP }, now).mark.key, 'layout.battery.volts');
  assert.deepEqual(bm.onBattery(now - 59, now), { key: 'layout.battery.time_min', vars: { m: 0 } });
  assert.deepEqual(bm.onBattery(now - (2 * 1440 + 185) * 60, now), { key: 'layout.battery.time_d', vars: { d: 2, h: 3 } });
  assert.equal(bm.onBattery(null), null);
});

test('temperature in the station units, and how long ago', () => {
  assert.equal(bm.temp(21.25, 'imperial'), '70 °F');
  assert.equal(bm.temp(21.25, 'metric'), '21.3 °C');
  assert.deepEqual(bm.ago(4.2), { key: 'layout.battery.ago_s', vars: { n: 4 } });
  assert.deepEqual(bm.ago(125), { key: 'layout.battery.ago_min', vars: { n: 2 } });
});
