// The sonar ping (old oasis's): when an APRS station the map draws is heard
// again, three rings spread from it in its source's colour (RF green, IS
// blue), three times over, then the marker is removed. A CSS animation on one
// throwaway element (map.css .tm-ping): nothing repaints once it ends, and a
// reduced-motion setting skips it. Only a station heard within HALO_S pings, so
// the history read at load does not, beyond what was heard in its last seconds.

import { HALO_S } from './map-model.js';

const MAX_PER_DRAW = 20;            // a burst after a reconnect never floods the page
const GONE_MS = 8000;               // the animation's end, or this, whichever first

const located = (r) => typeof r.lat === 'number' && typeof r.lon === 'number';
const isAprs = (r) => r.type === 'station' || r.type === 'object';

// The rows to ping: heard since they were last seen, and just now (within HALO_S).
export function arrivals(seen, rows, now) {
  const out = [];
  rows.filter((r) => isAprs(r) && located(r)).forEach((r) => {
    const was = seen.get(r.key);
    seen.set(r.key, r.heard_at);
    if (r.heard_at > (was ?? -Infinity) && now - r.heard_at <= HALO_S) out.push(r);
  });
  return out;
}

export function createPings() {
  const seen = new Map();
  return function ping(map, rows, now) {
    arrivals(seen, rows, now).slice(0, MAX_PER_DRAW).forEach((r) => {
      const el = document.createElement('div');
      el.className = `tm-ping ${r.via === 'is' ? 'is' : 'rf'}`;
      const marker = new window.maplibregl.Marker({ element: el, anchor: 'center' }).setLngLat([r.lon, r.lat]).addTo(map);
      let done = false;
      const remove = () => { if (!done) { done = true; marker.remove(); } };
      el.addEventListener('animationend', remove, { once: true });
      setTimeout(remove, GONE_MS);
    });
  };
}
