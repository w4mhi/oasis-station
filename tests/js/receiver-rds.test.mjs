// MONITOR's RDS line (plugins/receiver/web/panel/rds-model.js, decided 2026-10-19):
// the FM broadcast band only, one state while nothing is decoded, the alerts.
import test from 'node:test';
import assert from 'node:assert/strict';

const R = await import('../../src/oasis/plugins/receiver/web/panel/rds-model.js');
const STATION = { state: 'decoding', ps: 'KXXX', rt: 'Another Artist - Night Drive', pty: 6 };

test('outside the FM band there is no line; inside it, RDS WHEN AVAILABLE until something is decoded', () => {
  assert.equal(R.line({ hz: 146_520_000, mode: 'NFM', rds: null }).kind, 'none');
  assert.equal(R.line({ hz: 102_500_000, mode: 'WFM', rds: { state: 'none' } }).kind, 'wait');
  assert.equal(R.line({ hz: 102_500_000, mode: 'NFM', rds: STATION }).kind, 'wait');      // RDS rides on WFM
});

test('a station: its programme type and its RadioText; the name and RT+ are the tooltip\'s', () => {
  assert.deepEqual(R.line({ hz: 102_500_000, mode: 'WFM', rds: STATION }), { kind: 'rds', pty: 6, text: STATION.rt });
  const plus = { ...STATION, artist: 'Another Artist', title: 'Night Drive' };
  assert.equal(R.line({ hz: 102_500_000, mode: 'WFM', rds: plus }).text, STATION.rt);
  assert.equal(R.line({ hz: 102_500_000, mode: 'WFM', rds: { ...STATION, pty: 0 } }).pty, null);    // "none"
});

test('PTY 31 is an alert, its RadioText the message; 9A alone is not', () => {
  assert.equal(R.line({ hz: 102_500_000, mode: 'WFM', rds: { ...STATION, ews: true } }).kind, 'rds');
  assert.deepEqual(R.line({ hz: 102_500_000, mode: 'WFM', rds: { ...STATION, pty: 31 } }), { kind: 'alert', mhz: '102.5', text: STATION.rt });
  assert.equal(R.line({ hz: 102_700_000, mode: 'WFM', rds: { ...STATION, pty: 31, from_hz: 102_500_000 } }).mhz, '102.5');   // a neighbour's alarm
  assert.equal(R.mhz(87_550_000), '87.55');
});

test('an NWR channel shows the newest alert in force, else nothing', () => {
  assert.equal(R.line({ hz: 162_550_000, mode: 'NFM', rds: null, nwrAlert: null }).kind, 'none');
  assert.equal(R.line({ hz: 162_550_000, mode: 'NFM', nwrAlert: { event: 'Tornado Warning' } }).kind, 'nwr');
  const now = 1000;
  const recs = [{ event: 'TOR', issued: 10, expires: 2000 }, { event: 'SVR', issued: 20, expires: 500 },
    { event: 'RWT', issued: 30, expires: 2000, informational: true }];
  assert.equal(R.nwrInForce(recs, now).event, 'TOR');                    // expired and test messages left out
});

test('the programme types are North America\'s in the US, Europe\'s elsewhere', () => {
  assert.equal(R.ptyTable('US'), 'rbds');
  assert.equal(R.ptyTable('RO'), 'rds');
});
