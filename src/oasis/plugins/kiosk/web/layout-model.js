// SHOW ON THE KIOSK's state (specs/2026-10-28-kiosk-layout-spec.md §5): the boxes from AUTO
// (what is installed) or the operator's flags; a tick leaves AUTO with the board as shown.
import { auto, code, parse } from './core/layout.js';

export const ROWS = ['aprs', 'adsb', 'wx', 'sat', 'data'];
const FEATURE = { aprs: 'aprs', adsb: 'adsb', wx: 'nwr', sat: 'satellites' };    // DATA is core

/** choice: {auto, flags}; installed: state.plugins' ids. */
export function view(choice, installed) {
  const has = new Set(installed || []);
  const isAuto = !choice || choice.auto !== false || !parse(choice.flags);
  const flags = isAuto ? auto(installed) : { ...parse(choice.flags), adsb: choice.flags[1] === '1' };
  return {
    auto: isAuto,
    flags,
    rows: ROWS.map((key) => ({
      key, on: Boolean(flags[key]), installed: key === 'data' || has.has(FEATURE[key]),
      disabled: key === 'adsb' && !flags.aprs,
    })),
  };
}

/** The choice after one box changes. */
export function tick(v, key, on) {
  const f = { ...v.flags, [key]: on };
  if (!f.aprs) f.adsb = false;
  return { auto: false, flags: code(f) };
}
