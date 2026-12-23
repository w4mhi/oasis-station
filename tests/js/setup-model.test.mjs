// Setup's decisions (web/panels/setup/setup-model.js): what the switches change, the
// word each row shows, the group counts and the rail's hardware.
import test from 'node:test';
import assert from 'node:assert';

import { action, blockedBy, canRun, changes, flatten, groupCounts, hardwareRows, outcome, rowState, updatable, updateNames } from '../../src/oasis/web/panels/setup/setup-model.js';

const row = (id, extra = {}) => ({ id, group: 'services', available: true, installed: false, pulled: false, missing: [], ...extra });
const PLAN = { install: [{ id: 'nwr' }], remove: [{ id: 'adsb' }], choose: [], refused: [] };

test('an option follows its feature, in its group', () => {
  const rows = flatten([{ ...row('aprs', { group: 'services' }), options: [row('aprs.feed', { group: undefined })] }]);
  assert.deepStrictEqual(rows.map((r) => [r.id, r.group, r.parent]), [['aprs', 'services', undefined], ['aprs.feed', 'services', 'aprs']]);
});

test('only a switch moved away from the fact is a change', () => {
  const rows = [row('nwr'), row('adsb', { installed: true }), row('kiosk')];
  const want = new Map([['nwr', true], ['adsb', false], ['kiosk', false]]);
  assert.deepStrictEqual(changes(rows, want), { install: ['nwr'], remove: ['adsb'] });
});

test('each row reads one state, the running job first', () => {
  const st = { plan: PLAN, failed: new Set(['bench']) };
  assert.deepStrictEqual(rowState(row('nwr'), { ...st, now: { feature: 'nwr', action: 'install' } }), ['running', 'setup.state.installing']);
  assert.deepStrictEqual(rowState(row('nwr'), st), ['add', 'setup.state.to_install']);
  assert.deepStrictEqual(rowState(row('adsb', { installed: true }), st), ['drop', 'setup.state.to_remove']);
  assert.deepStrictEqual(rowState(row('bench'), st), ['failed', 'setup.state.failed']);
  assert.deepStrictEqual(rowState(row('rmsgw', { installed: true, missing: ['x'] }), st), ['attention', 'setup.state.needs_setup']);
  assert.deepStrictEqual(rowState(row('ax25', { installed: true, pulled: true }), st), ['pulled', 'setup.state.installed']);
  assert.deepStrictEqual(rowState(row('drapi', { available: false }), st), ['unavailable', 'setup.state.unavailable']);
  assert.deepStrictEqual(rowState(row('kiosk'), st), ['available', 'setup.state.not_installed']);
});

test('a row offers INSTALL or REMOVE, CANCEL for what the operator queued, nothing for what follows others', () => {
  const want = new Map([['nwr', true], ['adsb', false]]);
  const st = { want, plan: { install: [{ id: 'nwr' }, { id: 'bus' }], remove: [{ id: 'adsb' }, { id: 'traffic' }] } };
  assert.strictEqual(action(row('nwr'), st), 'cancel');
  assert.strictEqual(action(row('adsb', { installed: true }), st), 'cancel');
  assert.strictEqual(action(row('bus'), st), null);                                          // pulled into the queue
  assert.strictEqual(action(row('traffic', { installed: true, pulled: true }), st), null);   // follows others
  assert.strictEqual(action(row('gps', { installed: true }), st), 'remove');
  assert.strictEqual(action(row('kiosk'), st), 'install');
  assert.strictEqual(action(row('drapi', { available: false }), st), null);
  assert.strictEqual(action(row('rtc', { future: true, available: false }), st), null);
  assert.strictEqual(action(row('kiosk'), { ...st, running: { jobs: [], i: 0 } }), null);
});

test('a group counts what is installed and flags what needs setup', () => {
  const rows = [row('a', { installed: true }), row('b'), row('c', { installed: true, missing: ['x'] }), row('d', { group: 'shared' })];
  assert.deepStrictEqual(groupCounts(rows, 'services'), { on: 2, total: 3, attention: true });
});

test('hardware: detected is green, detected without its feature is an offer, the rest is known', () => {
  const kinds = [{ kind: 'rtl-sdr', feature: 'rtl_sdr', feature_installed: true },
                 { kind: 'pluto', feature: 'pluto', feature_installed: false },
                 { kind: 'digirig', feature: null, feature_installed: true }];
  const devices = [{ kind: 'rtl-sdr', present: true, label: null }, { kind: 'rtl-sdr', present: true, label: 'Attic' },
                   { kind: 'pluto', present: true }, { kind: 'digirig', present: false }];
  assert.deepStrictEqual(hardwareRows(kinds, devices).map((h) => [h.kind, h.state, h.count, h.labels]),
                         [['rtl-sdr', 'seen', 2, ['Attic']], ['pluto', 'offer', 1, []], ['digirig', 'known', 0, []]]);
  assert.deepStrictEqual(hardwareRows(kinds, null).map((h) => h.state), ['known', 'known', 'known']);
});

test('a service unlocks when any of its hardware is here, and is ready once its feature is installed', () => {
  const kinds = [{ kind: 'rtl-sdr', title: 'RTL-SDR', feature_installed: true },
                 { kind: 'pluto', title: 'PlutoSDR', feature_installed: false },
                 { kind: 'draws', title: 'DRAWS', feature_installed: true }];
  const services = [{ id: 'adsb', kinds: ['rtl-sdr'], installed: true },
                    { id: 'nwr', kinds: ['rtl-sdr', 'pluto'], installed: false },
                    { id: 'aprs', kinds: ['draws'], installed: true }];
  const c = canRun(services, kinds, [{ kind: 'pluto', present: true }]);
  assert.deepStrictEqual(c.rows.map((r) => [r.id, r.state]), [['adsb', 'locked'], ['nwr', 'unlocked'], ['aprs', 'locked']]);
  assert.deepStrictEqual([c.seen, c.kinds, c.running], [1, 3, 1]);
  const all = canRun(services, kinds, [{ kind: 'rtl-sdr', present: true }, { kind: 'draws', present: true }]);
  assert.deepStrictEqual(all.rows.map((r) => r.state), ['ready', 'unlocked', 'ready']);
});

test('planned hardware reads FUTURE RELEASE and is not counted in its group', () => {
  assert.deepStrictEqual(rowState(row('rtc_witty_pi', { future: true, available: false })), ['future', 'setup.state.future']);
  const rows = [row('a', { installed: true }), row('w', { future: true })];
  assert.deepStrictEqual(groupCounts(rows, 'services'), { on: 1, total: 1, attention: false });
});

test('a feature beside what it conflicts with offers no INSTALL and says why', () => {
  const rows = [row('draws', { title: 'DRAWS HAT', installed: true, conflicts: ['drapi'] }),
                row('drapi', { title: 'DRA-Pi HAT', conflicts: ['draws'] }), row('kiosk')];
  const blocked = blockedBy(rows[1], rows, {});
  assert.deepStrictEqual(blocked, ['DRAWS HAT']);
  assert.strictEqual(action({ ...rows[1], blocked }, {}), null);
  assert.deepStrictEqual(rowState({ ...rows[1], blocked }, {}), ['unavailable', 'setup.state.conflict']);
  const queued = blockedBy(rows[0], [{ ...rows[0], installed: false }, rows[1]], { want: new Map([['drapi', true]]) });
  assert.deepStrictEqual(blockedBy({ ...rows[0], installed: false }, rows, { want: new Map([['drapi', true]]) }), ['DRA-Pi HAT']);
  assert.deepStrictEqual(queued, []);                                     // an installed one is never blocked
});

test('a tick reads what is or is coming; the operator takes back only what they asked', async () => {
  const { tick, press } = await import('../../src/oasis/web/panels/setup/setup-model.js');
  const plan = { install: [{ id: 'radio' }], remove: [{ id: 'adsb' }], choose: [], refused: [] };
  const want = new Map([['adsb', false]]);
  const st = { want, plan };
  assert.deepStrictEqual(tick(row('adsb', { installed: true }), st), { on: false, locked: false });   // the operator's: CANCEL
  assert.deepStrictEqual(tick(row('radio'), st), { on: true, locked: true });                         // pulled in by the plan
  assert.deepStrictEqual(tick(row('nwr', { installed: true }), st), { on: true, locked: false });
  assert.strictEqual(tick(row('ax25', { installed: true, pulled: true }), st).locked, true);          // another feature needs it
  press(row('adsb', { installed: true }), want);
  press(row('kiosk'), want);
  assert.deepStrictEqual([...want], [['kiosk', true]]);
});

test('a tag names a feature short; the hotspot is found by its capability', async () => {
  const { shortName, offlineAccess } = await import('../../src/oasis/web/panels/setup/setup-model.js');
  assert.strictEqual(shortName('DRAWS HAT (NW Digital Radio)'), 'DRAWS');
  assert.strictEqual(shortName('52Pi Fan HAT (EP-0152)'), '52Pi Fan');
  assert.strictEqual(offlineAccess([row('kiosk'), row('ap', { capabilities: ['wifi_fallback'] })]).id, 'ap');
  assert.strictEqual(offlineAccess([row('kiosk')]), null);
});

test('co-tenant services are one row with their hardware joined', async () => {
  const { joinCotenants } = await import('../../src/oasis/web/panels/setup/setup-model.js');
  const rows = joinCotenants([
    { id: 'winlink', title: 'Winlink', cotenants: ['winlink-gw'], hw: ['draws', 'bt'], state: 'locked' },
    { id: 'adsb', title: 'ADS-B', cotenants: [], hw: ['rtl'], state: 'ready' },
    { id: 'winlink-gw', title: 'RMS gateway', cotenants: ['winlink'], hw: ['draws', 'digirig'], state: 'ready' }]);
  assert.deepStrictEqual(rows.map((r) => [r.title, r.hw, r.state]),
    [['Winlink / RMS gateway', ['draws', 'bt', 'digirig'], 'ready'], ['ADS-B', ['rtl'], 'ready']]);
});

test('a group reads by name, model numbers after names, planned hardware last, options under their feature', async () => {
  const { ordered } = await import('../../src/oasis/web/panels/setup/setup-model.js');
  const rows = ordered([row('ep', { title: '52Pi Fan HAT' }), row('kiosk', { title: 'Kiosk' }), row('witty', { title: 'Witty Pi 3 clock', future: true }),
    row('rgb', { title: 'RGB Cooling HAT' }), row('pwm', { title: 'PWM Cooling' }), row('pwm.x', { title: 'Option', parent: 'pwm' })]);
  assert.deepStrictEqual(rows.map((r) => r.id), ['kiosk', 'pwm', 'pwm.x', 'rgb', 'ep', 'witty']);
});

test('a finished job: green done, amber when its settings still lack something, red failed', () => {
  const st = {
    rows: [{ id: 'winlink', installed: true, missing: ['password'] }, { id: 'adsb', installed: true, missing: [] },
           { id: 'kiosk', installed: false }],
    outcome: new Map([['winlink', true], ['adsb', true], ['kiosk', true], ['nwr', false]]),
  };
  assert.equal(outcome('winlink', st), 'attention');
  assert.equal(outcome('adsb', st), 'installed');
  assert.equal(outcome('kiosk', st), 'installed');        // removed as asked
  assert.equal(outcome('nwr', st), 'failed');
  assert.equal(outcome('gps', st), null);                 // not run yet: its queued colour
});

test('an installed feature with an update reads UPDATE, after what it still needs', () => {
  const u = [{ kind: 'download', name: 'pat', from: '1.0.0', to: '1.0.1' }];
  assert.deepStrictEqual(rowState(row('winlink', { installed: true, updates: u })), ['update', 'setup.state.update']);
  assert.deepStrictEqual(rowState(row('winlink', { installed: true, updates: u, missing: ['x'] })), ['attention', 'setup.state.needs_setup']);
  assert.deepStrictEqual(rowState(row('winlink', { installed: true, updates: u }), { now: { feature: 'winlink', action: 'update' } }),
    ['running', 'setup.state.updating']);
  assert.deepStrictEqual(updatable([row('a', { installed: true, updates: u }), row('b', { installed: true }), row('c', { updates: u })]).map((r) => r.id), ['a']);
});

test('UPDATE ALL names the features an update waits for, by their short titles, in order', () => {
  const u = [{ kind: 'download', name: 'pat', from: '1.0.0', to: '1.0.1' }];
  const rows = [row('winlink', { title: 'Winlink (Pat)', installed: true, updates: u }), row('gps', { title: 'GPS', installed: true }),
    row('rtc', { title: 'Witty Pi HAT', installed: true, updates: u })];
  assert.deepStrictEqual(updateNames(rows), ['Winlink', 'Witty Pi']);
});

test('UPDATE ALL also names what the updates interrupt, once, after the features it updates', () => {
  const u = [{ kind: 'package', name: 'direwolf', from: '1.7-2', to: '1.7-3' }];
  const rows = [row('ax25', { title: 'AX.25', installed: true, updates: u, update_interrupts: ['Winlink (Pat)', 'RMS Gateway'] }),
    row('winlink', { title: 'Winlink (Pat)', installed: true, updates: u, update_interrupts: ['RMS Gateway'] }),
    row('gps', { title: 'GPS', installed: true, update_interrupts: ['Chrony'] })];
  assert.deepStrictEqual(updateNames(rows), ['AX.25', 'Winlink', 'RMS Gateway']);
});
