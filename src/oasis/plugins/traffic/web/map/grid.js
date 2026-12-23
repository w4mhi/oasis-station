// GRID in the header (old oasis's): the Maidenhead grid over the map, redrawn
// as the view moves, and the ruler with it: click the map to add points, the
// panel at the foot gives the length (the station's unit first, the other
// after it), the last leg's bearing, the whole path's and the grid squares;
// a double click or Esc starts again. GRID off clears both.

import { t } from '/js/texts.js';
import { FONT } from '/js/map/basemap-style.js';
import { latLonToGrid } from '/js/maidenhead.js';
import { dir, esc, metric } from '../list/format.js';
import { gridFeatures, measure } from './grid-model.js';

export const GRID = 'tm-grid';
export const MEASURE = 'tm-measure';
const EMPTY = { type: 'FeatureCollection', features: [] };

function addLayers(map, pal) {
  [GRID, `${GRID}-labels`, MEASURE].forEach((id) => map.addSource(id, { type: 'geojson', data: EMPTY }));
  map.addLayer({ id: GRID, type: 'line', source: GRID, paint: { 'line-color': pal.accent, 'line-width': 0.7, 'line-opacity': 0.45 } });
  map.addLayer({ id: `${GRID}-labels`, type: 'symbol', source: `${GRID}-labels`,
    layout: { 'text-field': ['get', 'grid'], 'text-font': FONT, 'text-size': 13, 'text-allow-overlap': false },
    paint: { 'text-color': pal.accent, 'text-halo-color': pal.bg, 'text-halo-width': 1.4, 'text-opacity': 0.9 } });
  map.addLayer({ id: MEASURE, type: 'line', source: MEASURE, filter: ['==', ['geometry-type'], 'LineString'],
    layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': pal.amber, 'line-width': 2, 'line-dasharray': [2, 1.5] } });
  map.addLayer({ id: `${MEASURE}-dots`, type: 'circle', source: MEASURE, filter: ['==', ['geometry-type'], 'Point'],
    paint: { 'circle-radius': 4, 'circle-color': pal.amber, 'circle-stroke-width': 1.5, 'circle-stroke-color': pal.bg } });
}

const length = (km) => {
  const mi = km / 1.609344;
  return metric() ? [`${km.toFixed(2)} km`, `${mi.toFixed(2)} mi`] : [`${mi.toFixed(2)} mi`, `${km.toFixed(2)} km`];
};

// button: GRID; panel: the ruler's readout; mode: what a click on the map does ({place, measure}).
export function createGrid({ button, panel, mode }) {
  const st = { map: null, on: false, points: [] };

  function readout() {
    const p = st.points;
    if (!p.length) { panel.innerHTML = esc(t('traffic.map.measure.empty')); return; }
    const last = p[p.length - 1], grid = latLonToGrid(last[1], last[0], 6);
    if (p.length === 1) {
      panel.innerHTML = esc(t('traffic.map.measure.start', { grid, lat: last[1].toFixed(4), lon: last[0].toFixed(4) }));
      return;
    }
    const m = measure(p), [main, other] = length(m.km);
    const parts = [`<b>${esc(main)}</b> (${esc(other)})`,
      esc(t('traffic.map.measure.leg', { deg: Math.round(m.leg), dir: dir(m.leg) }))];
    if (m.whole != null) parts.push(esc(t('traffic.map.measure.whole', { deg: Math.round(m.whole), dir: dir(m.whole) })));
    panel.innerHTML = `${parts.join(' · ')}<br><b>${esc(latLonToGrid(p[0][1], p[0][0], 6))}</b> &rarr; <b>${esc(grid)}</b>`;
  }

  function drawGrid() {
    if (!st.on || !st.map) return;
    const b = st.map.getBounds();
    const f = gridFeatures({ w: b.getWest(), s: b.getSouth(), e: b.getEast(), n: b.getNorth() }, st.map.getZoom(), latLonToGrid);
    st.map.getSource(GRID).setData(f.lines);
    st.map.getSource(`${GRID}-labels`).setData(f.labels);
  }

  function drawRuler() {
    const pts = st.points.map((c) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: c }, properties: {} }));
    if (st.points.length > 1) pts.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: st.points }, properties: {} });
    st.map?.getSource(MEASURE)?.setData({ type: 'FeatureCollection', features: pts });
    readout();
  }

  const restart = () => { st.points = []; drawRuler(); };

  function set(on) {
    st.on = on;
    button.setAttribute('aria-pressed', String(on));
    panel.hidden = !on;
    mode.measure = on;
    if (!st.map) return;
    st.map.getCanvas().classList.toggle('tm-measuring', on);
    if (on) { st.map.doubleClickZoom.disable(); drawGrid(); } else {
      st.map.doubleClickZoom.enable();
      [GRID, `${GRID}-labels`].forEach((id) => st.map.getSource(id).setData(EMPTY));
    }
    restart();
  }

  button.addEventListener('click', () => set(!st.on));
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && st.on) restart(); });

  return {
    ready(map, pal) {
      st.map = map;
      addLayers(map, pal);
      map.on('moveend', drawGrid);
      map.on('click', (e) => {
        if (!st.on || mode.place) return;              // placing an alert takes the click
        st.points.push([e.lngLat.lng, e.lngLat.lat]);
        drawRuler();
      });
      map.on('dblclick', (e) => { if (st.on) { e.preventDefault(); restart(); } });
      set(st.on);
    },
  };
}
