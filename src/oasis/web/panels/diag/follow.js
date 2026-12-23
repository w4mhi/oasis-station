// DIAG's FOLLOW: the chosen service's journal as it is written, straight from
// oasis-state (never one of oasis-web's threads). One stream at a time; a lost
// one is asked for again by the browser, a refused one is not.

import { stateUrl } from '/js/events.js';

const st = { source: null, key: null };

/** The row being followed, or null. */
export const following = () => st.key;

export function stop() {
  if (st.source) st.source.close();
  st.source = null;
  st.key = null;
}

/** Follow a row's journal: onLine({t, unit, msg, level, suspect}) for each new line. */
export function follow(key, onLine) {
  stop();
  st.key = key;
  st.source = new EventSource(stateUrl(`/journal?key=${encodeURIComponent(key)}`));
  st.source.addEventListener('message', (m) => {
    let line;
    try { line = JSON.parse(m.data); } catch (_) { return; }
    if (key === st.key) onLine(line);
  });
}
