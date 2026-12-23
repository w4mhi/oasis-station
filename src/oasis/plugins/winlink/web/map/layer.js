// What the two WINLINK map layers share: a glyph drawn on a canvas, one
// symbol layer with the callsign beside it, a popup of label / value rows (the
// traffic map's own popup look), and the GeoJSON read when first shown.

import { FONT } from '/js/map/basemap-style.js';

const EMPTY = { type: 'FeatureCollection', features: [] };
const PX = 2;                                          // drawn at twice the size, for sharp screens

// draw(ctx, size): the glyph on a size x size canvas.
export function addImage(map, id, draw, size = 22) {
  if (map.hasImage(id)) return;
  const c = document.createElement('canvas');
  c.width = c.height = size * PX;
  const ctx = c.getContext('2d');
  ctx.scale(PX, PX);
  draw(ctx, size);
  map.addImage(id, ctx.getImageData(0, 0, size * PX, size * PX), { pixelRatio: PX });
}

// minLabel: the callsigns are written from this zoom on (the gateways are many).
export function addLayer(map, { id, icon, pal, before, minLabel = 0 }) {
  map.addSource(id, { type: 'geojson', data: EMPTY });
  map.addLayer({ id, type: 'symbol', source: id,
    layout: { 'icon-image': icon, 'icon-allow-overlap': true, 'visibility': 'none',
      'text-field': ['step', ['zoom'], '', minLabel, ['get', 'call']], 'text-font': FONT,
      'text-size': 11, 'text-offset': [0, 1.3], 'text-anchor': 'top', 'text-optional': true },
    paint: { 'text-color': pal.text, 'text-halo-color': pal.bg, 'text-halo-width': 1.4 } }, before);
}

export function popupBody(call, rows) {
  const body = document.createElement('div');
  body.className = 'tm-pop';
  const head = document.createElement('div');
  head.className = 'tm-pop-call';
  head.textContent = call;
  body.append(head);
  rows.filter(([, v]) => v != null && v !== '').forEach(([label, value]) => {
    const row = document.createElement('div');
    row.className = 'tm-pop-row';
    const l = document.createElement('span');
    l.className = 'tm-pop-lbl';
    l.textContent = label;
    const v = document.createElement('span');
    v.className = 'tm-pop-val';
    v.textContent = value;
    row.append(l, v);
    body.append(row);
  });
  return body;
}

// A layer the map shows and hides, read from url on its first showing (again after a
// failure; every showing with again); note(doc) is the line under its box, and
// follow(on, doc) shows or hides what goes with it (lines, a list).
export function toggler(map, id, url, note, { again = false, follow = () => {} } = {}) {
  let doc = null;
  return async (on) => {
    map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none');
    if (!on) { follow(false, doc); return ''; }
    if (!doc || again) {
      try {
        const r = await fetch(url, { cache: 'no-store' });
        doc = r.ok ? await r.json() : null;
      } catch (_) {
        doc = null;
      }
      if (doc) map.getSource(id).setData(doc);
    }
    follow(true, doc);
    return note(doc);
  };
}

// Clicks and the pointer over a layer: pick(properties, [lon, lat]) on a click,
// unless busy() (the map is placing an alert or measuring).
export function clickable(map, id, busy, pick) {
  map.on('click', id, (e) => {
    const f = e.features && e.features[0];
    if (f && !busy()) pick(f.properties, f.geometry.coordinates);
  });
  map.on('mouseenter', id, () => { map.getCanvas().style.cursor = 'pointer'; });
  map.on('mouseleave', id, () => { map.getCanvas().style.cursor = ''; });
}

const KM_PER_NM = 1.852;
const MI_PER_NM = 1.150779;

// Nautical miles in the station's units: "12 mi" or "19 km".
export function distance(nm, units, t) {
  const metric = units === 'metric';
  const n = Math.round(nm * (metric ? KM_PER_NM : MI_PER_NM));
  return t(metric ? 'winlink.map.km' : 'winlink.map.mi', { n });
}

// Great-circle distance (nm) and true bearing from home to [lon, lat].
export function fromHome(home, [lon, lat]) {
  if (home?.lat == null || home?.lon == null) return null;
  const r = Math.PI / 180;
  const [p1, p2, dl] = [home.lat * r, lat * r, (lon - home.lon) * r];
  const c = Math.sin(p1) * Math.sin(p2) + Math.cos(p1) * Math.cos(p2) * Math.cos(dl);
  const nm = Math.acos(Math.min(1, Math.max(-1, c))) * 3440.065;
  const deg = Math.atan2(Math.sin(dl) * Math.cos(p2), Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl)) / r;
  return { nm, bearing: Math.round((deg + 360) % 360) };
}
