// The kiosk's board (specs/2026-10-28-kiosk-layout-spec.md): one flag per optional
// window, and where every shown card sits on a grid of 3 or 4 columns x 6 rows
// (a board row is three thirds). WINLINK's place, the stack, is always there.

export const FLAGS = ['aprs', 'adsb', 'wx', 'sat', 'data'];
const FEATURE = { aprs: 'aprs', adsb: 'adsb', wx: 'nwr', sat: 'satellites' };   // state.plugins' ids; DATA is core

// ADS-B counts only with APRS (R4: the kiosk's rule; Setup's graph is unchanged).
const normal = (f) => ({ ...f, adsb: Boolean(f.aprs && f.adsb) });
const at = (col, w, row, h) => ({ col, w, row, h });

/** AUTO: a window shows when its feature is installed; DATA always. */
export function auto(installed) {
  const has = new Set(installed || []);
  return normal({ ...Object.fromEntries(Object.entries(FEATURE).map(([k, id]) => [k, has.has(id)])), data: true });
}

/** '10110' (APRS ADS-B WEATHER SAT DATA) -> flags; anything else -> null. */
export function parse(text) {
  if (!/^[01]{5}$/.test(text || '')) return null;
  return normal(Object.fromEntries(FLAGS.map((k, i) => [k, text[i] === '1'])));
}

export const code = (f) => FLAGS.map((k) => (f[k] ? '1' : '0')).join('');

/** {cols, slots: {card: {col, w, row, h}}, stack: {wx, wl, data}}, rows in thirds; a card not in slots is not shown. */
export function place(flags) {
  const f = normal(flags);
  const o = f.aprs ? 0 : -1;                                   // R4: no APRS, column 2 is gone
  const slots = { time: at(1, 1, 1, 3), network: at(1, 1, 4, 3), monitor: at(3 + o, 2, 1, 3) };
  if (f.aprs) slots.aprs = at(2, 1, 1, f.adsb ? 3 : 6);        // R1
  if (f.adsb) slots.adsb = at(2, 1, 4, 3);
  if (f.sat) slots.satellites = at(3 + o, 1, 4, 3);
  slots.weather = at((f.sat ? 4 : 3) + o, f.sat ? 1 : 2, 4, 3);  // R3: the stack spreads over SATELLITES' column
  const wx = f.wx ? 1 : 0;
  const data = f.data ? 1 : 0;
  return { cols: 4 + o, slots, stack: { wx, wl: 3 - wx - data, data } };   // R2
}
