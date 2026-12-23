// The satellites page's pure parts: the map's geometry (plugins/satellites/web/map/geo.js)
// and the roster's views, filters and order (roster-model.js).
import test from 'node:test';
import assert from 'node:assert';

const G = await import('../../src/oasis/plugins/satellites/web/map/geo.js');
const R = await import('../../src/oasis/plugins/satellites/web/map/roster-model.js');

const near = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test('a line across the date line is unwrapped into one run', () => {
  assert.deepEqual(G.unwrap([[0, 170], [1, 179], [2, -178], [3, -170]]), [[0, 170], [1, 179], [2, 182], [3, 190]]);
  assert.deepEqual(G.unwrap([[0, -170], [0, 175]]), [[0, -170], [0, -185]]);
  assert.equal(G.path([[0, 0], [10, 10]]), 'M180.00 90.00L190.00 80.00');
  assert.equal(G.path([[0, 0]], 360, true), 'M540.00 90.00Z');
});

test('the footprint grows with height and shrinks with the floor', () => {
  const iss = G.footprintRadius(420) * 180 / Math.PI;
  near(iss, 20.3, 0.2);                                  // ISS: about 2,250 km to the horizon
  assert.ok(G.footprintRadius(420, 10) < G.footprintRadius(420));
  assert.ok(G.footprintRadius(20000) > G.footprintRadius(800));
  const ring = G.footprintRing(45, 25, 420);
  assert.equal(ring.length, 97);
  for (const [lat] of ring) assert.ok(lat > 20 && lat < 70);
});

test('a footprint over a pole closes over it', () => {
  assert.equal(G.poleInside(80, 800), 90);
  assert.equal(G.poleInside(-85, 800), -90);
  assert.equal(G.poleInside(10, 800), 0);
  const area = G.footprintArea(80, 0, 800);
  assert.equal(area[0][0], 90);
  assert.equal(area[area.length - 1][0], 90);
  const lons = area.map((p) => p[1]);
  assert.ok(Math.max(...lons) - Math.min(...lons) >= 359);
  assert.equal(G.footprintArea(10, 0, 800).length, 97);       // no pole: the ring as it is
});

test('the sky plot: the zenith in the centre, north up, east right, the horizon on the rim', () => {
  assert.deepEqual(G.skyXY(123, 90, 50), [0, -0]);
  const n = G.skyXY(0, 0, 50); near(n[0], 0); near(n[1], -50);
  const e = G.skyXY(90, 45, 50); near(e[0], 25); near(e[1], 0);
  const below = G.skyXY(0, -5, 50); near(below[1], -50);
});

test('a position between two computed ones, the short way round the date line', () => {
  const tr = { t0: 100, step: 10, points: [[0, 179, 400, 350, 10, 900], [2, -179, 402, 10, 20, 800]] };
  const mid = G.between(tr, 105);
  near(mid[0], 1); near(Math.abs(mid[1]), 180); near(mid[3], 0); near(mid[4], 15);
  assert.equal(G.between(tr, 99), null);
  assert.equal(G.between(tr, 111), null);
  assert.deepEqual(G.between(tr, 110), [2, -179, 402, 10, 20, 800]);
});

const ROSTER = [
  { norad: 7530, name: 'OSCAR 7', designator: 'AO-7', orbit: 'LEO', labels: ['LINEAR', 'SSB'], downlinks: [{ freq_mhz: 145.9775 }] },
  { norad: 25544, name: 'ISS', designator: null, orbit: 'LEO', labels: ['VOICE', 'FM', 'CREWED'], downlinks: [{ freq_mhz: 437.8 }] },
  { norad: 33591, name: 'NOAA 19', designator: null, orbit: 'LEO', labels: ['WEATHER'], downlinks: [{ freq_mhz: 137.1 }] },
  { norad: 1, name: 'MOLNIYA', designator: null, orbit: 'HEO', labels: ['DATA'], downlinks: [] },
];
const NOW = 1_000_000;
const PASSES = {
  7530: [{ aos: NOW - 600, los: NOW - 60, max_el: 50 }, { aos: NOW + 7200, los: NOW + 7800, max_el: 20 }],
  25544: [{ aos: NOW - 120, los: NOW + 300, max_el: 60 }],
  33591: [{ aos: NOW + 1800, los: NOW + 2600, max_el: 40 }],
};

test('the next pass is the one under way or the first ahead', () => {
  assert.equal(R.nextPass(PASSES[7530], NOW).aos, NOW + 7200);
  assert.equal(R.nextPass(PASSES[25544], NOW).aos, NOW - 120);
  assert.equal(R.nextPass([], NOW), null);
});

test('a pass puts its satellite in a section of the roster', () => {
  assert.equal(R.section(PASSES[25544][0], NOW), 'up');
  assert.equal(R.section({ aos: NOW + 600, los: NOW + 1200 }, NOW), 'soon');       // 10 minutes: still a tile
  assert.equal(R.section({ aos: NOW + 601, los: NOW + 1200 }, NOW), 'hour');
  assert.equal(R.section(PASSES[33591][0], NOW), 'hour');
  assert.equal(R.section(PASSES[7530][1], NOW), 'later');
  assert.equal(R.section(null, NOW), 'none');
});

test('views, search, filters and order', () => {
  const base = { roster: ROSTER, passes: PASSES, monitored: [7530, 33591], now: NOW };
  assert.deepEqual(R.rows(base).map((r) => r.norad), [25544, 33591, 7530, 1]);       // under way first, none last
  assert.deepEqual(R.rows({ ...base, view: 'mon' }).map((r) => r.norad), [33591, 7530]);
  assert.deepEqual(R.byName([{ name: 'iss' }, { name: 'AO-91' }, { name: 'AO-7' }]).map((r) => r.name), ['AO-7', 'AO-91', 'iss']);   // ALL: A to Z, numbers as numbers
  assert.deepEqual(R.rows({ ...base, search: 'ao-7' }).map((r) => r.norad), [7530]);
  assert.deepEqual(R.rows({ ...base, search: '25544' }).map((r) => r.name), ['ISS']);
  assert.deepEqual(R.rows({ ...base, filters: { kinds: ['weather', 'crewed'] } }).map((r) => r.norad), [25544, 33591]);
  assert.deepEqual(R.rows({ ...base, filters: { kinds: ['voice'] } }).map((r) => r.norad), [25544]);     // by any label: the ISS is white, and voice
  assert.deepEqual(R.rows({ ...base, filters: { kinds: ['data'] } }).map((r) => r.norad), [1]);
  assert.deepEqual(R.rows({ ...base, filters: { bands: ['2m'] } }).map((r) => r.norad), [7530]);
  assert.deepEqual(R.rows({ ...base, filters: { labels: ['WEATHER'], orbits: ['HEO'] } }).map((r) => r.norad), [25544, 33591, 7530, 1]);   // old keys kept in a browser: ignored
  assert.equal(R.rows(base)[2].monitored, true);
  assert.deepEqual(R.rows(base).map((r) => r.section), ['up', 'hour', 'later', 'none']);
  assert.equal(R.filterCount({ kinds: ['voice'], bands: ['2m', 'wx'] }), 3);
  assert.equal(R.filterCount({}), 0);
});

test('range rate and Doppler from the computed ranges', () => {
  const tr = { t0: 100, step: 10, points: [[0, 0, 420, 0, 10, 1000], [0, 0, 420, 0, 20, 940], [0, 0, 420, 0, 25, 920]] };
  near(G.rangeRate(tr, 105), -6);
  near(G.rangeRate(tr, 115), -2);
  assert.equal(G.rangeRate(tr, 99), null);
  near(G.doppler(145.8, -6), 145.8e3 * 6 / G.C_KMS);          // coming closer: heard higher
  assert.ok(G.doppler(437.8, 5) < 0);
});

test('the compass point', () => {
  assert.equal(R.compass(0), 'N');
  assert.equal(R.compass(359), 'N');
  assert.equal(R.compass(135), 'SE');
  assert.equal(R.compass(-90), 'W');
});

test('which downlinks can be heard, as the listening daemon says (listen_api.py)', () => {
  assert.deepEqual(['FM', 'FMN', 'AFSK', 'GMSK USP', 'SSTV', 'APT'].map(R.listenMode), Array(6).fill('NFM'));
  assert.deepEqual(['USB', 'SSB', 'LSB', 'CW', 'DSB'].map(R.listenMode), ['USB', 'USB', 'LSB', 'CW', 'USB']);
  assert.deepEqual(['BPSK', 'LoRa', '', null].map(R.listenMode), Array(4).fill(null));
  assert.equal(R.listenMode('LRPT'), 'WFM');                    // Meteor: its IQ recorded, as listen_api.py
});

test('a satellite is drawn in its most telling label', () => {
  assert.equal(R.kindOf({ labels: ['VOICE', 'FM', 'CREWED'] }), 'crewed');
  assert.equal(R.kindOf({ labels: ['LINEAR', 'SSB', 'DATA'] }), 'linear');
  assert.equal(R.kindOf({ labels: ['DATA', 'APRS'] }), 'aprs');
  assert.equal(R.kindOf({ labels: ['WEATHER'] }), 'weather');
  assert.equal(R.kindOf({ labels: [] }), 'data');
  assert.equal(R.kindOfLabel('FM'), 'voice');
});

test('only the filter options some satellite has are offered', () => {
  const p = R.present(ROSTER);
  assert.deepEqual(p.bands, [{ v: '2m', n: 1 }, { v: '70cm', n: 1 }, { v: 'wx', n: 1 }]);     // no 23 cm bird
  assert.deepEqual(p.kinds, [{ v: 'crewed', n: 1 }, { v: 'voice', n: 1 }, { v: 'linear', n: 1 }, { v: 'weather', n: 1 }, { v: 'data', n: 1 }]);
});

test('a filter pressed: on, off, and every one chosen is none', () => {
  assert.deepEqual(R.toggle([], 'aprs', ['aprs', 'sstv', 'data']), ['aprs']);
  assert.deepEqual(R.toggle(['aprs'], 'aprs', ['aprs', 'sstv']), []);
  assert.deepEqual(R.toggle(['aprs'], 'sstv', ['aprs', 'sstv']), []);
  assert.deepEqual(R.toggle(undefined, 'wx', ['2m', 'wx']), ['wx']);
});

test('the map fills the width and cuts the latitudes round the station', () => {
  assert.deepEqual(G.fitView(2, 47), [0, 0, 360, 180]);              // 2:1, the whole world
  assert.deepEqual(G.fitView(1.5, 47), [0, 0, 360, 180]);            // taller: the whole world, bands above and below
  assert.deepEqual(G.fitView(3, 0), [0, 30, 360, 120]);              // centred on the equator
  assert.deepEqual(G.fitView(3, 47.5), [0, 0, 360, 120]);            // 47.5 N: up to the north pole, no further
  assert.deepEqual(G.fitView(4, 20), [0, 25, 360, 90]);
  assert.deepEqual(G.fitView(3, -80), [0, 60, 360, 120]);
});

test('the floor is the skyline or the minimum elevation, the higher', () => {
  const mask = { step: 2, mask: Array(180).fill(0) };
  mask.mask[45] = 8; mask.mask[46] = 6;                           // 90 and 92 degrees
  near(G.skyline(mask, 91), 7);
  near(G.skyline(mask, 451), 7);                                  // round the circle
  near(G.skyline(mask, -269), 7);
  assert.equal(G.skyline(null, 91), 0);
  assert.equal(G.floorAt(mask, 90, 3), 8);
  assert.equal(G.floorAt(mask, 200, 3), 3);
  assert.equal(G.floorAt(null, 200, 10), 10);
});

test('zoomed, the view is centred on the station, past the date line if need be', () => {
  assert.deepEqual(G.fitView(2, 45, -100, 110), [25, 17.5, 110, 55]);
  assert.deepEqual(G.fitView(2, 45, 170, 110), [295, 17.5, 110, 55]);         // runs past +180
  assert.deepEqual(G.fitView(0.5, 0, 0, 110), [125, 0, 110, 180]);           // a tall box: every latitude
  assert.equal(G.nearX(-175, 340), 365);                                       // drawn in the copy east of the line
  assert.equal(G.nearX(10, 190), 190);
});

const L = await import('../../src/oasis/plugins/satellites/web/map/labels.js');

test('a name alone goes above its bird', () => {
  const out = L.placeLabels([{ id: 1, x: 100, y: 100, size: 22, text: 'SO-50' }], [{ x: 100, y: 100, size: 22 }], 11);
  assert.equal(out[1].place, 'above');
  assert.equal(out[1].anchor, 'middle');
  assert.ok(out[1].y < 100);
});

test('names of birds close together are staggered, the first placed keeps above', () => {
  const birds = [{ x: 100, y: 100, size: 33 }, { x: 104, y: 108, size: 33 }, { x: 98, y: 116, size: 22 }];
  const items = [{ id: 'a', ...birds[0], text: 'AO-7' }, { id: 'b', ...birds[1], text: 'NETSAT 1' }, { id: 'c', ...birds[2], text: 'EO-80' }];
  const out = L.placeLabels(items, birds, 11);
  assert.equal(out.a.place, 'above');
  const places = new Set(Object.values(out).map((o) => `${Math.round(o.x)},${Math.round(o.y)},${o.anchor}`));
  assert.equal(places.size, 3);
  assert.notEqual(out.b.place, 'above');
});

test('a name keeps last time\'s place while it still fits', () => {
  const birds = [{ x: 100, y: 100, size: 22 }];
  const out = L.placeLabels([{ id: 1, x: 100, y: 100, size: 22, text: 'ISS' }], birds, 11, { 1: 'right' });
  assert.equal(out[1].place, 'right');
});
