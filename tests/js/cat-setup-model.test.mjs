// RADIO SETUP's rules (plugins/cat/web/panel/setup-model.js): finding a radio, its defaults, what blocks a SAVE.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as S from '../../src/oasis/plugins/cat/web/panel/setup-model.js';

const RIGS = [
  { rig: 3073, mfg: 'Icom', model: 'IC-7300', status: 'Stable' },
  { rig: 3085, mfg: 'Icom', model: 'IC-705', status: 'Stable' },
  { rig: 1022, mfg: 'Yaesu', model: 'FT-857', status: 'Stable' },
  { rig: 2035, mfg: 'Kenwood', model: 'TM-V71(A)', status: 'Stable' },
];

test('a radio is found by any word of its maker, model or Hamlib number, by maker then model', () => {
  assert.deepEqual(S.findRigs(RIGS, 'icom').map((r) => r.rig), [3085, 3073]);
  assert.deepEqual(S.findRigs(RIGS, '7300').map((r) => r.rig), [3073]);
  assert.deepEqual(S.findRigs(RIGS, 'yaesu 857').map((r) => r.rig), [1022]);
  assert.deepEqual(S.findRigs(RIGS, '2035').map((r) => r.rig), [2035]);
  assert.equal(S.findRigs(RIGS, '').length, 4);
  assert.equal(S.findRigs(Array.from({ length: 400 }, (_, i) => ({ rig: i, mfg: 'M', model: `X${i}` })), '').length, S.SHOWN);
});

test('a newly chosen radio takes Hamlib\'s serial settings and keeps a PTT that still applies', () => {
  const was = { rig: 0, baud: 9600, serial: '8N1', handshake: 'none', civ: '0x70', ptt: 'rts' };
  assert.deepEqual(S.forRig(was, 1022, { baud: 38400, serial: '8N2', handshake: 'none' }),
    { rig: 1022, baud: 38400, serial: '8N2', handshake: 'none', civ: '', ptt: 'rts' });
  // Hamlib silent on the model: the baud on screen stays.
  assert.equal(S.forRig(was, 99998, null).baud, 9600);
  // Back to no radio: CAT PTT cannot stay.
  assert.equal(S.forRig({ ...was, ptt: 'cat' }, 0, null).ptt, 'rts');
  assert.deepEqual(S.pttChoices(0), ['rts', 'dtr', 'vox']);
  assert.deepEqual(S.pttChoices(3073), ['cat', 'rts', 'dtr', 'vox']);
});

test('what blocks a SAVE is said, and an unchanged form is the saved one', () => {
  const ok = { rig: 3073, baud: 115200, serial: '8N1', handshake: 'none', civ: '', ptt: 'cat' };
  assert.equal(S.problem(ok), null);
  assert.equal(S.problem({ ...ok, ptt: 'rts', handshake: 'hardware' }), 'cat.setup.rts_handshake');
  assert.equal(S.problem({ ...ok, civ: '94' }), 'cat.setup.civ_bad');
  assert.equal(S.problem({ ...ok, civ: '0x94' }), null);
  assert.equal(S.problem({ ...ok, rig: 0 }), 'cat.setup.cat_needs_rig');
  assert.ok(S.same(ok, { ...ok }) && !S.same(ok, { ...ok, baud: 19200 }));
  assert.equal(S.rigName(RIGS[0]), 'Icom IC-7300');
});

test('the plugged-in ports come first, and the drawer opens on one', () => {
  const ports = [
    { device: 'digirig-old', present: false, connected: false },
    { device: 'digirig-new', present: true, connected: false },
    { device: 'IC-705', present: true, connected: true },
  ];
  assert.deepEqual(S.orderPorts(ports).map((p) => p.device), ['IC-705', 'digirig-new', 'digirig-old']);
  assert.equal(S.pickPort(S.orderPorts(ports), null, null), 'IC-705');
  assert.equal(S.pickPort([ports[0], ports[1]], null, null), 'digirig-new');      // never the unplugged one first
  assert.equal(S.pickPort(ports, 'digirig-old', 'IC-705'), 'digirig-old');       // RADIO's chosen radio wins
  assert.equal(S.pickPort(ports, 'gone', 'digirig-new'), 'digirig-new');         // then the one already shown
  assert.equal(S.pickPort([], null, null), null);
});

test('CONNECT, TEST and SAVE each do one job', () => {
  const ft = { rig: 1022, baud: 38400, serial: '8N2', handshake: 'none', civ: '', ptt: 'rts' };
  const none = { rig: 0, baud: 9600, serial: '8N1', handshake: 'none', civ: '', ptt: 'rts' };
  // Nothing set up: no radio chosen, nothing to do.
  let b = S.buttons({ form: none, saved: none, connected: false, passed: null });
  assert.deepEqual([b.connect.enabled, b.test, b.save], [false, false, false]);
  // A radio chosen: CONNECT and TEST, no SAVE before a TEST answers.
  b = S.buttons({ form: ft, saved: none, connected: false, passed: null });
  assert.deepEqual([b.connect.label, b.connect.enabled, b.test, b.save], ['connect', true, true, false]);
  // Connected and tested with these settings: SAVE; CONNECT has nothing left to do.
  b = S.buttons({ form: ft, saved: ft, connected: true, passed: ft });
  assert.deepEqual([b.connect.label, b.connect.enabled, b.test, b.save], ['connect', false, true, true]);
  // A field changed while connected: APPLY restarts CAT; SAVE waits for a new TEST.
  b = S.buttons({ form: { ...ft, baud: 9600 }, saved: ft, connected: true, passed: ft });
  assert.deepEqual([b.connect.label, b.connect.enabled, b.save], ['apply', true, false]);
  // Disconnected, the port still holding the radio: CONNECT puts it back on.
  b = S.buttons({ form: ft, saved: ft, connected: false, passed: null });
  assert.deepEqual([b.connect.label, b.connect.enabled], ['connect', true]);
  // A setting that cannot work blocks all three.
  b = S.buttons({ form: { ...ft, ptt: 'rts', handshake: 'hardware' }, saved: ft, connected: false, passed: null });
  assert.deepEqual([b.connect.enabled, b.test, b.save], [false, false, false]);
});

test('a KISS radio\'s cable: no button of RADIO SETUP touches it', () => {
  const f = { rig: 1022, baud: 9600, serial: '8N1', handshake: 'none', civ: '', ptt: 'cat' };
  const b = S.buttons({ form: f, saved: null, connected: false, passed: f, kiss: true });
  assert.deepStrictEqual([b.connect.enabled, b.test, b.save], [false, false, false]);
});
