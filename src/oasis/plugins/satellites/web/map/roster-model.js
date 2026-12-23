// The roster's decisions, pure: each satellite's next pass and its section
// (in a pass, rising within 10 minutes, the next hour, later, none), the view
// (ALL, MON), the filters (kind, band) and the search. The roster,
// the map, the timeline and the sky all draw what this keeps.

export const VIEWS = ['all', 'mon'];
export const BANDS = { '2m': [144, 148], '70cm': [420, 450], '23cm': [1240, 1300], wx: [137, 138] };
export const HOUR_S = 3600;
export const SOON_S = 600;        // AOS within 10 minutes: a tile, amber
export const STALE_DAYS = 7;       // elements a week old put a pass minutes off

// A satellite's colour on the map is its most telling label's (decided with the
// maintainer 2026-10-07): crewed white, voice orange, linear violet, APRS
// green (as APRS on the air everywhere in OASIS), SSTV blue, weather cyan, data sand.
export const KINDS = ['crewed', 'voice', 'linear', 'aprs', 'sstv', 'weather', 'data'];
const KIND_OF_LABEL = { CREWED: 'crewed', VOICE: 'voice', FM: 'voice', LINEAR: 'linear', SSB: 'linear', APRS: 'aprs',
  SSTV: 'sstv', WEATHER: 'weather', DATA: 'data' };

export function kindOfLabel(label) {
  return KIND_OF_LABEL[label] || 'data';
}

/** The kind a satellite is drawn in: its first label in KINDS order. */
export function kindOf(sat) {
  const kinds = new Set((sat.labels || []).map(kindOfLabel));
  return KINDS.find((k) => kinds.has(k)) || 'data';
}

/** Every kind a satellite's labels give it (a chosen kind keeps it by any of them: APRS keeps the ISS). */
export function kindsOf(sat) {
  const kinds = new Set((sat.labels || []).map(kindOfLabel));
  return kinds.size ? [...kinds] : ['data'];
}

/** The filter options worth offering, with how many satellites of the roster each keeps. */
export function present(roster) {
  const sats = roster || [];
  const count = (fn) => (v) => ({ v, n: sats.filter((s) => fn(s).includes(v)).length });
  return {
    kinds: KINDS.map(count(kindsOf)).filter((x) => x.n),
    bands: Object.keys(BANDS).map(count(bandsOf)).filter((x) => x.n),
  };
}

/** A filter value pressed: on or off; every one shown chosen is the same as none (TRAFFIC's pills). */
export function toggle(chosen, v, shown) {
  const out = new Set(chosen || []);
  if (out.has(v)) out.delete(v); else out.add(v);
  return shown.length && shown.every((x) => out.has(x)) ? [] : [...out];
}

/** The pass under way or the next one: the first whose LOS is still ahead. */
export function nextPass(passes, now) {
  return (passes || []).find((p) => p.los > now) || null;
}

/** Where a pass puts its satellite in the roster: 'up' under way, 'soon'
 *  AOS within 10 minutes, 'hour' within the hour, 'later', or 'none'. */
export function section(pass, now) {
  if (!pass) return 'none';
  if (pass.aos <= now) return 'up';
  if (pass.aos - now <= SOON_S) return 'soon';
  return pass.aos - now <= HOUR_S ? 'hour' : 'later';
}

export function bandsOf(sat) {
  return Object.keys(BANDS).filter((b) => (sat.downlinks || []).some((d) => d.freq_mhz >= BANDS[b][0] && d.freq_mhz <= BANDS[b][1]));
}

/** The name the operator knows a satellite by, and the rest of it. */
export function nameOf(sat) {
  return sat.designator || sat.name;
}

/** Every satellite with its next pass, its section and whether it is
 *  monitored, kept by the view, the filters and the search, the next AOS first. */
export function rows({ roster, passes, monitored, view = 'all', search = '', filters = {}, now }) {
  const mon = new Set(monitored || []);
  const q = search.trim().toLowerCase();
  const kinds = filters.kinds && filters.kinds.length ? new Set(filters.kinds) : null;
  const bands = filters.bands && filters.bands.length ? new Set(filters.bands) : null;
  const out = [];
  for (const sat of roster || []) {
    const pass = nextPass((passes || {})[sat.norad], now);
    const row = { sat, norad: sat.norad, name: nameOf(sat), pass, monitored: mon.has(sat.norad), section: section(pass, now) };
    if (view === 'mon' && !row.monitored) continue;
    if (q && !`${sat.name} ${sat.designator || ''} ${sat.norad}`.toLowerCase().includes(q)) continue;
    if (kinds && !kindsOf(sat).some((k) => kinds.has(k))) continue;
    if (bands && !bandsOf(sat).some((b) => bands.has(b))) continue;
    out.push(row);
  }
  return out.sort((a, b) => (a.pass ? a.pass.aos : Infinity) - (b.pass ? b.pass.aos : Infinity) || a.name.localeCompare(b.name));
}

/** ALL as the operator reads a roster: by name, A to Z (MON stays in time order). */
export const byName = (rows) => [...rows].sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base', numeric: true }));

/** How many filters are on. */
export const filterCount = (f) => ['kinds', 'bands'].reduce((n, k) => n + ((f && f[k]) || []).length, 0);

/** An azimuth as its 16-wind compass point. */
export function compass(az) {
  const points = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
  return points[Math.round((((az % 360) + 360) % 360) / 22.5) % 16];
}

/** The listening daemon's mode for a downlink (NFM, USB, LSB, CW; WFM for Meteor's LRPT, whose IQ is
 *  recorded), or null when it cannot be heard (listen_api.py mode_for). */
export function listenMode(mode) {
  const toks = String(mode || '').toUpperCase().split(/[^A-Z0-9]+/).filter(Boolean);
  if (toks.some((t) => t.startsWith('LRPT'))) return 'WFM';
  for (const t of toks) {
    if (t.startsWith('CW')) return 'CW';
    if (t.startsWith('LSB')) return 'LSB';
    if (['USB', 'SSB', 'DSB'].some((p) => t.startsWith(p))) return 'USB';
  }
  const fm = ['FM', 'NFM', 'FMN', 'AFSK', 'FSK', 'GFSK', 'GMSK', 'MSK', 'SSTV', 'APT', 'APRS', 'DUV'];
  return toks.some((t) => fm.some((p) => t.startsWith(p))) ? 'NFM' : null;
}

