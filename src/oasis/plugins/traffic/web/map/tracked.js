// The tracked stations on the map (tracking is the TRAFFIC list's, station-wide):
// each ringed in blue with its callsign in blue, always, whatever the filters;
// and a card listing them, newest first, with what is not heard yet. A row
// flies to its station.

import { t } from '/js/texts.js';
import { FONT } from '/js/map/basemap-style.js';
import { setBody } from './cards.js';
import { SOURCES, ago, esc } from '../list/format.js';
import { callOf } from '../list/list-model.js';
import { mark, onSpoken } from '../list/spoken.js';

export const RING = 'tm-tracked';

// A ring under the stations; and over everything the callsign, in the stations'
// own label place, so it covers theirs and still shows with Callsigns turned off.
export function addTracked(map, pal, beforeId) {
  map.addSource(RING, { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  map.addLayer({ id: RING, type: 'circle', source: RING,
    paint: { 'circle-radius': 17, 'circle-color': pal.blue, 'circle-opacity': 0.1, 'circle-stroke-width': 2, 'circle-stroke-color': pal.blue } }, beforeId);
  map.addLayer({ id: `${RING}-name`, type: 'symbol', source: RING,
    layout: { 'text-field': ['get', 'call'], 'text-font': FONT, 'text-size': 12, 'text-anchor': 'bottom', 'text-offset': [0, -1.6],
      'text-allow-overlap': true, 'text-ignore-placement': true },
    paint: { 'text-color': pal.blue, 'text-halo-color': pal.bg, 'text-halo-width': 2 } });
}

export function setTracked(map, rows) {
  map.getSource(RING)?.setData({ type: 'FeatureCollection', features: rows.filter((r) => typeof r.lat === 'number' && typeof r.lon === 'number')
    .map((r) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [r.lon, r.lat] }, properties: { key: r.key, call: callOf(r) } })) });
}

// {body, count}: the card; reveal(name) the first time there is something tracked.
export function createTrackedCard({ body, count, onPick, reveal }) {
  body.addEventListener('click', (ev) => {
    const row = ev.target.closest('[data-key]');
    if (row) onPick(row.dataset.key);
  });
  onSpoken(() => mark(body));                 // the station being announced, amber while it is said
  // tracking: {rows, unheard, patterns}, from the list.
  return function paint(tracking, now) {
    const { rows, unheard, patterns } = tracking;
    count.textContent = patterns.length ? String(rows.length) : '';
    setBody(body, rows.map((r) => `<div class="map-row" data-key="${esc(r.key)}">`
      + `<span class="map-row-call" style="--src:${(SOURCES[r.via] || {}).color || 'var(--text)'}">${esc(callOf(r))}</span>`
      + `<span class="map-row-end">${esc(ago(Math.max(0, now - r.heard_at)))}</span></div>`).join('')
      + unheard.map((p) => `<div class="map-row tm-unheard"><span class="map-row-call">${esc(p)}</span>`
        + `<span class="map-row-end">${esc(t('traffic.track.never'))}</span></div>`).join('')
      || `<p class="map-empty">${esc(t('traffic.map.tracked.none'))}</p>`);
    mark(body);
    if (patterns.length) reveal('tracked');
  };
}
