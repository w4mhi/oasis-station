// The map engine's pure parts: the base style, the archive URL, the view, the locale.
import test from 'node:test';
import assert from 'node:assert';

const style = await import('../../src/oasis/web/js/map/basemap-style.js');
const engine = await import('../../src/oasis/web/js/map/engine.js');

// Old oasis's ids, in its order (and poi-labels, back 2026-10-07 once the glyphs were
// whole): the traffic page toggles and inspects by them.
const OLD_IDS = ['background', 'water-poly-fill', 'waterways-line', 'landcover-wood', 'landcover-grass',
  'landuse-park', 'gr-park-fill', 'gr-park-outline', 'landuse-residential', 'landuse-commercial',
  'landuse-industrial', 'airport-area', 'road-minor', 'road-secondary', 'road-primary', 'road-motorway',
  'railways', 'ferry-line', 'airport-runway', 'buildings-fill', 'boundaries', 'road-labels', 'place-labels',
  'pois-circle', 'airport-label', 'mountain-peak', 'gr-park-label', 'gr-water-label', 'poi-labels', 'exit-numbers'];

test('the layer ids are old oasis’s, in its order', () => {
  assert.deepEqual(style.LAYER_IDS, OLD_IDS);
});

test('the place labels are the notable ones, never a bus stop', () => {
  const poi = style.baseStyle('', style.FALLBACK, { origin: '' }).layers.find((l) => l.id === 'poi-labels');
  assert.equal(poi.minzoom, 13);
  assert.deepEqual(poi.filter, ['all', ['<=', ['coalesce', ['get', 'rank'], 99], 6], ['!=', ['get', 'subclass'], 'bus_stop']]);
});

test('the style reads one OpenMapTiles source with absolute glyphs and the credit', () => {
  const s = style.baseStyle('pmtiles://http://pi/api/maps/graywolf/wa.pmtiles', style.FALLBACK, { origin: 'http://pi' });
  assert.equal(s.version, 8);
  assert.equal(s.glyphs, 'http://pi/vendor/fonts/{fontstack}/{range}.pbf');
  assert.deepEqual(s.sources, { basemap: { type: 'vector', url: 'pmtiles://http://pi/api/maps/graywolf/wa.pmtiles',
    attribution: '© OpenStreetMap · OpenMapTiles' } });
  for (const layer of s.layers.slice(1)) assert.equal(layer.source, 'basemap', layer.id);
  const omt = new Set(s.layers.map((l) => l['source-layer']).filter(Boolean));
  for (const name of ['water', 'transportation', 'place', 'boundary']) assert.ok(omt.has(name), name);
  for (const name of ['earth', 'roads', 'places']) assert.ok(!omt.has(name), name);
  for (const layer of s.layers.filter((l) => l.type === 'symbol')) {
    assert.deepEqual(layer.layout['text-font'], ['Open Sans Regular'], layer.id);
  }
});

test('colours come from the page, the rest from old oasis', () => {
  const s = style.baseStyle('', { ...style.FALLBACK, water: 'rgb(1, 2, 3)' }, { origin: '' });
  const byId = Object.fromEntries(s.layers.map((l) => [l.id, l]));
  assert.equal(byId['water-poly-fill'].paint['fill-color'], 'rgb(1, 2, 3)');
  assert.equal(byId.background.paint['background-color'], '#111827');
  assert.equal(byId['road-motorway'].paint['line-color'], '#8b5a00');
  const partial = style.baseStyle('', { water: 'red' }, { origin: '' });
  assert.equal(partial.layers[0].paint['background-color'], '#111827');
});

test('tokens() reads --map-<name> and keeps the fallback where the page sets none', () => {
  const root = {};
  globalThis.getComputedStyle = () => ({ getPropertyValue: (p) => (p === '--map-water' ? '  #123456 ' : '') });
  try {
    const c = style.tokens(root);
    assert.equal(c.water, '#123456');
    assert.equal(c.background, style.FALLBACK.background);
  } finally {
    delete globalThis.getComputedStyle;
  }
  assert.deepEqual(style.tokens(null), style.FALLBACK);
});

test('peaks read in the station’s units', () => {
  const peak = (units) => style.baseStyle('', style.FALLBACK, { origin: '', units })
    .layers.find((l) => l.id === 'mountain-peak').layout['text-field'];
  assert.deepEqual(peak('imperial').slice(-2), [['get', 'ele_ft'], 'ft']);
  assert.deepEqual(peak('metric').slice(-2), [['get', 'ele'], 'm']);
});

test('an archive URL names a source and a file, encoded', () => {
  assert.equal(engine.archiveUrl({ source: 'station', name: 'home' }, 'http://pi:8083'),
    'pmtiles://http://pi:8083/api/maps/station/home.pmtiles');
  assert.equal(engine.archiveUrl({ source: 'graywolf', name: 'a b' }, ''), 'pmtiles:///api/maps/graywolf/a%20b.pmtiles');
});

test('the view is the archive’s center, else its bounds, else the default', () => {
  assert.deepEqual(engine.viewOf({ center: [-122.3, 47.6, 9] }), { center: [-122.3, 47.6], zoom: 9 });
  assert.deepEqual(engine.viewOf({ center: [-122.3, 47.6, 0] }), { center: [-122.3, 47.6], zoom: 7 });
  assert.deepEqual(engine.viewOf({ center: [0, 0, 0], bounds: [20, 44, 30, 48] }), { center: [25, 46], zoom: 7 });
  assert.deepEqual(engine.viewOf({ kind: 'unreadable' }), engine.DEFAULT_VIEW);
  assert.deepEqual(engine.viewOf(null), engine.DEFAULT_VIEW);
});

test('scale units and the zoom readout', () => {
  assert.equal(engine.scaleUnit('metric'), 'metric');
  assert.equal(engine.scaleUnit('imperial'), 'imperial');
  assert.equal(engine.scaleUnit(undefined), 'imperial');
  assert.equal(engine.zoomText(7.25), '7.3');
  assert.equal(engine.zoomText(undefined), '—');
});

test('MapLibre’s control words come from the language files', () => {
  const locale = engine.mapLocale((key) => `<${key}>`);
  assert.equal(locale['NavigationControl.ZoomIn'], '<map.zoom_in>');
  assert.equal(locale['AttributionControl.ToggleAttribution'], '<map.toggle_attribution>');
  for (const value of Object.values(locale)) assert.match(value, /^<map\./);
});
