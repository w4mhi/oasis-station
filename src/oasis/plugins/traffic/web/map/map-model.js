// The traffic map's decisions, as data: which region to draw, which station
// ?focus= names, the GeoJSON of stations and aircraft, the range rings. No DOM,
// no MapLibre, no texts: the modules beside it draw.

import { stale } from '../list/list-model.js';
import { shapeFor } from './aircraft-shapes.js';

export const REGION_KEY = 'oasis.traffic.map.region';     // the last region chosen, this browser's
export const RINGS = [10, 25, 50, 100, 200];               // in the station's unit
const KM_PER = { km: 1, mi: 1.609344 };
const R_KM = 6371;

// /api/maps entries as menu rows. Only an OpenMapTiles archive draws: any other kind would draw blank.
export function regionsOf(maps) {
  return (maps || []).map((m) => ({ ...m, value: `${m.source}/${m.name}`, usable: m.kind === 'omt' }));
}

// The remembered region when it is still there and usable, else the first usable, else none.
export function pickRegion(regions, remembered) {
  return regions.find((r) => r.usable && r.value === remembered) || regions.find((r) => r.usable) || null;
}

// An uploaded file's name as a map's: what a URL can carry.
export const mapName = (file) => String(file || '').replace(/\.pmtiles$/i, '').replace(/[^A-Za-z0-9._-]+/g, '_')
  .replace(/^[._]+/, '') || 'map';

// [[w, s], [e, n]] for fitBounds, or null when the archive says nothing usable.
export function boundsOf(region) {
  const [w, s, e, n] = region?.bounds || [];
  if (![w, s, e, n].every(Number.isFinite) || w >= e || s >= n) return null;
  return [[w, s], [e, n]];
}

// The base style with no archive: its background and glyphs only (labels still draw).
export function bareStyle(style) {
  return { version: 8, glyphs: style.glyphs, sources: {}, layers: [style.layers[0]] };
}

// ?focus=<key>: a station key as the list uses it (aprs.N0CALL-9, adsb.a1b2c3).
export function focusOf(search) {
  const key = new URLSearchParams(search || '').get('focus');
  const k = key ? key.trim() : '';
  return k && k.length <= 120 ? k : null;
}

const located = (r) => typeof r.lat === 'number' && typeof r.lon === 'number';

// An APRS station's image: its symbol (two characters), drawn from the sprite sheets.
export const stationImage = (symbol) => `aprs:${typeof symbol === 'string' && symbol.length >= 2 ? symbol.slice(0, 2) : '/-'}`;
export const aircraftImage = (shape, colour) => `ac:${shape.key}:${shape.filled ? 'f' : 'h'}:${colour}`;
export function parseImage(id) {
  if (id.startsWith('aprs:')) return { kind: 'station', symbol: id.slice(5) };
  const m = /^ac:([a-z]+):([fh]):(.+)$/.exec(id);
  return m ? { kind: 'aircraft', shape: { key: m[1], filled: m[2] === 'f' }, colour: m[3] } : null;
}

const collection = (features) => ({ type: 'FeatureCollection', features });
const point = (r, properties) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [r.lon, r.lat] }, properties });

// APRS stations and objects with a position.
// A station heard within HALO_S wears a halo in its source's colour (old oasis: its last refresh).
export const HALO_S = 15;

export function stationFeatures(rows, now) {
  return collection(rows.filter((r) => (r.type === 'station' || r.type === 'object') && located(r))
    .map((r) => point(r, { key: r.key, label: r.call || r.key, icon: stationImage(r.symbol), stale: stale(r, now) ? 1 : 0,
      fresh: now - r.heard_at <= HALO_S ? 1 : 0, src: r.via === 'is' ? 'is' : 'rf' })));
}

// Aircraft the bus still holds, with a position: shaped by category, coloured by altitude, turned to the course.
export function aircraftFeatures(rows, now, colourOf) {
  return collection(rows.filter((r) => r.type === 'aircraft' && r.live && located(r)).map((r) => {
    const colour = colourOf(r.on_ground ? 'ground' : r.alt_ft);
    return point(r, { key: r.key, label: `${r.call || r.hex || ''}${r.emergency ? ' ⚠' : ''}`.toUpperCase(),
      icon: aircraftImage(shapeFor(r), colour), course: typeof r.course === 'number' ? r.course : 0,
      stale: stale(r, now) ? 1 : 0 });
  }));
}

// The point d km from (lat, lon) on bearing brg, great circle.
export function destination(lat, lon, d, brg) {
  const r = Math.PI / 180, a = d / R_KM, p1 = lat * r, l1 = lon * r, b = brg * r;
  const p2 = Math.asin(Math.sin(p1) * Math.cos(a) + Math.cos(p1) * Math.sin(a) * Math.cos(b));
  const l2 = l1 + Math.atan2(Math.sin(b) * Math.sin(a) * Math.cos(p1), Math.cos(a) - Math.sin(p1) * Math.sin(p2));
  return [((l2 / r + 540) % 360) - 180, p2 / r];
}

// The range rings round the station, in its unit: a circle each, and its label at the top.
export function ringFeatures(lat, lon, units, steps = 96) {
  if (typeof lat !== 'number' || typeof lon !== 'number') return collection([]);
  const unit = units === 'metric' ? 'km' : 'mi';
  const out = [];
  for (const n of RINGS) {
    const d = n * KM_PER[unit];
    const line = Array.from({ length: steps + 1 }, (_, i) => destination(lat, lon, d, (360 * i) / steps));
    out.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: line }, properties: { ring: n } });
    out.push({ type: 'Feature', geometry: { type: 'Point', coordinates: destination(lat, lon, d, 0) },
      properties: { label: `${n} ${unit}` } });
  }
  return collection(out);
}
