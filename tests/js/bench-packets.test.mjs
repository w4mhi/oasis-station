/*
 * TUNE's packets, SNR and direwolf's lines (plugins/bench/web/panel/packets-model.js).
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { audioUrl, levelLamps, logHtml, nudgeVol, packetRows, perMin, sinceText, snrLamps, volCells, whyItems }
  from '../../src/oasis/plugins/bench/web/panel/packets-model.js';

const k = (key, vars) => (vars ? `${key}${JSON.stringify(vars)}` : key);
const time = () => '12:00:00';
const A = [
  { id: 2, at: 2, result: 'failed', why: 'bench.why.noisy', vars: { snr: 8.8 }, src: null, path: null, snr: 8.8, decoders: null, of: null, ms: 680 },
  { id: 1, at: 1, result: 'decoded', why: 'bench.why.marginal', vars: { n: 1, of: 9 }, src: 'N0CALL-9', path: 'N0DIG-2*', snr: 9.1, decoders: 1, of: 9, ms: 640 },
];

test('the audio is this host on 8093', () => {
  assert.equal(audioUrl({ protocol: 'http:', hostname: 'station.local' }), 'http://station.local:8093/audio');
});

test('the whys as filters: ALL first, then the most common, each with its count', () => {
  assert.deepEqual(whyItems({ 'bench.why.noisy': 9, 'bench.why.noise': 2, 'bench.why.marginal': 4 }, k),
    [{ key: 'all', label: 'bench.why.all 15' }, { key: 'bench.why.noisy', label: 'bench.why.short.noisy 9' },
      { key: 'bench.why.marginal', label: 'bench.why.short.marginal 4' }, { key: 'bench.why.noise', label: 'bench.why.short.noise 2' }]);
});

test('a packet row: its why as a chip and a line, its tip, who, SNR, decoders; a filter keeps one why', () => {
  const all = packetRows(A, 'all', null, k, time);
  assert.equal((all.match(/<tr /g) || []).length, 2);
  assert.match(all, /bench\.why\.short\.noisy/);
  assert.match(all, /title="bench\.why\.tip\.noisy"/);
  assert.match(all, /N0CALL-9/);
  assert.match(all, /title="N0DIG-2\*"/);
  const one = packetRows(A, 'bench.why.marginal', 1, k, time);
  assert.equal((one.match(/<tr /g) || []).length, 1);
  assert.match(one, /class="sel"/);
});

test('the log: a DCD with no frame is one line in words; the chosen packet\'s lines are lit; text escaped', () => {
  const html = logHtml([{ t: 1, text: 'DCD 0 = 1', id: 1, kind: 'dcd' }, { t: 1, text: '[0.3] N0CALL>APRS:<b>', id: 1, kind: 'pk' },
    { t: 2, text: null, id: 2, kind: 'fail', ms: 171 }], 1, k, time);
  assert.match(html, /bench\.dw\.no_frame\{&quot;ms&quot;:171\}/);
  assert.doesNotMatch(html, /<b>/);
  assert.equal((html.match(/class="hl"/g) || []).length, 2);
});

test('SNR lamps: a dB a lamp to 30, red under 6, amber under 12, the peak outlined', () => {
  const l = snrLamps(9.4, 11);
  assert.equal(l.length, 30);
  assert.equal(l.filter((c) => c.on).length, 9);
  assert.deepEqual([l[0].zone, l[6].zone, l[12].zone], ['r', 'a', 'g']);
  assert.equal(l.findIndex((c) => c.peak), 10);
  assert.equal(snrLamps(null, null).filter((c) => c.on).length, 0);
});

test('level lamps: twenty, 5 a lamp, amber low, red high', () => {
  const l = levelLamps(40);
  assert.equal(l.filter((c) => c.on).length, 8);
  assert.deepEqual([l[0].zone, l[5].zone, l[17].zone], ['a', 'g', 'r']);
});

test('per minute since RESET, and the time since it', () => {
  assert.equal(perMin(6, 1000, 1000_000 + 120_000), '3.0');
  assert.equal(perMin(0, null, 0), '—');
  assert.equal(sinceText(1000, 1000_000 + 65_000, k, time), 'bench.since{"at":"12:00:00","t":"1:05"}');
});

test('the volume: ten lamps, 10 % a lamp, steps of 5', () => {
  assert.equal(volCells(35).filter((c) => c.on).length, 4);
  assert.equal(nudgeVol(100, 1), 100);
  assert.equal(nudgeVol(5, -1), 0);
});

test('another version\'s shapes draw nothing, never fail', () => {
  assert.equal(logHtml({ a: [], b: [] }, null, k, time), '');
  assert.equal(packetRows({ a: [] }, 'all', null, k, time), '');
});
