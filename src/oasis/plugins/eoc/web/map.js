import { archiveUrl, createMap, loadLibraries, viewOf } from '/js/map/engine.js';
import { polygons, coverage } from './model.js';
import { FONT, baseStyle, tokens } from '/js/map/basemap-style.js';
import { latLonToGrid } from '/js/maidenhead.js';
import { t } from '/js/texts.js';

const $ = id => document.getElementById(id);
let map, state, markers = [];
const hidden = new Set();
let zones = new Map(), generation = 0, handlers;

export async function loadZones(selected, redraw) {
  const request = ++generation;
  zones = new Map();
  const select = $('overlay');
  select.replaceChildren(new Option(selected || t('eoc.overlay'), selected));
  $('zone-status').textContent = '';
  try {
    const list = await fetch('/api/maps/overlays', { cache: 'no-store' }).then(r => r.json());
    if (generation !== request) return;
    for (const item of list.overlays) {
      if (item.name !== selected) select.add(new Option(item.name, item.name));
    }
    if (!selected) return;
    const item = list.overlays.find(o => o.name === selected);
    if (!item) throw new Error();
    const response = await fetch(item.url, { cache: 'no-store' });
    const data = await response.json();
    if (generation !== request) return;
    if (response.ok) zones = polygons(data);
    if (!zones.size) throw new Error();
    redraw();
  } catch {
    if (generation === request) $('zone-status').textContent = t('eoc.missing');
  }
}

export function zoneName(key) {
  return zones.get(key)?.name || key;
}

export function showZones() {
  hidden.delete('zones');
  document.querySelector('[data-layer="zones"]').setAttribute('aria-pressed', 'true');
}

export function renderMap(next) {
  state = next;
  if (!map || !state) return;
  const away = state.traffic;
  map.getSource('eoc-zones')?.setData({ type: 'FeatureCollection',
    features: away || hidden.has('zones') ? [] : coverage(zones, state.teams, t('eoc.open')).map(feature => {
      feature.properties.generation = generation;
      return feature;
    }) });
  const source = map.getSource('eoc-tracks');
  if (source) source.setData({
    type: 'FeatureCollection',
    features: away || state.trails === 'off' || hidden.has('tracks') ? [] : [...state.teams.values(), ...state.people.values()]
      .filter(team => team.track?.length > 1 && (state.trails !== 'selected' || team === state.selected))
      .sort((a, b) => Number(a === state.selected) - Number(b === state.selected))
      .map(team => ({ type: 'Feature', properties: { selected: team === state.selected }, geometry: {
        type: 'LineString', coordinates: team.track.map(p => [p.lon, p.lat]),
      } })),
  });
  markers.forEach(m => m.remove());
  markers = [];
  for (const [kind, items] of [['place', state.places], ['team', state.teams], ['person', state.people]]) {
    if (away || hidden.has(kind)) continue;
    for (const item of items.values()) {
      if (item.lat == null) continue;
      const node = document.createElement('div');
      node.className = item === state.selected ? 'eoc-marker sel' : 'eoc-marker';
      node.dataset.kind = kind;
      node.textContent = kind !== 'place' ? item.text : t(`eoc.${item.type}`) + ' · ' + item.text;
      node.addEventListener('click', e => {
        e.stopPropagation();
        handlers.select(kind, item);
      });
      markers.push(new window.maplibregl.Marker({ element: node }).setLngLat([item.lon, item.lat]).addTo(map));
    }
  }
}

export function locate(team, kind = 'team') {
  hidden.delete(kind);
  document.querySelector(`[data-layer="${kind}"]`).setAttribute('aria-pressed', 'true');
  renderMap(state);
  if (map && team.lat != null) map.jumpTo({ center: [team.lon, team.lat], zoom: Math.max(map.getZoom(), 10) });
}

export async function mountMap(station, actions) {
  handlers = actions;
  const [, data] = await Promise.all([loadLibraries(), fetch('/api/maps').then(r => r.json())]);
  const lat = parseFloat(station.latitude), lon = parseFloat(station.longitude);
  const regions = data.maps.filter(m => m.kind === 'omt');
  const region = regions.find(({ bounds: b }) => b && lon >= b[0] && lon <= b[2] && lat >= b[1] && lat <= b[3]) || regions[0];
  const units = station.units;
  const style = baseStyle(region ? archiveUrl(region) : '', tokens(), { units });
  const view = Number.isFinite(lat) && Number.isFinite(lon)
    ? { center: [lon, lat], zoom: Number(station.map_zoom) || 10 } : viewOf(region);
  if (!region) { style.sources = {}; style.layers = [style.layers[0]]; }
  $('region').textContent = region?.label || t('eoc.nomap');
  map = createMap($('map'), { style, ...view, units });
  map.on('load', () => {
    const color = name => getComputedStyle(document.body).getPropertyValue('--' + name).trim();
    const fill = ['match', ['get', 'state'], 'site', color('amber'), 'route', color('blue'), color('green')];
    map.addSource('eoc-zones', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
    map.addLayer({ id: 'eoc-zones', type: 'fill', source: 'eoc-zones',
      paint: { 'fill-color': fill, 'fill-opacity': 0.17 } });
    map.addLayer({ id: 'eoc-outline', type: 'line', source: 'eoc-zones',
      paint: { 'line-color': fill, 'line-width': 2 } });
    map.addLayer({ id: 'eoc-labels', type: 'symbol', source: 'eoc-zones',
      layout: { 'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': 13 },
      paint: { 'text-color': color('text'), 'text-halo-color': color('bg'), 'text-halo-width': 2 } });
    const selected = ['get', 'selected'];
    map.addSource('eoc-tracks', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
    map.addLayer({ id: 'eoc-tracks', type: 'line', source: 'eoc-tracks',
      paint: { 'line-color': ['case', selected, color('amber'), color('blue')],
        'line-width': ['case', selected, 6, 3] } });
    renderMap(state);
    actions.ready(map);
  });
  map.on('mousemove', ({ lngLat: p }) => { $('cursor').textContent = latLonToGrid(p.lat, p.wrap().lng); });
  map.on('click', ({ lngLat: p, point }) => {
    if (state?.traffic) return;
    const hit = !hidden.has('zones') && map.getLayer('eoc-zones') &&
      map.queryRenderedFeatures(point, { layers: ['eoc-zones'] })[0];
    const zone = hit?.properties?.zone;
    handlers.click(hit?.properties?.generation === generation && zones.has(zone) ? zone : null, { lat: p.lat, lon: p.wrap().lng });
  });
  $('layers').onclick = e => {
    const k = e.target.dataset.layer;
    if (!k) return;
    if (hidden.has(k)) hidden.delete(k); else hidden.add(k);
    e.target.setAttribute('aria-pressed', String(!hidden.has(k)));
    renderMap(state);
  };
  renderMap(state);
}
