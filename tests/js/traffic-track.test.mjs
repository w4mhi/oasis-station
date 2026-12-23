// plugins/traffic/web/panel/track-model.js: an aircraft's track as data.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { clean, flText, flights, phases, phaseOf, prepare, rangeFor, ringStep } from '../../src/oasis/plugins/traffic/web/panel/track-model.js';

const STN = { lat: 45, lon: 25 };

test('points are placed in the station\'s unit from the station, north up', () => {
  // One degree of latitude: 111.19 km, 69.09 mi (no nautical miles: the maintainer's call, 2026-10-05).
  const [north, east] = prepare([{ t: 0, lat: 46, lon: 25 }, { t: 10, lat: 45, lon: 26 }], STN, 'km');
  assert.ok(Math.abs(north.y - 111.19) < 0.1 && Math.abs(north.x) < 1e-9);
  assert.ok(Math.abs(north.brg) < 1e-9);
  assert.ok(Math.abs(east.brg - 90) < 1e-9);
  assert.ok(Math.abs(east.dist - 111.19 * Math.cos(Math.PI / 4)) < 0.1);
  const [mi] = prepare([{ t: 0, lat: 46, lon: 25 }], STN, 'mi');
  assert.ok(Math.abs(mi.dist - 69.09) < 0.1);
  assert.equal(prepare([{ t: 0, lat: 46, lon: 25 }], STN)[0].dist, mi.dist);    // miles unless told km
});

test('without the station, the first position is the centre', () => {
  const [a] = prepare([{ t: 0, alt_ft: 100 }, { t: 1, lat: 45, lon: 25 }], null);
  assert.equal(a.x, undefined);
  assert.equal(prepare([{ t: 1, lat: 45, lon: 25 }], null)[0].dist, 0);
});

test('a silence over 90 s is a gap', () => {
  const p = prepare([{ t: 0 }, { t: 60 }, { t: 151 }], STN);
  assert.deepEqual(p.map((x) => x.gap), [false, false, true]);
});

test('vertical speed is ADS-B\'s, or worked out over 20 s, never across a gap', () => {
  const p = prepare([{ t: 0, alt_ft: 1000 }, { t: 10, alt_ft: 1200 }, { t: 30, alt_ft: 2000, vrate_fpm: 1500 },
    { t: 40, alt_ft: 2400 }, { t: 200, alt_ft: 3000 }], STN);
  assert.equal(p[1].vs, null);
  assert.equal(p[2].vs, 1500);
  assert.equal(p[3].vs, Math.round((1200 / 30) * 60));
  assert.equal(p[4].vs, null);
});

test('phases: climb, level, descent, a short bump folded in', () => {
  assert.equal(phaseOf(301), 'climb');
  assert.equal(phaseOf(-301), 'descent');
  assert.equal(phaseOf(300), 'level');
  assert.equal(phaseOf(null), 'level');
  const vs = [1500, 1500, 1500, 1500, 0, 0, 0, -800, 0, 0, 0, -2000, -2000, -2000, -2000];
  const pts = vs.map((v, i) => ({ t: i * 10, vs: v }));
  const runs = phases(pts);
  assert.deepEqual(runs.map((s) => [s.phase, s.a, s.b]), [['climb', 0, 3], ['level', 4, 10], ['descent', 11, 14]]);
  assert.equal(pts[7].phase, 'level');
});

test('a short first run takes the next phase', () => {
  const pts = [0, 2000, 2000, 2000, 2000, 2000].map((v, i) => ({ t: i * 10, vs: v }));
  assert.deepEqual(phases(pts).map((s) => [s.phase, s.a, s.b]), [['climb', 0, 5]]);
});

test('ranges and rings', () => {
  assert.equal(rangeFor(3), 5);
  assert.equal(rangeFor(19.5), 40);
  assert.equal(rangeFor(900), 250);
  assert.equal(ringStep(40), 10);
  assert.equal(flText(36000), '360');
  assert.equal(flText(950), '010');
  assert.equal(flText(-50), '000');
});


// From A5E29A on .46 (2026-10-09): four flights over three days, a third of
// its records repeating the last position, two altitude decodes far off.
test('the same airframe on another day is another flight', () => {
  const recs = [{ t: 0 }, { t: 600 }, { t: 600 + 1201 }, { t: 2000 }, { t: 40000 }];
  assert.deepEqual(flights(recs).map((f) => f.map((r) => r.t)), [[0, 600], [1801, 2000], [40000]]);
  assert.deepEqual(flights([]), []);
});

test('a repeated position leaves the path, and the path across it is dashed', () => {
  const recs = [
    { t: 0, lat: 41.58402, lon: -72.9412, alt_ft: 11475, speed_kt: 339 },
    { t: 7, lat: 41.58402, lon: -72.9412, alt_ft: 11625, speed_kt: 339 },     // stale
    { t: 12, lat: 41.58402, lon: -72.9412, alt_ft: 11775, speed_kt: 339 },    // stale
    { t: 120, lat: 41.5775, lon: -72.8, alt_ft: 12025, speed_kt: 339 },       // new, 120 s after the last new one
    { t: 121, lat: 41.5773, lon: -72.799, alt_ft: 12050, speed_kt: 339 },
  ];
  const c = clean(recs);
  assert.deepEqual(c.map((r) => !!r.stale), [false, true, true, false, false]);
  const pts = prepare(c, { lat: 41.6, lon: -73 }, 'mi');
  assert.deepEqual(pts.map((p) => p.x != null), [true, false, false, true, true]);
  assert.deepEqual(pts.map((p) => !!p.pgap), [false, false, false, true, false]);
  assert.deepEqual(pts.map((p) => p.gap), [false, false, false, true, false]);   // the profile keeps its own gaps
});

test('an altitude decode far from its window\'s median takes it; the table keeps what was heard', () => {
  const alts = [10675, 23125, 10700, 10700, 10775, 450, 10850];
  const c = clean(alts.map((a, i) => ({ t: i, alt_ft: a })));
  assert.deepEqual(c.map((r) => r.alt_ft), [10675, 10700, 10700, 10700, 10775, 10737.5, 10850]);
  assert.deepEqual(c.map((r) => r.raw_alt), alts);
  assert.deepEqual(c.map((r) => !!r.alt_spike), [false, true, false, false, false, true, false]);
  assert.equal(clean([{ t: 0, alt_ft: 5000 }, { t: 1, alt_ft: 9000 }])[1].alt_ft, 9000);   // too few neighbours: kept
});

test('a position no aircraft could reach is left out, the next good one kept', () => {
  const c = clean([
    { t: 0, lat: 41.5, lon: -73, speed_kt: 300 },
    { t: 2, lat: 42.5, lon: -73, speed_kt: 300 },          // 111 km in 2 s
    { t: 4, lat: 41.5005, lon: -73.003, speed_kt: 300 },
  ]);
  assert.deepEqual(c.map((r) => !!r.outlier), [false, true, false]);
});

test('a stale position keeps its distance and bearing, off the path', () => {
  // The last record repeats the one before it (the decoder holds the last position): the
  // readout's FROM STATION read "–" while the records said 13.3 mi.
  const [fresh, stale, odd] = prepare([{ t: 0, lat: 46, lon: 25 }, { t: 30, lat: 46, lon: 25, stale: true },
    { t: 60, lat: 80, lon: 25, outlier: true }], STN, 'km');
  assert.ok(Math.abs(stale.dist - fresh.dist) < 1e-9 && Math.abs(stale.brg - fresh.brg) < 1e-9);
  assert.equal(stale.x, undefined);
  assert.equal(odd.dist, undefined);
});
