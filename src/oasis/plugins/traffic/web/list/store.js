// TRAFFIC's rows, one per station: from the recorder's history for the chosen
// window (/api/traffic), updated in place by the traffic bus as it is heard.
// A record of the air, not a live view that forgets: a station no longer heard
// stays. Nothing is polled. Shared by the TRAFFIC panel and the map.

export const EMERGENCY_S = 48 * 3600;
// The operator's alerts ride the same bus (traffic.alerts.*, alerts.py): not stations,
// and the list never shows them; the cleared hazards are one row under this key.
export const CLEARED_KEY = 'alerts.cleared';          // the emergency chip's own window, whatever the age window
export const TRACKED_KEY = 'alerts.tracked';          // the tracked callsigns, one row too
export const HISTORY_MIN = 72 * 60;            // all the recorder keeps: a tracked station is looked for that far back

// A bus envelope into rows: heard updates its one row; gone marks it no longer
// heard, never deletes it. Returns the row's key.
export function heard(rows, env) {
  const key = env.topic.slice('traffic.'.length);
  const had = rows.get(key);
  if (!env.data || env.data.gone) {
    if (had) had.live = false;
  } else {
    rows.set(key, { ...had, ...env.data, key, live: true, first_heard: had ? had.first_heard : env.data.heard_at });
  }
  return key;
}

// The recorder's stations into rows. A live row is fresher than its history,
// so history fills in only what the bus has not said; but first heard is always
// the recorder's (the bus's replay can only say the latest beacon).
export function remember(rows, stations) {
  (stations || []).forEach((r) => {
    const had = rows.get(r.key);
    if (!had || (had.heard_at || 0) < r.last_heard) {
      rows.set(r.key, { ...r, heard_at: r.last_heard, live: had ? had.live : false });
    } else if (r.first_heard != null && !(had.first_heard <= r.first_heard)) {
      had.first_heard = r.first_heard;
    }
  });
}

// bus: the traffic bus (../bus.js). fn() on every change.
export function createStore(bus, get = (url) => fetch(url, { cache: 'no-store' }).then((r) => r.json())) {
  const rows = new Map();
  const listeners = new Set();
  const changed = () => listeners.forEach((fn) => fn());
  bus.subscribe('traffic', (env) => { heard(rows, env); changed(); });
  return {
    rows,
    cleared: () => rows.get(CLEARED_KEY)?.cleared || {},
    tracked: () => rows.get(TRACKED_KEY)?.patterns || [],
    excluded: () => rows.get(TRACKED_KEY)?.excluded || [],          // callsigns left out of the patterns that cover them
    announced: () => rows.get(TRACKED_KEY)?.announce === true,      // the voice says the tracked stations' news
    onStatus: (fn) => bus.onStatus(fn),
    onChange: (fn) => { listeners.add(fn); },
    async history(minutes) {
      try { remember(rows, (await get(`/api/traffic?minutes=${Math.max(minutes, HISTORY_MIN)}`)).stations); }
      catch (_) { /* the live part still fills the list */ }
      changed();
    },
  };
}
