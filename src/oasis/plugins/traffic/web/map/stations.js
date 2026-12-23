// APRS stations and objects on the map: one GPU symbol layer, each station its
// APRS symbol from the plugin's sprite sheets (hessu/aprs-symbols, 24 px cells)
// and its callsign above it. A station not heard lately is dimmed, as in the list.

import { FONT } from '/js/map/basemap-style.js';
import { symbolCell } from '../list/list-model.js';
import { stationFeatures } from './map-model.js';

export const LAYER = 'tm-stations';
const CELL = 24;
const SHEETS = [0, 1].map((n) => new URL(`../assets/aprs-symbols-24-${n}.png`, import.meta.url).href);
let sheets = [null, null];

// The two sheets, loaded once; a sheet that fails leaves its symbols undrawn.
export function loadSheets() {
  return Promise.all(SHEETS.map((src) => new Promise((resolve) => {
    const img = new Image();
    img.addEventListener('load', () => resolve(img));
    img.addEventListener('error', () => resolve(null));
    img.src = src;
  }))).then((loaded) => { sheets = loaded; });
}

// The image for one symbol, rasterised from its cell; an overlay character in a
// box at the corner, as old oasis drew it. False until the sheets are in.
export function ensureStationImage(map, id, pal) {
  if (map.hasImage(id)) return true;
  const symbol = id.slice('aprs:'.length);
  const c = symbolCell(symbol);
  const sheet = sheets[c.sheet];
  if (!sheet) return false;
  const cv = document.createElement('canvas');
  cv.width = CELL;
  cv.height = CELL;
  const ctx = cv.getContext('2d');
  ctx.drawImage(sheet, c.col * CELL, c.row * CELL, CELL, CELL, 0, 0, CELL, CELL);
  if (c.overlay) {
    ctx.globalAlpha = 0.75;
    ctx.fillStyle = pal.bg;
    ctx.fillRect(15, 15, 9, 9);
    ctx.globalAlpha = 1;
    ctx.fillStyle = pal.text;
    ctx.font = 'bold 7px monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(c.overlay, 19.5, 19.5);
  }
  map.addImage(id, ctx.getImageData(0, 0, CELL, CELL), { pixelRatio: 1 });
  return true;
}

const dim = ['case', ['==', ['get', 'stale'], 1], 0.45, 1];

export const HALO = 'tm-stations-halo';

// The labels sit above the icon and give way in a crowd; the icons never do. A
// station just heard has a halo under it (map-model.js HALO_S): RF green, IS blue.
export function addStations(map, pal, beforeId) {
  map.addSource(LAYER, { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  const bySrc = ['case', ['==', ['get', 'src'], 'is'], pal.is, pal.rf];
  map.addLayer({ id: HALO, type: 'circle', source: LAYER, filter: ['==', ['get', 'fresh'], 1],
    paint: { 'circle-radius': 15, 'circle-color': bySrc, 'circle-opacity': 0.12,
      'circle-stroke-width': 2, 'circle-stroke-color': bySrc, 'circle-stroke-opacity': 0.55 } }, beforeId);
  map.addLayer({
    id: LAYER, type: 'symbol', source: LAYER,
    layout: {
      'icon-image': ['get', 'icon'], 'icon-allow-overlap': true, 'icon-ignore-placement': true, 'icon-anchor': 'center',
      'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': 12, 'text-offset': [0, -1.6],
      'text-anchor': 'bottom', 'text-optional': true, 'text-allow-overlap': false,
    },
    paint: { 'text-color': pal.text, 'text-halo-color': pal.bg, 'text-halo-width': 1.6, 'text-halo-blur': 0.4,
      'icon-opacity': dim, 'text-opacity': dim },
  }, beforeId);
}

// The rows the list shows: their images first, then the data.
export function setStations(map, rows, now, pal) {
  const data = stationFeatures(rows, now);
  data.features.forEach((f) => ensureStationImage(map, f.properties.icon, pal));
  map.getSource(LAYER)?.setData(data);
}
