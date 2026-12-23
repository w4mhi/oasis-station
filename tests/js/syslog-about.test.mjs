// SYSLOG's column: what an event is about, the ONLY filter, the station's list.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { about, awaited, concerns, counts, notRunning, only } from '../../src/oasis/web/panels/syslog/about.js';

const rows = [
  { key: 'nwr', id: 'nwr', owner: 'nothing', feeder: { device: 'sdr3', port: 'rx' } },
  { key: 'radio', id: 'radio', owner: 'nothing', feeder: { device: 'sdr3', port: 'rx' } },
  { key: 'adsb', id: 'adsb', owner: 'running', feeder: { device: 'sdr1', port: 'rx' } },
  { key: 'receiver', id: 'receiver', owner: 'operator' },
  { key: 'keep:aprs', id: 'aprs', base: true, owner: 'service' },
  { key: 'core:state', id: 'oasis-state', core: true, owner: 'running' },
];
const ev = (topic, data) => ({ topic, data });

test('a service event is about its own row; a plugin kept running is keep:<id>', () => {
  assert.deepEqual(about(ev('service.stop', { service: 'nwr', base: false }), rows), { kind: 'service', keys: ['nwr'], device: 'sdr3' });
  assert.deepEqual(about(ev('service.failed', { service: 'aprs', base: true }), rows).keys, ['keep:aprs']);
  assert.deepEqual(about(ev('hardware.intent', { service: 'receiver', running: false }), rows).keys, ['receiver']);
});

test('a device event is about every service it feeds, the device kept for the filter', () => {
  assert.deepEqual(about(ev('hardware.absent', { device: 'sdr3', feeds: ['nwr', 'radio'] }), rows),
    { kind: 'service', keys: ['nwr', 'radio'], device: 'sdr3' });
  assert.deepEqual(about(ev('hardware.present', { device: 'spare' }), rows), { kind: 'station' });
});

test('the disk, then everything else is the station', () => {
  assert.deepEqual(about(ev('safety.warning', { reason: 'disk_pct', value: 91 }), rows), { kind: 'disk' });
  assert.deepEqual(about(ev('safety.warning', { reason: 'temp_c' }), rows), { kind: 'station' });
  assert.deepEqual(about(ev('state.reboot', {}), rows), { kind: 'station' });
  assert.deepEqual(about(ev('service.stop', { service: 'gone' }), rows), { kind: 'station' });
});

test('ONLY: the service\'s own events and its device\'s', () => {
  const f = only(rows[0]);
  assert.deepEqual(f, { key: 'nwr', id: 'nwr', device: 'sdr3' });
  assert.ok(concerns(ev('service.start', { service: 'nwr' }), f));
  assert.ok(concerns(ev('hardware.absent', { device: 'sdr3', feeds: ['nwr'] }), f));
  assert.ok(concerns(ev('hardware.assigned', { service: 'nwr', device: 'sdr3' }), f));
  assert.ok(!concerns(ev('service.start', { service: 'adsb' }), f));
  assert.ok(!concerns(ev('state.reboot', {}), f));
  assert.ok(!concerns(ev('service.start', { service: 'aprs' }), only(rows[3])));
});

test('the station: faults first, nothing running left out; the counts as DIAG\'s bar', () => {
  assert.deepEqual(notRunning(rows).map((r) => r.key), ['keep:aprs', 'receiver', 'nwr', 'radio']);
  assert.deepEqual(counts(rows), { service: 1, system: 0, operator: 1, running: 2, nothing: 2 });
});

test('the device a row waits for: its feeder, an automatic service\'s device that is away, or none', () => {
  // .120, 2026-11-15: gpsd with its GPS unplugged (feeder null, feeders) took SYSLOG down.
  assert.equal(awaited({ feeder: { device: 'pluto', port: 'rx' } }), 'pluto');
  assert.equal(awaited({ feeder: null, feeders: [{ device: 'gps-usb-1-1', port: 'nmea', present: false }] }), 'gps-usb-1-1');
  assert.equal(awaited({ feeder: null, feeders: [{ device: 'a', present: true }, { device: 'b', present: false }] }), 'b');
  assert.equal(awaited({ feeder: null, feeders: [] }), null);
  assert.equal(awaited({ feeder: null }), null);
});
