// The map's right cards, as data (old oasis's right stack): the base map's
// layer groups, each row's type and the type filter, the APRS stations just
// heard, the aircraft held, the hazards and the aircraft near the station.
// No DOM, no texts: cards.js and lists.js draw.

import { AIRCRAFT_SYMBOL, EMERGENCY_SQUAWKS, hazardKeyOf, symbolKind } from '../list/list-model.js';

// The base style's layers (/js/map/basemap-style.js) by what the operator turns off, in menu order.
export const LAYER_GROUPS = {
  airports: ['airport-area', 'airport-runway', 'airport-label'],
  boundaries: ['boundaries'],
  buildings: ['buildings-fill'],
  citytown: ['place-labels'],
  landuse: ['landcover-wood', 'landcover-grass', 'landuse-residential', 'landuse-commercial', 'landuse-industrial'],
  exits: ['exit-numbers'],
  peaks: ['mountain-peak'],
  pois: ['poi-labels'],
  parks: ['landuse-park', 'gr-park-fill', 'gr-park-outline', 'gr-park-label'],
  transit: ['railways', 'ferry-line'],
  roads: ['road-minor', 'road-secondary', 'road-primary', 'road-motorway', 'road-labels'],
  villages: ['pois-circle'],
  water: ['water-poly-fill', 'gr-water-label'],
  waterways: ['waterways-line'],
};

// Aircraft near the station: red inside RED_KM (or an emergency squawk, at any
// range), amber inside AMBER_KM, green out to ALERT_KM; the closest ALERT_CAP listed.
export const ALERT_KM = 15;
export const AMBER_KM = 5;
export const RED_KM = 2;
export const ALERT_CAP = 10;

const located = (r) => typeof r.lat === 'number' && typeof r.lon === 'number';
const isAprs = (r) => r.type === 'station' || r.type === 'object';

// A row's type: its hazard (hazards.json) wins, else what its symbol says.
export function typeOf(row, hazards) {
  return hazardKeyOf(row, hazards) || symbolKind(row.symbol || (row.type === 'aircraft' ? AIRCRAFT_SYMBOL : null));
}

// [{key, n}] of the located rows: the hazards first (in their catalog's order), then
// public safety, then by count and name.
export function typeCounts(rows, hazards) {
  const n = {};
  rows.filter(located).forEach((r) => { const k = typeOf(r, hazards); n[k] = (n[k] || 0) + 1; });
  const pinned = [...(hazards || []).map((h) => h.key), 'safety'];
  const rank = (k) => (pinned.includes(k) ? pinned.indexOf(k) : pinned.length);
  return Object.keys(n).sort((a, b) => rank(a) - rank(b) || n[b] - n[a] || a.localeCompare(b)).map((key) => ({ key, n: n[key] }));
}

// The type filter: the types turned off. A type never seen before is on.
export const shows = (off, key) => !off.has(key);
export const soloed = (off, key, keys) => !off.has(key) && keys.every((k) => k === key || off.has(k));

// Clicking a type's name: only it; clicking it again while alone: every type.
export function solo(off, key, keys) {
  const was = soloed(off, key, keys);
  off.clear();
  if (!was) keys.forEach((k) => { if (k !== key) off.add(k); });
  return off;
}

// The APRS stations on the map (the list's window already applied), newest first.
export const plottedAprs = (rows) => rows.filter((r) => isAprs(r) && located(r)).sort((a, b) => b.heard_at - a.heard_at);

// The aircraft the bus still holds with a position, by callsign.
export const heldAircraft = (rows) => rows.filter((r) => r.type === 'aircraft' && r.live && located(r))
  .sort((a, b) => String(a.call || a.hex).localeCompare(String(b.call || b.hex)));

// {key: n} of the hazards heard.
export function hazardCounts(rows, hazards) {
  const n = {};
  rows.forEach((r) => { const k = hazardKeyOf(r, hazards); if (k) n[k] = (n[k] || 0) + 1; });
  return n;
}

export function alertTier(squawk, km) {
  if (EMERGENCY_SQUAWKS.includes(squawk)) return 'red';
  if (km == null) return null;
  if (km < RED_KM) return 'red';
  if (km < AMBER_KM) return 'amber';
  return km <= ALERT_KM ? 'green' : null;
}

// [{row, km, tier, squawk}] of the aircraft held: emergency squawks first, then the closest.
// kmOf(row): the distance from the station, null without one.
export function aircraftAlerts(rows, kmOf) {
  return rows.filter((r) => r.type === 'aircraft' && r.live).map((r) => {
    const km = located(r) ? kmOf(r) : null;
    return { row: r, km, tier: alertTier(r.squawk, km), squawk: EMERGENCY_SQUAWKS.includes(r.squawk) };
  }).filter((a) => a.tier)
    .sort((a, b) => (b.squawk - a.squawk) || ((a.km ?? Infinity) - (b.km ?? Infinity)));
}
