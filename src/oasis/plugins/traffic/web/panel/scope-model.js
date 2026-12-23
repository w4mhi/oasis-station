// What the station's own radios hear, the pure half: where a station sits on
// the scope (north up, the station at the centre). No DOM, no texts.

import { HOUR_S, bearing, sectionOf, squawking, stale } from '../list/list-model.js';

export const RINGS = [5, 25, 100, 250];        // in the station's unit, mi or km
export const R = 110;                           // the outer ring, in the scope's own units
const KM_PER = { km: 1, mi: 1.609344 };
const rad = (d) => (d * Math.PI) / 180;

// Square-root range: a car 3 away and an aircraft 130 away both read. Beyond
// the outer ring a station sits on it.
export const radius = (d, max = RINGS[RINGS.length - 1]) => R * Math.sqrt(Math.min(Math.max(d, 0), max) / max);

export function distanceKm(lat1, lon1, lat2, lon2) {
  const a = Math.sin(rad(lat2 - lat1) / 2) ** 2 + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(a));
}

// rows: what the list shows. Only what was heard on the air here (RF, ADS-B):
// APRS-IS says nothing about this station's reach. An aircraft only until
// the list dims it (not heard for a minute: it has moved on from where it is
// drawn); anything else only if heard in the last hour:
// the scope is what is around now, never a dimmed past. Oldest first, so the
// newest is drawn on top. all: a hazard or the emergency chip listed alone,
// every one of them with a position, whatever its source or age. tracked: the
// tracked stations, always drawn where they were last heard, and marked.
export function blips(rows, station, unit, now, all = false, tracked = []) {
  if (!station || station.lat == null || station.lon == null) return [];
  const mine = new Set(tracked.map((r) => r.key));
  const drawn = rows.filter((r) => !mine.has(r.key) && (all || (r.via !== 'is' && (r.type === 'aircraft' ? !stale(r, now) : now - r.heard_at <= HOUR_S))));
  return [...drawn, ...tracked].filter((r) => r.lat != null && r.lon != null).map((r) => {
    const d = distanceKm(station.lat, station.lon, r.lat, r.lon) / KM_PER[unit];
    const b = rad(bearing(station.lat, station.lon, r.lat, r.lon)), rr = radius(d);
    return { key: r.key, call: r.call || r.hex || r.key, via: r.via, x: rr * Math.sin(b), y: -rr * Math.cos(b),
      aircraft: r.type === 'aircraft', course: typeof r.course === 'number' ? r.course : null,
      section: sectionOf(Math.max(0, now - r.heard_at)), emergency: squawking(r, now), tracked: mine.has(r.key) };
  }).sort((a, b) => (a.tracked ? 1 : 0) - (b.tracked ? 1 : 0)
    || (a.section === b.section ? 0 : a.section === 'now' ? 1 : b.section === 'now' ? -1 : 0));
}
