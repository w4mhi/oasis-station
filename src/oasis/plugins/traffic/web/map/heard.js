// Two cards of what is on the map now (old oasis's "APRS plotted" and "ADS-B
// aircraft"): the APRS stations plotted in the list's window (named after the
// card's title), newest first, and the aircraft the bus holds, by callsign. Both show what
// the map shows; a row flies to its station. When the filters hide them all,
// the card says how many it hides, so a narrowed view never reads as a dead receiver.

import { t } from '/js/texts.js';
import { setBody } from './cards.js';
import { altColor } from '/js/adsb.js';
import { ageOf } from '../list/list-model.js';
import { AGO_TEXT, SOURCES, alt, esc } from '../list/format.js';
import { heldAircraft, plottedAprs } from './cards-model.js';

function empty(n, noneKey, vars) {
  return `<p class="map-empty">${esc(n ? t('traffic.map.empty.hidden', { n }) : t(noneKey, vars))}</p>`;
}

const callSpan = (r) => `<span class="map-row-call" style="--src:${(SOURCES[r.via] || {}).color || 'var(--text)'}">${esc(r.call || r.hex || r.key)}</span>`;

function aprsRow(r, now) {
  const a = ageOf(Math.max(0, now - r.heard_at));
  // RF or IS is the callsign's colour; no tag.
  return `<div class="map-row" data-key="${esc(r.key)}">${callSpan(r)}`
    + `<span class="map-row-end">${esc(t(AGO_TEXT[a.unit], { n: a.n }))}</span></div>`;
}

function aircraftRow(r) {
  const colour = altColor(r.on_ground ? 'ground' : r.alt_ft);
  return `<div class="map-row" data-key="${esc(r.key)}">${callSpan(r)}`
    + `<span class="map-row-end" style="color:${colour}">${typeof r.alt_ft === 'number' ? esc(alt(r.alt_ft)) : ''}</span></div>`;
}

// The list's windows, short (its IN menu, and the emergency chip's 48 h): APRS HEARD · 24H.
const WINDOW_TEXT = { 15: 'traffic.map.window.15', 60: 'traffic.map.window.60', 1440: 'traffic.map.window.1440',
  2880: 'traffic.map.window.2880', 4320: 'traffic.map.window.4320', 0: 'traffic.map.window.all' };

// cards: {aprs: {body, count}, adsb: {body, count}}; win: where the window is named;
// reveal(name) the first time one has rows.
export function createHeard({ cards, win, onPick, reveal }) {
  Object.values(cards).forEach(({ body }) => body.addEventListener('click', (ev) => {
    const row = ev.target.closest('[data-key]');
    if (row) onPick(row.dataset.key);
  }));
  cards.aprs.count.closest('summary').title = t('traffic.map.heard.tip');

  // all: what the list shows; shown: what the map shows of it; minutes: the window (0: every age).
  return function paint(all, shown, now, minutes) {
    win.textContent = `\u00b7 ${t(WINDOW_TEXT[minutes] || 'traffic.map.window.all')}`;
    const aprs = plottedAprs(shown);
    cards.aprs.count.textContent = String(aprs.length);
    setBody(cards.aprs.body, aprs.length ? aprs.map((r) => aprsRow(r, now)).join('')
      : empty(plottedAprs(all).length, 'traffic.map.empty.heard'));
    const planes = heldAircraft(shown);
    cards.adsb.count.textContent = String(planes.length);
    setBody(cards.adsb.body, planes.length ? planes.map(aircraftRow).join('')
      : empty(heldAircraft(all).length, 'traffic.map.empty.adsb'));
    if (aprs.length) reveal('aprs');
    if (planes.length) reveal('adsb');
  };
}
