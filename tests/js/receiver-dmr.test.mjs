// MONITOR's DMR card (plugins/receiver/web/panel/dmr-model.js, decided 2026-10-22).
// Made-up IDs and callsigns.
import test from 'node:test';
import assert from 'node:assert/strict';

const D = await import('../../src/oasis/plugins/receiver/web/panel/dmr-model.js');
const ANN = { slot: 1, tg: 91, src: 3100001, call: 'N0CALL', name: 'Ann', country: 'United States' };

test('the state: no decoder, listening, a voice, and an encrypted call or an emergency before it', () => {
  assert.equal(D.state(false, { 1: ANN }), 'off');
  assert.equal(D.state(true, { 1: null, 2: null }), 'listening');
  assert.equal(D.state(true, { 1: ANN, 2: null }), 'voice');
  assert.equal(D.state(true, { 1: ANN, 2: { ...ANN, slot: 2, encrypted: true } }), 'encrypted');
  assert.equal(D.state(true, { 1: { ...ANN, emergency: true }, 2: { ...ANN, encrypted: true } }), 'emergency');
});

test('who: the callsign from the ID file, else the radio ID alone', () => {
  assert.deepEqual(D.who(ANN), { call: 'N0CALL', src: 3100001, name: 'Ann', country: 'United States' });
  assert.deepEqual(D.who({ slot: 1, tg: 9, src: 2260001, call: null }), { call: null, src: 2260001, name: '', country: '' });
});

test('durations and the clock', () => {
  assert.equal(D.dur(12.4), '0:12');
  assert.equal(D.dur(75), '1:15');
  assert.equal(D.dur(null), '0:00');
  assert.match(D.clock(1_800_000_000), /^\d\d:\d\d:\d\d$/);
});

test('HEAR dims the slot not heard', () => {
  assert.equal(D.muted('both', 1), false);
  assert.equal(D.muted('1', 1), false);
  assert.equal(D.muted('1', 2), true);
});

test('the dial line has a call per busy slot, slot 1 first', () => {
  assert.deepEqual(D.dial({ 1: null, 2: { ...ANN, slot: 2, tg: 9 } }), [{ slot: 2, tg: 9, call: 'N0CALL', src: 3100001 }]);
  assert.deepEqual(D.dial({ 1: ANN, 2: { slot: 2, tg: 9, src: 2260001 } }).map((x) => x.slot), [1, 2]);
  assert.deepEqual(D.dial(null), []);
});

test('an idle slot names its last call', () => {
  const calls = [{ ...ANN, slot: 2 }, ANN, { ...ANN, src: 1 }];
  assert.equal(D.lastOn(calls, 1), calls[1]);
  assert.equal(D.lastOn(calls, 3), null);
});
