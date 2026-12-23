// The grid and the ruler, as data (old oasis's): the Maidenhead lines and labels
// for a view (fields, squares or subsquares by zoom), and a measured path's
// length and bearings. No DOM, no MapLibre: grid.js draws.

import { bearing } from '../list/list-model.js';

const MAX_LINES = 400;          // a runaway view never builds too much
const R_KM = 6371;
const rad = (d) => (d * Math.PI) / 180;

// The cell size and the label's characters for a zoom: fields, squares, subsquares.
export function gridLevel(zoom) {
  if (zoom < 5) return { dLon: 20, dLat: 10, precision: 2 };
  if (zoom < 8.5) return { dLon: 2, dLat: 1, precision: 4 };
  return { dLon: 5 / 60, dLat: 2.5 / 60, precision: 6 };
}

// {lines, labels} as GeoJSON for the view {w, s, e, n}; toGrid(lat, lon, precision) names a cell.
export function gridFeatures(view, zoom, toGrid) {
  const { dLon, dLat, precision } = gridLevel(zoom);
  const w = Math.max(-180, Math.floor(view.w / dLon) * dLon), e = Math.min(180, Math.ceil(view.e / dLon) * dLon);
  const s = Math.max(-90, Math.floor(view.s / dLat) * dLat), n = Math.min(90, Math.ceil(view.n / dLat) * dLat);
  const nx = Math.min(MAX_LINES, Math.round((e - w) / dLon)), ny = Math.min(MAX_LINES, Math.round((n - s) / dLat));
  const line = (coordinates) => ({ type: 'Feature', geometry: { type: 'LineString', coordinates }, properties: {} });
  const lines = [];
  for (let i = 0; i <= nx; i++) lines.push(line([[w + i * dLon, s], [w + i * dLon, n]]));
  for (let j = 0; j <= ny; j++) lines.push(line([[w, s + j * dLat], [e, s + j * dLat]]));
  const labels = [];
  for (let i = 0; i < nx; i++) {
    for (let j = 0; j < ny; j++) {
      const lon = w + (i + 0.5) * dLon, lat = s + (j + 0.5) * dLat;
      const grid = toGrid(lat, lon, precision);
      if (grid) labels.push({ type: 'Feature', geometry: { type: 'Point', coordinates: [lon, lat] }, properties: { grid } });
    }
  }
  return { lines: { type: 'FeatureCollection', features: lines }, labels: { type: 'FeatureCollection', features: labels } };
}

export function kmBetween([lon1, lat1], [lon2, lat2]) {
  const a = Math.sin(rad(lat2 - lat1) / 2) ** 2 + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
  return 2 * R_KM * Math.asin(Math.sqrt(a));
}

// A measured path of [lon, lat] points: its length (km), its last leg's bearing and,
// past two points, the bearing from the first to the last. Null with fewer than two.
export function measure(points) {
  if (points.length < 2) return null;
  let km = 0;
  for (let i = 1; i < points.length; i++) km += kmBetween(points[i - 1], points[i]);
  const [a, b] = points.slice(-2), first = points[0], last = points[points.length - 1];
  return { km, leg: bearing(a[1], a[0], b[1], b[0]), whole: points.length > 2 ? bearing(first[1], first[0], last[1], last[0]) : null };
}
