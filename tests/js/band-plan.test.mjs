/* web/js/band-plan.js -- everything the Band Plan pages derive from a plan.

   The plan file carries entries, not layout: rows, label sides, ticks, the
   licence badge and the gap between two FCC ranges are all worked out here, so
   the two pages (and RADIO, later) cannot disagree about them. The fixture is
   a small hand-built plan in the shape scripts/build-band-plan.py writes. */
import test from 'node:test';
import assert from 'node:assert';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const BP = require('../../src/oasis/web/js/band-plan.js');
// 2.x: the model's own words are text keys, turned into words by the page's
// translation function; the English file stands in for it here.
const EN = require('../../src/oasis/configuration/core/languages/en.json');
BP.text = (key) => EN[key] || key;

const MHZ = 1e6;
function plan() {
  return {
    schema: 1, id: 'us-fcc', name: 'United States (FCC)',
    license_classes: [
      { id: 'technician', label: 'Technician', short: 'Tech' },
      { id: 'general', label: 'General', short: 'General' },
      { id: 'advanced', label: 'Advanced', short: 'Advanced' },
      { id: 'extra', label: 'Amateur Extra', short: 'Extra' },
    ],
    entries: [
      { layer: 'band', kind: 'amateur', id: '2m', label: '2 m', title: '2 Meters',
        lo: 144 * MHZ, hi: 148 * MHZ, status: 'primary', row_breaks: [146 * MHZ],
        extra_ticks: [147 * MHZ], notes: ['146.52 MHz: calling'] },
      { layer: 'band', kind: 'amateur', id: '40m', label: '40 m', lo: 7 * MHZ, hi: 7.3 * MHZ },
      { layer: 'band', kind: 'amateur', id: '12m', label: '12 m', lo: 24890000, hi: 24990000 },
      { layer: 'band', kind: 'amateur', id: '1.25m', label: '1.25 m', lo: 219 * MHZ, hi: 225 * MHZ,
        status: 'primary' },
      { layer: 'band', kind: 'weather', id: 'noaa-wx', label: 'NOAA WX', title: 'NOAA Weather Radio',
        lo: 162400000, hi: 162550000 },
      { layer: 'band', kind: 'marine', id: 'marine-vhf', label: 'Marine VHF',
        lo: 156000000, hi: 162025000 },
      { layer: 'spot', band: 'marine-vhf', kind: 'channel', label: 'AIS 2', detail: 'Automatic Identification System',
        lo: 162025000, hi: 162025000 },
      { layer: 'spot', band: 'noaa-wx', kind: 'channel', label: 'WX1', detail: 'NOAA Weather Radio',
        lo: 162550000, hi: 162550000 },
      { layer: 'spot', kind: 'channel', label: 'MURS', detail: 'Multi-Use Radio Service channel',
        lo: 151820000, hi: 151820000 },
      { layer: 'use', band: '2m', kind: 'cw', label: 'CW / Weak Signal', lo: 144 * MHZ, hi: 144.3 * MHZ },
      { layer: 'use', band: '2m', kind: 'satellite', label: 'Satellite', lo: 144.3 * MHZ, hi: 146 * MHZ },
      { layer: 'use', band: '2m', kind: 'fm-repeater', label: 'FM Repeater', lo: 146 * MHZ, hi: 148 * MHZ,
        detail: 'Repeater outputs' },
      { layer: 'spot', band: '2m', kind: 'calling', label: '146.52', detail: 'FM Calling',
        lo: 146520000, hi: 146520000 },
      { layer: 'use', band: '40m', kind: 'cw', label: 'CW', lo: 7 * MHZ, hi: 7.125 * MHZ },
      { layer: 'use', band: '40m', kind: 'ssb', label: 'Phone', lo: 7.125 * MHZ, hi: 7.3 * MHZ },
      { layer: 'use', band: '1.25m', kind: 'fm-repeater', label: 'FM Repeater', lo: 222 * MHZ, hi: 225 * MHZ },
      { layer: 'privilege', band: '2m', lo: 144 * MHZ, hi: 148 * MHZ,
        classes: ['technician', 'general', 'advanced', 'extra'] },
      { layer: 'privilege', band: '40m', lo: 7 * MHZ, hi: 7.025 * MHZ, classes: ['extra'] },
      { layer: 'privilege', band: '40m', lo: 7.025 * MHZ, hi: 7.125 * MHZ,
        classes: ['technician', 'general', 'advanced', 'extra'] },
      { layer: 'privilege', band: '40m', lo: 7.125 * MHZ, hi: 7.3 * MHZ,
        classes: ['general', 'advanced', 'extra'] },
      { layer: 'privilege', band: '12m', lo: 24890000, hi: 24990000,
        classes: ['general', 'advanced', 'extra'] },
      { layer: 'privilege', band: '1.25m', lo: 219 * MHZ, hi: 220 * MHZ,
        classes: ['technician', 'general', 'advanced', 'extra'] },
      { layer: 'privilege', band: '1.25m', lo: 222 * MHZ, hi: 225 * MHZ,
        classes: ['technician', 'general', 'advanced', 'extra'] },
      { layer: 'emission', band: '40m', lo: 7 * MHZ, hi: 7.1 * MHZ, modes: ['RTTY', 'data'] },
      { layer: 'emission', band: '1.25m', lo: 219 * MHZ, hi: 220 * MHZ, modes: ['data'] },
    ],
  };
}

test('MHz text drops trailing zeros and never rounds', () => {
  assert.strictEqual(BP.mhz(146520000), '146.52');
  assert.strictEqual(BP.mhz(1240000000), '1240');
  assert.strictEqual(BP.mhz(24890000), '24.89');
  assert.strictEqual(BP.mhz(5351500), '5.3515');
});

test('amateur bands only, highest frequency first', () => {
  assert.deepStrictEqual(BP.amateurBands(plan()).map((b) => b.id), ['1.25m', '2m', '12m', '40m']);
});

test('the licence badge is the lowest class holding any privilege in the band', () => {
  assert.strictEqual(BP.licenseBadge(plan(), '40m'), 'Tech+');   // the legacy page said General+
  assert.strictEqual(BP.licenseBadge(plan(), '12m'), 'General+');
});

test('a plan without privileges has no badge rather than a wrong one', () => {
  const p = plan();
  p.entries = p.entries.filter((e) => e.layer !== 'privilege');
  assert.strictEqual(BP.licenseBadge(p, '40m'), null);
});

test('rows break where the plan says, labels alternate starting below', () => {
  const rows = BP.rows(plan(), '2m');
  assert.deepStrictEqual(rows.map((r) => [r.lo, r.hi]), [[144 * MHZ, 146 * MHZ], [146 * MHZ, 148 * MHZ]]);
  assert.deepStrictEqual(rows[0].segments.map((s) => s.side), ['below', 'above']);
  assert.deepStrictEqual(rows[0].ticks.map((t) => [t.hz, t.side]),
    [[144 * MHZ, 'below'], [144.3 * MHZ, 'above'], [146 * MHZ, 'below']]);
});

test('extra ticks and spots land in their own row', () => {
  const second = BP.rows(plan(), '2m')[1];
  assert.ok(second.ticks.some((t) => t.hz === 147 * MHZ));
  assert.deepStrictEqual(second.spots.map((s) => s.label), ['146.52']);
  assert.deepStrictEqual(BP.rows(plan(), '2m')[0].spots, []);
});

test('a stretch with no sub-band is filled, and says whether amateurs may use it', () => {
  // 1.25 m: 219-220 has privileges but no sub-band; 220-222 is no amateur
  // allocation at all; 222-225 is planned.
  const segs = BP.rows(plan(), '1.25m')[0].segments;
  assert.deepStrictEqual(segs.map((s) => [s.lo, s.hi, s.kind]), [
    [219 * MHZ, 220 * MHZ, 'none'],
    [220 * MHZ, 222 * MHZ, 'none'],
    [222 * MHZ, 225 * MHZ, 'fm-repeater'],
  ]);
  assert.notStrictEqual(segs[0].label, segs[1].label);
});

test('privileges clipped to a range, for a segment detail', () => {
  assert.deepStrictEqual(BP.privilegesIn(plan(), '40m', 7 * MHZ, 7.125 * MHZ).map((p) => [p.lo, p.hi, p.classes]), [
    [7 * MHZ, 7.025 * MHZ, ['Amateur Extra']],
    [7.025 * MHZ, 7.125 * MHZ, ['Technician', 'General', 'Advanced', 'Amateur Extra']],
  ]);
});

test('lookup finds the spot, the segment, and who may transmit there', () => {
  const p = plan();
  assert.strictEqual(BP.lookup(p, 146520000).spot.label, '146.52');
  const cw = BP.lookup(p, 7010000);
  assert.strictEqual(cw.band.id, '40m');
  assert.strictEqual(cw.segment.label, 'CW');
  assert.deepStrictEqual(cw.classes, ['Amateur Extra']);
  assert.deepStrictEqual(cw.modes, ['RTTY', 'data']);
  assert.deepStrictEqual(BP.lookup(p, 7050000).classes,
    ['Technician', 'General', 'Advanced', 'Amateur Extra']);
});

test('lookup outside every amateur band is null -- a weather band is not one', () => {
  assert.strictEqual(BP.lookup(plan(), 162550000), null);
  assert.strictEqual(BP.lookup(plan(), 150 * MHZ), null);
});

test('frequency groups follow the ITU names', () => {
  assert.strictEqual(BP.group(7 * MHZ), 'HF');
  assert.strictEqual(BP.group(1.8 * MHZ), 'HF');      // 160 m is an HF band by amateur usage
  assert.strictEqual(BP.group(222 * MHZ), 'VHF');     // the legacy page filed 1.25 m under UHF
  assert.strictEqual(BP.group(1240 * MHZ), 'UHF');
  assert.strictEqual(BP.group(0.1357 * MHZ), 'LF/MF');  // 2200 m
  assert.strictEqual(BP.group(10368 * MHZ), 'SHF');
  assert.strictEqual(BP.group(47000 * MHZ), 'EHF');
});

/* ── RADIO: the strip and the readout ───────────────────────────────────────
   RADIO shows every band, not only the amateur ones, so these two read the
   whole plan -- and the services must never leak back into the Band Plan
   page's amateurBands(), which the test above already pins. */

test('strip: what falls inside a window, clipped to it', () => {
  const s = BP.strip(plan(), 145.9 * MHZ, 147.1 * MHZ);
  assert.deepStrictEqual(s.bands.map((b) => [b.id, b.lo, b.hi, b.amateur]),
    [['2m', 145.9 * MHZ, 147.1 * MHZ, true]]);
  assert.deepStrictEqual(s.uses.map((u) => [u.label, u.lo, u.hi]), [
    ['Satellite', 145.9 * MHZ, 146 * MHZ],
    ['FM Repeater', 146 * MHZ, 147.1 * MHZ],
  ]);
  assert.deepStrictEqual(s.spots.map((x) => x.label), ['146.52']);
});

test('strip: services beside each other, and a spot at the very edge', () => {
  const s = BP.strip(plan(), 161.4 * MHZ, 162.6 * MHZ);
  assert.deepStrictEqual(s.bands.map((b) => [b.id, b.amateur]), [['marine-vhf', false], ['noaa-wx', false]]);
  assert.deepStrictEqual(s.bands[0].hi, 162025000);
  assert.deepStrictEqual(s.spots.map((x) => x.label), ['AIS 2', 'WX1']);
  assert.deepStrictEqual(s.uses, []);
});

test('strip: an empty window is empty, not an error', () => {
  const s = BP.strip(plan(), 300 * MHZ, 301.2 * MHZ);
  assert.deepStrictEqual([s.bands, s.uses, s.spots], [[], [], []]);
  assert.deepStrictEqual(BP.strip(null, 0, 1), { bands: [], uses: [], spots: [] });
});

test('describe: an amateur frequency is band, use and who may transmit there', () => {
  assert.strictEqual(BP.describe(plan(), 147 * MHZ), '2 m · FM Repeater · Tech+');
  assert.strictEqual(BP.describe(plan(), 7010000), '40 m · CW · Extra');
});

test('describe: a calling frequency adds what it is for', () => {
  assert.strictEqual(BP.describe(plan(), 146520000), '2 m · FM Repeater · Tech+ · FM Calling');
});

test('describe: a service is its name, and a channel its label', () => {
  assert.strictEqual(BP.describe(plan(), 162500000), 'NOAA WX');
  assert.strictEqual(BP.describe(plan(), 162550000), 'NOAA WX · WX1');
  assert.strictEqual(BP.describe(plan(), 151820000), 'MURS');
});

test('describe: a spot named only by its frequency says what it is for instead', () => {
  const p = plan();
  p.entries.push({ layer: 'band', kind: 'aviation', id: 'air-voice', label: 'Air band',
                   lo: 118 * MHZ, hi: 136975000 });
  p.entries.push({ layer: 'spot', band: 'air-voice', kind: 'channel', label: '121.500',
                   detail: 'Emergency and distress', lo: 121500000, hi: 121500000 });
  assert.strictEqual(BP.describe(p, 121500000), 'Air band \u00b7 Emergency and distress');
});

test('describe: between allocations there is nothing to say', () => {
  assert.strictEqual(BP.describe(plan(), 300 * MHZ), null);
  assert.strictEqual(BP.describe(null, 146520000), null);
});
