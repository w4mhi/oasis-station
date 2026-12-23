// The alerts an operator places on the map (old oasis's Insert Alerts), station-
// wide: the server's list (/api/traffic/alerts) is the truth, read at load and
// again whenever the traffic bus says it changed (traffic.alerts.*), so every
// screen shows the same set. Choose a type in the card, click the map: it is
// placed there. Each marker's popup holds its note, REMOVE and, while the APRS
// plugin is installed, its broadcast: LOCAL, or an APRS object through GrayWolf
// on IS, RF or both, chosen by the operator (decided 2026-10-07; aprs/broadcast.py).

import { t } from '/js/texts.js';
import { hazardIcon } from '../list/hazard-icons.js';
import { esc } from '../list/format.js';
import { setBody } from './cards.js';

const WRITE = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const TYPE_TEXT = {
  animal_shelter: 'traffic.alert.animal_shelter', eoc: 'traffic.alert.eoc', fire: 'traffic.alert.fire',
  first_aid: 'traffic.alert.first_aid', flood: 'traffic.alert.flood', hazmat: 'traffic.alert.hazmat', wind: 'traffic.alert.wind',
  ice: 'traffic.alert.ice', medical: 'traffic.alert.medical', power: 'traffic.alert.power', roadblock: 'traffic.alert.roadblock',
  shelter: 'traffic.alert.shelter', storm: 'traffic.alert.storm', tornado: 'traffic.alert.tornado', water: 'traffic.alert.water',
  weather: 'traffic.alert.weather',
};
export const alertName = (kind) => (TYPE_TEXT[kind] ? t(TYPE_TEXT[kind]) : kind);
// A broadcast's path: GrayWolf's send_path, '' for local only.
const PATHS = ['', 'is_only', 'rf', 'both'];
const PATH_TEXT = { '': 'traffic.map.broadcast.local', is_only: 'traffic.map.broadcast.is', rf: 'traffic.map.broadcast.rf',
  both: 'traffic.map.broadcast.both' };
const GW_TEXT = { rejected: 'traffic.map.broadcast.gw_rejected', unreachable: 'traffic.map.broadcast.gw_unreachable',
  unconfigured: 'traffic.map.broadcast.gw_unconfigured' };

async function send(method, url, body) {
  try {
    const r = await fetch(url, { method, headers: WRITE, body: body ? JSON.stringify(body) : undefined });
    return await r.json();
  } catch (_) {
    return { ok: false };
  }
}

// body, count: the card's; bus: the traffic bus; mode: what a click on the map does ({place, measure}).
export function createPlaced({ body, count, bus, mode }) {
  // bc: the APRS plugin's broadcasts ({status, broadcasts}), null while it is not installed.
  const st = { map: null, types: [], alerts: [], armed: null, markers: new Map(), pending: null, bc: null };
  const onAir = (id) => st.bc?.broadcasts?.[id];

  function paintCard() {
    count.textContent = st.alerts.length ? String(st.alerts.length) : '';
    const types = [...st.types].sort((a, b) => alertName(a.id).localeCompare(alertName(b.id)));
    // The instructions are tips: on each type (and the card's title), never a line in the card.
    const tip = (id) => esc(t(st.armed === id ? 'traffic.map.place.armed' : 'traffic.map.place.hint'));
    setBody(body, `<div class="tm-place-types">${types.map((x) => `<button type="button" class="tm-place-type${st.armed === x.id ? ' active' : ''}"`
        + ` data-type="${esc(x.id)}" aria-pressed="${st.armed === x.id}" title="${tip(x.id)}">${hazardIcon(x.id)} ${esc(alertName(x.id))}</button>`).join('')}</div>`
      + (st.alerts.length ? `<div class="tm-placed">${st.alerts.map((a) => `<div class="map-row" data-alert="${esc(a.id)}">`
        + `<span class="tm-placed-ico">${hazardIcon(a.type)}</span><span class="tm-placed-text">${esc(a.note || alertName(a.type))}</span>`
        + (onAir(a.id)?.on_air ? `<span class="tm-placed-air">${esc(t(PATH_TEXT[onAir(a.id).path]))}</span>` : '')
        + `<button type="button" class="tm-placed-del" data-del="${esc(a.id)}" title="${esc(t('traffic.map.place.remove'))}"`
        + ` aria-label="${esc(t('traffic.map.place.remove'))}">&#10005;</button></div>`).join('')}</div>`
        : `<p class="map-empty">${esc(t('traffic.map.place.none'))}</p>`));
  }

  function popupContent(a) {
    const box = document.createElement('div');
    box.className = 'tm-pop';
    const head = document.createElement('div');
    head.className = 'tm-pop-call tm-alert-head';
    head.innerHTML = `${hazardIcon(a.type)} ${esc(alertName(a.type))}`;
    const input = document.createElement('input');
    input.className = 'tm-alert-note';
    input.maxLength = 50;
    input.value = a.note || '';
    input.placeholder = t('traffic.map.place.note');
    let timer = null;
    input.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        await send('PATCH', `/api/traffic/alerts/${encodeURIComponent(a.id)}`, { note: input.value });
        if (onAir(a.id)?.path) send('POST', '/api/aprs/broadcasts/reconcile');     // the object's comment follows
      }, 400);
    });
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'sbtn cancel';
    remove.textContent = t('traffic.map.place.remove');
    remove.addEventListener('click', () => removeAlert(a.id));
    box.append(head, input);
    if (st.bc) box.append(broadcastControl(a));
    box.append(remove);
    return box;
  }

  // LOCAL / IS / RF / RF+IS, and what GrayWolf holds; disabled, with the reason, until its login works.
  function broadcastControl(a) {
    const wrap = document.createElement('div');
    wrap.className = 'tm-bc';
    const seg = document.createElement('div');
    seg.className = 'seg';
    const line = document.createElement('div');
    line.className = 'tm-bc-status';
    const ready = st.bc.status === 'ok';
    const paint = () => {
      const b = onAir(a.id) || { path: '' };
      seg.querySelectorAll('button').forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.path === (b.path || ''))));
      line.className = `tm-bc-status${b.on_air ? ' on' : ''}`;
      line.textContent = !ready ? t(GW_TEXT[st.bc.status] || GW_TEXT.unreachable)
        : !b.path ? t('traffic.map.broadcast.is_local')
          : b.on_air ? t('traffic.map.broadcast.on_air', { name: b.name, path: t(PATH_TEXT[b.path]) })
            : t('traffic.map.broadcast.pending');
    };
    PATHS.forEach((p) => {
      const x = document.createElement('button');
      x.type = 'button';
      x.dataset.path = p;
      x.textContent = t(PATH_TEXT[p]);
      x.disabled = !ready && p !== '';
      x.addEventListener('click', async () => {
        seg.querySelectorAll('button').forEach((y) => { y.disabled = true; });
        const d = await send('PUT', `/api/aprs/broadcasts/${encodeURIComponent(a.id)}`, { path: p });
        if (d.ok && d.broadcasts) st.bc.broadcasts = d.broadcasts;
        seg.querySelectorAll('button').forEach((y) => { y.disabled = !ready && y.dataset.path !== ''; });
        paint();
        paintCard();
      });
      seg.append(x);
    });
    const label = document.createElement('span');
    label.className = 'tm-bc-label';
    label.textContent = t('traffic.map.broadcast.label');
    wrap.append(label, seg, line);
    paint();
    return wrap;
  }

  // Markers follow the list: added, moved, dropped, never rebuilt (an open popup stays as it is).
  function paintMarkers() {
    if (!st.map) return;
    const ids = new Set(st.alerts.map((a) => a.id));
    st.markers.forEach((m, id) => { if (!ids.has(id)) { m.remove(); st.markers.delete(id); } });
    st.alerts.forEach((a) => {
      const had = st.markers.get(a.id);
      if (had) { had.setLngLat([a.lon, a.lat]); return; }
      const el = document.createElement('div');
      el.className = 'tm-alert-mark';
      el.innerHTML = hazardIcon(a.type, '100%');
      el.title = alertName(a.type);
      const popup = new window.maplibregl.Popup({ offset: 16, maxWidth: '260px', className: 'tm-popup' });
      popup.on('open', () => popup.setDOMContent(popupContent(st.alerts.find((x) => x.id === a.id) || a)));
      const m = new window.maplibregl.Marker({ element: el, anchor: 'center' }).setLngLat([a.lon, a.lat]).setPopup(popup).addTo(st.map);
      st.markers.set(a.id, m);
      if (st.pending === a.id) { m.togglePopup(); st.pending = null; }
    });
  }

  async function refresh() {
    try {
      const d = await (await fetch('/api/traffic/alerts', { cache: 'no-store' })).json();
      st.types = d.types || [];
      st.alerts = d.alerts || [];
    } catch (_) { /* the bus's next word tries again */ }
    try {
      const r = await fetch('/api/aprs/broadcasts', { cache: 'no-store' });
      st.bc = r.ok ? await r.json() : null;          // 404: the APRS plugin is not installed
      // The read only reads: an alert on the air is brought to GrayWolf by the POST (a GrayWolf restarted, say).
      if (st.bc && st.bc.status === 'ok' && Object.values(st.bc.broadcasts || {}).some((b) => b.path)) {
        const d = await send('POST', '/api/aprs/broadcasts/reconcile');
        if (d && d.ok && d.broadcasts) st.bc.broadcasts = d.broadcasts;
      }
    } catch (_) { st.bc = null; }
    paintCard();
    paintMarkers();
  }

  async function removeAlert(id) {
    st.markers.get(id)?.getPopup()?.remove();
    await send('DELETE', `/api/traffic/alerts/${encodeURIComponent(id)}`);
    if (onAir(id)?.path || onAir(id)?.on_air) await send('POST', '/api/aprs/broadcasts/reconcile');   // killed on the air
    refresh();
  }

  function arm(kind) {
    st.armed = st.armed === kind ? null : kind;
    mode.place = !!st.armed;
    st.map?.getCanvas().classList.toggle('tm-placing', !!st.armed);
    paintCard();
  }

  body.addEventListener('click', (ev) => {
    const del = ev.target.closest('[data-del]');
    if (del) { removeAlert(del.dataset.del); return; }
    const type = ev.target.closest('[data-type]');
    if (type) { arm(type.dataset.type); return; }
    const row = ev.target.closest('[data-alert]');
    const a = row && st.alerts.find((x) => x.id === row.dataset.alert);
    if (a && st.map) st.map.flyTo({ center: [a.lon, a.lat], zoom: Math.max(st.map.getZoom(), 11), speed: 1.4, essential: true });
  });
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && st.armed) arm(st.armed); });
  let soon = null;
  bus.subscribe('traffic.alerts', () => { clearTimeout(soon); soon = setTimeout(refresh, 250); });
  refresh();

  return {
    ready(map) {
      st.map = map;
      map.on('click', async (e) => {
        if (!st.armed) return;
        const kind = st.armed;
        arm(kind);                                  // one click, one alert
        const d = await send('POST', '/api/traffic/alerts', { type: kind, lat: e.lngLat.lat, lon: e.lngLat.lng, note: '' });
        if (d.ok && d.alert) st.pending = d.alert.id;   // its popup opens for the note
        refresh();
      });
      paintMarkers();
    },
  };
}
