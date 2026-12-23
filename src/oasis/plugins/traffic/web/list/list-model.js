// TRAFFIC's list, the pure half (old oasis's list, ported): the APRS symbol's
// sprite cell and kind, the last-heard date, the age's band, the compass, the
// per-column filters. No DOM, no texts: the panel renders.

// An APRS symbol is two characters: the table ('/' primary, else alternate or an
// overlay) and the code. Sheets of 16 x 6 cells, codes from '!' (hessu/aprs-symbols).
export function symbolCell(symbol) {
  const s = typeof symbol === 'string' && symbol.length >= 2 ? symbol : '/-';
  let idx = s.charCodeAt(1) - 33;
  if (idx < 0 || idx > 95) idx = 0;
  // An overlay (a digit or a capital as the table character) is drawn over the alternate symbol.
  const overlay = /^[0-9A-Z]$/.test(s[0]) ? s[0] : '';
  return { sheet: s[0] === '/' ? 0 : 1, col: idx % 16, row: Math.floor(idx / 16), overlay };
}

// An aircraft with no symbol from its source: the primary table's small aircraft.
export const AIRCRAFT_SYMBOL = "/'";
export const EMERGENCY_SQUAWKS = ['7500', '7600', '7700'];

// An aircraft's comment, old oasis's: the squawk, an emergency squawk flagged, a military
// mark (confirmed by its ICAO block, or suspected). Text keys: the panel renders them.
export function aircraftComment(r) {
  const bits = [];
  if (r.squawk) bits.push(['traffic.ac.squawk', { code: r.squawk }]);
  if (EMERGENCY_SQUAWKS.includes(r.squawk)) bits.push(['traffic.ac.emergency', { code: r.squawk }]);
  if (r.military === 'confirmed') bits.push(['traffic.ac.military', {}]);
  if (r.military === 'suspected') bits.push(['traffic.ac.suspected', {}]);
  return bits;
}

const KIND = {
  '>': 'car', j: 'car', v: 'car', '<': 'motorcycle', k: 'truck', u: 'truck', R: 'rv', U: 'bus', '=': 'train',
  b: 'bicycle', "'": 'aircraft', '^': 'aircraft', g: 'aircraft', X: 'heli', O: 'balloon',
  s: 'marine', Y: 'marine', C: 'marine', '[': 'pedestrian', p: 'pedestrian', _: 'wx', W: 'wx',
  '#': 'digi', '&': 'igate', r: 'antenna', y: 'antenna', '`': 'antenna', '-': 'home',
  '!': 'safety', P: 'safety', a: 'safety', f: 'safety', d: 'safety', c: 'safety', A: 'safety', h: 'safety',
  o: 'safety', '+': 'safety', '?': 'services', $: 'services', ';': 'services', B: 'services', K: 'services',
  ':': 'fire',
};

// Public safety is the primary table's codes. In the alternate table the same
// codes mean a church, a ham store, parking: only these are safety there, and
// its 'a' badge only as ARES, RACES or SATERN (or bare): an L over it is LoRa,
// a W Winlink.
const ALT_SAFETY = { '!': true, c: true, a: ['\\', 'A', 'R', 'S'] };

// The kind of station a symbol says (old oasis's aprs-types table: the code
// decides, except for public safety, where the table does too).
export function symbolKind(symbol) {
  const [table, code] = typeof symbol === 'string' && symbol.length >= 2 ? symbol : ['', ''];
  const kind = KIND[code] || 'other';
  if (kind !== 'safety' || table === '/') return kind;
  const alt = ALT_SAFETY[code];
  return alt === true || (Array.isArray(alt) && alt.includes(table)) ? 'safety' : 'other';
}

const two = (v) => String(v).padStart(2, '0');

// Last heard, as old oasis wrote it: the UTC date and time, and the local time.
export function heardText(epochS) {
  const d = new Date(epochS * 1000);
  if (Number.isNaN(d.getTime())) return null;
  return { utc: `${d.toISOString().slice(0, 19).replace('T', ' ')}Z`,
    local: `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}` };
}

// Age: {n, unit: 's'|'m'|'h', band: 'ok' (under 30 min) | 'warn' (under 6 h) | 'old'}.
export function ageOf(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return { n: s, unit: 's', band: 'ok' };
  if (s < 3600) return { n: Math.floor(s / 60), unit: 'm', band: s < 1800 ? 'ok' : 'warn' };
  return { n: Math.floor(s / 3600), unit: 'h', band: s < 6 * 3600 ? 'warn' : 'old' };
}

export const COMPASS = ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw'];
export const compass = (deg) => COMPASS[Math.round((((deg % 360) + 360) % 360) / 45) % 8];

// Initial bearing from (lat1, lon1) to (lat2, lon2), degrees true.
export function bearing(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180, p1 = lat1 * r, p2 = lat2 * r, dl = (lon2 - lon1) * r;
  const y = Math.sin(dl) * Math.cos(p2);
  const x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
  return ((Math.atan2(y, x) / r) + 360) % 360;
}

// The callsign filter: a case-insensitive prefix, or a * wildcard over the whole call (K7*9).
export function callMatches(call, pattern) {
  const p = String(pattern || '').trim().toUpperCase();
  if (!p) return true;
  const c = String(call || '').toUpperCase();
  if (!p.includes('*')) return c.startsWith(p);
  const re = new RegExp(`^${p.split('*').map((x) => x.replace(/[.+?^${}()|[\]\\]/g, '\\$&')).join('.*')}$`);
  return re.test(c);
}

// The grid filter's value for a row: its 4-character square, or '' with no position.
export const grid4 = (grid) => (grid && grid !== '—' ? grid.slice(0, 4) : '');

// Every row passes when no filter is set; 'nofix' is the grid filter's "no position".
export function passes(row, f) {
  if (f.call && !callMatches(row.call, f.call)) return false;
  if (f.kind && row.kind !== f.kind) return false;
  if (f.grid && (f.grid === 'nofix' ? row.grid4 !== '' : row.grid4 !== f.grid)) return false;
  return true;
}

// A hazard (hazards.json): matched by the symbol alone; a whole word of name_exclude in the
// comment or call vetoes it. The hazard's key, or null.
export function hazardKeyOf(row, hazards) {
  const sym = typeof row.symbol === 'string' && row.symbol.length >= 2 ? row.symbol : '';
  if (!sym) return null;
  const text = `${row.comment || ''} ${row.call || ''}`.toUpperCase();
  const vetoed = (kw) => kw && new RegExp(`\\b${String(kw).toUpperCase().replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`).test(text);
  for (const h of hazards || []) {
    if (!(h.symbols || []).some((p) => p[0] === sym[0] && p[1] === sym[1])) continue;
    if ((h.name_exclude || []).some(vetoed)) continue;
    return h.key;
  }
  return null;
}

// A hazard an operator marked cleared (station-wide, alerts.py): hidden until the
// station reports again (a newer heard_at than the one it was cleared on).
export const isCleared = (row, cleared) => cleared != null && cleared[row.key] != null && row.heard_at <= cleared[row.key] + 0.5;

// An incident reported fully contained is over: not counted, not listed.
export function contained(row) {
  const m = String(row.comment || '').match(/Containment:\s*(\d+)\s*%/i);
  return m != null && Number(m[1]) === 100;
}

// Not heard for this long: dimmed. By source: an aircraft talks every second,
// an APRS station beacons every 10 to 30 minutes.
// A hazard's comment as its feed writes it ("RIVER Fire | Cause: Human | Size:
// 15 Acres | Containment: 0%"), in two: how big it is and how far contained
// (what an operator must not lose to a cut line; the values alone, their
// labels would wrap the tile), and the rest, in its order.
export function hazardFacts(comment) {
  const facts = [], rest = [];
  String(comment || '').split('|').map((p) => p.trim()).filter(Boolean)
    .forEach((p) => {
      const m = p.match(/^(?:size|containment)\s*:\s*(.*)$/i);
      if (m) facts.push(m[1]); else rest.push(p);
    });
  return { facts: facts.join(' · '), rest: rest.join(' | ') };
}

export const STALE_S = { adsb: 60, aprs: 3600 };
export const STALE_DEFAULT_S = 60;

// A row the bus no longer holds, or not heard within its source's window.
export const stale = (row, now) => !row.live || now - row.heard_at > (STALE_S[row.source] ?? STALE_DEFAULT_S);

/** A source pill pressed: on or off. Every pill shown chosen is the same view as
 *  none, so it goes back to none: the pills return to their unfilled look (old
 *  oasis's kiosk rule; the kiosk's chips do the same). */
export function togglePill(chosen, v, shown) {
  const out = new Set(chosen);
  if (out.has(v)) out.delete(v); else out.add(v);
  return shown.length && shown.every((x) => out.has(x)) ? new Set() : out;
}

// The list's time sections, newest first: heard in the last NOW_S, in the last hour, earlier.
export const NOW_S = 300;
export const HOUR_S = 3600;
export const sectionOf = (ageS) => (ageS <= NOW_S ? 'now' : ageS <= HOUR_S ? 'hour' : 'old');

// An aircraft in an emergency (its flag, or an emergency squawk) while it is still heard.
export const squawking = (r, now) => r.type === 'aircraft' && now - r.heard_at <= NOW_S
  && (!!r.emergency || EMERGENCY_SQUAWKS.includes(r.squawk));

export const NEW_HAZARD_S = 3600;      // a hazard is new for this long after it is first heard
export const MAX_TILES = 3;

// ALERTS, from items [{r, hazard: its key or null, km: from the station or null}].
// tiles: what is live or new (an aircraft in an emergency, a hazard in its first
// hour), emergencies first, then the nearest. lines: one per hazard type, every
// age, with its nearest and when the newest was first heard. A hazard is posted
// once and seldom repeated, so it is counted, not shown as a tile for ever.
export function alertsOf(items, now) {
  const far = (x) => (x.km == null ? Infinity : x.km);
  const tiles = items.map((x) => ({ ...x, live: squawking(x.r, now) }))
    .filter((x) => x.live || (x.hazard && now - (x.r.first_heard ?? x.r.heard_at) <= NEW_HAZARD_S))
    .sort((a, b) => (b.live ? 1 : 0) - (a.live ? 1 : 0) || far(a) - far(b));
  const by = new Map();
  items.filter((x) => x.hazard).forEach((x) => {
    const first = x.r.first_heard ?? x.r.heard_at;
    const l = by.get(x.hazard) || { key: x.hazard, n: 0, near: null, newest: 0 };
    l.n += 1;
    if (x.km != null && (!l.near || x.km < l.near.km)) l.near = x;
    l.newest = Math.max(l.newest, first);
    by.set(x.hazard, l);
  });
  return { tiles, lines: [...by.values()] };
}

// Tracking (station-wide, alerts.py): a callsign exactly, or a pattern with *
// over the whole call (N0CALL-* is every SSID). An aircraft with no callsign
// yet goes by its address.
export const callOf = (r) => String(r.call || r.hex || '').toUpperCase();
export function tracks(call, pattern) {
  const p = String(pattern || '').toUpperCase(), c = String(call || '').toUpperCase();
  if (!p || !c) return false;
  if (!p.includes('*')) return c === p;
  return new RegExp(`^${p.split('*').map((x) => x.replace(/[.+?^${}()|[\]\\]/g, '\\$&')).join('.*')}$`).test(c);
}
// The pattern that tracks this call: its own first, else the first wildcard; null when
// none, or when the call is excluded from the patterns that cover it (alerts.py).
export const trackedBy = (call, patterns, excluded = []) => patterns.find((p) => !p.includes('*') && tracks(call, p))
  || (excluded.includes(String(call || '').toUpperCase()) ? null : patterns.find((p) => tracks(call, p)) || null);

