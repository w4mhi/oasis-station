// WEATHER in the display area, pure (view.js draws it).

export const SUSPECT_HOLD_S = 6 * 3600;  // nwr's traffic.py: a suspect clock cannot date the alert

// The NWS's channels and numbers, WX1 to WX7 (not in frequency order: 162.550 is WX1).
export const CHANNELS = [[162550000, 'WX1'], [162400000, 'WX2'], [162475000, 'WX3'], [162425000, 'WX4'],
  [162450000, 'WX5'], [162500000, 'WX6'], [162525000, 'WX7']];

/** When an alert stops being in force: its expiry, or a while after it was heard when the clock was off. */
export const ends = (a) => (a.clock_suspect || a.expires == null ? a.heard_at + SUSPECT_HOLD_S : a.expires);

/** The alerts as WEATHER lists them: in force first, then the newest heard first. */
export const ordered = (alerts, now) => [...alerts].sort((a, b) => (now < ends(b)) - (now < ends(a)) || b.heard_at - a.heard_at);

/** Each channel's level over the band's median, 0-1 at 20 dB (WEATHER's bars), null unmeasured. */
export function levels(powers) {
  const vals = CHANNELS.map(([hz]) => powers?.[hz]).filter((v) => typeof v === 'number');
  const floor = vals.length ? [...vals].sort((a, b) => a - b)[Math.floor(vals.length / 2)] : null;
  return Object.fromEntries(CHANNELS.map(([hz]) => [hz, typeof powers?.[hz] === 'number' && floor != null
    ? Math.min(1, Math.max(0, powers[hz] - floor) / 20) : null]));
}
