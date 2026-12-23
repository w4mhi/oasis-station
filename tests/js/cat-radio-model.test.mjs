// RADIO's model (plugins/cat/web/panel/model.js): what a radio can do, who holds it, its meters.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as M from '../../src/oasis/plugins/cat/web/panel/model.js';

const IC705 = { device: 'IC-705-1', hamlib: 3085, modes: ['FM', 'USB'], reads: ['freq', 's', 'duplex', 'supply'], sets: ['freq', 'duplex', 'mode'], extras: ['civ'] };
const FT817 = { device: 'FT-1', hamlib: 1020, modes: ['FM'], reads: ['freq', 's'], sets: ['freq', 'duplex', 'offset', 'tone'], extras: [] };
const HANDHELD = { device: 'HH', hamlib: null, modes: [], reads: [], sets: [], extras: [] };

test('a capability is the model\'s word: set, read, or neither', () => {
  assert.ok(M.sets(IC705, 'duplex') && M.reads(IC705, 'duplex') && M.knows(IC705, 'duplex'));
  assert.ok(M.sets(FT817, 'offset') && !M.reads(FT817, 'offset'));
  assert.ok(!M.knows(FT817, 'af') && M.extra(IC705, 'civ') && !M.extra(FT817, 'civ'));
  assert.ok(M.hasCat(IC705) && !M.hasCat(HANDHELD) && !M.hasCat(null));
});

test('a value set and never read back shows what OASIS sent, marked', () => {
  assert.deepEqual(M.shown(IC705, 'duplex', '+', '-'), { v: '+', set: false });       // the radio's own reading wins
  assert.deepEqual(M.shown(FT817, 'offset', undefined, 600000), { v: 600000, set: true });
  assert.deepEqual(M.shown(FT817, 'offset', undefined, undefined), { v: null, set: false });
  assert.deepEqual(M.shown(HANDHELD, 'offset', 1, 2), { v: null, set: false });
});

test('who holds the radio: the gateway in a session holds the dial, Winlink the mode', () => {
  assert.deepEqual(M.holder({}), { who: 'free', tune: false, mode: false });
  assert.deepEqual(M.holder({ held: true }), { who: 'winlink', tune: false, mode: true });
  assert.deepEqual(M.holder({ held: true, gateway: { busy: true } }), { who: 'gateway', tune: true, mode: true });
  assert.deepEqual(M.holder({ gateway: { busy: false, listening: true } }).who, 'free');
  assert.deepEqual(M.holder({ held_by: 'satellites' }), { who: 'satellites', tune: true, mode: true });   // the pass tunes it
});

test('the radio\'s word in its box', () => {
  const svc = { state: 'active', running: true, present: true };
  assert.equal(M.state(HANDHELD, svc, null), 'audio_only');
  assert.equal(M.state(IC705, null, null), 'nodevice');
  assert.equal(M.state(IC705, { ...svc, running: false, state: 'stopped' }, null), 'stopped');
  assert.equal(M.state(IC705, svc, { answering: null }), 'waiting');
  assert.equal(M.state(IC705, svc, { answering: false }), 'noanswer');
  assert.equal(M.state(IC705, svc, { answering: true, radio: {} }), 'active');
  assert.equal(M.state(IC705, svc, { answering: true, radio: { held: true } }), 'active');   // the hold is HELD BY's
});

test('the S-meter, TX TIME and the audio strip', () => {
  assert.equal(M.sLamps(-54), 0); assert.equal(M.sLamps(0), 18); assert.equal(M.sLamps(60), 30); assert.equal(M.sLamps(null), 0);
  assert.equal(M.sWord(0), 'S9'); assert.equal(M.sWord(20), 'S9+20');
  assert.equal(M.txLamps(0), 0); assert.equal(M.txLamps(9), 1); assert.equal(M.txLamps(180), 20); assert.equal(M.txLamps(400), 20);
  assert.equal(M.txZone(12), 'g'); assert.equal(M.txZone(13), 'a'); assert.equal(M.txZone(19), 'r');        // red at 180 s
  assert.equal(M.audioLevel(null), 0); assert.equal(M.audioLevel(-60), 0); assert.equal(M.audioLevel(-27), 1);
});

test('the IC-705\'s filters, supply and GPS read as before the split', () => {
  assert.deepEqual(M.filters('USB', 2, 2600), [3000, 2600, 1800]);
  assert.deepEqual(M.filters('FM', 1, 12000), [15000, 10000, 7000]);       // FM's widths are fixed
  assert.equal(M.filters('WFM', 1, 0), null);
  assert.equal(M.supply(13.8), 'external'); assert.equal(M.supply(8.1), 'battery'); assert.equal(M.supply(0), null);
  const IC705W = [[0.03, 470, 10]];
  assert.equal(M.watts(0.5, 13.8, IC705W, 145e6), 5); assert.equal(M.watts(0.5, 8, IC705W, 145e6), 2.5);
  assert.equal(M.gpsState({ each: { [M.RADIO_GPS]: '3d' } }), 'active');
  assert.equal(M.gpsState({ each: { [M.RADIO_GPS]: 'none' } }), 'searching');
  assert.equal(M.gpsState(null), 'off');
  assert.equal(M.stepTone(1000, 1), 1035); assert.equal(M.stepTone(undefined, 0), 1035);
});

test('the memories: one per frequency, stored, found and forgotten', () => {
  const a = { f: 146520000, mode: 'FM', name: '2 m calling' };
  let list = M.store([], a);
  list = M.store(list, { f: 144940000, mode: 'FM', name: 'Gateway' });
  list = M.store(list, { ...a, name: 'renamed' });                    // the same frequency: replaced
  assert.deepEqual(list.map((m) => m.name), ['Gateway', 'renamed']);
  assert.equal(M.at(list, 146520400).name, 'renamed');
  assert.equal(M.at(list, 146525000), null);
  assert.deepEqual(M.remove(list, 146520000).map((m) => m.f), [144940000]);
  assert.ok(M.matches(a, '146.52') && M.matches(a, 'CALL') && !M.matches(a, 'gateway'));
  assert.equal(M.repWord('+', 5e6), '+5.000'); assert.equal(M.repWord('S', 0), null);
});

test('the IC-705\'s steps and words, as SIGINT tested them before the split', () => {
  assert.equal(M.widthLabel(2400), '2.4 kHz'); assert.equal(M.widthLabel(500), '500 Hz');
  assert.equal(M.stepTone(2541, 1), 2541);
  assert.equal(M.stepLevel(0.3, 1), 0.35); assert.equal(M.stepLevel(0.98, 1), 1); assert.equal(M.stepLevel(0.02, -1), 0);   // 5 %, a lamp a press
  assert.equal(M.stepLevel(0.301961, 1), 0.35);                    // a radio's own value snaps to the next 5 %
  const W = [[0.03, 470, 10]];
  assert.equal(M.watts(1, 14.9, W, 7e6), 10); assert.equal(M.watts(1, 12.55, W, 7e6), 10); assert.equal(M.watts(1, 8.0, W, 7e6), 5);
  assert.equal(M.clampHz(500e6), 470e6);
  assert.equal(M.gpsState({ each: { '/dev/ttySC0': '3d' } }), 'off');     // the DRAWS's fix is not the radio's
  assert.equal(M.GAIN_DB, 6);
});

test('the squelch steps 5 % a press on 20 lamps', () => {
  assert.equal(M.KNOB_LAMPS, 20);
  assert.equal(M.stepSql(0.3, 1), 0.35); assert.equal(M.stepSql(0.3, -1), 0.25);
  assert.equal(M.stepSql(0.98, 1), 1); assert.equal(M.stepSql(0.02, -1), 0);
  assert.equal(M.stepSql(0.31, 1), 0.35);                    // the radio's own value snaps to the step
});

test('a radio not answering shows no RX it cannot know, and an absent one is never the one shown', () => {
  assert.deepEqual(M.pttView(true, false), ['cat.radio.rx', 'up']);
  assert.deepEqual(M.pttView(true, true), ['cat.radio.tx', 'down']);
  assert.deepEqual(M.pttView(false, false), ['cat.radio.ptt_unknown', '']);       // the IC-705 unplugged
  const radios = [{ device: 'ic705' }, { device: 'digirig' }];
  const gone = (r) => r.device === 'ic705';
  assert.equal(M.pick(radios, 'ic705', gone), 'digirig');                         // chosen but gone
  assert.equal(M.pick(radios, 'digirig', gone), 'digirig');
  assert.equal(M.pick(radios, 'ic705', () => true), 'ic705');                     // none there: the first, NO DEVICE
  assert.equal(M.pick([], null, gone), null);
});

test('quick release finds the port Winlink holds on this radio', () => {
  const services = [{ id: 'winlink', feeder: { device: 'digirig-1', port: 'audio' } }, { id: 'cat@digirig-1', feeder: { device: 'digirig-1', port: 'cat' } }];
  assert.deepEqual(M.winlinkFeed(services, 'digirig-1'), { device: 'digirig-1', port: 'audio' });
  assert.equal(M.winlinkFeed(services, 'ic705'), null);
});

test('RF POWER in watts is the model\'s full power on the dial\'s band, else none', () => {
  const IC7000 = [[1.8, 54, 100], [144, 148, 50], [430, 450, 35]];
  assert.equal(M.watts(0.2, undefined, IC7000, 144.92e6), 10);          // 2 m: 50 W full
  assert.equal(M.watts(0.2, undefined, IC7000, 14.07e6), 20);           // HF: 100 W full
  assert.equal(M.watts(1, undefined, IC7000, 446e6), 35);
  assert.equal(M.watts(0.5, undefined, IC7000, 162.55e6), null);        // receive only there
  assert.equal(M.watts(0.5, 13.8, [], 145e6), null);                    // no table: percent
  assert.equal(M.watts(0.5, 13.8, undefined, 145e6), null);
});

test('RX GAIN reads in dB, a CM108 step being 1 dB from -12', () => {
  assert.equal(M.gainDb(12, [-12, 1]), '0');
  assert.equal(M.gainDb(18, [-12, 1]), '+6');
  assert.equal(M.gainDb(0, [-12, 1]), '-12');
  assert.equal(M.gainDb(null, [-12, 1]), null);
});
