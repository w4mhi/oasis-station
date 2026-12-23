// The traffic map: what TRAFFIC lists, on the station's offline map, under the
// list's own bar (its filters decide what is plotted; the list is the tab's). Wiring
// only; each part is its own module. Nothing is polled: the rows come from the
// traffic bus and the recorder (../list/store.js), the region list from
// /api/maps once. A display tick only ages the dimming.

import { ready as textsReady, t } from '/js/texts.js';
import { DEFAULT_VIEW, createMap, loadLibraries, viewOf } from '/js/map/engine.js';
import { tokens } from '/js/map/basemap-style.js';
import { traffic } from '../bus.js';
import { createStore } from '../list/store.js';
import { loadPlace, place } from '../list/format.js';
import { applyRegion, fitRegion, listRegions, remembered, styleFor } from './basemap.js';
import { createPicker } from './picker.js';
import { focusOf, parseImage, pickRegion } from './map-model.js';
import { LAYER as STATIONS, addStations, ensureStationImage, loadSheets, setStations } from './stations.js';
import { LAYER as AIRCRAFT, addAircraft, ensureAircraftImage, setAircraft } from './aircraft.js';
import { HOME, RINGS, addHome, setHome } from './home.js';
import { createPopups, stationContent } from './popups.js';
import { createList } from '../list/list.js';
import { addTracked, createTrackedCard, setTracked } from './tracked.js';
import { applyGroups, mountCards, mountLayers } from './cards.js';
import { createTypes } from './types.js';
import { createHeard } from './heard.js';
import { createAlerts } from './alerts.js';
import { addLines } from './lines.js';
import { createOverlay } from './overlay.js';
import { createCoverage } from './coverage.js';
import { createPings } from './ping.js';
import { buttons } from './buttons.js';
import { createPlaced } from './placed.js';
import { mount as mountAccess } from '/js/access-cell.js';
import { createGrid } from './grid.js';
import { createOverlays } from './overlays.js';
import { callOf, contained, hazardKeyOf, isCleared, trackedBy } from '../list/list-model.js';

const TICK_MS = 5000;
const $ = (id) => document.getElementById(id);
// The kiosk's map (plugins/kiosk, the maintainer 2026-10-25): no header, cards or bar; the
// kiosk's header sends its filters once this page says it is ready.
const KIOSK = new URLSearchParams(location.search).has('kiosk');
if (KIOSK) document.documentElement.classList.add('tm-kiosk');

await textsReady();
const sheets = loadSheets();
await loadPlace();
const css = getComputedStyle(document.documentElement);
const token = (name) => css.getPropertyValue(name).trim();
// MapLibre paint and canvases cannot read var(): the tokens, resolved once.
const pal = { bg: token('--bg'), text: token('--text'), dim: token('--text-dim'), amber: token('--amber'), accent: token('--accent'),
  red: token('--red'), blue: token('--blue'), rf: token('--src-rf'), is: token('--src-is'), coverage: token('--amber'), track: token('--track-col') };
const view = { rows: [], now: 0, minutes: 1440, groups: {}, labels: true, hazards: [], ready: false,
  tracking: { rows: [], unheard: [], patterns: [], excluded: [] }, tracked: '' };
const focus = focusOf(location.search);
let map = null;
let popups = null;
let focused = false;

function note(key) {
  $('map-note').hidden = !key;
  $('map-note').textContent = key ? t(key) : '';
}

// Every APRS station kept, whatever the list's filters: what the alerts count.
const aprsKept = () => [...store.rows.values()].filter((r) => (r.type === 'station' || r.type === 'object') && !contained(r));
const stations = () => aprsKept().filter((r) => !isCleared(r, store.cleared()));
const isHazard = (r) => !!hazardKeyOf(r, view.hazards);
// What a click on the map does besides opening a popup: place an alert, or measure (GRID).
const mode = { place: false, measure: false };

const trackedOf = (r) => trackedBy(callOf(r), view.tracking.patterns, view.tracking.excluded);

// What the map draws: the list's rows less the types the Types card hides, and
// the tracked stations whatever the filters; or, while an alert is chosen, that
// hazard's stations alone.
function draw() {
  const all = stations();
  alerts.paint(all, view.rows, aprsKept().filter((r) => isHazard(r) && isCleared(r, store.cleared())).length);
  const hz = alerts.hazard();
  const listed = view.rows.filter(types.shows);
  const shown = hz ? all.filter((r) => hazardKeyOf(r, view.hazards) === hz)
    : [...listed, ...view.tracking.rows.filter((r) => !listed.includes(r))];
  trackedCard(view.tracking, view.now);
  heardCards(view.rows, shown, view.now, hz ? 0 : view.minutes);
  types.paint(view.rows);
  overlay.draw(view.rows, shown, view.now, view.minutes);
  if (!view.ready) return;
  setStations(map, shown, view.now, pal);
  ping(map, shown, view.now);
  setAircraft(map, shown, view.now, pal);
  setTracked(map, hz ? [] : view.tracking.rows);
  // What is tracked changed: an open popup's TRACK follows.
  const sig = `${view.tracking.patterns.join(' ')}|${(view.tracking.excluded || []).join(' ')}`;
  popups.refresh(sig !== view.tracked);
  view.tracked = sig;
  if (focus && !focused) focused = open(focus, true);
}

function applyLayers() {
  if (!view.ready) return;
  applyGroups(map, view.groups);
  [STATIONS, AIRCRAFT].forEach((id) => map.setLayoutProperty(id, 'text-field', view.labels ? ['get', 'label'] : ''));
}

const store = createStore(traffic);
const ping = createPings();
// A station opened, from the map or a card: its popup; a tracked APRS station shows its track too.
function open(key, fly) {
  const r = store.rows.get(key);
  const shown = popups?.show(key, { fly });
  if (shown && r && r.type !== 'aircraft' && trackedOf(r)) overlay.showTrack(key);
  return shown;
}
const pick = (key) => open(key, true);
const cards = mountCards($('map-cards'));
const card = (name) => ({ body: $(`tm-body-${name}`), count: $(`tm-n-${name}`) });
const placed = createPlaced({ ...card('placed'), bus: traffic, mode });
// An alert broadcast over APRS needs an approved device: THIS DEVICE in the head, with the APRS plugin.
fetch('/api/aprs/broadcasts', { cache: 'no-store' }).then((r) => {
  if (r.ok) mountAccess(document.querySelector('.ph-actions'), ['approved'], document.querySelector('[data-page-items]'));
}).catch(() => {});
const grid = createGrid({ button: $('tm-grid'), panel: $('tm-measure'), mode });
const overlays = createOverlays({ card: $('tm-overlays-card'), body: $('tm-overlays'), count: $('tm-n-overlays') });
const types = createTypes({ ...card('types'), onChange: draw });
const heardCards = createHeard({ cards: { aprs: card('aprs'), adsb: card('adsb') }, win: $('tm-win-aprs'), onPick: pick,
  reveal: cards.reveal });
const trackedCard = createTrackedCard({ ...card('tracked'), onPick: pick, reveal: cards.reveal });
const alerts = createAlerts({ cards: { aprs: card('aprs-alerts'), adsb: card('adsb-alerts') }, onPick: pick,
  reveal: cards.reveal, onHazard: () => { draw(); fitHazard(); } });
const coverage = createCoverage({ card: document.querySelector('details[data-card="coverage"]'), ...card('coverage'),
  onChange: () => overlay.coverageChanged() });
const overlay = createOverlay({ auto: $('tm-auto'), coverage, rowOf: (key) => store.rows.get(key), pal,
  onStatus: () => popups?.refresh(true) });

// A chosen hazard's stations, all in view.
function fitHazard() {
  const hz = alerts.hazard();
  const pts = hz ? stations().filter((r) => hazardKeyOf(r, view.hazards) === hz && typeof r.lat === 'number') : [];
  if (!view.ready || !pts.length) return;
  const lons = pts.map((r) => r.lon), lats = pts.map((r) => r.lat);
  map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
    { padding: 80, maxZoom: 12, duration: 800 });
}
mountLayers($('tm-body-layers'), ({ groups, labels }) => { view.groups = groups; view.labels = labels; applyLayers(); });
fetch('/api/traffic/hazards', { cache: 'no-store' }).then((r) => r.json()).then((d) => d.hazards, () => [])
  .then((h) => { view.hazards = h; types.setHazards(h); alerts.setHazards(h); draw(); });
// The list, for its bar and what it lets through; its lines are never painted here.
const list = createList({ head: $('tm-bar'), body: $('tm-list'), store, visible: false,
  onShown: (rows, now, minutes, _alone, tracking) => { Object.assign(view, { rows, now, minutes, tracking }); draw(); } });
setInterval(() => list.render(), TICK_MS);
if (KIOSK) {
  window.addEventListener('message', (ev) => { if (ev.origin === location.origin && ev.data?.type === 'traffic.filter') list.set(ev.data); });
  window.parent.postMessage({ type: 'traffic.map.ready' }, location.origin);
}

let libraries = true;
try { await loadLibraries(); } catch (_) { libraries = false; }
const regions = await listRegions();
let region = pickRegion(regions, remembered());
const initial = region;
const colours = tokens();

// Before the overlays are in, the load handler applies the choice.
function onPick(next) {
  region = next;
  note(null);
  if (map && view.ready) {
    applyRegion(map, next, colours, place.units, `${RINGS}-line`);
    applyLayers();
  }
}
createPicker({ card: $('tm-regions'), dialog: $('tm-pick'), current: region, onPick }).set(regions);

if (!libraries) {
  note('traffic.map.failed');
} else {
  if (!region) note('traffic.map.none');
  // Over the station at its zoom (station.json map_zoom), as old oasis opened; with no
  // position, the chosen map framed. Picking another map frames that one.
  const home = place.lat != null && place.lon != null;
  const start = home ? { center: [place.lon, place.lat], zoom: place.zoom } : initial ? viewOf(initial) : DEFAULT_VIEW;
  map = createMap($('tm-map'), { style: styleFor(initial, colours, place.units), ...start, units: place.units, t });
  if (initial && !home) fitRegion(map, initial, false);
  popups = createPopups(map, (key) => store.rows.get(key),
    (r) => buttons(r, overlay, { hazard: isHazard(r), close: () => popups.close(), tracked: trackedOf(r) }));
  map.on('load', async () => {
    await sheets;
    // Rings and the station under the stations, the aircraft over everything.
    addHome(map, pal);
    addLines(map, pal);
    addStations(map, pal);
    addAircraft(map, pal);
    addTracked(map, pal, STATIONS);
    setHome(map, place);
    map.on('styleimagemissing', (e) => {
      const spec = parseImage(e.id);
      if (spec?.kind === 'station') ensureStationImage(map, e.id, pal);
      else if (spec?.kind === 'aircraft') ensureAircraftImage(map, e.id, pal);
    });
    // The cursor's position in the header; it keeps the last one when the cursor leaves the map.
    map.on('mousemove', (e) => { $('tm-lat').textContent = e.lngLat.lat.toFixed(5); $('tm-lon').textContent = e.lngLat.lng.toFixed(5); });
    map.on('click', HOME, () => !mode.place && !mode.measure && popups.showStation([place.lon, place.lat], stationContent(place.fields, place.values)));
    [STATIONS, AIRCRAFT, HOME].forEach((id) => {
      if (id !== HOME) map.on('click', id, (e) => { const f = e.features && e.features[0]; if (f && !mode.place && !mode.measure) open(f.properties.key, false); });
      map.on('mouseenter', id, () => { map.getCanvas().style.cursor = 'pointer'; });
      map.on('mouseleave', id, () => { map.getCanvas().style.cursor = ''; });
    });
    overlay.ready(map);
    placed.ready(map);
    grid.ready(map, pal);
    overlays.ready(map, pal, STATIONS, { units: place.units, home: place.lat == null ? null : { lat: place.lat, lon: place.lon },
      popup: (ll, node) => popups.showStation(ll, node), busy: () => mode.place || mode.measure,
      host: document.querySelector('.tm-main') });
    view.ready = true;
    if (region !== initial) applyRegion(map, region, colours, place.units, `${RINGS}-line`);
    applyLayers();
    draw();
  });
}
