// The traffic map's decisions (plugins/traffic/web/map/map-model.js,
// aircraft-shapes.js) and the rows it shares with TRAFFIC (web/list/store.js).
import test from 'node:test';
import assert from 'node:assert';

const M = await import('../../src/oasis/plugins/traffic/web/map/map-model.js');
const S = await import('../../src/oasis/plugins/traffic/web/map/aircraft-shapes.js');
const store = await import('../../src/oasis/plugins/traffic/web/list/store.js');
const L = await import('../../src/oasis/plugins/traffic/web/list/list-model.js');

const MAPS = [
  { source: 'graywolf', name: 'protomaps', kind: 'other', size: 10 },
  { source: 'graywolf', name: 'wa', kind: 'omt', size: 20, bounds: [-125, 45, -116, 49.1] },
  { source: 'station', name: 'broken', kind: 'unreadable', size: 3 },
  { source: 'station', name: 'or', kind: 'omt', size: 30, bounds: [-125, 41.9, -116.4, 46.3] },
];

test('only an OpenMapTiles archive can be chosen; each region names its source', () => {
  const r = M.regionsOf(MAPS);
  assert.deepEqual(r.map((x) => [x.value, x.usable]),
    [['graywolf/protomaps', false], ['graywolf/wa', true], ['station/broken', false], ['station/or', true]]);
  assert.deepEqual(M.regionsOf(undefined), []);
});

test('the remembered region wins while it is there and usable, else the first usable, else none', () => {
  const r = M.regionsOf(MAPS);
  assert.equal(M.pickRegion(r, 'station/or').value, 'station/or');
  assert.equal(M.pickRegion(r, 'graywolf/protomaps').value, 'graywolf/wa');     // never a map that draws blank
  assert.equal(M.pickRegion(r, 'graywolf/gone').value, 'graywolf/wa');
  assert.equal(M.pickRegion(r, null).value, 'graywolf/wa');
  assert.equal(M.pickRegion(M.regionsOf(MAPS.filter((m) => m.kind !== 'omt')), 'graywolf/protomaps'), null);
  assert.equal(M.pickRegion([], 'x'), null);
});

test('a region fits to its bounds, and an archive with none or nonsense is not fitted', () => {
  assert.deepEqual(M.boundsOf(M.regionsOf(MAPS)[1]), [[-125, 45], [-116, 49.1]]);
  assert.equal(M.boundsOf({ bounds: [0, 0, 0, 0] }), null);
  assert.equal(M.boundsOf({}), null);
  assert.equal(M.boundsOf(null), null);
});

test('with no map the style is the background and the glyphs alone', () => {
  const style = { version: 8, glyphs: 'http://pi/vendor/fonts/{fontstack}/{range}.pbf', sources: { basemap: {} },
    layers: [{ id: 'background', type: 'background' }, { id: 'water-poly-fill', source: 'basemap' }] };
  assert.deepEqual(M.bareStyle(style), { version: 8, glyphs: style.glyphs, sources: {}, layers: [style.layers[0]] });
});

test('?focus= names a station key, trimmed; nothing or too long is no focus', () => {
  assert.equal(M.focusOf('?focus=aprs.N0CALL-9'), 'aprs.N0CALL-9');
  assert.equal(M.focusOf('?zoom=3&focus=%20adsb.a1b2c3%20'), 'adsb.a1b2c3');
  assert.equal(M.focusOf('?focus='), null);
  assert.equal(M.focusOf(''), null);
  assert.equal(M.focusOf(`?focus=${'x'.repeat(121)}`), null);
});

const NOW = 1_000_000;
const ROWS = [
  { key: 'aprs.N0CALL', type: 'station', source: 'aprs', call: 'N0CALL', symbol: '/>', lat: 47, lon: -122, live: true, heard_at: NOW - 30 },
  { key: 'aprs.OBJ', type: 'object', source: 'aprs', call: 'OBJ', symbol: 'S#', lat: 47.1, lon: -122.1, live: false, heard_at: NOW - 30 },
  { key: 'aprs.OLD', type: 'station', source: 'aprs', call: 'OLD', symbol: '/-', lat: 47.2, lon: -122.2, live: true, heard_at: NOW - 4000 },
  { key: 'aprs.NOPOS', type: 'station', source: 'aprs', call: 'NOPOS', symbol: '/>', lat: null, lon: null, live: true, heard_at: NOW },
  { key: 'adsb.a1', type: 'aircraft', source: 'adsb', hex: 'A1', call: 'abc123', category: 'A3', alt_ft: 30000, course: 90,
    lat: 47.5, lon: -122.5, live: true, heard_at: NOW - 10 },
  { key: 'adsb.a2', type: 'aircraft', source: 'adsb', hex: 'A2', call: 'A2', military: 'suspected', alt_ft: 41000,
    lat: 47.6, lon: -122.6, live: true, heard_at: NOW - 90, emergency: true },
  { key: 'adsb.gone', type: 'aircraft', source: 'adsb', hex: 'A3', lat: 47.7, lon: -122.7, live: false, heard_at: NOW - 10 },
  { key: 'adsb.ground', type: 'aircraft', source: 'adsb', hex: 'A4', call: 'GND1', on_ground: true, lat: 47.8, lon: -122.8,
    live: true, heard_at: NOW - 5 },
  { key: 'nwr.x', type: 'alert', lat: 47, lon: -122, live: true, heard_at: NOW },
];

test('stations and objects with a position, their symbol as the image, dimmed like the list', () => {
  const fc = M.stationFeatures(ROWS, NOW);
  assert.equal(fc.type, 'FeatureCollection');
  assert.deepEqual(fc.features.map((f) => [f.properties.key, f.properties.icon, f.properties.stale]),
    [['aprs.N0CALL', 'aprs:/>', 0], ['aprs.OBJ', 'aprs:S#', 1], ['aprs.OLD', 'aprs:/-', 1]]);
  assert.deepEqual(fc.features[0].geometry, { type: 'Point', coordinates: [-122, 47] });
  assert.equal(fc.features[0].properties.label, 'N0CALL');
  assert.equal(M.stationImage(undefined), 'aprs:/-');
});

test('aircraft the bus still holds, shaped, coloured by altitude and turned to the course', () => {
  const colour = (alt) => (alt === 'ground' ? 'G' : `c${alt}`);
  const fc = M.aircraftFeatures(ROWS, NOW, colour);
  assert.deepEqual(fc.features.map((f) => f.properties.key), ['adsb.a1', 'adsb.a2', 'adsb.ground']);
  const [a1, a2, gnd] = fc.features.map((f) => f.properties);
  assert.deepEqual([a1.icon, a1.course, a1.stale, a1.label], ['ac:big:f:c30000', 90, 0, 'ABC123']);
  assert.deepEqual([a2.icon, a2.course, a2.stale, a2.label], ['ac:mil:h:c41000', 0, 1, 'A2 ⚠']);
  assert.equal(gnd.icon, 'ac:big:f:G');
});

test('an image id says how to draw it', () => {
  assert.deepEqual(M.parseImage('aprs:\\^'), { kind: 'station', symbol: '\\^' });
  assert.deepEqual(M.parseImage('ac:heli:f:#00ff00'), { kind: 'aircraft', shape: { key: 'heli', filled: true }, colour: '#00ff00' });
  assert.deepEqual(M.parseImage(M.aircraftImage({ key: 'mil', filled: false }, '#b8c4d0')).shape, { key: 'mil', filled: false });
  assert.equal(M.parseImage('home'), null);
});

test('the aircraft shape: a known category wins, then military confirmed or suspected, else the big jet', () => {
  assert.deepEqual(S.shapeFor({ category: 'A1' }), { key: 'small', filled: true });
  assert.deepEqual(S.shapeFor({ category: 'A7', military: 'confirmed' }), { key: 'heli', filled: true });
  assert.deepEqual(S.shapeFor({ category: 'B2' }), { key: 'glider', filled: true });
  assert.deepEqual(S.shapeFor({ category: 'C1' }), { key: 'ground', filled: true });
  assert.deepEqual(S.shapeFor({ military: 'confirmed' }), { key: 'mil', filled: true });
  assert.deepEqual(S.shapeFor({ military: 'suspected' }), { key: 'mil', filled: false });
  assert.deepEqual(S.shapeFor({ category: 'A0' }), { key: 'big', filled: true });
  for (const key of Object.values(S.CATEGORY_SHAPE)) assert.ok(S.AC_SHAPES[key].paths.length, key);
});

test('the range rings: a circle each in the station unit, labelled at the top', () => {
  const fc = M.ringFeatures(47, -122, 'imperial', 8);
  const lines = fc.features.filter((f) => f.geometry.type === 'LineString');
  const labels = fc.features.filter((f) => f.geometry.type === 'Point').map((f) => f.properties.label);
  assert.equal(lines.length, M.RINGS.length);
  assert.deepEqual(labels, M.RINGS.map((n) => `${n} mi`));
  assert.equal(lines[0].geometry.coordinates.length, 9);
  assert.deepEqual(lines[0].geometry.coordinates[0], lines[0].geometry.coordinates[8]);
  // 10 mi north is 16.09 km: about 0.1447 degrees of latitude
  assert.ok(Math.abs(lines[0].geometry.coordinates[0][1] - 47.1447) < 0.001);
  assert.deepEqual(M.ringFeatures(47, -122, 'metric').features.filter((f) => f.properties.label).map((f) => f.properties.label),
    M.RINGS.map((n) => `${n} km`));
  assert.deepEqual(M.ringFeatures(null, null, 'metric').features, []);
});

test('destination wraps the antimeridian', () => {
  const [lon, lat] = M.destination(0, 179.9, 50, 90);
  assert.ok(lon < -179 && Math.abs(lat) < 0.01, `${lon},${lat}`);
});

test('the store: the bus updates a row in place, gone keeps it as not heard; history fills only what is older', () => {
  const rows = new Map();
  assert.equal(store.heard(rows, { topic: 'traffic.aprs.N0CALL', data: { call: 'N0CALL', heard_at: 10 } }), 'aprs.N0CALL');
  store.heard(rows, { topic: 'traffic.aprs.N0CALL', data: { call: 'N0CALL', heard_at: 20, lat: 1 } });
  assert.deepEqual(rows.get('aprs.N0CALL'), { call: 'N0CALL', heard_at: 20, lat: 1, key: 'aprs.N0CALL', live: true, first_heard: 10 });
  store.heard(rows, { topic: 'traffic.aprs.N0CALL', data: { gone: true } });
  assert.equal(rows.get('aprs.N0CALL').live, false);
  store.heard(rows, { topic: 'traffic.aprs.NEVER', data: { gone: true } });
  assert.ok(!rows.has('aprs.NEVER'));
  store.remember(rows, [{ key: 'aprs.N0CALL', last_heard: 15, call: 'OLD' }, { key: 'aprs.X', last_heard: 5 }]);
  assert.equal(rows.get('aprs.N0CALL').call, 'N0CALL');                 // the bus said more recently
  assert.deepEqual(rows.get('aprs.X'), { key: 'aprs.X', last_heard: 5, heard_at: 5, live: false });
});

test('the store asks the recorder for all it keeps, 72 hours: a tracked station is looked for that far back', async () => {
  const asked = [];
  let fn = null;
  const bus = { subscribe: (_p, f) => { fn = f; }, onStatus: () => {} };
  const s = store.createStore(bus, async (url) => { asked.push(url); return { stations: [{ key: 'aprs.Y', last_heard: 3 }] }; });
  let changes = 0;
  s.onChange(() => { changes += 1; });
  await s.history(15);
  await s.history(4320);
  assert.deepEqual(asked, ['/api/traffic?minutes=4320', '/api/traffic?minutes=4320']);
  fn({ topic: 'traffic.aprs.Y', data: { heard_at: 9 } });
  assert.equal(s.rows.get('aprs.Y').live, true);
  assert.equal(changes, 3);
});

test('stale: not live, or past the source\'s window', () => {
  assert.equal(L.stale({ live: true, source: 'adsb', heard_at: 0 }, 60), false);
  assert.equal(L.stale({ live: true, source: 'adsb', heard_at: 0 }, 61), true);
  assert.equal(L.stale({ live: true, source: 'aprs', heard_at: 0 }, 3600), false);
  assert.equal(L.stale({ live: false, source: 'aprs', heard_at: 0 }, 1), true);
  assert.equal(L.stale({ live: true, source: 'nwr', heard_at: 0 }, 61), true);
});

// The right cards (plugins/traffic/web/map/cards-model.js).
const C = await import('../../src/oasis/plugins/traffic/web/map/cards-model.js');
const HZ = [{ key: 'fire', symbols: [['/', ':']], name_exclude: ['STATION'] }, { key: 'flood', symbols: [['\\', 'w']] }];
const at = (o) => ({ lat: 47, lon: -122, ...o });

test('every layer group names layers the base style draws', async () => {
  const style = (await import('../../src/oasis/web/js/map/basemap-style.js')).baseStyle('pmtiles://x', {});
  const ids = new Set(style.layers.map((l) => l.id));
  Object.values(C.LAYER_GROUPS).flat().forEach((id) => assert.ok(ids.has(id), id));
});

test('a hazard is its own type, ahead of public safety, then by count', () => {
  const rows = [at({ type: 'station', symbol: '/>' }), at({ type: 'station', symbol: '/>' }), at({ type: 'object', symbol: '/:' }),
    at({ type: 'object', symbol: '/:', comment: 'FIRE STATION 3' }), at({ type: 'station', symbol: '/P' }),
    at({ type: 'aircraft' }), { type: 'station', symbol: '/>' }];
  // The vetoed fire station is not a hazard, but its symbol's kind is fire too: one row.
  assert.deepEqual(C.typeCounts(rows, HZ), [{ key: 'fire', n: 2 }, { key: 'safety', n: 1 }, { key: 'car', n: 2 },
    { key: 'aircraft', n: 1 }]);
});

test('a type alone, then every type again; a type never seen is shown', () => {
  const off = new Set();
  const keys = ['car', 'wx', 'fire'];
  C.solo(off, 'wx', keys);
  assert.deepEqual([...off].sort(), ['car', 'fire']);
  assert.ok(C.soloed(off, 'wx', keys));
  assert.ok(C.shows(off, 'balloon'));
  C.solo(off, 'wx', keys);
  assert.equal(off.size, 0);
});

test('APRS heard: the located stations of the list\'s window, newest first; aircraft held, by call', () => {
  const now = 10000;
  const rows = [at({ key: 'a', type: 'station', heard_at: now - 60 }), at({ key: 'b', type: 'object', heard_at: now - 5 }),
    at({ key: 'c', type: 'station', heard_at: now - 7200 }), { key: 'd', type: 'station', heard_at: now },
    at({ key: 'e', type: 'aircraft', call: 'ZZ1', live: true }), at({ key: 'f', type: 'aircraft', call: 'AA1', live: true }),
    at({ key: 'g', type: 'aircraft', call: 'BB1', live: false })];
  assert.deepEqual(C.plottedAprs(rows).map((r) => r.key), ['b', 'a', 'c']);     // the list already windowed them
  assert.deepEqual(C.heldAircraft(rows).map((r) => r.key), ['f', 'e']);
});

test('aircraft near the station by band; an emergency squawk is red and first at any range', () => {
  assert.equal(C.alertTier(null, 1.9), 'red');
  assert.equal(C.alertTier(null, 4), 'amber');
  assert.equal(C.alertTier(null, 15), 'green');
  assert.equal(C.alertTier(null, 15.1), null);
  assert.equal(C.alertTier('7700', null), 'red');
  const rows = [at({ key: 'far', type: 'aircraft', live: true, d: 40, squawk: '7600' }), at({ key: 'near', type: 'aircraft', live: true, d: 1 }),
    at({ key: 'mid', type: 'aircraft', live: true, d: 8 }), at({ key: 'out', type: 'aircraft', live: true, d: 30 }),
    at({ key: 'gone', type: 'aircraft', live: false, d: 1 })];
  assert.deepEqual(C.aircraftAlerts(rows, (r) => r.d).map((a) => [a.row.key, a.tier]),
    [['far', 'red'], ['near', 'red'], ['mid', 'green']]);
});

test('hazards are counted by the catalogue, a vetoed name is not one', () => {
  const rows = [{ symbol: '/:' }, { symbol: '/:', call: 'FIRE STATION' }, { symbol: '\\w' }, { symbol: '/>' }];
  assert.deepEqual(C.hazardCounts(rows, HZ), { fire: 1, flood: 1 });
});

// The map's lines (plugins/traffic/web/map/lines-model.js).
const LN = await import('../../src/oasis/plugins/traffic/web/map/lines-model.js');
const HOME = { lat: 47, lon: -122 };
const stn = (o) => ({ type: 'station', lat: 47.5, lon: -122.5, via: 'rf', heard_at: 100, ...o });

test('a path runs through the digipeaters that relayed it and are on the map; the last is the receiver', () => {
  const calls = LN.byCall([stn({ call: 'DIGI-1', lat: 47.2, lon: -122.2 }), stn({ call: 'GATE-2', lat: 47.1, lon: -122.1 })]);
  const r = LN.pathOf(stn({ call: 'N0CALL-9', path: ['DIGI-1*', 'GONE-3*', 'GATE-2*', 'WIDE2-1'] }), calls, HOME);
  assert.deepEqual([r.hops, r.used, r.skipped, r.direct], [2, 3, 1, null]);
  assert.deepEqual(r.features.map((f) => f.properties.kind || f.geometry.type), ['LineString', 'hop', 'receiver']);
  assert.deepEqual(r.features[0].geometry.coordinates, [[-122.5, 47.5], [-122.2, 47.2], [-122.1, 47.1]]);
});

test('heard direct: a line home in its source colour; digipeated with no relay on the map: a question mark', () => {
  const d = LN.pathOf(stn({ call: 'N0CALL-9', via: 'is', path: ['TCPIP'] }), {}, HOME);
  assert.equal(d.direct, 'is');
  assert.deepEqual(d.features[0].properties, { src: 'is', kind: 'direct' });
  assert.equal(LN.pathOf(stn({ call: 'N0CALL', path: [] }), {}, HOME, 'n0call').features.length, 0);     // never to ourselves
  assert.equal(LN.pathOf(stn({ call: 'N0CALL-9', path: [] }), {}, null).features.length, 0);              // no home known
  assert.equal(LN.pathOf(stn({ call: 'N0CALL-9' }), {}, HOME), null);                                       // no path known: no line
  const q = LN.pathOf(stn({ call: 'N0CALL-9', path: ['FAR-1*'] }), {}, HOME);
  assert.deepEqual(q.features.map((f) => f.properties.kind), ['incomplete']);
});

test('auto-path: the stations heard in the last minute, else the newest', () => {
  const rows = [stn({ key: 'a', heard_at: 1000 }), stn({ key: 'b', heard_at: 990 }), stn({ key: 'c', heard_at: 900 }),
    { key: 'p', type: 'aircraft', lat: 47, lon: -122, heard_at: 1000 }];
  assert.deepEqual(LN.autoRows(rows, 1030).map((r) => r.key), ['a', 'b']);
  assert.deepEqual(LN.autoRows(rows, 5000).map((r) => r.key), ['a']);
});

test('a track: the records in the window, ending where the station is now', () => {
  const recs = [{ t: 100, lat: 1, lon: 1 }, { t: 3000, lat: 2, lon: 2 }, { t: 3500, lat: 3, lon: 3 }];
  const tr = LN.trackOf(recs, { lat: 4, lon: 4 }, 60, 4000);       // since 400: the first record is out
  assert.equal(tr.n, 3);
  assert.deepEqual(tr.data.features[0].geometry.coordinates, [[2, 2], [3, 3], [4, 4]]);
  assert.equal(tr.data.features.at(-1).properties.latest, 1);
  assert.equal(LN.trackOf(recs, { lat: 4, lon: 4 }, 0, 4000).n, 4);
  assert.equal(LN.trackOf([], { lat: 4, lon: 4 }, 60, 3600).data.features.length, 0);
});

test('a trail grows as its aircraft moves, one line per colour, then fades once it is lost', () => {
  const tr = LN.createTrails();
  const colour = (a) => (a.alt_ft > 5000 ? '#00ff00' : '#0000ff');
  tr.update([{ key: 'x', lat: 1, lon: 1, alt_ft: 1000 }], colour, 0);
  tr.update([{ key: 'x', lat: 1, lon: 1, alt_ft: 1000 }], colour, 1);         // parked: no new point
  tr.update([{ key: 'x', lat: 2, lon: 2, alt_ft: 1000 }], colour, 2);
  tr.update([{ key: 'x', lat: 3, lon: 3, alt_ft: 9000 }], colour, 3);
  tr.update([{ key: 'x', lat: 4, lon: 4, alt_ft: 9000 }], colour, 4);
  const f = tr.features(4).features;
  assert.deepEqual(f.map((x) => [x.properties.colour, x.geometry.coordinates.length]), [['#0000ff', 3], ['#00ff00', 2]]);
  tr.update([], colour, 10);
  assert.ok(tr.fading());
  assert.ok(tr.features(10 + LN.TRAIL_FADE_MS / 2).features[0].properties.opacity < LN.TRAIL_OPACITY);
  assert.equal(tr.features(10 + LN.TRAIL_FADE_MS).features.length, 0);
  assert.equal(LN.darken('#ff8000', 0.5), '#804000');
});

test("an uploaded file's name becomes a map's name a URL can carry", async () => {
  const { mapName } = M;
  assert.equal(mapName('Oregon 2026.pmtiles'), 'Oregon_2026');
  assert.equal(mapName('wa.v2.PMTILES'), 'wa.v2');
  assert.equal(mapName('..hidden.pmtiles'), 'hidden');
  assert.equal(mapName('.pmtiles'), 'map');
});

test('coverage: a line from each station to the last relay on the map; a relay turned off draws nothing', () => {
  const calls = LN.byCall([stn({ key: 'd', call: 'DIGI-1', lat: 47.2, lon: -122.2 }), stn({ key: 'g', call: 'GATE-2', lat: 47.1, lon: -122.1 })]);
  const rows = [stn({ key: 'a', call: 'A', path: ['DIGI-1*', 'GATE-2*'] }), stn({ key: 'b', call: 'B', path: ['DIGI-1*', 'WIDE2-1'] }),
    stn({ key: 'c', call: 'C', path: ['FAR-9*'] }), stn({ key: 'e', call: 'E', path: ['TCPIP'] }),
    stn({ key: 'g', call: 'GATE-2', lat: 47.1, lon: -122.1, path: ['GATE-2*'] })];       // a relay never fans to itself
  const cov = LN.coverageOf(rows, calls);
  assert.deepEqual(cov.relays, [{ call: 'DIGI-1', n: 1 }, { call: 'GATE-2', n: 1 }]);
  assert.deepEqual(cov.data.features.filter((f) => f.geometry.type === 'LineString').map((f) => f.geometry.coordinates[1]),
    [[-122.1, 47.1], [-122.2, 47.2]]);
  const off = LN.coverageOf(rows, calls, new Set(['GATE-2']));
  assert.deepEqual(off.relays.map((r) => r.call), ['DIGI-1', 'GATE-2']);                   // still listed, so it can come back
  assert.deepEqual(off.data.features.map((f) => f.properties.label).filter(Boolean), ['DIGI-1']);
});

test('a station heard in the last 15 s wears a halo in its source colour', () => {
  const f = M.stationFeatures([{ key: 'a', type: 'station', lat: 1, lon: 1, heard_at: 100, via: 'is', live: true },
    { key: 'b', type: 'station', lat: 1, lon: 1, heard_at: 100 - M.HALO_S - 1, via: 'rf', live: true }], 100).features;
  assert.deepEqual(f.map((x) => [x.properties.fresh, x.properties.src]), [[1, 'is'], [0, 'rf']]);
});

test('a station pings when it is heard again, and only just now', async () => {
  const { arrivals } = await import('../../src/oasis/plugins/traffic/web/map/ping.js');
  const seen = new Map();
  const at = (key, heard_at, o = {}) => ({ key, type: 'station', lat: 1, lon: 1, heard_at, ...o });
  assert.deepEqual(arrivals(seen, [at('a', 100), at('b', 50)], 105).map((r) => r.key), ['a']);   // b: heard long ago
  assert.deepEqual(arrivals(seen, [at('a', 100), at('b', 50)], 106), []);                         // nothing new
  assert.deepEqual(arrivals(seen, [at('a', 110), at('p', 110, { type: 'aircraft' })], 112).map((r) => r.key), ['a']);
});

// The grid and the ruler (map/grid-model.js); the cleared hazards (list-model, store).
const G = await import('../../src/oasis/plugins/traffic/web/map/grid-model.js');

test('the grid is fields, squares or subsquares by zoom, one label per cell', () => {
  assert.deepEqual([G.gridLevel(3).precision, G.gridLevel(6).precision, G.gridLevel(10).precision], [2, 4, 6]);
  const f = G.gridFeatures({ w: -123.5, s: 46.5, e: -120.5, n: 48.5 }, 6, (lat, lon, p) => `${p}:${lat}:${lon}`);
  // squares 2° x 1°: lon -124..-120 (2 columns), lat 46..49 (3 rows)
  assert.equal(f.labels.features.length, 6);
  assert.equal(f.lines.features.length, 3 + 4);
  assert.equal(f.labels.features[0].properties.grid, '4:46.5:-123');
});

test('the ruler: the length along the points, the last leg, the whole path past two points', () => {
  assert.equal(G.measure([[0, 0]]), null);
  const two = G.measure([[0, 0], [0, 1]]);
  assert.ok(Math.abs(two.km - 111.19) < 0.1 && Math.round(two.leg) === 0 && two.whole === null);
  const three = G.measure([[0, 0], [0, 1], [1, 1]]);
  assert.ok(Math.abs(three.km - (111.19 + 111.18)) < 0.2 && Math.round(three.leg) === 90 && Math.round(three.whole) === 45);
});

test('a hazard cleared stays hidden until the station reports again', () => {
  const cleared = { 'aprs.fire-1': 1000 };
  assert.ok(L.isCleared({ key: 'aprs.fire-1', heard_at: 1000 }, cleared));
  assert.ok(!L.isCleared({ key: 'aprs.fire-1', heard_at: 1001 }, cleared));
  assert.ok(!L.isCleared({ key: 'aprs.other', heard_at: 1000 }, cleared));
  const rows = new Map();
  store.heard(rows, { topic: 'traffic.alerts.cleared', data: { type: 'alert_cleared', cleared } });
  assert.deepEqual(rows.get(store.CLEARED_KEY).cleared, cleared);
});
