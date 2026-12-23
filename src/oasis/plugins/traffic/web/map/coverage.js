// The DIGIPEATERS card (old oasis's "Gate coverage"): open, the map draws a line
// from every station to the last digipeater that relayed it (lines-model.js
// coverageOf); closed, nothing. The card lists those relays, most first, each
// with a box that shows or hides its fan; ALL and NONE. AUTO-PATH and coverage
// are never on together: opening the card turns AUTO-PATH off.

import { t } from '/js/texts.js';
import { esc } from '../list/format.js';
import { setBody } from './cards.js';

// card: the <details>; body, count: its parts; onChange() when what it shows changes.
export function createCoverage({ card, body, count, onChange }) {
  const off = new Set();
  let calls = [];

  card.addEventListener('toggle', () => {
    if (!card.open) { setBody(body, ''); count.textContent = ''; }
    onChange();
  });
  body.addEventListener('change', (ev) => {
    const call = ev.target.dataset.relay;
    if (call == null) return;
    if (ev.target.checked) off.delete(call); else off.add(call);
    onChange();
  });
  body.addEventListener('click', (ev) => {
    const all = ev.target.closest('[data-all]');
    if (!all) return;
    off.clear();
    if (all.dataset.all === '0') calls.forEach((c) => off.add(c));
    onChange();
  });

  return {
    on: () => card.open,
    off,
    close() { card.open = false; },
    // relays: [{call, n}] as coverageOf gives them.
    paint(relays) {
      calls = relays.map((r) => r.call);
      count.textContent = relays.length ? String(relays.length) : '';
      setBody(body, relays.length
        ? `<div class="tm-type-all"><button type="button" class="sbtn nav" data-all="1">${esc(t('traffic.map.types.all'))}</button>`
          + `<button type="button" class="sbtn nav" data-all="0">${esc(t('traffic.map.types.none'))}</button></div>`
          + relays.map(({ call, n }) => `<label class="map-check"><input type="checkbox" data-relay="${esc(call)}"${off.has(call) ? '' : ' checked'}>`
            + `<span>${esc(call)}</span><span class="map-n">${n}</span></label>`).join('')
        : `<p class="map-empty">${esc(t('traffic.map.coverage.none'))}</p>`);
    },
  };
}
