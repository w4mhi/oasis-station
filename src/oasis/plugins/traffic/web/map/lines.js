// The map's lines (old oasis's): aircraft trails under the aircraft; a
// station's track, the RF paths (one station's, or auto-path's) and coverage,
// under the stations. Paths in their station's colour (RF green, IS blue); the
// digipeaters' fans in amber, so they never read as a path; a track in magenta
// (--track-col) over a dark edge: no road, forest, water or other line here is
// that colour.

import { FONT } from '/js/map/basemap-style.js';

export const TRAILS = 'tm-trails';
export const TRACK = 'tm-track';
export const PATHS = 'tm-paths';
export const COVERAGE = 'tm-coverage';
const EMPTY = { type: 'FeatureCollection', features: [] };
const bySrc = (pal) => ['case', ['==', ['get', 'src'], 'is'], pal.is, pal.rf];

// beforeId: the stations' layer, so a line never covers a station.
export function addLines(map, pal, beforeId) {
  [TRAILS, TRACK, PATHS, COVERAGE].forEach((id) => map.addSource(id, { type: 'geojson', data: EMPTY }));
  map.addLayer({ id: `${COVERAGE}-line`, type: 'line', source: COVERAGE, filter: ['==', ['geometry-type'], 'LineString'],
    paint: { 'line-color': pal.coverage, 'line-width': 1.3, 'line-opacity': 0.55 } }, beforeId);
  map.addLayer({ id: `${COVERAGE}-relay`, type: 'circle', source: COVERAGE, filter: ['==', ['get', 'kind'], 'relay'],
    paint: { 'circle-radius': 6, 'circle-color': pal.text, 'circle-stroke-width': 2.5, 'circle-stroke-color': pal.coverage,
      'circle-blur': 0.15 } }, beforeId);
  map.addLayer({ id: `${COVERAGE}-label`, type: 'symbol', source: COVERAGE, filter: ['==', ['get', 'kind'], 'relay'],
    layout: { 'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': 11, 'text-offset': [0, 1.1],
      'text-anchor': 'top', 'text-allow-overlap': true },
    paint: { 'text-color': pal.coverage, 'text-halo-color': pal.bg, 'text-halo-width': 1.4 } }, beforeId);
  map.addLayer({ id: TRAILS, type: 'line', source: TRAILS, layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': ['get', 'colour'], 'line-width': 2, 'line-opacity': ['get', 'opacity'] } }, beforeId);
  map.addLayer({ id: `${TRACK}-edge`, type: 'line', source: TRACK, filter: ['==', ['geometry-type'], 'LineString'],
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': pal.bg, 'line-width': 6, 'line-opacity': 0.8 } }, beforeId);
  map.addLayer({ id: `${TRACK}-line`, type: 'line', source: TRACK, filter: ['==', ['geometry-type'], 'LineString'],
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': pal.track, 'line-width': 3 } }, beforeId);
  map.addLayer({ id: `${TRACK}-dots`, type: 'circle', source: TRACK,
    filter: ['all', ['==', ['geometry-type'], 'Point'], ['==', ['get', 'latest'], 0]],
    paint: { 'circle-radius': 4, 'circle-color': pal.track, 'circle-stroke-width': 1.5, 'circle-stroke-color': pal.bg } }, beforeId);
  map.addLayer({ id: `${TRACK}-latest`, type: 'circle', source: TRACK,
    filter: ['all', ['==', ['geometry-type'], 'Point'], ['==', ['get', 'latest'], 1]],
    paint: { 'circle-radius': 9, 'circle-color': pal.text, 'circle-stroke-width': 2.5, 'circle-stroke-color': pal.track } }, beforeId);
  map.addLayer({ id: `${PATHS}-line`, type: 'line', source: PATHS, filter: ['==', ['geometry-type'], 'LineString'],
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': bySrc(pal), 'line-width': 2.5, 'line-opacity': 0.9, 'line-dasharray': [2, 1.2] } }, beforeId);
  map.addLayer({ id: `${PATHS}-hop`, type: 'circle', source: PATHS, filter: ['==', ['get', 'kind'], 'hop'],
    paint: { 'circle-radius': 5, 'circle-color': bySrc(pal), 'circle-stroke-width': 1.5, 'circle-stroke-color': pal.bg } }, beforeId);
  // The receiver: a white core in its colour's ring, with a soft glow.
  map.addLayer({ id: `${PATHS}-rx`, type: 'circle', source: PATHS, filter: ['==', ['get', 'kind'], 'receiver'],
    paint: { 'circle-radius': 7, 'circle-color': pal.text, 'circle-stroke-width': 2.5, 'circle-stroke-color': bySrc(pal),
      'circle-blur': 0.15 } }, beforeId);
  map.addLayer({ id: `${PATHS}-incomplete`, type: 'circle', source: PATHS, filter: ['==', ['get', 'kind'], 'incomplete'],
    paint: { 'circle-radius': 7, 'circle-color': pal.red, 'circle-stroke-width': 2, 'circle-stroke-color': pal.bg } }, beforeId);
  map.addLayer({ id: `${PATHS}-label`, type: 'symbol', source: PATHS, filter: ['==', ['geometry-type'], 'Point'],
    layout: { 'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': 11, 'text-offset': [0, 1.1],
      'text-anchor': 'top', 'text-allow-overlap': true },
    paint: { 'text-color': pal.text, 'text-halo-color': pal.bg, 'text-halo-width': 1.4 } }, beforeId);
}

export const setData = (map, id, data) => map.getSource(id)?.setData(data || EMPTY);
