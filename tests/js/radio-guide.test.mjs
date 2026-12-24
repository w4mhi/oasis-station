// The RT-950's checklist (plugins/ax25/web/radio-guide-model.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import { head, lines, older } from '../../src/oasis/plugins/ax25/web/radio-guide-model.js';

const C = { on: true, hz: 144390000, dbm: -63 };
const GOOD = { cable: true, mode: 'hybrid', version: '0.9.18', owner: 'aprs', hz: 144390000, sure: true, by_hand: false,
  dry: false, battery: 80, slots: { A: { on: true, hz: 462600000 }, B: { on: false, hz: 146520000 }, C }, heard: 1000 };
const by = (d, now = 1010) => Object.fromEntries(lines(d, now).map((l) => [l.id, l]));

test('everything OASIS can read turns green, and the rest is said to be unread', () => {
  const l = by(GOOD);
  for (const id of ['kiss', 'version', 'dry', 'slots', 'battery', 'heard']) assert.equal(l[id].tone, 'up', id);
  for (const id of ['callsign', 'region', 'low_power', 'power', 'squelch']) assert.equal(l[id].tone, '', id);
  assert.deepEqual(head(GOOD), { key: 'ax25.guide.aprs', tone: 'up', vars: { mhz: '144.390' } });
});

test('a slot on 2 m, Dry TX, a low battery and no packet lately are named', () => {
  const l = by({ ...GOOD, dry: true, battery: 9, slots: { ...GOOD.slots, A: { on: true, hz: 147080000 } } }, 5000);
  assert.equal(l.slots.tone, 'warn');
  assert.equal(l.slots.value, 'A 147.080');
  assert.equal(l.dry.tone, 'warn');
  assert.equal(l.battery.tone, 'warn');
  assert.equal(l.heard.tone, '');
});

test('in KISS mode nothing is claimed read, and KISS is the line to change', () => {
  const kiss = { cable: true, mode: 'kiss', kiss_seen: false };
  assert.equal(head(kiss).key, 'ax25.guide.kiss');
  assert.equal(head({ ...kiss, kiss_seen: true }).key, 'ax25.guide.kiss_sure');
  const l = by(kiss);
  assert.equal(l.kiss.tone, 'warn');
  assert.ok(['version', 'dry', 'slots', 'battery'].every((id) => l[id].tone === ''));
});

test('RETUNE is offered only when the frequency was changed by hand', () => {
  assert.equal(head({ ...GOOD, by_hand: true }).retune, true);
  assert.equal(head(GOOD).retune, undefined);
  assert.equal(head({ ...GOOD, owner: 'winlink' }).key, 'ax25.guide.winlink');
  assert.equal(head(null).tone, 'down');
  assert.equal(head({ cable: true, mode: 'old', version: '0.9.15' }).key, 'ax25.guide.old');
});

test('versions', () => {
  assert.equal(older('0.9.16'), true);
  assert.equal(older('v0.9.17'), false);
  assert.equal(older('1.0.0'), false);
  assert.equal(older(null), false);
});
