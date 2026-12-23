// The two alert cards (old oasis's): APRS alerts, one row per hazard heard
// (hazards.json) with its count, whatever the list's filters (an incident is
// never hidden by a pill), a row showing that hazard alone on the map, its
// stations plotted even where the filters hide them (again: back as it was);
// and ADS-B alerts, the aircraft near the station by distance band (red, amber,
// green), an emergency squawk always red and first. Each stays with a quiet
// "No alerts" rather than leaving the stack, and opens itself once.

import { t } from '/js/texts.js';
import { setBody } from './cards.js';
import { hazardIcon } from '../list/hazard-icons.js';
import { HAZARD_TEXT, distText, esc, km, metric } from '../list/format.js';
import { ALERT_CAP, ALERT_KM, AMBER_KM, RED_KM, aircraftAlerts, hazardCounts } from './cards-model.js';

const SQUAWK_TEXT = { 7500: 'traffic.map.squawk.7500', 7600: 'traffic.map.squawk.7600', 7700: 'traffic.map.squawk.7700' };
const none = () => `<p class="map-empty">${esc(t('traffic.map.empty.alerts'))}</p>`;
const inUnit = (k) => (metric() ? `${k} km` : `${Math.round((k / 1.609344) * 10) / 10} mi`);

// cards: {aprs: {body, count}, adsb: {body, count}}. onHazard(): the hazard shown alone changed.
// A footer counts the hazards marked cleared, and RESTORE brings them all back.
export function createAlerts({ cards, onHazard, onPick, reveal }) {
  let hazards = [];
  let chosen = null;
  cards.aprs.body.addEventListener('click', (ev) => {
    if (ev.target.closest('[data-restore]')) {
      fetch('/api/traffic/cleared', { method: 'DELETE', headers: { 'X-OASIS-Request': '1' } }).catch(() => {});
      return;
    }
    const row = ev.target.closest('[data-hazard]');
    if (!row) return;
    chosen = chosen === row.dataset.hazard ? null : row.dataset.hazard;
    onHazard();
  });
  cards.adsb.body.addEventListener('click', (ev) => {
    const row = ev.target.closest('[data-key]');
    if (row) onPick(row.dataset.key);
  });
  cards.adsb.count.closest('summary').title = t('traffic.map.alerts.tip',
    { far: inUnit(ALERT_KM), amber: inUnit(AMBER_KM), red: inUnit(RED_KM) });

  function paintAprs(rows, clearedN) {
    const foot = clearedN ? `<div class="tm-cleared"><span>${esc(t('traffic.map.cleared.count', { n: clearedN }))}</span>`
      + `<button type="button" class="sbtn nav" data-restore="1">${esc(t('traffic.map.cleared.restore'))}</button></div>` : '';
    const n = hazardCounts(rows, hazards);
    const present = hazards.filter((h) => n[h.key]);
    if (chosen && !n[chosen]) chosen = null;          // over: the map is back as it was on the next draw
    cards.aprs.count.textContent = String(present.reduce((s, h) => s + n[h.key], 0));
    setBody(cards.aprs.body, present.length ? present.map((h) => {
      const on = chosen === h.key;
      return `<button type="button" class="tm-hz-row${on ? ' active' : ''}" data-hazard="${esc(h.key)}" aria-pressed="${on}"`
        + ` style="--hz:${esc(h.color || 'var(--red)')}" title="${esc(t('traffic.map.alerts.solo'))}">`
        + `<span>${hazardIcon(h.key)} ${esc(HAZARD_TEXT[h.key] ? t(HAZARD_TEXT[h.key]) : h.label || h.key)}</span>`
        + `<span class="map-n">${n[h.key]}</span></button>`;
    }).join('') + foot : none() + foot);
    if (present.length) reveal('aprs-alerts');
  }

  function paintAdsb(rows) {
    const near = aircraftAlerts(rows, (r) => km(r.lat, r.lon));
    cards.adsb.count.textContent = String(near.length);
    setBody(cards.adsb.body, near.length ? near.slice(0, ALERT_CAP).map(({ row, tier, squawk }) => {
      const detail = squawk ? `${row.squawk} · ${t(SQUAWK_TEXT[row.squawk])}` : distText(row);
      return `<div class="map-row" data-key="${esc(row.key)}"><span class="map-row-call tm-${tier}">${esc(row.call || row.hex)}</span>`
        + `<span class="map-row-end">${esc(detail)}</span></div>`;
    }).join('') + (near.length > ALERT_CAP ? `<p class="map-empty">${esc(t('traffic.map.alerts.more', { n: near.length - ALERT_CAP }))}</p>` : '')
      : none());
    if (near.length) reveal('adsb-alerts');
  }

  return {
    setHazards(h) { hazards = h || []; },
    hazard: () => chosen,
    // stations: every APRS station kept, any filter, the cleared ones left out; rows: what
    // the list shows; clearedN: the hazards marked cleared.
    paint(stations, rows, clearedN = 0) { paintAprs(stations, clearedN); paintAdsb(rows); },
  };
}
