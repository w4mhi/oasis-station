// One panel asking another to show something: SYSLOG opens DIAG on a service,
// DIAG opens SYSLOG on that service's events. The layout shows the panel; the
// panel hears what was asked, at once if it is mounted, else when it mounts.

const waiting = new Map();      // panel id -> what was asked, until it listens
const listeners = new Map();    // panel id -> fn(what)
let shower = null;

/** The layout's part: how a panel is shown. */
export function onShow(fn) { shower = fn; }

/** Show the panel and hand it what. */
export function ask(id, what) {
  const fn = listeners.get(id);
  if (fn) fn(what); else waiting.set(id, what);
  if (shower) shower(id);
}

/** A panel's part: fn(what) for every ask, one waiting from before it mounted too. */
export function asked(id, fn) {
  listeners.set(id, fn);
  if (waiting.has(id)) { const what = waiting.get(id); waiting.delete(id); fn(what); }
}
