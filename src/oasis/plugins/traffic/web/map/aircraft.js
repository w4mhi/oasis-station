// Aircraft on the map: old oasis's shapes by category or military mark
// (aircraft-shapes.js), filled in the flight-level colour (/js/adsb.js), turned
// to the course. Rasterised on demand and cached by shape and colour, so only
// the combinations in view cost anything. Only aircraft the bus still holds.

import { altColor } from '/js/adsb.js';
import { FONT } from '/js/map/basemap-style.js';
import { AC_SHAPES } from './aircraft-shapes.js';
import { aircraftFeatures, parseImage } from './map-model.js';

export const LAYER = 'tm-aircraft';
const ICON_PX = 36;
const RATIO = 2;          // drawn at twice the size, for a crisp outline on a HiDPI kiosk

export function ensureAircraftImage(map, id, pal) {
  if (map.hasImage(id)) return true;
  const spec = parseImage(id);
  if (!spec || spec.kind !== 'aircraft') return false;
  const shape = AC_SHAPES[spec.shape.key] || AC_SHAPES.big;
  const size = ICON_PX * RATIO, pad = 3 * RATIO, sc = (size - pad * 2) / shape.vb;
  const cv = document.createElement('canvas');
  cv.width = size;
  cv.height = size;
  const ctx = cv.getContext('2d');
  ctx.setTransform(sc, 0, 0, sc, pad, pad);
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  // Every part stroked, then every part filled: only the outer rim shows.
  const parts = shape.paths.map((d) => new Path2D(d));
  if (spec.shape.filled) {
    ctx.globalAlpha = 0.92;
    ctx.strokeStyle = pal.bg;
    ctx.lineWidth = 4.8 / sc;           // the same on-screen rim whatever the viewBox
    parts.forEach((p) => ctx.stroke(p));
    ctx.globalAlpha = 1;
    ctx.fillStyle = spec.colour;
    parts.forEach((p) => ctx.fill(p));
  } else {
    // Hollow, a dark body in a coloured outline: suspected, not confirmed.
    ctx.globalAlpha = 0.55;
    ctx.fillStyle = pal.bg;
    parts.forEach((p) => ctx.fill(p));
    ctx.globalAlpha = 1;
    ctx.strokeStyle = spec.colour;
    ctx.lineWidth = 3.2 / sc;
    parts.forEach((p) => ctx.stroke(p));
  }
  map.addImage(id, ctx.getImageData(0, 0, size, size), { pixelRatio: RATIO });
  return true;
}

const dim = ['case', ['==', ['get', 'stale'], 1], 0.45, 1];

export function addAircraft(map, pal) {
  map.addSource(LAYER, { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  map.addLayer({
    id: LAYER, type: 'symbol', source: LAYER,
    layout: {
      'icon-image': ['get', 'icon'], 'icon-rotate': ['get', 'course'], 'icon-rotation-alignment': 'map',
      'icon-allow-overlap': true, 'icon-ignore-placement': true, 'icon-anchor': 'center',
      'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': 13, 'text-offset': [0, -1.6],
      'text-anchor': 'bottom', 'text-optional': true, 'text-allow-overlap': false,
    },
    paint: { 'text-color': pal.text, 'text-halo-color': pal.bg, 'text-halo-width': 1.6, 'text-halo-blur': 0.4,
      'icon-opacity': dim, 'text-opacity': dim },
  });
}

export function setAircraft(map, rows, now, pal) {
  const data = aircraftFeatures(rows, now, altColor);
  data.features.forEach((f) => ensureAircraftImage(map, f.properties.icon, pal));
  map.getSource(LAYER)?.setData(data);
}
