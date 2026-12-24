// STATION's model: lanes hold every supported kind, a board opens into its
// parts' ports, and a connection names everything it would displace.

import test from 'node:test';
import assert from 'node:assert';

const { automaticOnly, lanes, routesOf, routeFor, displaced, pathClass, settingsLine, wires, BENCH_SET } = await import('../../src/oasis/web/panels/station/model.js');

const CAT = {
  kinds: {
    'rtl-sdr': { family: 'sdr', ports: [{ id: 'rx', routes: [{ service: 'adsb' }, { service: 'feed' }] }] },
    pluto: { family: 'sdr', ports: [{ id: 'rx', routes: [{ service: 'feed' }] }] },
    draws: { family: 'board', parts: ['draws-audio', 'gps-draws'] },
    'draws-audio': { family: 'tnc', part_of: 'draws', ports: [
      { id: 'left', routes: [{ service: 'aprs' }, { service: 'winlink' }, { service: 'winlink-gw' }, { service: ['winlink', 'winlink-gw'] }] },
      { id: 'right', routes: [{ service: 'aprs' }] }] },
    'gps-draws': { family: 'gps', part_of: 'draws', ports: [{ id: 'nmea', routes: [{ service: 'gpsd' }] }] },
    'gps-usb': { family: 'gps', ports: [{ id: 'nmea', routes: [{ service: 'gpsd' }] }] },
  },
};
const ROWS = [
  { id: 'rtl-1', kind: 'rtl-sdr', assignments: { rx: ['feed'] } },
  { id: 'rtl-2', kind: 'rtl-sdr', assignments: {} },
  { id: 'draws', kind: 'draws', assignments: {} },
  { id: 'draws-audio', kind: 'draws-audio', parent: 'draws', assignments: {} },
  { id: 'gps-draws', kind: 'gps-draws', parent: 'draws', assignments: {} },
];
const SERVICES = [
  { id: 'feed', feeder: { device: 'rtl-1', port: 'rx' }, excludes: ['aprs'] },
  { id: 'aprs', feeder: { device: 'rtl-1', port: 'rx' }, via: 'feed', excludes: ['feed'], connect_inside: true },
];

test('every kind has a line; two dongles two lines; a kind not fitted one dim line', () => {
  const out = lanes(CAT, ROWS, false);
  assert.deepStrictEqual(out.map((l) => l.lane), ['sdr', 'tnc', 'gps']);
  assert.deepStrictEqual(out[0].lines.map((l) => (l.row ? l.row.id : `ghost:${l.kind}`)), ['rtl-1', 'rtl-2', 'ghost:pluto']);
  assert.deepStrictEqual(out[2].lines.map((l) => (l.row ? l.row.id : `ghost:${l.kind}`)), ['ghost:gps-usb']);
  assert.deepStrictEqual(lanes(CAT, ROWS, true).map((l) => l.lines.length), [2, 1]);
});

test('the board opens into its parts ports, in the radio interfaces lane', () => {
  const board = lanes(CAT, ROWS, false)[1].lines[0];
  assert.deepStrictEqual(board.ports.map((p) => `${p.device}:${p.port}`), ['draws-audio:left', 'draws-audio:right', 'gps-draws:nmea']);
  assert.strictEqual(board.ports[2].single, true);
});

test('Winlink and the gateway connect alone, or share a radio when one joins the other', () => {
  assert.deepStrictEqual(routesOf(CAT, 'draws-audio', 'left').slice(1), [['winlink'], ['winlink-gw'], ['winlink', 'winlink-gw']]);
  assert.deepStrictEqual(routeFor(CAT, 'draws-audio', 'left', null, 'winlink-gw'), ['winlink-gw']);
  assert.deepStrictEqual(routeFor(CAT, 'draws-audio', 'left', ['winlink'], 'winlink-gw'), ['winlink', 'winlink-gw']);
  assert.deepStrictEqual(routeFor(CAT, 'draws-audio', 'left', ['aprs'], 'winlink'), ['winlink']);
  // Joining keeps what the port carried: nothing is lost.
  assert.deepStrictEqual(displaced(ROWS.concat([{ id: 'x', kind: 'draws-audio', assignments: { left: ['winlink'] } }]),
    [], 'x', 'left', ['winlink', 'winlink-gw']), []);
});

test('connecting APRS names the feed it stops; moving a service names where it was', () => {
  assert.deepStrictEqual(displaced(ROWS, SERVICES, 'draws-audio', 'left', ['aprs']),
    [{ what: 'excluded', service: 'feed', from: { device: 'rtl-1', port: 'rx' } }]);
  assert.deepStrictEqual(displaced(ROWS, SERVICES, 'rtl-2', 'rx', ['feed']),
    [{ what: 'moves', service: 'feed', from: { device: 'rtl-1', port: 'rx' } }]);
  assert.deepStrictEqual(displaced(ROWS, SERVICES, 'rtl-1', 'rx', ['adsb']), [{ what: 'loses', service: 'feed' }]);
});

test('a running path is green, or blue when finished inside the service', () => {
  assert.strictEqual(pathClass({ state: 'active' }), 'active');
  assert.strictEqual(pathClass({ state: 'active', connect_inside: true, feeder: { device: 'd' } }), 'inside');
  assert.strictEqual(pathClass({ state: 'waiting' }), 'paused');           // WAITING FOR CAT: amber like PAUSED
  assert.strictEqual(pathClass({ state: 'silent' }), 'paused');            // running, its stream carries nothing: amber
  assert.strictEqual(pathClass({ state: 'active', connect_inside: true, feeder: { device: 'd' }, via: 'feed' }), 'active');
  assert.strictEqual(pathClass({ state: 'no_device' }), 'gone');
  assert.strictEqual(pathClass({ state: 'stopped', running: false }), 'off');      // the operator's STOP: no error
  assert.strictEqual(pathClass({ state: 'stopped', running: true }), 'stopped');   // stopped against the wish: red
  assert.strictEqual(pathClass(undefined), 'idle');
});

test('an RTL-SDR reads its settings in one line, set in BENCH', () => {
  const k = (key, v) => (v ? `${key}${JSON.stringify(v)}` : key);
  assert.equal(settingsLine({ gain: '32.8', ppm: -2, fir: '3', vol: 0.5 }, k),
    'station.view.sdr.line{"gain":"station.view.sdr.db{\\"v\\":\\"32.8\\"}","ppm":-2,"fir":"3","vol":"0.50"}');
  assert.match(settingsLine({ gain: 'auto', ppm: 0, fir: 'off', vol: 1 }, k), /"gain":"station.view.param.auto".*"fir":"station.view.param.off","vol":"1.00"/);
  assert.deepEqual(BENCH_SET, ['rtl-sdr']);                 // Pluto, GPS and digirig keep their STATION editors
});

test('a port with no routes yet is not an automatic one (the IC-705 before its services)', () => {
  const auto = (route) => route.every((id) => id === 'gpsd');
  assert.strictEqual(automaticOnly([], auto), false);
  assert.strictEqual(automaticOnly([['gpsd']], auto), true);
  assert.strictEqual(automaticOnly([['gpsd'], ['aprs']], auto), false);
});

test('RENAME: a kind whose installed plugin can, a serial by its socket, the sockets that share one', async () => {
  const M = await import('../../src/oasis/web/panels/station/model.js');
  const cat = { kinds: { 'rtl-sdr': { rename: true, plugin: 'rtl_sdr' }, pluto: { plugin: 'pluto' } } };
  assert.strictEqual(M.renamer(cat, 'rtl-sdr', new Set(['rtl_sdr'])), 'rtl_sdr');
  assert.strictEqual(M.renamer(cat, 'rtl-sdr', new Set()), null);
  assert.strictEqual(M.renamer(cat, 'pluto', new Set(['pluto'])), null);
  const ports = [{ port: '1-1.2', serial: '00000001', twins: 1 }, { port: '1-1.3', serial: '00000001', twins: 1 },
    { port: '1-1.4', serial: 'ADSB1090', twins: 0 }];
  assert.strictEqual(M.portOf(ports, 'ADSB1090'), '1-1.4');
  assert.strictEqual(M.portOf(ports, '00000001'), null);
  assert.deepStrictEqual(M.twins(ports), [{ serial: '00000001', ports: ['1-1.2', '1-1.3'] }]);
  assert.ok(M.SERIAL.test('ADSB1090') && !M.SERIAL.test('a b') && !M.SERIAL.test('X'.repeat(17)));
});

test('DETECTED leaves out an absent device; ALL draws it', () => {
  const rows = [...ROWS, { id: 'rtl-3', kind: 'rtl-sdr', present: false, assignments: {} }];
  assert.deepStrictEqual(lanes(CAT, rows, true)[0].lines.map((l) => l.row.id), ['rtl-1', 'rtl-2']);
  assert.ok(lanes(CAT, rows, false)[0].lines.some((l) => l.row && l.row.id === 'rtl-3'));
});

test('a CAT port waits on RADIO until its radio is set up, then offers its routes', async () => {
  const { waitsOn } = await import('../../src/oasis/web/panels/station/model.js');
  const cat = { kinds: {
    digirig: { params: { rig: { type: 'int', default: 0, editor: 'radio' }, rx_gain: { type: 'int', default: 0 } },
      ports: [{ id: 'cat', requires: 'rig' }, { id: 'audio', with: 'cat' }] },
    'ic-705': { params: { rig: { type: 'int', default: 3085, editor: 'radio' } }, ports: [{ id: 'cat' }] },
  } };
  assert.equal(waitsOn(cat, 'digirig', 'cat', {}), 'radio');
  assert.equal(waitsOn(cat, 'digirig', 'cat', { rig: 0 }), 'radio');
  assert.equal(waitsOn(cat, 'digirig', 'cat', { rig: 1022 }), null);
  assert.equal(waitsOn(cat, 'digirig', 'audio', {}), null);                 // its audio needs no radio
  assert.equal(waitsOn(cat, 'ic-705', 'cat', {}), null);                    // its own radio: nothing to wait on
  assert.equal(waitsOn(cat, 'nope', 'cat', {}), null);
});

test('a serial cable is one wire: connecting its KISS end names the CAT it stops, and the other way round', () => {
  const cat = { kinds: { 'usb-serial': { ports: [{ id: 'cat' }, { id: 'kiss', shares: 'cat' }] } } };
  const cable = (assignments) => [{ id: 'c', kind: 'usb-serial', assignments }];
  assert.deepStrictEqual(displaced(cable({ cat: ['cat'] }), [], 'c', 'kiss', ['winlink'], cat), [{ what: 'loses', service: 'cat' }]);
  assert.deepStrictEqual(displaced(cable({ kiss: ['winlink'] }), [], 'c', 'cat', ['cat'], cat), [{ what: 'loses', service: 'winlink' }]);
  assert.deepStrictEqual(displaced(cable({}), [], 'c', 'kiss', ['winlink'], cat), []);
});

test('co-tenants share a wire; a service with a link of its own has its own', () => {
  const cat = { kinds: { cable: { chain: { links: { 'aprs-kiss': ['link'] } } }, 'draws-audio': {} } };
  assert.deepEqual(wires(cat, 'draws-audio', ['winlink', 'winlink-gw']), [['winlink', 'winlink-gw']]);
  assert.deepEqual(wires(cat, 'cable', ['winlink', 'aprs-kiss']), [['winlink'], ['aprs-kiss']]);
  assert.deepEqual(wires(cat, 'cable', ['aprs-kiss']), [['aprs-kiss']]);
});
