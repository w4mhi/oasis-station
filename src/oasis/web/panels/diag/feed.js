// The one reader of /api/diag, for the tab's tag and the panel: read when the
// bus says a service, an intent or safety changed (and at once: the retained
// ones arrive on subscribing). No timer.

import { subscribe } from '/js/events.js';

// Events that change who holds a service.
const TOPICS = ['hardware.services', 'hardware.intent', 'service', 'safety'];
const SETTLE_MS = 400;          // a burst of events (a chain restarting) is one read

const st = { listeners: [], last: null, timer: null, asked: 0, started: false };

/** Read now; every listener hears the answer. Null when the server does not answer. */
export async function read() {
  const asked = ++st.asked;
  let d = null;
  try {
    d = await (await fetch('/api/diag', { cache: 'no-store' })).json();
  } catch (_) { /* no answer: what was read stays */ }
  if (!d || !d.ok || asked !== st.asked) return null;
  st.last = d;
  st.listeners.forEach((fn) => fn(d));
  return d;
}

/** fn({rows, boot}) now if it was read already, and after every read. */
export function follow(fn) {
  st.listeners.push(fn);
  if (st.last) fn(st.last);
  if (st.started) return;
  st.started = true;
  const changed = (env) => {
    if (env && env.topic === 'safety.battery') return;      // a reading every few seconds, never a hold
    clearTimeout(st.timer); st.timer = setTimeout(read, SETTLE_MS);
  };
  TOPICS.forEach((topic) => subscribe(topic, changed));
  changed();                    // with oasis-state down no event comes: its row must still say so
}
