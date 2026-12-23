// The ON THE MAP card (traffic.map.card.types; old oasis's APRS Info): every type on the map, aircraft
// included, with its icon and count; a box shows or hides it on the map, its
// name shows it alone (again: every type). The hazards come first. The list
// below the map is not narrowed: its own Type filter does that.

import { t } from '/js/texts.js';
import { setBody } from './cards.js';
import { hazardIcon } from '../list/hazard-icons.js';
import { HAZARD_TEXT, KIND_TEXT, esc, symbolHtml } from '../list/format.js';
import { shows, solo, typeCounts, typeOf } from './cards-model.js';

// Each kind's icon: a representative symbol, drawn as the list draws it.
const KIND_SYMBOL = {
  car: '/>', truck: '/k', bus: '/U', motorcycle: '/<', bicycle: '/b', rv: '/R', aircraft: "/'", heli: '/X',
  balloon: '/O', marine: '/Y', train: '/=', pedestrian: '/[', wx: '/_', digi: '/#', igate: '/&', antenna: '/r',
  home: '/-', safety: '/P', services: '/?', fire: '/:', other: '//',
};

export const typeName = (key) => t(HAZARD_TEXT[key] || KIND_TEXT[key] || KIND_TEXT.other);

function iconHtml(key, hazards) {
  if (hazards.some((h) => h.key === key)) return `<span class="tm-type-hz">${hazardIcon(key)}</span>`;
  return symbolHtml({ type: 'station', symbol: KIND_SYMBOL[key] || '//' });
}

// onChange() when the types shown change.
export function createTypes({ body, count, onChange }) {
  const off = new Set();
  let keys = [];
  let hazards = [];

  function paint(rows) {
    const types = typeCounts(rows, hazards);
    keys = types.map((x) => x.key);
    count.textContent = keys.length ? String(keys.length) : '';
    if (!types.length) {
      setBody(body, `<p class="map-empty">${esc(t('traffic.map.empty.types'))}</p>`);
      return;
    }
    const tip = esc(t('traffic.map.types.solo'));
    setBody(body, `<div class="tm-type-all"><button type="button" class="sbtn nav" data-all="1">${esc(t('traffic.map.types.all'))}</button>`
      + `<button type="button" class="sbtn nav" data-all="0">${esc(t('traffic.map.types.none'))}</button></div>`
      + types.map(({ key, n }) => `<label class="map-check${hazards.some((h) => h.key === key) ? ' tm-hz' : ''}">`
        + `<input type="checkbox" data-type="${esc(key)}"${shows(off, key) ? ' checked' : ''}>${iconHtml(key, hazards)}`
        + `<span class="tm-type-name" data-solo="${esc(key)}" title="${tip}">${esc(typeName(key))}</span>`
        + `<span class="map-n">${n}</span></label>`).join(''));
  }

  body.addEventListener('change', (ev) => {
    const k = ev.target.dataset.type;
    if (!k) return;
    if (ev.target.checked) off.delete(k); else off.add(k);
    onChange();
  });
  body.addEventListener('click', (ev) => {
    const name = ev.target.closest('[data-solo]');
    const all = ev.target.closest('[data-all]');
    if (name) {
      ev.preventDefault();               // the name is inside the label: never also toggle the box
      solo(off, name.dataset.solo, keys);
    } else if (all) {
      off.clear();
      if (all.dataset.all === '0') keys.forEach((k) => off.add(k));
    } else {
      return;
    }
    onChange();
  });

  return {
    paint,
    setHazards(h) { hazards = h || []; },
    shows: (row) => shows(off, typeOf(row, hazards)),
  };
}
