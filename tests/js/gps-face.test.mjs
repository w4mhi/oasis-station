// The GPS tile's face (layout/gps-face.js): the dashboard's tile and the kiosk say the same.
import test from 'node:test';
import assert from 'node:assert/strict';

import { face } from '../../src/oasis/web/layout/gps-face.js';

const fix = { gpsd: true, device: '/dev/ttySC0', fix: '3d', sats_used: 8, sats_seen: 22, hdop: 1.46, time_source: 'pps', receivers: 1, lat: 0, lon: 0 };

test('3D: green, the marker, DRAWS and PPS SYNC, a grid', () => {
  assert.deepEqual(face(fix, true, true), {
    state: 'up', badge: 'layout.gps.fix.3d', iface: 'layout.gps.iface.draws', sync: ['ok', 'layout.gps.sync.pps'], fixed: true,
    mark: { key: 'layout.gps.mark', vars: { used: 8, seen: 22, hdop: '1.5' } },
  });
});

test('2D amber, NO FIX red (no grid), gpsd silent red', () => {
  assert.equal(face({ ...fix, fix: '2d' }, true, true).state, 'warn');
  const none = face({ ...fix, fix: 'none' }, true, true);
  assert.deepEqual([none.state, none.badge, none.fixed], ['down', 'layout.gps.fix.none', false]);
  assert.deepEqual([face({ ...fix, gpsd: false }, true, true).state, face({ ...fix, gpsd: false }, true, true).badge], ['down', 'layout.gps.no_gpsd']);
});

test('not installed, no device: absent; NTP blue', () => {
  assert.deepEqual([face(fix, false, false).state, face(fix, false, false).badge], ['absent', 'state.not_installed']);
  assert.equal(face({ gpsd: true, receivers: 0 }, true, false).badge, 'state.no_device');
  assert.deepEqual(face({ ...fix, time_source: 'ntp' }, true, true).sync, ['net', 'layout.gps.sync.ntp']);
});
