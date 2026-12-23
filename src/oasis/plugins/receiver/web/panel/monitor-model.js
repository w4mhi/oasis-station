// MONITOR's pure parts (monitor.js draws them): which channels, their lamps,
// each lamp's colour. The levels come measured from oasis-receiver
// (monitor.py): dB over the noise, and the seconds each channel stood over the
// squelch. Decided with the maintainer 2026-10-17 (specs/2026-10-17-radio-monitor-spec.md).

export const LAMPS = 20;
export const COLUMNS = 15;                   // drawn always: the most the HDMI monitor shows (the maintainer, 2026-10-18)
export const SLOTS = [3, 6, 9];              // a lamp's seconds: one, two or three minutes
export const VIEWS = ['main', 'mon', 'scan', 'all'];
export const KEEP_S = 180;                   // the longest span: 20 lamps of 9 s
export const MIN_OVER_DB = 3;                // monitor.py's: the noise never counts

/** How well a station copies, by its strength over the noise (the maintainer, 2026-10-17):
 *  blue weak (under 10 dB), green readable (10-20), amber strong (over 20; amber, as on
 *  SIGNAL and the audio lamps, is the strong end). */
export const WEAK_DB = 10, STRONG_DB = 20;
export const strength = (db) => (db < WEAK_DB ? 'b' : db <= STRONG_DB ? 'g' : 'a');

/** The lamps of one channel, foot first: dB or null. secs: Map sec -> dB (the seconds that
 *  counted). Slots fixed on the clock, so a lit block keeps its shape and every column steps
 *  up together; the foot is the slot under way, lit too while the channel is over the gate now. */
export function lamps(secs, nowSec, slotS, liveDb = null, gateDb = MIN_OVER_DB) {
  const cur = nowSec - (nowSec % slotS), out = [];
  for (let i = 0; i < LAMPS; i++) {
    const from = i === 0 ? cur : cur - i * slotS, to = i === 0 ? nowSec + 1 : from + slotS;
    let best = null;
    for (let s = from; s < to; s++) {
      const db = secs ? secs.get(s) : undefined;
      if (db != null && (best == null || db > best)) best = db;
    }
    if (i === 0 && liveDb != null && liveDb >= gateDb) best = Math.max(best ?? 0, liveDb);
    out.push(best);
  }
  return out;
}

/** Each lamp its own slot's colour (the maintainer, 2026-10-18, replacing one colour per
 *  transmission: a station that never stops is one run, and one strong slot turned the whole
 *  column amber, then green again once it scrolled away). */
export const colours = (levels) => levels.map((db) => (db == null ? null : strength(db)));

/** LAST, for "last station, come again": {f, sec, db} of the channel whose latest counted
 *  second is the latest of all (a tie: the stronger), within KEEP_S; null while any channel
 *  is over the gate now (its name is lit already). secsByHz: Map hz -> Map sec -> dB. */
export function last(secsByHz, levels, gateDb, nowSec) {
  for (const db of Object.values(levels || {})) if (db != null && db >= gateDb) return null;
  let best = null;
  for (const [f, secs] of secsByHz || []) {
    for (const [sec, db] of secs) {
      if (sec < nowSec - KEEP_S) continue;
      if (!best || sec > best.sec || (sec === best.sec && db > best.db)) best = { f, sec, db };
    }
  }
  return best;
}

/** The columns a view shows: [{f, label, here}], at most COLUMNS. MON: the marked memories;
 *  SCAN: SCAN's ringed lines; ALL: the list's inside the window. Those inside the window first,
 *  in the list's order, from the left; a marked one outside it after them (drawn dimmed, unlit). */
export function columns(view, list, marks, here) {
  const marked = new Set(marks || []), seen = new Set(), inside = [], outside = [];
  for (const m of list || []) {
    if (!m.label || seen.has(m.f)) continue;
    const isIn = here(m.f);
    if (view === 'mon' || view === 'scan' ? marked.has(m.f) : view === 'all' && isIn) {
      seen.add(m.f);
      (isIn ? inside : outside).push({ f: m.f, label: m.label, here: isIn });
    }
  }
  return [...inside, ...outside].slice(0, COLUMNS);
}

/** The clock beside the time axis (the maintainer, 2026-10-18: a station transmitting
 *  without a break lights every lamp, and the columns are seen to stand still): a bar per
 *  lamp, foot first, a bar more lit each slot, stepping as the lamps step (never a smooth
 *  fill: it broke the look), and from the foot again once the top is lit. */
export function clock(nowMs, slotS) {
  const k = Math.floor(nowMs / 1000 / slotS) % LAMPS;
  return Array.from({ length: LAMPS }, (_, i) => (i <= k ? 1 : 0));
}
export const CLOCK_W = 10;                   // the clock's bars, px, at the axis's left

/** Where the columns sit: the width after the time axis cut into n equal cells, a column
 *  (at most 40 px, 6 px apart at least) in the middle of each: spread over the whole card. */
export function layout(n, width, axisW = 48, gap = 6) {
  const room = width - axisW, cell = n ? room / n : 0, cw = n ? Math.min(40, Math.max(6, cell - gap)) : 0;
  return { cw, cell, x: (k) => axisW + cell * k + (cell - cw) / 2 };
}

/** A column's name in its cell: what fits (about 7 px a letter, a note in brackets
 *  dropped), or, when the cells are narrow, the label's last number. */
export const shortName = (label, cell) => {
  const room = Math.floor((cell - 4) / 7), name = label.replace(/\s*\(.*$/, '').trim() || label;
  if (room >= 5) return name.length <= room ? name : name.slice(0, room);
  const digits = (name.match(/\d+/g) || []).pop();
  return digits ? digits.slice(-3) : name.slice(0, Math.max(1, room));
};
