// A station's or an aircraft's facts in a popup (old oasis's buildPopup and
// buildAdsbPopup), in the station's units. Built as DOM; the only markup is the
// list's own escaped cells. One popup at a time; it follows its station as
// the bus moves it.

import { t } from '/js/texts.js';
import { ageOf, heardText } from '../list/list-model.js';
import { AGO_TEXT, SOURCES, altHtml, callHtml, commentOf, distText, gridOf, place, speedHtml, typeHtml } from '../list/format.js';

const located = (r) => typeof r?.lat === 'number' && typeof r?.lon === 'number';

function line(body, key, value, html = false, label = null) {
  const row = document.createElement('div');
  row.className = 'tm-pop-row';
  const lbl = document.createElement('span');
  lbl.className = 'tm-pop-lbl';
  lbl.textContent = label ?? t(key);
  const val = document.createElement('span');
  val.className = 'tm-pop-val';
  if (html) val.innerHTML = value; else val.textContent = value;
  row.append(lbl, val);
  body.append(row);
}

// The packet's path, a digipeater that relayed it marked: "N0CALL-2* › WIDE2-1".
function hops(path) {
  const box = document.createElement('span');
  path.forEach((h, i) => {
    if (i) box.append(' \u203a ');
    const hop = document.createElement('span');
    hop.className = String(h).endsWith('*') ? 'tm-hop used' : 'tm-hop';
    hop.title = t(String(h).endsWith('*') ? 'traffic.map.pop.relayed' : 'traffic.map.pop.requested');
    hop.textContent = h;
    box.append(hop);
  });
  return box;
}

export function content(r, now = Date.now() / 1000) {
  const body = document.createElement('div');
  body.className = 'tm-pop';
  const call = document.createElement('div');
  call.className = 'tm-pop-call';
  call.innerHTML = callHtml(r);
  body.append(call);
  const plane = r.type === 'aircraft';
  if (!plane) line(body, 'traffic.col.type', typeHtml(r), true);
  const h = heardText(r.heard_at);
  if (h) line(body, 'traffic.col.heard', `${h.utc} [${h.local}]`);
  const a = ageOf(Math.max(0, now - r.heard_at));
  line(body, 'traffic.col.age', t(AGO_TEXT[a.unit], { n: a.n }));
  if (typeof r.alt_ft === 'number' || (plane && r.on_ground)) line(body, 'traffic.col.alt', altHtml(r, r.alt_ft), true);
  if (r.speed_kt > 0) line(body, 'traffic.col.speed', speedHtml(r), true);
  line(body, 'traffic.map.pop.position', `${r.lat.toFixed(4)}, ${r.lon.toFixed(4)}`);
  line(body, 'traffic.col.grid', gridOf(r));
  if (place.lat != null) line(body, 'traffic.col.dist', distText(r));
  if (plane && r.hex) line(body, 'traffic.map.pop.icao', String(r.hex).toUpperCase());
  const src = SOURCES[r.via];
  line(body, 'traffic.col.via', src ? t(src.key) : String(r.via || ''));
  if (Array.isArray(r.path) && r.path.length) {
    line(body, 'traffic.map.pop.path', '');
    body.lastChild.lastChild.append(hops(r.path));
  }
  const comment = commentOf(r);
  if (comment) {
    const c = document.createElement('div');
    c.className = 'tm-pop-comment';
    c.textContent = comment;
    body.append(c);
  }
  return body;
}

// The station itself (the house): what station.json holds, each field under its own label
// (the map's own zoom is not a fact about the station).
export function stationContent(fields, values) {
  const body = document.createElement('div');
  body.className = 'tm-pop';
  const call = document.createElement('div');
  call.className = 'tm-pop-call';
  call.textContent = values.callsign || t('traffic.map.home.title');
  body.append(call);
  Object.entries(fields).forEach(([k, f]) => {
    const v = values[k];
    if (k === 'callsign' || k === 'map_zoom' || v == null || v === '') return;
    const shown = f.choice_names?.[v] ?? (typeof v === 'number' && (k === 'latitude' || k === 'longitude') ? v.toFixed(4) : v);
    line(body, null, String(shown), false, f.label || k);
  });
  return body;
}

// rowOf(key): the row the list holds for a key. extras(row): what follows the facts (the
// path and track buttons), or null.
export function createPopups(map, rowOf, extras = () => null) {
  const { maplibregl } = window;
  let open = null;            // { key, popup, sig }
  // What the popup shows changing: a new report, or the age ticking over.
  const sig = (r) => {
    const a = ageOf(Math.max(0, Date.now() / 1000 - r.heard_at));
    return `${r.heard_at}|${r.live}|${r.lat}|${r.lon}|${a.n}${a.unit}`;
  };

  function build(r) {
    const body = content(r);
    const more = extras(r);
    if (more) body.append(more);
    return body;
  }

  function close() {
    if (open) open.popup.remove();
    open = null;
  }

  // Opens a station's popup; fly: centre the map on it first. False with no position.
  function show(key, { fly = false } = {}) {
    const r = rowOf(key);
    if (!located(r)) return false;
    close();
    if (fly) map.flyTo({ center: [r.lon, r.lat], zoom: Math.max(map.getZoom(), 11), speed: 1.4, essential: true });
    const popup = new maplibregl.Popup({ offset: 14, maxWidth: '280px', className: 'tm-popup' })
      .setLngLat([r.lon, r.lat]).setDOMContent(build(r)).addTo(map);
    const mine = { key, popup, sig: sig(r) };
    open = mine;
    popup.on('close', () => { if (open === mine) open = null; });
    return true;
  }

  // The house: the station's own facts at its position.
  function showStation(ll, node) {
    close();
    const popup = new maplibregl.Popup({ offset: 14, maxWidth: '280px', className: 'tm-popup' }).setLngLat(ll)
      .setDOMContent(node).addTo(map);
    open = { key: null, popup, sig: '' };
    return popup;
  }

  // After a render: the open popup follows its station and reads its latest facts.
  // force: its buttons changed.
  function refresh(force = false) {
    if (!open || open.key == null) return;
    const r = rowOf(open.key);
    if (!located(r) || (!force && sig(r) === open.sig)) return;
    open.sig = sig(r);
    open.popup.setLngLat([r.lon, r.lat]).setDOMContent(build(r));
  }

  return { show, showStation, refresh, close };
}
