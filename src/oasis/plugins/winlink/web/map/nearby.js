// WINLINK NEARBY on the traffic map: the users of the last NEARBY reply the
// operator applied in WINLINK, only those reported within 24 hours (the server's
// NEARBY_HOURS), a white envelope; read again each time it is shown. A white
// dashed line from the station to each, its distance at the middle.

import { t } from '/js/texts.js';
import { FONT } from '/js/map/basemap-style.js';
import { addImage, addLayer, clickable, distance, popupBody, toggler } from './layer.js';

const ID = 'wl-nearby';
const LINES = 'wl-nearby-lines';

function envelope(ctx, s, pal) {
  const [x, y, w, h] = [3, 6, s - 6, s - 11];
  ctx.fillStyle = pal.bg;
  ctx.strokeStyle = pal.text;
  ctx.lineWidth = 1.8;
  ctx.lineJoin = 'round';
  ctx.fillRect(x, y, w, h);
  ctx.strokeRect(x, y, w, h);
  ctx.beginPath();
  ctx.moveTo(x, y); ctx.lineTo(s / 2, y + h * 0.6); ctx.lineTo(x + w, y);
  ctx.stroke();
}

function reported(iso) {
  const d = new Date(iso);
  const h = Math.max(0, Math.round((Date.now() - d.getTime()) / 3600e3));
  return `${d.toISOString().slice(0, 16).replace('T', ' ')} UTC · ${t('winlink.map.pop.hours_ago', { n: h })}`;
}

function body(p, ctx) {
  return popupBody(p.call, [
    [t('winlink.map.pop.reported'), reported(p.reported)],
    [t('winlink.map.pop.dist'), `${distance(p.dist_nm, ctx.units, t)} @ ${p.bearing}°`],
    [t('winlink.map.pop.comment'), p.comment],
  ]);
}

// The lines from the station, as GeoJSON; none while the station has no position.
function lines(doc, home, units) {
  const features = home ? (doc?.features || []).map((f) => ({ type: 'Feature',
    geometry: { type: 'LineString', coordinates: [[home.lon, home.lat], f.geometry.coordinates] },
    properties: { dist: distance(f.properties.dist_nm, units, t) } })) : [];
  return { type: 'FeatureCollection', features };
}

function addLines(map, pal, before) {
  map.addSource(LINES, { type: 'geojson', data: lines(null) });
  map.addLayer({ id: LINES, type: 'line', source: LINES, layout: { 'visibility': 'none', 'line-cap': 'round' },
    paint: { 'line-color': pal.text, 'line-width': 1.4, 'line-opacity': 0.8, 'line-dasharray': [3, 3] } }, before);
  map.addLayer({ id: `${LINES}-d`, type: 'symbol', source: LINES,
    layout: { 'visibility': 'none', 'symbol-placement': 'line-center', 'text-field': ['get', 'dist'], 'text-font': FONT,
      'text-size': 11, 'text-offset': [0, -0.7], 'text-keep-upright': true },
    paint: { 'text-color': pal.text, 'text-halo-color': pal.bg, 'text-halo-width': 1.6 } }, before);
}

export function mount(ctx) {
  const { map, pal, before } = ctx;
  addImage(map, 'wl-envelope', (c, s) => envelope(c, s, pal));
  addLines(map, pal, before);
  addLayer(map, { id: ID, icon: 'wl-envelope', pal, before });
  clickable(map, ID, ctx.busy, (p, at) => ctx.popup(at, body(p, ctx)));
  const follow = (on, doc) => {
    [LINES, `${LINES}-d`].forEach((id) => map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none'));
    if (on) map.getSource(LINES).setData(lines(doc, ctx.home, ctx.units));
  };
  return {
    label: t('winlink.map.nearby'),
    show: toggler(map, ID, '/api/winlink/map/nearby',
      (doc) => (doc ? t('winlink.map.nearby_n', { n: doc.features.length, older: doc.older }) : t('winlink.map.nearby_none')),
      { again: true, follow }),
  };
}
