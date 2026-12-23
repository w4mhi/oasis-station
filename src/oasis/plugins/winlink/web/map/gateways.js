// WINLINK GATEWAYS on the traffic map: every RMS gateway in Pat's list (the
// DATA card's, refreshed at 30 days), a blue mast; its channels in the popup.
// Its age is the list's: a gateway is not heard, it is listed.

import { t } from '/js/texts.js';
import { FONT } from '/js/map/basemap-style.js';
import { addImage, addLayer, clickable, distance, fromHome, popupBody, toggler } from './layer.js';
import { createGatewayList } from './gateway-list.js';

const ID = 'wl-gateways';
const LABEL_ZOOM = 8;
const CHOSEN = 'wl-gateway-chosen';
const NONE = { type: 'FeatureCollection', features: [] };

function mast(ctx, s, pal) {
  ctx.strokeStyle = pal.blue;
  ctx.fillStyle = pal.bg;
  ctx.lineWidth = 2;
  ctx.lineJoin = 'round';
  ctx.beginPath();
  ctx.moveTo(s / 2, 6); ctx.lineTo(s / 2 - 5, s - 2); ctx.lineTo(s / 2 + 5, s - 2); ctx.closePath();
  ctx.fill(); ctx.stroke();
  ctx.beginPath();
  ctx.arc(s / 2, 6, 4, Math.PI * 1.2, Math.PI * 1.8);
  ctx.stroke();
  ctx.beginPath();
  ctx.arc(s / 2, 6, 1.6, 0, Math.PI * 2);
  ctx.fillStyle = pal.blue;
  ctx.fill();
}

function body(p, ctx) {
  let chans = [];
  try { chans = JSON.parse(p.channels || '[]'); } catch (_) { /* none */ }
  const rows = [[t('winlink.map.pop.grid'), p.grid]];
  if (typeof p.hours_since === 'number') rows.push([t('winlink.map.pop.status'), t('winlink.map.pop.hours_ago', { n: p.hours_since })]);
  const from = ctx.home && fromHome(ctx.home, ctx.at);
  if (from) rows.push([t('winlink.map.pop.dist'), `${distance(from.nm, ctx.units, t)} @ ${from.bearing}°`]);
  chans.forEach((c) => rows.push([c.mhz ? `${c.mhz.toFixed(3)} MHz` : '', [c.mode, c.hours && `${c.hours} h`].filter(Boolean).join(' · ')]));
  return popupBody(p.call, rows);
}

// The chosen gateway (from the list or the map): the blue ring and callsign a
// tracked APRS station wears (traffic's tracked.js), until its popup closes.
function addChosen(map, pal, before) {
  map.addSource(CHOSEN, { type: 'geojson', data: NONE });
  map.addLayer({ id: CHOSEN, type: 'circle', source: CHOSEN,
    paint: { 'circle-radius': 17, 'circle-color': pal.blue, 'circle-opacity': 0.1, 'circle-stroke-width': 2,
      'circle-stroke-color': pal.blue } }, before);
  map.addLayer({ id: `${CHOSEN}-name`, type: 'symbol', source: CHOSEN,
    layout: { 'text-field': ['get', 'call'], 'text-font': FONT, 'text-size': 12, 'text-anchor': 'bottom',
      'text-offset': [0, -1.6], 'text-allow-overlap': true },
    paint: { 'text-color': pal.blue, 'text-halo-color': pal.bg, 'text-halo-width': 2 } });
}

// The page's sheet for the list, once.
function sheet() {
  if (document.querySelector('link[data-wl-map]')) return;
  const l = document.createElement('link');
  l.rel = 'stylesheet';
  l.href = new URL('./map.css', import.meta.url).href;
  l.dataset.wlMap = '';
  document.head.append(l);
}

export function mount(ctx) {
  const { map, pal, before } = ctx;
  sheet();
  addImage(map, 'wl-mast', (c, s) => mast(c, s, pal));
  addChosen(map, pal, before);
  addLayer(map, { id: ID, icon: 'wl-mast', pal, before, minLabel: LABEL_ZOOM });
  let current = null;                     // the chosen gateway's popup
  const choose = (p, at) => {
    map.getSource(CHOSEN).setData(p ? { type: 'FeatureCollection', features: [{ type: 'Feature',
      geometry: { type: 'Point', coordinates: at }, properties: { call: p.call } }] } : NONE);
  };
  const open = (p, at) => {
    const popup = ctx.popup(at, body(p, { ...ctx, at }));
    current = popup;
    choose(p, at);
    popup?.on('close', () => { if (current === popup) { current = null; choose(null); } });
  };
  clickable(map, ID, ctx.busy, open);
  const list = createGatewayList(ctx, (f) => {
    const at = f.geometry.coordinates;
    map.flyTo({ center: at, zoom: Math.max(map.getZoom(), 9), duration: 800 });
    open(f.properties, at);
  });
  return {
    label: t('winlink.map.gateways'),
    show: toggler(map, ID, '/api/winlink/map/gateways',
      (doc) => (doc ? t('winlink.map.gateways_n', { n: doc.features.length }) : t('winlink.map.gateways_none')),
      { follow: (on, doc) => { list.show(on, doc); if (!on) choose(null); } }),
  };
}
