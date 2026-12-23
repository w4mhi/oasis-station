// The radio console's model (plugins/receiver/web/panel/model.js): the
// frozen design's rules (specs/2026-10-16-cat-ic705-spec.md §10).

import test from 'node:test';
import assert from 'node:assert';

const M = await import('../../src/oasis/plugins/receiver/web/panel/model.js');

test('MONITOR shows an SDR\'s modes only (RTTY and DV are RADIO\'s), its NFM is FM; DMR with its option', () => {
  assert.deepStrictEqual(M.MODES, ['FM', 'AM', 'USB', 'LSB', 'CW', 'WFM', 'DMR']);
  assert.deepStrictEqual(M.sdrModes(), ['FM', 'AM', 'USB', 'LSB', 'CW', 'WFM']);
  assert.deepStrictEqual(M.sdrModes(true), ['FM', 'AM', 'USB', 'LSB', 'CW', 'WFM', 'DMR']);
  assert.strictEqual(M.toReceiver('FM'), 'NFM');
  assert.strictEqual(M.fromReceiver('NFM'), 'FM');
  assert.strictEqual(M.toReceiver('RTTY'), null);
});

test('the gain steps: the Pluto 0..70 by 5, an RTL-SDR as RADIO offers it', () => {
  assert.strictEqual(M.gainSteps('pluto:ip:pluto.local').length, 16);
  assert.strictEqual(M.stepGain('pluto', 'auto', 1), '0');
  assert.strictEqual(M.stepGain('pluto', '70', 1), '70');
  assert.strictEqual(M.stepGain('pluto', '0', -1), 'auto');
  assert.deepStrictEqual(M.gainSteps('rtl'), ['auto', '10', '20', '30', '40']);
});

test('the meters: one scale, 30 lamps of 2 dB over the noise in MONITOR colours; the squelch 2 dB a press to 40', () => {
  assert.strictEqual(M.overLamps(0), 0);
  assert.strictEqual(M.overLamps(60), 30);
  assert.strictEqual(M.overLamps(99), 30);
  assert.strictEqual(M.overLamps(21), 11);
  assert.strictEqual(M.overLamps(null), 0);
  assert.strictEqual(Array.from({ length: 30 }, (_, i) => M.overZone(i)).join(''), 'bbbbbgggggaaaaaaaaaaaaaaaaaaaa');
  assert.strictEqual(M.stepSquelch(10, 1), 12);
  assert.strictEqual(M.stepSquelch(0, -1), 0);
  assert.strictEqual(M.stepSquelch(40, 1), 40);
  assert.strictEqual(M.stepSquelch(9, 1), 12);              // a stray value snaps to its step first
  assert.strictEqual(M.squelchAt(50), 40);                  // a drop past the knob's top
  assert.strictEqual(M.squelchAt(13), 14);
  assert.strictEqual(M.overloaded(0.5), true);              // a share of samples on the rail
  assert.strictEqual(M.overloaded(0.01), false);            // a stray peak
  assert.strictEqual(M.overloaded(null), false);
  assert.strictEqual(M.VOL_LAMPS, 20);
  assert.strictEqual(Array.from({ length: 20 }, (_, i) => M.volZone(i)).join(''), 'bbbbbbbbbbbbaaaaarrr');
  assert.strictEqual(M.stepVolume(98, 1), 100);
});

test('the audio lamps: 10 a column, 5 green, 3 amber, 2 red; the peak falls 0.04 a frame', () => {
  assert.deepStrictEqual(Array.from({ length: M.EQ_LAMPS }, (_, i) => M.eqZone(i)).join(''), 'ggggggaaaarr');
  assert.strictEqual(M.eqPeak(0, 0.5), 0.46);
  assert.strictEqual(M.eqPeak(0.8, 0.5), 0.8);
  assert.strictEqual(M.eqLevel(M.EQ_CEIL_DB, 100), 1);
  assert.strictEqual(M.eqLevel(M.EQ_CEIL_DB, 50), 0.5);
  assert.strictEqual(M.eqLevel(-90, 100), 0);
});

test('SIGNAL · 5 MIN keeps a column a second, its loudest, for 300 seconds', () => {
  const h = [];
  M.pushHistory(h, 1000, -80); M.pushHistory(h, 1500, -60); M.pushHistory(h, 2100, -90);
  assert.deepStrictEqual(h, [{ sec: 1, db: -60 }, { sec: 2, db: -90 }]);
  M.pushHistory(h, 302000, -70);
  assert.deepStrictEqual(h.map((c) => c.sec), [302]);
});

test('the trace is the mean of its last 3 frames', () => {
  assert.strictEqual(M.TRACE_FRAMES, 3);
  assert.deepStrictEqual(M.smooth([[-90, -60], [-90, -90], [-60, -90]]), [-80, -80]);
});

test('a memory is in the scope only inside the window; its occupancy is dB over the floor', () => {
  assert.strictEqual(M.xOf(102.5e6, 102.5e6, 2.4e6), 0.5);
  assert.strictEqual(M.xOf(110e6, 102.5e6, 2.4e6), null);
  const bins = new Array(512).fill(-100); bins[256] = -60;
  assert.strictEqual(M.occupancy(bins, 102.5e6, 2.4e6, 102.5e6, 180e3, -100), 40);
  assert.strictEqual(M.occupancy(bins, 102.5e6, 2.4e6, 120e6, 180e3, -100), null);
  assert.strictEqual(M.occLamps(40), 20);
});

test('the dial: 9 digits under 1 GHz, 10 above; each source its own range', () => {
  assert.strictEqual(M.digits(444525000), '444525000');
  assert.strictEqual(M.digits(1296000000), '1296000000');
  assert.strictEqual(M.digits(7074000), '007074000');
  assert.strictEqual(M.clampHz(10e6, 'pluto'), 70e6);
  // The radio's own range, once the daemon has asked it (a stock AD9363: no 2 m).
  assert.strictEqual(M.clampHz(146.52e6, 'pluto', [325e6, 3.8e9]), 325e6);
  assert.strictEqual(M.inRange(46.875e6, 'pluto', [70e6, 6e9]), false);
  assert.strictEqual(M.inRange(147.08e6, 'pluto', [70e6, 6e9]), true);
  assert.deepStrictEqual(M.tuneRange('pluto', [0, 0]), [70e6, 6e9]);
  assert.strictEqual(M.rangeMhz(46875001), '46.875');
  assert.strictEqual(M.rangeMhz(6e9), '6000');
  assert.strictEqual(M.clampHz(3e9, 'rtl'), 1766e6);
  assert.strictEqual(M.snap(102502400), 102500000);
});

test('the state, in RADIO\'s order, and its word', () => {
  assert.strictEqual(M.stateOf(null, { feeder: null }), 'unassigned');
  assert.strictEqual(M.stateOf({ last_error: M.DAEMON_DOWN }, { feeder: { device: 'pluto' }, present: false }), 'absent');
  assert.strictEqual(M.stateOf({ running: true, source: 'pluto', data_seen: true }), null);
  assert.strictEqual(M.stateOf({ running: true, source: 'rtl', serial: '' }), 'unassigned');
  assert.strictEqual(M.stateOf({ running: true, source: 'pluto', stalled: true }), 'stalled');
  assert.strictEqual(M.stateOf({ running: false, source: 'pluto' }), 'stopped');
  assert.deepStrictEqual(M.stateWord(null), ['active', 'up']);
  assert.deepStrictEqual(M.stateWord('nodata'), ['silent', 'warn']);
  assert.deepStrictEqual(M.stateWord('absent'), ['nodevice', '']);
});

test('STORE puts the dial first in MEMORY, once within 1 kHz', () => {
  const list = [{ label: 'A', f: 146520000, mode: 'NFM' }];
  assert.strictEqual(M.store(list, 146520400, 'NFM'), null);
  assert.deepStrictEqual(M.store(list, 144390000, 'NFM')[0], { label: '144.390', f: 144390000, mode: 'NFM' });   // by frequency
  // PRE-SET, the CHIRP plan: its order kept, the new one last on the next channel number.
  const plan = [{ label: 'B', f: 462562500, mode: 'NFM', ch: 1 }, { label: 'A', f: 162550000, mode: 'NFM', ch: 0 }];
  const next = M.store(plan, 433325000, 'DMR', true);
  assert.deepStrictEqual(next.map((m) => m.label), ['B', 'A', '433.325']);
  assert.deepStrictEqual(next[2], { label: '433.325', f: 433325000, mode: 'DMR', ch: 2 });
  assert.equal(M.store([], 433325000, 'DMR', true)[0].ch, 0);
  assert.deepStrictEqual(M.store(list, 446000000, 'NFM').map((m) => m.f), [146520000, 446000000]);
  assert.strictEqual(M.matches({ label: 'Club repeater', f: 444525000 }, 'club'), true);
  assert.strictEqual(M.matches({ label: 'x', f: 444525000 }, '444.5'), true);
});

test('the scope shows 40 dB of depth', () => {
  assert.deepStrictEqual(M.scopeRange(-100, -90), [-105, -65]);
});

test('the waterfall\'s depth in seconds: the line interval averaged, a label about every 70 px', () => {
  assert.strictEqual(M.frameMs(null, 100), 100);
  assert.strictEqual(M.frameMs(100, 5000), 100);                 // a retune's gap is not the rate
  assert.strictEqual(M.frameMs(100, 200), 110);
  assert.strictEqual(M.niceSeconds(10, 100), 10);                  // the Pluto: 100 px of 10 lines a second
  assert.strictEqual(M.niceSeconds(24, 100), 20);
});

test('memories on one frequency share one flag, named by the one picked', () => {
  const a = { f: 162550000, label: 'WX1' }, b = { f: 162550200, label: 'NOAA' }, c = { f: 162400000, label: 'WX2' };
  assert.deepStrictEqual(M.oneFlagEach([a, b, c], null), [a, c]);
  assert.deepStrictEqual(M.oneFlagEach([a, b, c], b), [b, c]);
});

test('flags that would overlap are left out, the tuned one first', () => {
  const items = [{ f: 462562500, x: 100, w: 50 }, { f: 462587500, x: 120, w: 50 }, { f: 462700000, x: 300, w: 50 }];
  assert.deepStrictEqual([...M.placeFlags(items, 0)].sort(), [0, 2]);
  assert.deepStrictEqual([...M.placeFlags(items, 462587500)].sort(), [1, 2]);          // tuned on the second: it keeps its place
});

test('the audio lamps\' axis: the edges heard and the middle, never past the stream\'s Nyquist', () => {
  assert.deepStrictEqual(M.eqAxis(300, 3000, 48000), [300, 949, 3000]);
  assert.deepStrictEqual(M.eqAxis(30, 15000, 48000), [30, 671, 15000]);
  assert.deepStrictEqual(M.eqAxis(200, 3000, 6000), [200, 743, 2760]);      // a 6 kHz stream holds 2.76 kHz
  assert.deepStrictEqual(M.eqAxis(100, 3000, null), [100, 548, 3000]);
});

test('DEVICE says what streams: the cable and the rate', () => {
  const t = (k, v) => ({ 'receiver.console.link_usb': 'USB', 'receiver.console.link_ethernet': 'ethernet',
    'receiver.console.msps': `${v && v.n} MS/s` }[k]);
  assert.strictEqual(M.streamWords(true, ['ethernet'], 2.4e6, t), 'ethernet · 2.4 MS/s');
  assert.strictEqual(M.streamWords(true, ['usb', 'ethernet'], 2.4e6, t), 'ethernet + USB · 2.4 MS/s');
  assert.strictEqual(M.streamWords(false, [], 2.048e6, t), 'USB · 2.05 MS/s');
  assert.strictEqual(M.streamWords(true, [], 0, t), '');
});

test('a knob lamp clicked goes there: that lamp the top one lit, the top one again turns it off', () => {
  assert.strictEqual(M.lampClicked(9, 3), 10);
  assert.strictEqual(M.lampClicked(2, 3), 2);
  assert.strictEqual(M.lampClicked(0, 1), 0);               // to none
  assert.strictEqual(M.gainAtLamps('pluto', 20, 20), '70');
  assert.strictEqual(M.gainAtLamps('pluto', 10, 20), '35');
  assert.strictEqual(M.gainAtLamps('pluto', 0, 20), '0');
  assert.strictEqual(M.gainAtLamps('rtl', 0, 20), '10');     // never AUTO: that is below the lowest step
  assert.strictEqual(M.gainAtLamps('rtl', 14, 20), '30');
});

test('the scope reads dB over the noise: every 10 dB inside the range, 20 past 80', () => {
  assert.deepStrictEqual(M.scopeTicks(-70, -75, -35), [0, 10, 20, 30]);
  assert.deepStrictEqual(M.scopeTicks(-70, -62, -20), [10, 20, 30, 40, 50]);
  assert.deepStrictEqual(M.scopeTicks(-70, -75, 20), [0, 20, 40, 60, 80]);
  assert.deepStrictEqual(M.scopeTicks(null, -75, -35), []);
});

test('a pre-set carries its CHIRP channel: shown on its line and found by its number', () => {
  const m = { label: 'Club repeater', f: 146940000, ch: 12 };
  assert.strictEqual(M.channel(m), '12');
  assert.strictEqual(M.channel({ label: 'x', f: 146940000 }), '');      // MEMORY's have none
  assert.strictEqual(M.matches(m, '12'), true);
  assert.strictEqual(M.matches(m, '13'), false);
});

test('the scope\'s lower edge is typed in MHz: a comma is the point, anything else is no frequency', () => {
  assert.strictEqual(M.edgeHz('123.850'), 123850000);
  assert.strictEqual(M.edgeHz(' 123,85 '), 123850000);
  assert.strictEqual(M.edgeHz('433'), 433000000);
  for (const bad of ['', 'abc', '0', '-5', '12.3.4', null, undefined]) assert.strictEqual(M.edgeHz(bad), null, String(bad));
});
