// The offline base map: a dark MapLibre style for OpenMapTiles archives (the
// schema GrayWolf's regions use). It draws nothing from a Protomaps archive:
// /api/maps marks those "other" so a page can say so.
//
// Layer ids are stable; pages toggle and inspect by them. The vector source is
// always 'basemap': map.getSource('basemap').setUrl(url) swaps the archive.
//
// MapLibre paint cannot read CSS var(), so colours arrive resolved: tokens()
// reads each --map-<name> from the page, and a name the page leaves unset keeps
// FALLBACK (old oasis's dark palette).

import { t } from '../texts.js';

export const FALLBACK = {
  background: '#111827',
  water: '#1a3a5c',
  waterway: '#1a4a7a',
  wood: '#1a2e1a',
  grass: '#1e2e18',
  park: '#162616',
  protected: 'hsl(140, 34%, 13%)',
  'protected-edge': 'hsl(140, 30%, 26%)',
  residential: '#1a1a2a',
  commercial: '#1e1a22',
  industrial: '#1a1e22',
  airport: '#1c2130',
  'road-minor': '#2a2a3a',
  'road-secondary': '#3a3a4e',
  'road-primary': '#4a4a20',
  'road-motorway': '#8b5a00',
  rail: '#4a4f5e',
  ferry: '#2f5f86',
  runway: '#5a6472',
  building: '#1e2030',
  'building-edge': '#2a2a4a',
  boundary: '#3b4a5a',
  'road-label': '#e8e8ff',
  halo: '#080810',
  'place-label': '#ffffff',
  'place-halo': '#05070d',
  'village-label': '#b0b0c0',
  'airport-label': '#9fb2c9',
  'peak-label': '#a0c0a0',
  'protected-label': 'hsl(140, 45%, 62%)',
  'protected-halo': '#06120a',
  'water-label': 'hsl(205, 55%, 68%)',
  'water-halo': '#04101c',
  'poi-label': 'hsl(40, 25%, 62%)',
  'poi-halo': '#100c04',
  'exit-label': '#ffffff',
  'exit-halo': 'hsl(130, 55%, 20%)',
};

export const FONT = ['Open Sans Regular'];
export const ATTRIBUTION = '© OpenStreetMap · OpenMapTiles';

// The colours a page sets (--map-<name> on its root), over FALLBACK.
export function tokens(root = globalThis.document?.documentElement) {
  const out = { ...FALLBACK };
  if (!root || typeof getComputedStyle !== 'function') return out;
  const css = getComputedStyle(root);
  for (const name of Object.keys(FALLBACK)) {
    const v = css.getPropertyValue(`--map-${name}`).trim();
    if (v) out[name] = v;
  }
  return out;
}

const lerp = (...stops) => ['interpolate', ['linear'], ['zoom'], ...stops];
const match = (values) => ['match', ['get', 'class'], values, true, false];
const is = (value) => ['==', ['get', 'class'], value];
const SRC = { source: 'basemap' };

// Peak heights in the station's units; OpenMapTiles carries both.
export const elevation = (units) => (units === 'metric' ? [['get', 'ele'], 'm'] : [['get', 'ele_ft'], 'ft']);

// The style for one archive URL ('pmtiles://<origin>/api/maps/<source>/<name>.pmtiles').
// Glyphs are absolute: MapLibre's workers run from a blob: URL and cannot resolve a relative one.
export function baseStyle(sourceUrl, colours = FALLBACK, {
  origin = globalThis.location?.origin ?? '', units = 'imperial',
} = {}) {
  const c = { ...FALLBACK, ...colours };
  const label = (layout, color, halo, width) => ({
    layout: { 'text-font': FONT, ...layout },
    paint: { 'text-color': color, 'text-halo-color': halo, 'text-halo-width': width },
  });
  return {
    version: 8,
    glyphs: `${origin}/vendor/fonts/{fontstack}/{range}.pbf`,
    sources: { basemap: { type: 'vector', url: sourceUrl, attribution: ATTRIBUTION } },
    layers: [
      { id: 'background', type: 'background', paint: { 'background-color': c.background } },
      { id: 'water-poly-fill', type: 'fill', ...SRC, 'source-layer': 'water', paint: { 'fill-color': c.water } },
      { id: 'waterways-line', type: 'line', ...SRC, 'source-layer': 'waterway',
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': c.waterway, 'line-width': lerp(8, 1, 14, 4) } },
      { id: 'landcover-wood', type: 'fill', ...SRC, 'source-layer': 'landcover', filter: is('wood'),
        paint: { 'fill-color': c.wood, 'fill-opacity': 0.8 } },
      { id: 'landcover-grass', type: 'fill', ...SRC, 'source-layer': 'landcover', filter: match(['grass', 'crop', 'scrub']),
        paint: { 'fill-color': c.grass, 'fill-opacity': 0.6 } },
      { id: 'landuse-park', type: 'fill', ...SRC, 'source-layer': 'landuse',
        filter: match(['park', 'national_park', 'nature_reserve']),
        paint: { 'fill-color': c.park, 'fill-opacity': 0.7 } },
      { id: 'gr-park-fill', type: 'fill', ...SRC, 'source-layer': 'park',
        paint: { 'fill-color': c.protected, 'fill-opacity': 0.55 } },
      { id: 'gr-park-outline', type: 'line', ...SRC, 'source-layer': 'park', minzoom: 6,
        paint: { 'line-color': c['protected-edge'], 'line-width': 0.6 } },
      { id: 'landuse-residential', type: 'fill', ...SRC, 'source-layer': 'landuse', filter: is('residential'),
        paint: { 'fill-color': c.residential, 'fill-opacity': 0.5 } },
      { id: 'landuse-commercial', type: 'fill', ...SRC, 'source-layer': 'landuse', filter: match(['commercial', 'retail']),
        paint: { 'fill-color': c.commercial, 'fill-opacity': 0.5 } },
      { id: 'landuse-industrial', type: 'fill', ...SRC, 'source-layer': 'landuse', filter: is('industrial'),
        paint: { 'fill-color': c.industrial, 'fill-opacity': 0.5 } },
      { id: 'airport-area', type: 'fill', ...SRC, 'source-layer': 'aeroway', filter: match(['aerodrome', 'apron']),
        paint: { 'fill-color': c.airport, 'fill-opacity': 0.7 } },
      { id: 'road-minor', type: 'line', ...SRC, 'source-layer': 'transportation',
        filter: match(['minor', 'service', 'track', 'path']), minzoom: 12,
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': c['road-minor'], 'line-width': 1 } },
      { id: 'road-secondary', type: 'line', ...SRC, 'source-layer': 'transportation',
        filter: match(['secondary', 'tertiary']), minzoom: 9,
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': c['road-secondary'], 'line-width': lerp(9, 1, 14, 3) } },
      { id: 'road-primary', type: 'line', ...SRC, 'source-layer': 'transportation', filter: is('primary'), minzoom: 7,
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': c['road-primary'], 'line-width': lerp(7, 1, 14, 4) } },
      { id: 'road-motorway', type: 'line', ...SRC, 'source-layer': 'transportation', filter: match(['motorway', 'trunk']),
        layout: { 'line-cap': 'round', 'line-join': 'round' },
        paint: { 'line-color': c['road-motorway'], 'line-width': lerp(5, 1, 14, 6) } },
      { id: 'railways', type: 'line', ...SRC, 'source-layer': 'transportation', filter: match(['rail', 'transit']), minzoom: 9,
        paint: { 'line-color': c.rail, 'line-dasharray': [3, 3], 'line-width': lerp(9, 0.6, 15, 2) } },
      { id: 'ferry-line', type: 'line', ...SRC, 'source-layer': 'transportation', filter: is('ferry'),
        paint: { 'line-color': c.ferry, 'line-dasharray': [2, 4], 'line-width': 1 } },
      { id: 'airport-runway', type: 'line', ...SRC, 'source-layer': 'aeroway', filter: match(['runway', 'taxiway']),
        layout: { 'line-cap': 'butt', 'line-join': 'round' },
        paint: { 'line-color': c.runway, 'line-width': lerp(11, 1, 15, 5) } },
      { id: 'buildings-fill', type: 'fill', ...SRC, 'source-layer': 'building', minzoom: 12,
        paint: { 'fill-color': c.building, 'fill-outline-color': c['building-edge'],
                 'fill-opacity': lerp(12, 0.5, 15, 0.9) } },
      { id: 'boundaries', type: 'line', ...SRC, 'source-layer': 'boundary',
        filter: ['all', ['<=', ['get', 'admin_level'], 4], ['!=', ['get', 'maritime'], 1]],
        layout: { 'line-join': 'round' },
        paint: { 'line-color': c.boundary, 'line-dasharray': [2, 2], 'line-width': 1 } },
      { id: 'road-labels', type: 'symbol', ...SRC, 'source-layer': 'transportation_name', minzoom: 13,
        ...label({ 'symbol-placement': 'line', 'symbol-spacing': 250, 'text-field': ['get', 'name'],
                   'text-size': lerp(13, 10, 17, 13), 'text-max-angle': 30, 'text-padding': 5,
                   'text-allow-overlap': false }, c['road-label'], c.halo, 1.5) },
      { id: 'place-labels', type: 'symbol', ...SRC, 'source-layer': 'place', filter: match(['city', 'town']),
        ...label({ 'text-field': ['get', 'name'], 'text-size': lerp(5, 12, 10, 15, 14, 18),
                   'text-letter-spacing': 0.05, 'text-anchor': 'center', 'text-padding': 6, 'text-max-width': 8,
                   'text-allow-overlap': false }, c['place-label'], c['place-halo'], 2) },
      { id: 'pois-circle', type: 'symbol', ...SRC, 'source-layer': 'place', minzoom: 9,
        filter: match(['village', 'suburb', 'hamlet', 'neighbourhood', 'quarter']),
        ...label({ 'text-field': ['get', 'name'], 'text-size': lerp(9, 10, 14, 13), 'text-anchor': 'center',
                   'text-padding': 4, 'text-allow-overlap': false }, c['village-label'], c.halo, 1.2) },
      { id: 'airport-label', type: 'symbol', ...SRC, 'source-layer': 'aerodrome_label', minzoom: 10,
        ...label({ 'text-field': ['get', 'name'], 'text-size': 11, 'text-anchor': 'top', 'text-offset': [0, 0.4] },
                 c['airport-label'], c.halo, 1.2) },
      { id: 'mountain-peak', type: 'symbol', ...SRC, 'source-layer': 'mountain_peak', minzoom: 9,
        ...label({ 'text-field': ['concat', ['get', 'name'], '\n', ...elevation(units)], 'text-size': 10,
                   'text-anchor': 'top', 'text-offset': [0, 0.3] }, c['peak-label'], c.halo, 1) },
      // A park's named point, once per park: on its polygon the name repeats in every tile it crosses.
      { id: 'gr-park-label', type: 'symbol', ...SRC, 'source-layer': 'park', minzoom: 6,
        filter: ['==', ['geometry-type'], 'Point'],
        ...label({ 'text-field': ['get', 'name'], 'text-size': lerp(6, 10, 12, 13), 'text-max-width': 8,
                   'text-padding': 6 }, c['protected-label'], c['protected-halo'], 1.4) },
      { id: 'gr-water-label', type: 'symbol', ...SRC, 'source-layer': 'water_name', minzoom: 8,
        ...label({ 'text-field': ['get', 'name'], 'text-size': lerp(8, 10, 14, 13), 'symbol-placement': 'point',
                   'text-max-width': 7 }, c['water-label'], c['water-halo'], 1.3) },
      // The notable places (rank 6 or better), from street zoom. Never a bus stop: the
      // rank is per tile, so in a quiet area the stops rank high and crowd the names out.
      { id: 'poi-labels', type: 'symbol', ...SRC, 'source-layer': 'poi', minzoom: 13,
        filter: ['all', ['<=', ['coalesce', ['get', 'rank'], 99], 6], ['!=', ['get', 'subclass'], 'bus_stop']],
        ...label({ 'text-field': ['get', 'name'], 'text-size': 10, 'text-anchor': 'top', 'text-offset': [0, 0.4],
                   'text-max-width': 7 }, c['poi-label'], c['poi-halo'], 1) },
      { id: 'exit-numbers', type: 'symbol', ...SRC, 'source-layer': 'transportation_name', minzoom: 13,
        filter: ['all', ['==', ['get', 'subclass'], 'junction'], ['has', 'ref']],
        ...label({ 'text-field': ['concat', t('map.exit'), ' ', ['get', 'ref']], 'text-size': lerp(13, 10, 16, 12),
                   'text-anchor': 'center', 'text-padding': 4,
                   'text-allow-overlap': true, 'text-ignore-placement': true }, c['exit-label'], c['exit-halo'], 2.2) },
    ],
  };
}

export const LAYER_IDS = Object.freeze(baseStyle('', FALLBACK, { origin: '' }).layers.map((l) => l.id));
