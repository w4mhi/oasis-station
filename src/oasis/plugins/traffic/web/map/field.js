import { DEFAULT_VIEW, createMap, loadLibraries, viewOf } from '/js/map/engine.js';
import { tokens } from '/js/map/basemap-style.js';
import { t } from '/js/texts.js';
import { place } from '../list/format.js';
import { listRegions, remembered, styleFor } from './basemap.js';
import { pickRegion } from './map-model.js';
import { LAYER as STATIONS, addStations, loadSheets, setStations } from './stations.js';
import { LAYER as AIRCRAFT, addAircraft, setAircraft } from './aircraft.js';
import { addHome, setHome } from './home.js';
import { addTracked, setTracked } from './tracked.js';
import { addLines, TRACK, setData } from './lines.js';
import { histories } from './history.js';

export async function fieldMap(el) {
  await loadLibraries();
  const region = pickRegion(await listRegions(), remembered());
  const start = place.lat != null && place.lon != null ? { center: [place.lon, place.lat], zoom: place.zoom }
    : region ? viewOf(region) : DEFAULT_VIEW;
  const map = createMap(el, { style: styleFor(region, tokens(), place.units), ...start, units: place.units, t });
  return new Promise(resolve => map.on('load', () => resolve(map)));
}

export async function layers(map, pick, status) {
  await loadSheets();
  const css = getComputedStyle(document.documentElement);
  const token = name => css.getPropertyValue('--' + name).trim();
  const pal = { bg: token('bg'), text: token('text'), dim: token('text-dim'), amber: token('amber'), accent: token('accent'),
    red: token('red'), blue: token('blue'), rf: token('src-rf'), is: token('src-is'), coverage: token('amber'), track: token('track-col') };
  addHome(map, pal);
  addLines(map, pal);
  addStations(map, pal);
  addAircraft(map, pal);
  addTracked(map, pal, STATIONS);
  setHome(map, place);
  const paths = histories((data, failed) => {
    setData(map, TRACK, data);
    status.textContent = failed ? t('traffic.field.failed') : '';
  });
  map.on('click', e => {
    const hit = map.queryRenderedFeatures(e.point, { layers: [STATIONS, AIRCRAFT] })[0];
    if (hit) pick(hit.properties.key);
  });
  return {
    focus(row) {
      if (row?.lat != null && row.lon != null) map.jumpTo({ center: [row.lon, row.lat] });
    },
    draw(rows, now, minutes, tracked, mode, key) {
      setStations(map, rows, now, pal);
      setAircraft(map, rows, now, pal);
      const keys = new Set(tracked.map(r => r.key));
      const marked = rows.filter(r => keys.has(r.key));
      setTracked(map, marked);
      paths(mode === 'all' ? marked : mode === 'selected' ? rows.filter(r => r.key === key) : [], minutes, now);
    },
  };
}
