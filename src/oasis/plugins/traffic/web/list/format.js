// How TRAFFIC writes a station: in the station's units (aircraft too: km/h or
// mph, never knots or nautical miles), with old oasis's styling. Returns
// escaped markup or plain text. Shared by the TRAFFIC list, its records and
// the map's popups.

import { altColor, operator } from '/js/adsb.js';
import { t, whole } from '/js/texts.js';
import { latLonToGrid } from '/js/maidenhead.js';
import { AIRCRAFT_SYMBOL, ageOf, aircraftComment, bearing, compass, symbolCell, symbolKind } from './list-model.js';

// The station: its units and position (/api/station). Distances need the position.
// zoom: where the traffic map opens over the station (station.json map_zoom).
export const place = { units: 'imperial', lat: null, lon: null, zoom: 10, callsign: '', fields: {}, values: {} };

export async function loadPlace() {
  try {
    const d = await (await fetch('/api/station', { cache: 'no-store' })).json();
    const v = d.values || {};
    place.fields = d.fields || {};          // station.json, its labels in the station's language
    place.values = v;
    place.units = v.units || 'imperial';
    place.callsign = v.callsign || '';
    place.lat = typeof v.latitude === 'number' ? v.latitude : null;
    place.lon = typeof v.longitude === 'number' ? v.longitude : null;
    if (typeof v.map_zoom === 'number') place.zoom = v.map_zoom;
  } catch (_) { /* no distances without the station's position */ }
  return place;
}

export const SOURCES = { adsb: { key: 'traffic.via.adsb', color: 'var(--src-adsb)' },
  rf: { key: 'traffic.via.rf', color: 'var(--src-rf)' }, is: { key: 'traffic.via.is', color: 'var(--src-is)' } };
export const KIND_TEXT = {
  car: 'traffic.kind.car', motorcycle: 'traffic.kind.motorcycle', truck: 'traffic.kind.truck', rv: 'traffic.kind.rv',
  bus: 'traffic.kind.bus', train: 'traffic.kind.train', bicycle: 'traffic.kind.bicycle', aircraft: 'traffic.kind.aircraft',
  heli: 'traffic.kind.heli', balloon: 'traffic.kind.balloon', marine: 'traffic.kind.marine', pedestrian: 'traffic.kind.pedestrian',
  wx: 'traffic.kind.wx', digi: 'traffic.kind.digi', igate: 'traffic.kind.igate', antenna: 'traffic.kind.antenna',
  home: 'traffic.kind.home', safety: 'traffic.kind.safety', services: 'traffic.kind.services', fire: 'traffic.kind.fire',
  other: 'traffic.kind.misc',          // not .other: that ending is a plural form's
};
export const HAZARD_TEXT = { fire: 'traffic.hazard.fire', hurricane: 'traffic.hazard.hurricane', tornado: 'traffic.hazard.tornado',
  flood: 'traffic.hazard.flood', smoke: 'traffic.hazard.smoke', skywarn: 'traffic.hazard.skywarn', emergency: 'traffic.hazard.emergency' };
const COMPASS_TEXT = { n: 'traffic.compass.n', ne: 'traffic.compass.ne', e: 'traffic.compass.e', se: 'traffic.compass.se',
  s: 'traffic.compass.s', sw: 'traffic.compass.sw', w: 'traffic.compass.w', nw: 'traffic.compass.nw' };
export const AGO_TEXT = { s: 'traffic.ago.s', m: 'traffic.ago.m', h: 'traffic.ago.h' };
const AC_TEXT = { 'traffic.ac.squawk': 'traffic.ac.squawk', 'traffic.ac.emergency': 'traffic.ac.emergency',
  'traffic.ac.military': 'traffic.ac.military', 'traffic.ac.suspected': 'traffic.ac.suspected' };
const SYM_PX = 20;
const R_KM = 6371;
const rad = (d) => (d * Math.PI) / 180;

export const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;');

export function km(lat, lon) {
  if (place.lat == null || lat == null || lon == null) return null;
  const a = Math.sin(rad(lat - place.lat) / 2) ** 2
    + Math.cos(rad(place.lat)) * Math.cos(rad(lat)) * Math.sin(rad(lon - place.lon) / 2) ** 2;
  return 2 * R_KM * Math.asin(Math.sqrt(a));
}
export const metric = () => place.units === 'metric';
export const alt = (ft) => (typeof ft !== 'number' ? '—' : metric() ? `${whole(ft * 0.3048)} m` : `${whole(ft)} ft`);
export const speed = (kt) => (typeof kt !== 'number' ? '—' : metric() ? `${Math.round(kt * 1.852)} km/h` : `${Math.round(kt * 1.150779)} mph`);
export const dist = (k) => (k == null ? '—' : metric() ? `${k.toFixed(1)} km` : `${(k / 1.609344).toFixed(1)} mi`);
export const dir = (deg) => t(COMPASS_TEXT[compass(deg)]);
// A time ago, as the list writes it (3m ago).
export function ago(seconds) {
  const a = ageOf(seconds);
  return t(AGO_TEXT[a.unit], { n: a.n });
}
export const symbolOf = (r) => r.symbol || (r.type === 'aircraft' ? AIRCRAFT_SYMBOL : null);
export const kindOf = (r) => symbolKind(symbolOf(r));
export const commentOf = (r) => (r.type === 'aircraft'
  ? aircraftComment(r).map(([k, v]) => t(AC_TEXT[k], v)).join(' · ') : r.comment || '');
export const gridOf = (r) => (r.lat != null && r.lon != null ? latLonToGrid(r.lat, r.lon, 6) : '—');
export const age = (s) => (s < 60 ? `${Math.round(s)} s` : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h`);

// Distance and the direction from the station, as old oasis: one decimal under 100.
export function distText(r) {
  const k = km(r.lat, r.lon);
  if (k == null) return '—';
  const v = metric() ? k : k / 1.609344;
  if (v < 0.1) return t('traffic.here');
  const n = v < 100 ? v.toFixed(1) : String(Math.round(v));
  return `${n} ${metric() ? 'km' : 'mi'} ${dir(bearing(place.lat, place.lon, r.lat, r.lon))}`;
}
// Speed, and while moving its course: an arrow turned to it, the compass point and the degrees.
export function speedHtml(r) {
  if (!(r.speed_kt > 0) || typeof r.course !== 'number') return esc(speed(r.speed_kt));
  return `${esc(speed(r.speed_kt))} <span class="tr-dir"><i style="transform:rotate(${Math.round(r.course)}deg)">&#8593;</i>`
    + ` ${esc(dir(r.course))} ${Math.round(r.course)}&deg;</span>`;
}
// TYPE: the APRS symbol (hessu/aprs-symbols, old oasis's sprites) and what it says.
export function symbolHtml(r) {
  const c = symbolCell(symbolOf(r));
  return `<span class="tr-sym" style="background-image:url('/plugins/traffic/assets/aprs-symbols-24-${c.sheet}.png');`
    + `background-position:${-c.col * SYM_PX}px ${-c.row * SYM_PX}px">${c.overlay ? `<b class="tr-ovl">${esc(c.overlay)}</b>` : ''}</span>`;
}
export const kindText = (r) => t(KIND_TEXT[kindOf(r)]);
export const typeHtml = (r) => `${symbolHtml(r)}${esc(kindText(r))}`;

// Old oasis's aircraft styling (adopted 2026-10-02): the call in its source's
// colour, an airline's telephony name after it. No callsign heard yet: the
// ICAO address stands in, dimmed so it never reads as one.
export function callHtml(r) {
  const noCall = r.type === 'aircraft' && (!r.call || r.call === r.hex);
  const name = r.type === 'aircraft' && !noCall ? operator(r.call) : '';
  const tip = noCall ? ` title="${esc(t('traffic.no_callsign'))}"` : '';
  return `<span class="tr-call${noCall ? ' tr-hex' : ''}"${tip} style="--src:${(SOURCES[r.via] || {}).color || 'var(--text)'}">${esc(r.call || r.hex)}</span>`
    + (name ? ` <span class="tr-op">[${esc(name)}]</span>` : '')
    + (r.type === 'object' ? ` <span class="tr-obj">[${esc(t('traffic.obj'))}]</span>` : '');
}

// An aircraft's altitude in the flight-level colours. Only aircraft: an APRS
// altitude is the ground's elevation, which the ramp would misrepresent.
export function altHtml(r, ft) {
  if (r.type !== 'aircraft' || (typeof ft !== 'number' && !r.on_ground)) return esc(alt(ft));
  const colour = altColor(r.on_ground ? 'ground' : ft);
  return `<span class="tr-alt" style="--alt:${colour}">${esc(alt(ft))}</span>`;
}
