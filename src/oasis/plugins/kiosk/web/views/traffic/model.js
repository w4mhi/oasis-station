// TRAFFIC's list in the display area, pure (view.js draws it).

const STATION = new Set(['aircraft', 'station', 'object']);

// The age window's steps, as old oasis's kiosk: 24 h first, then 15, 30, 60
// minutes, then every station on record (0).
export const WINDOWS_MIN = [1440, 15, 30, 60, 0];
export const nextWindow = (min) => WINDOWS_MIN[(WINDOWS_MIN.indexOf(min) + 1) % WINDOWS_MIN.length];

/** The stations heard in the window (0: all), newest first, at most n: no alert, no
 *  operator's marker; sources narrows to those ways ([] or all three: every way). */
export function heard(rows, now, n, windowS = 24 * 3600, sources = []) {
  return [...rows.values()]
    .filter((r) => STATION.has(r.type) && r.heard_at && (!windowS || now - r.heard_at <= windowS)
      && (!sources.length || sources.includes(r.via)))
    .sort((a, b) => b.heard_at - a.heard_at)
    .slice(0, n);
}

/** A source chip pressed: on or off; all three is the same as none. */
export function toggleSource(sources, which, all = ['rf', 'is', 'adsb']) {
  const out = sources.includes(which) ? sources.filter((s) => s !== which) : [...sources, which];
  return out.length === all.length ? [] : out;
}

/** How many of those came by each way: {all, rf, is, adsb}. */
export function counts(rows, now, windowS = 24 * 3600) {
  const out = { all: 0, rf: 0, is: 0, adsb: 0 };
  heard(rows, now, Infinity, windowS).forEach((r) => {
    out.all += 1;
    if (r.via in out) out[r.via] += 1;
  });
  return out;
}
