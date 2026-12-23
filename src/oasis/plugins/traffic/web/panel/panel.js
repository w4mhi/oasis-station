// TRAFFIC: the stations heard on the air (aircraft, APRS stations and
// objects), the list (../list/list.js, shared with the map's drawer), one
// station's records over it, and in the side column what the station's own
// radios hear (scope.js) and the tracked stations (tracked.js). Other rows on the bus (NWR's alerts) are another
// panel's. Nothing is polled; a display tick only ages the Age column while
// the panel is in front.

import { workspace } from '../workspace.js';
import { formatDate, t } from '/js/texts.js';
import { latLonToGrid } from '/js/maidenhead.js';
import { Track } from './track.js';
import { clean, flights, prepare } from './track-model.js';
import { who } from './who.js';
import { SOURCES, age, alt, altHtml, callHtml, dist, esc, km, metric, place, speed } from '../list/format.js';

const TICK_MS = 5000;              // the Age column, while the panel is shown

const st = { el: null, store: null, list: null, tick: null, open: null, track: null, workspace: null, side: null, mapping: false };
const q = (id) => st.el.querySelector(`#tr-${id}`);

// One station's records, detection to last contact, over the list; an
// aircraft's track drawn beside them (track.js).
async function openRecords(key) {
  const r = st.store.rows.get(key);
  if (!r) return;
  st.open = key;
  q('ov-map').disabled = r.lat == null || r.lon == null;
  q('ov-map').onclick = () => { closeRecords(); st.workspace.locate(key); };
  st.track.none();
  q('overlay').hidden = false;
  q('ov-title').innerHTML = callHtml({ ...r, call: r.call || key });
  q('ov-meta').textContent = '';
  q('ov-rows').innerHTML = '';
  showWho(r, key);
  let recs = [];
  try {
    recs = (await (await fetch(`/api/traffic/records?id=${encodeURIComponent(key)}`, { cache: 'no-store' })).json()).records || [];
  } catch (_) { /* shown as none */ }
  if (st.open !== key) return;
  const when = (s) => formatDate(new Date(s * 1000), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
  const plane = r.type === 'aircraft';
  // An aircraft's records are its flights (a silence of FLIGHT_S between), the
  // latest shown first; each cleaned for drawing (track-model.clean), never stored.
  const list = plane && recs.length ? flights(recs) : [recs];
  const pick = q('ov-flight');
  pick.hidden = list.length < 2;
  pick.innerHTML = list.map((f, n) => `<option value="${n}">${esc(t('traffic.flight', {
    n: n + 1, total: list.length, first: when(f[0].t), last: when(f[f.length - 1].t) }))}</option>`).reverse().join('');
  pick.value = String(list.length - 1);
  pick.onchange = () => showFlight(r, key, plane ? clean(list[Number(pick.value)]) : list[0], when);
  showFlight(r, key, plane ? clean(list[list.length - 1]) : list[0], when);
}

// The second line: the licence behind the callsign, or that it cannot be had.
async function showWho(r, key) {
  const line = q('ov-who');
  line.hidden = r.type === 'aircraft';
  line.textContent = '';
  if (line.hidden) return;
  const w = await who(r.call || key.split('.').pop());
  if (st.open !== key) return;
  line.innerHTML = w ? `<b>${esc(w.name)}</b>${w.rest.map((x) => `<span>${esc(x)}</span>`).join('')}` : esc(t('traffic.who.none'));
}

function showFlight(r, key, recs, when) {
  q('ov-meta').textContent = recs.length
    ? t('traffic.records', { n: recs.length, first: when(recs[0].t), last: when(recs[recs.length - 1].t) })
    : t('traffic.records.none');
  const plane = r.type === 'aircraft';
  q('overlay').classList.toggle('tr-no-vs', !plane);      // vertical speed is an aircraft's alone
  const station = place.lat == null ? null : { lat: place.lat, lon: place.lon };
  const pts = prepare(recs, station, metric() ? 'km' : 'mi');
  const vs = (p) => (!plane || p.vs == null ? '—' : `${p.vs > 0 ? '+' : ''}${p.vs}`);
  // The table shows what was heard (raw_alt), the scope the cleaned path; newest first.
  // How each record was heard, in its source's colour; its digipeaters in the tip.
  const via = (x) => { const s = SOURCES[x.via]; return s ? `<td class="tr-rec-via" style="--src:${s.color}" title="${esc((x.path || []).join(' '))}">${esc(t(s.key))}</td>` : '<td>—</td>'; };
  q('ov-rows').innerHTML = pts.map((x) => `<tr data-i="${x.i}"><td>${esc(when(x.t))}</td>${via(x)}<td class="tr-num">${altHtml({ ...x, type: r.type }, x.raw_alt === undefined ? x.alt_ft : x.raw_alt)}</td>`
    + `<td class="tr-num tr-vs">${esc(vs(x))}</td>`
    + `<td class="tr-num">${esc(speed(x.speed_kt))}</td><td class="tr-num">${esc(x.course == null ? '—' : `${Math.round(x.course)}°`)}</td>`
    + `<td>${esc(x.lat != null && x.lon != null ? latLonToGrid(x.lat, x.lon, 6) : '—')}</td>`
    + `<td class="tr-num">${esc(dist(km(x.lat, x.lon)))}</td><td class="tr-num">${esc(x.lat == null ? '—' : x.lat.toFixed(4))}</td>`
    + `<td class="tr-num">${esc(x.lon == null ? '—' : x.lon.toFixed(4))}</td><td>${esc(x.comment || '')}</td></tr>`).reverse().join('');
  if (plane && pts.some((p) => p.x != null)) {
    st.track.show(pts, { station, unit: metric() ? 'km' : 'mi', call: r.call || key, live: !!r.live, alt, speed, when: (s) => when(s), age });
  } else {
    st.track.none();
  }
}

function closeRecords() {
  st.open = null;
  st.track.hide();
  q('overlay').hidden = true;
}

export async function mount(el, { detached = false, capabilities = [] } = {}) {
  st.el = el;
  if (detached && capabilities.includes('incident_log')) {
    const main = document.createElement('div'), side = document.createElement('aside');
    main.className = 'panel-main';
    side.className = 'panel-side tr-watch';
    main.append(...el.childNodes);
    el.classList.add('with-side', 'tr-wall');
    el.append(main, side);
    import('/plugins/eoc/watch.js').then(m => m.mount(side)).catch(() => { side.textContent = t('eoc.failed'); });
  }
  st.track = new Track(q('overlay'));
  document.addEventListener('oasis:units', (e) => { place.units = e.detail; st.list.later(); });
  st.workspace = await workspace({ head: el.querySelector('.panel-hdr'), body: q('list'), box: q('map'),
    bar: q('field'), wall: detached, records: detached ? null : openRecords,
    onView(local, mapping) { st.mapping = mapping; sideView(); } });
  Object.assign(st, { store: st.workspace.store, list: st.workspace.list });
  if (detached) return;
  if (capabilities.includes('incident_log')) {
    const slot = document.createElement('section');
    q('list').parentElement.append(slot);
    import('/plugins/eoc/journal.js').then(m => m.mount(slot)).catch(() => { slot.textContent = t('eoc.failed'); });
  }
  q('ov-close').addEventListener('click', closeRecords);
  el.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') closeRecords(); });
}

// The side column (layout.json "side"): the scope, drawn from what the list shows,
// and under it the tracked stations. The map already shows where the stations
// are, so with it open the scope is hidden and TRACKED has the whole column.
function sideView() {
  st.side?.classList.toggle('tr-mapped', st.mapping);
}

export function overlay(side) {
  st.side = side;
  st.workspace.side(side);
  sideView();
}

export function show() {
  if (!st.tick) st.tick = setInterval(() => st.list?.render(), TICK_MS);
  st.list?.render();
}

export function hide() {
  clearInterval(st.tick);
  st.tick = null;
}
