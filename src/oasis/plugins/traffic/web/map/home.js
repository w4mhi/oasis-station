// The station on the map: old oasis's house outline (unfilled, so whatever it
// sits on stays readable; its base on the station's position) and the range
// rings round it in the station's unit. Below the aircraft, which pass over it.

import { FONT } from '/js/map/basemap-style.js';
import { ringFeatures } from './map-model.js';

export const RINGS = 'tm-rings';
export const HOME = 'tm-home';
const HOME_PATH = 'M-8.5 -1.2 L-8.5 -11.5 L0 -19.5 L8.5 -11.5 L8.5 -1.2 Z';
const W = 48, H = 46;     // viewBox -12 -22 24 23, at twice its size

function houseImage(pal) {
  const cv = document.createElement('canvas');
  cv.width = W;
  cv.height = H;
  const ctx = cv.getContext('2d');
  ctx.setTransform(2, 0, 0, 2, 24, 44);
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  const p = new Path2D(HOME_PATH);
  ctx.globalAlpha = 0.85;
  ctx.strokeStyle = pal.bg;
  ctx.lineWidth = 4.2;
  ctx.stroke(p);
  ctx.globalAlpha = 1;
  ctx.strokeStyle = pal.amber;
  ctx.lineWidth = 2.2;
  ctx.stroke(p);
  return ctx.getImageData(0, 0, W, H);
}

// beforeId: the first layer the rings and the house go under.
export function addHome(map, pal, beforeId) {
  map.addImage(HOME, houseImage(pal), { pixelRatio: 2 });
  map.addSource(RINGS, { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  map.addSource(HOME, { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  map.addLayer({ id: `${RINGS}-line`, type: 'line', source: RINGS, filter: ['==', ['geometry-type'], 'LineString'],
    paint: { 'line-color': pal.dim, 'line-width': 1, 'line-opacity': 0.6, 'line-dasharray': [4, 3] } }, beforeId);
  map.addLayer({ id: `${RINGS}-label`, type: 'symbol', source: RINGS, filter: ['==', ['geometry-type'], 'Point'],
    layout: { 'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': 11, 'text-anchor': 'bottom',
      'text-offset': [0, -0.2], 'text-allow-overlap': false },
    paint: { 'text-color': pal.dim, 'text-halo-color': pal.bg, 'text-halo-width': 1.2 } }, beforeId);
  map.addLayer({ id: HOME, type: 'symbol', source: HOME,
    layout: { 'icon-image': HOME, 'icon-anchor': 'bottom', 'icon-allow-overlap': true, 'icon-ignore-placement': true } },
  beforeId);
}

export function setHome(map, place) {
  const known = typeof place.lat === 'number' && typeof place.lon === 'number';
  map.getSource(HOME)?.setData({ type: 'FeatureCollection', features: known
    ? [{ type: 'Feature', geometry: { type: 'Point', coordinates: [place.lon, place.lat] }, properties: {} }] : [] });
  map.getSource(RINGS)?.setData(ringFeatures(place.lat, place.lon, place.units));
}
