// The kiosk's shared helpers (plugins/kiosk/web/core).
import test from 'node:test';
import assert from 'node:assert/strict';

import * as F from '../../src/oasis/plugins/kiosk/web/core/format.js';
import * as S from '../../src/oasis/plugins/kiosk/web/core/screen.js';

test('two digits and HH:MM', () => {
  assert.equal(F.two(7), '07');
  assert.equal(F.hhmm(new Date(2026, 0, 1, 9, 5)), '09:05');
});

test('a 10-LED meter: lit count, the peak outlined', () => {
  assert.deepEqual(F.leds(3, 5, 3).map((l) => [l.on, l.peak]),
    [[true, false], [true, false], [true, false], [false, true], [false, false]]);
  assert.equal(F.ledsHtml(F.leds(1, 2)), '<span class="leds"><i class="s"></i><i></i></span>');
});

test('Wi-Fi signal: one LED per 8 dB above -90, coloured by level (spec card 2)', () => {
  assert.deepEqual([-58, -71, -81, -95, -40].map(F.signalLeds), [4, 3, 2, 0, 5]);
  assert.deepEqual([-60, -67, -68, -75, -76].map(F.signalState), ['g', 'g', 'a', 'a', 'r']);
});

test('distance and compass between two points', () => {
  assert.equal(Math.round(F.distanceKm(0, 0, 0, 1)), 111);
  assert.equal(F.compass(F.bearing(0, 0, 1, 1)), 'NE');
  assert.equal(F.compass(359), 'N');
});

test('age in the largest whole unit', () => {
  assert.deepEqual(F.ago(12), { n: 12, unit: 's' });
  assert.deepEqual(F.ago(240), { n: 4, unit: 'min' });
  assert.deepEqual(F.ago(7300), { n: 2, unit: 'h' });
});

test('a value is old after three times its p99 gap (spec 4.3)', () => {
  assert.equal(S.isOld('gps.fix', 30), false);
  assert.equal(S.isOld('gps.fix', 32), true);
  assert.equal(S.isOld('aprs.flow', 91), true);
  assert.equal(S.isOld('nwr.alerts', 9999), false);
  // No battery set up: said once, never again; card 2 must not grey (.31, .28 2026-10-24).
  assert.equal(S.quiet('safety.battery', { state: 'none' }), true);
  assert.equal(S.quiet('safety.battery', { state: 'unset' }), true);
  assert.equal(S.quiet('safety.battery', { state: 'good', volts: 13.1 }), false);
  assert.equal(S.quiet('system.status', {}), false);
});

test('takeover: a running countdown, never idle or cooldown', () => {
  assert.equal(S.takeover({ mode: 'idle' }), null);
  assert.equal(S.takeover({ mode: 'cooldown', reason: 'temp' }), null);
  assert.deepEqual(S.takeover({ mode: 'armed', reason: 'battery', seconds_left: 42, hard: false }),
    { reason: 'battery', secondsLeft: 42, hard: false });
});
