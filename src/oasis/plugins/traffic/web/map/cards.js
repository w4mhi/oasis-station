// The cards at the map's right (old oasis's right stack): one collapsible
// style for all of them (<details class="map-card">). What the operator opened
// or closed is remembered in this browser, except a card marked data-forget
// (DIGIPEATERS: open is a mode, so every page starts with it off); a card
// never touched opens once, the first time it has something to show. And the Map layers card: the base
// map's groups and the callsign labels, remembered too.

import { t } from '/js/texts.js';
import { LAYER_GROUPS } from './cards-model.js';

const CARDS_KEY = 'oasis.traffic.map.cards';
const LAYERS_KEY = 'oasis.traffic.map.layers';
const GROUP_TEXT = {
  airports: 'traffic.map.group.airports', boundaries: 'traffic.map.group.boundaries', buildings: 'traffic.map.group.buildings',
  citytown: 'traffic.map.group.citytown', landuse: 'traffic.map.group.landuse', exits: 'traffic.map.group.exits',
  peaks: 'traffic.map.group.peaks', pois: 'traffic.map.group.pois', parks: 'traffic.map.group.parks', transit: 'traffic.map.group.transit',
  roads: 'traffic.map.group.roads', villages: 'traffic.map.group.villages', water: 'traffic.map.group.water',
  waterways: 'traffic.map.group.waterways', labels: 'traffic.map.group.labels',
};

function read(key) {
  try { return JSON.parse(window.localStorage.getItem(key) || '{}'); } catch (_) { return {}; }
}

function write(key, value) {
  try { window.localStorage.setItem(key, JSON.stringify(value)); } catch (_) { /* this browser's only */ }
}

// A card's body is redrawn only when it changes: a redraw under the pointer would eat the click.
export function setBody(el, html) {
  if (el.dataset.html !== html) {
    el.innerHTML = html;
    el.dataset.html = html;
  }
}

// reveal(name): open a card the operator never touched, once.
export function mountCards(root) {
  const chosen = read(CARDS_KEY);
  const revealed = new Set();
  const opening = new Set();          // opened here, not by the operator: not remembered
  root.querySelectorAll('details.map-card').forEach((d) => {
    if ('forget' in d.dataset) return;
    if (d.dataset.card in chosen) d.open = !!chosen[d.dataset.card];
    d.addEventListener('toggle', () => {
      if (opening.delete(d.dataset.card)) return;
      chosen[d.dataset.card] = d.open;
      write(CARDS_KEY, chosen);
    });
  });
  return {
    reveal(name) {
      if (name in chosen || revealed.has(name)) return;
      revealed.add(name);
      const d = root.querySelector(`details.map-card[data-card="${name}"]`);
      if (!d || d.open) return;
      opening.add(name);
      d.open = true;
    },
  };
}

// onChange({groups: {name: shown}, labels}) now and on every change.
export function mountLayers(body, onChange) {
  const saved = read(LAYERS_KEY);
  const state = Object.fromEntries([...Object.keys(LAYER_GROUPS), 'labels'].map((k) => [k, saved[k] !== false]));
  body.innerHTML = '';
  Object.keys(state).forEach((k) => {
    const row = document.createElement('label');
    row.className = 'map-check';
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.checked = state[k];
    box.dataset.group = k;
    const name = document.createElement('span');
    name.textContent = t(GROUP_TEXT[k]);
    row.append(box, name);
    body.append(row);
  });
  const report = () => {
    const { labels, ...groups } = state;
    onChange({ groups, labels });
  };
  body.addEventListener('change', (ev) => {
    const k = ev.target.dataset.group;
    if (!k) return;
    state[k] = ev.target.checked;
    write(LAYERS_KEY, state);
    report();
  });
  report();
}

// The base map's groups on the map: each one shown or not.
export function applyGroups(map, groups) {
  Object.entries(LAYER_GROUPS).forEach(([g, ids]) => ids.forEach((id) => {
    if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', groups[g] === false ? 'none' : 'visible');
  }));
}
