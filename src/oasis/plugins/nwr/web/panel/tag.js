// WEATHER's tab tag: how many alerts wait for an acknowledgement, from the
// NWR traffic source's summary on oasis-state (nwr.alerts), shown before the
// panel is ever opened.

import { subscribe } from '/js/events.js';

export function prime(tagEl) {
  subscribe('nwr.alerts', (env) => {
    const n = (env.data || {}).unacked || 0;
    tagEl.textContent = n ? String(n) : '';
  });
}
