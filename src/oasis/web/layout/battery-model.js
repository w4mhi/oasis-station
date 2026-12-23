// The battery on System Health (decided 2026-10-19, the mock-up's B): pure, for
// a test. From oasis-safety's retained safety.battery:
//   none        no battery feature: System Health as it always was
//   unset       installed, not set up: SET UP BATTERY in amber, the tile's colour kept
//   starting    the reader just started: nothing said yet
//   no_signal   set up, nothing heard for a minute: BATTERY NO SIGNAL in amber
//   good, charging, low, critical   the lamps, the volts and the time on this
//               battery; LOW and CRITICAL colour the tile and take its big word
// Three dots (HW ASSIGN's pips), red, amber, green, always drawn dim; the battery's word lights one
// (the maintainer, 2026-10-29: the ten-lamp gauge read the chemistry, not the word).

export const SEGMENTS = 3;
const LIT = { critical: 0, low: 1, good: 2, charging: 2 };
const TONES = ['r', 'a', 'g'];

/** The battery is on System Health at all. */
export const shown = (v) => !!v && v.state && v.state !== 'none';

/** The three lamps' classes: each its colour, dim ("rd") unless the word lights it. */
export function lamps(v) {
  const on = v ? LIT[v.state] : undefined;
  return TONES.map((tone, i) => (i === on ? tone : `${tone}d`));
}

/** How long this battery has been on, from safety.battery's since (epoch s): words key and vars, or null. */
export function onBattery(since, now = Date.now() / 1000) {
  if (since == null) return null;
  const m = Math.max(0, Math.floor((now - since) / 60));
  if (m < 60) return { key: 'layout.battery.time_min', vars: { m } };
  if (m < 1440) return { key: 'layout.battery.time_h', vars: { h: Math.floor(m / 60), m: m % 60 } };
  return { key: 'layout.battery.time_d', vars: { d: Math.floor(m / 1440), h: Math.floor((m % 1440) / 60) } };
}

/** {mark: {lamps, key, vars, amber} | null, word: key | null, card: 'warn' | 'down' | null, line: key | null}. */
export function face(v, now = Date.now() / 1000) {
  if (!shown(v)) return { mark: null, word: null, card: null, line: null };
  const line = 'layout.health.watching_battery';
  if (v.state === 'unset') return { mark: { lamps: null, key: 'layout.battery.set_up', amber: true }, word: null, card: null, line: null };
  if (v.state === 'starting') return { mark: { lamps: lamps(null), key: 'layout.battery.starting' }, word: null, card: null, line };
  if (v.state === 'no_signal') {
    return { mark: { lamps: lamps(null), key: v.key_error ? 'layout.battery.wrong_key' : 'layout.battery.no_signal', amber: true },
      word: null, card: null, line };
  }
  const on = onBattery(v.since, now);
  const mark = on ? { lamps: lamps(v), key: 'layout.battery.volts_time', vars: { volts: v.volts.toFixed(2) }, time: on }
    : { lamps: lamps(v), key: 'layout.battery.volts', vars: { volts: v.volts.toFixed(2) } };
  if (v.state === 'critical') return { mark, word: 'layout.battery.critical', card: 'down', line };
  if (v.state === 'low') return { mark, word: 'layout.battery.low', card: 'warn', line };
  return { mark, word: null, card: null, line };
}

/** The temperature in the station's units. */
export function temp(c, units) {
  if (c == null) return null;
  return units === 'metric' ? `${c.toFixed(1)} °C` : `${Math.round(c * 9 / 5 + 32)} °F`;
}

/** "n s ago" / "n min ago" as words keys. */
export function ago(seconds) {
  if (seconds == null) return null;
  return seconds < 60 ? { key: 'layout.battery.ago_s', vars: { n: Math.max(0, Math.round(seconds)) } }
    : { key: 'layout.battery.ago_min', vars: { n: Math.floor(seconds / 60) } };
}

/** The drawer's value class for the volts: as the lamps say it. */
export const voltsClass = (v) => ({ good: 'ok', charging: 'ok', low: 'warn', critical: 'hot' }[v && v.state] || '');
