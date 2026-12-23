// The Overlays card, under Map layers, closed until opened: the operator's own GeoJSON files in
// data/user/overlays/ (zones, areas), one check box each, remembered in this
// browser. Drawn under the stations: an outline, a faint fill, each feature's
// name. A file is read when first shown. After them, what installed plugins draw
// (manifest "map_layers", /api/maps/layers): each module's mount(ctx) gives its
// label and show(on), which resolves to the line under its box.

import { t } from '/js/texts.js';
import { FONT } from '/js/map/basemap-style.js';

const KEY = 'oasis.traffic.map.overlays';
const EMPTY = { type: 'FeatureCollection', features: [] };
const POLY = ['match', ['geometry-type'], ['Polygon', 'MultiPolygon'], true, false];
const POINT = ['match', ['geometry-type'], ['Point', 'MultiPoint'], true, false];
const ids = (name) => {
  const id = `tm-ov-${name}`;
  return { src: id, fill: `${id}-fill`, line: `${id}-line`, dot: `${id}-dot`, label: `${id}-label` };
};

function read() {
  try { return JSON.parse(window.localStorage.getItem(KEY) || '{}'); } catch (_) { return {}; }
}

function write(value) {
  try { window.localStorage.setItem(KEY, JSON.stringify(value)); } catch (_) { /* this browser's only */ }
}

function addLayers(map, name, colour, bg, before) {
  const id = ids(name);
  map.addSource(id.src, { type: 'geojson', data: EMPTY });
  map.addLayer({ id: id.fill, type: 'fill', source: id.src, filter: POLY, paint: { 'fill-color': colour, 'fill-opacity': 0.08 } }, before);
  map.addLayer({ id: id.line, type: 'line', source: id.src, filter: ['!', POINT],
    layout: { 'line-join': 'round' }, paint: { 'line-color': colour, 'line-width': 2, 'line-opacity': 0.85 } }, before);
  map.addLayer({ id: id.dot, type: 'circle', source: id.src, filter: POINT,
    paint: { 'circle-radius': 4, 'circle-color': colour, 'circle-stroke-width': 1.5, 'circle-stroke-color': bg } }, before);
  map.addLayer({ id: id.label, type: 'symbol', source: id.src,
    layout: { 'text-field': ['coalesce', ['get', 'name'], ''], 'text-font': FONT, 'text-size': 13 },
    paint: { 'text-color': colour, 'text-halo-color': bg, 'text-halo-width': 1.4 } }, before);
}

// card: the Overlays card (hidden while there is none), body: its boxes, count: how many are shown.
export function createOverlays({ card, body, count }) {
  const shown = read();
  const st = { map: null, pal: null, before: null, list: [], loaded: new Set(), specs: null, layers: [] };

  async function load(name) {
    const o = st.list.find((x) => x.name === name);
    try {
      const r = await fetch(o.url, { cache: 'no-store' });
      if (!r.ok) throw new Error(r.status);
      st.map.getSource(ids(name).src).setData(await r.json());
      st.loaded.add(name);
      status(name, '');
    } catch (_) {
      status(name, t('traffic.map.overlays_failed', { name }));
    }
  }

  function status(name, text) {
    const el = body.querySelector(`[data-status="${CSS.escape(name)}"]`);
    if (el) { el.textContent = text; el.hidden = !text; }
  }

  function apply(name) {
    if (!st.map) return;
    const on = !!shown[name];
    Object.entries(ids(name)).forEach(([k, id]) => {
      if (k !== 'src' && st.map.getLayer(id)) st.map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none');
    });
    if (on && !st.loaded.has(name)) load(name);
  }

  function render() {
    body.innerHTML = '';
    card.hidden = !st.list.length && !st.layers.length;
    counted();
    if (card.hidden) return;
    st.list.forEach(({ name }) => {
      const row = document.createElement('label');
      row.className = 'map-check';
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = !!shown[name];
      box.dataset.overlay = name;
      const label = document.createElement('span');
      label.textContent = name;
      row.append(box, label);
      const err = document.createElement('div');
      err.className = 'tm-ov-status';
      err.dataset.status = name;
      err.hidden = true;
      body.append(row, err);
    });
    st.layers.forEach((l) => {
      const row = document.createElement('label');
      row.className = 'map-check';
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = !!shown[l.key];
      box.dataset.layer = l.key;
      const label = document.createElement('span');
      label.textContent = l.label;
      row.append(box, label);
      const note = document.createElement('div');
      note.className = 'tm-ov-note';
      note.dataset.note = l.key;
      note.hidden = true;
      body.append(row, note);
    });
  }

  function counted() {
    const n = st.list.filter(({ name }) => shown[name]).length + st.layers.filter((l) => shown[l.key]).length;
    count.textContent = n ? String(n) : '';
  }

  async function showLayer(l) {
    const text = await l.show(!!shown[l.key]);
    const el = body.querySelector(`[data-note="${CSS.escape(l.key)}"]`);
    if (el) { el.textContent = text || ''; el.hidden = !text; }
  }

  // ctx: what a plugin's layer is given besides the map (units, home, popup, busy, host:
  // the element the map and its cards are in).
  async function mountLayers(ctx) {
    const found = await Promise.all((st.specs || []).map(async (spec) => {
      try {
        const mod = await import(spec.module);
        return { key: `layer:${spec.plugin}.${spec.id}`, ...mod.mount({ ...ctx, map: st.map, pal: st.pal, before: st.before }) };
      } catch (_) {
        return null;                    // one plugin's layer never stops the map
      }
    }));
    st.layers = found.filter(Boolean);
    render();
    st.layers.forEach(showLayer);
  }

  body.addEventListener('change', (ev) => {
    const layer = st.layers.find((l) => l.key === ev.target.dataset.layer);
    if (layer) {
      shown[layer.key] = ev.target.checked;
      write(shown);
      counted();
      showLayer(layer);
      return;
    }
    const name = ev.target.dataset.overlay;
    if (!name) return;
    shown[name] = ev.target.checked;
    write(shown);
    counted();
    apply(name);
  });

  const specs = fetch('/api/maps/layers', { cache: 'no-store' }).then((r) => r.json()).then((d) => d.layers || [], () => []);
  fetch('/api/maps/overlays', { cache: 'no-store' }).then((r) => r.json()).then((d) => d.overlays || [], () => [])
    .then((list) => {
      st.list = list;
      render();
      if (st.map) list.forEach(({ name }) => { addLayers(st.map, name, st.pal.blue, st.pal.bg, st.before); apply(name); });
    });

  return {
    // before: the layer the overlays go under (the stations); ctx: for plugins' layers.
    async ready(map, pal, before, ctx) {
      Object.assign(st, { map, pal, before });
      st.list.forEach(({ name }) => { addLayers(map, name, pal.blue, pal.bg, before); apply(name); });
      st.specs = await specs;
      await mountLayers(ctx);
    },
  };
}
