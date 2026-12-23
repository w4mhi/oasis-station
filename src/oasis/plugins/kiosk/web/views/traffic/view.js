// TRAFFIC in the display area (the maintainer, 2026-10-25): one header, two views. The
// list (APRS's tap): the old kiosk's, newest first, scrolling, in the TRAFFIC panel's
// columns and words. The map (ADS-B's tap): TRAFFIC's map page in kiosk mode, loaded on
// open and emptied on close (WebGL is the Pi's heaviest page), its filters this header's
// by message. The title line: LIVE and the count; then the age window, the RF/IS/ADS-B
// chips, the emergency chip and a pill per hazard, a glyph and its count each. Every open
// starts from RF and ADS-B, no IS. The store opens on the first show and stays; nothing
// is drawn while hidden.
import { t } from '/js/texts.js';
import { ICONS } from '/layout/icons.js';
import { traffic } from '/plugins/traffic/bus.js';
import { EMERGENCY_S, createStore } from '/plugins/traffic/list/store.js';
import { HAZARD_TEXT, SOURCES, altHtml, callHtml, commentOf, distText, esc, gridOf, kindOf, loadPlace, speedHtml, symbolHtml }
  from '/plugins/traffic/list/format.js';
import { contained, hazardKeyOf, isCleared } from '/plugins/traffic/list/list-model.js';
import { hazardIcon } from '/plugins/traffic/list/hazard-icons.js';
import { counts, heard, nextWindow, toggleSource } from './model.js';

export const id = 'traffic';

const MAX = 300;                       // rows drawn; the count says how many are listed
const EVERY_MS = 1000;                 // a busy bus repaints at most this often
const BADGE_CLASS = { live: 'up', reconnecting: 'warn', offline: 'down' };
const LINK = { live: 'kiosk.live', reconnecting: 'kiosk.reconnecting', offline: 'kiosk.offline' };
const WIN = { 1440: 'kiosk.win.24h', 15: 'kiosk.win.15m', 30: 'kiosk.win.30m', 60: 'kiosk.win.60m', 0: 'kiosk.win.all' };
const CHIP = { rf: 'kiosk.rf', is: 'kiosk.is', adsb: 'kiosk.adsb' };
const COLS = ['traffic.col.call', 'traffic.col.type', 'traffic.col.age', 'traffic.col.speed', 'traffic.col.alt',
  'traffic.col.dist', 'traffic.col.grid', 'traffic.col.comment'];

let box;
let store = null;
let on = false;
let hazards = [];
let only = null;                       // 'emergency' or a hazard's key: it owns the list
let mode = 'list';
let link = null;                       // the bus's state, the last said
const st = { win: 1440, sources: [] };
const $ = (sel) => box.querySelector(sel);
const ALL_MIN = 72 * 60;               // the map's All: what the recorder keeps

function ago(s) {
  if (s < 60) return t('kiosk.ago.s', { n: Math.max(0, Math.round(s)) });
  return s < 3600 ? t('kiosk.ago.m', { n: Math.floor(s / 60) }) : t('kiosk.ago.h', { n: Math.floor(s / 3600) });
}

// The course as an arrow and its compass point; its degrees left out for COMMENT's room.
const speedCell = (r) => speedHtml(r).replace(/\s*\d+&deg;/, '');

export function mount(body, head) {
  box = body;
  head.innerHTML = `${ICONS.rf}<span class="n">${esc(t('kiosk.traffic.title'))}</span>`
    + '<span class="tr-badge con-dot con-badge" id="kt-live"></span><span class="panel-meta" id="kt-n"></span>';
  body.classList.add('k-tv');
  body.innerHTML = '<div class="k-head"><span class="tr-age"><button type="button" id="kt-win"></button></span>'
    + '<span class="src-pills k-srcs">' + Object.keys(CHIP).map((k) => `<button type="button" class="src-pill" data-src="${k}"`
      + ` style="--src:${SOURCES[k].color}" aria-pressed="false"></button>`).join('')
    + '</span><span class="k-alerts"><button type="button" class="tr-emerg" id="kt-emerg" aria-pressed="false"></button>'
    + '<span class="src-pills" id="kt-hazards"></span></span></div>'
    + `<div class="k-row k-cols">${COLS.map((k) => `<span>${esc(t(k))}</span>`).join('')}</div>`
    + '<div class="k-rows" id="kt-rows"></div><iframe class="k-map" id="kt-map" hidden></iframe>';
  // TRAFFIC's own sheet: its badge, pills, age box, symbols.
  document.head.append(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: '/plugins/traffic/list/list.css' }));
  $('#kt-win').addEventListener('click', () => { st.win = nextWindow(st.win); sync(); paint(); });
  $('.k-srcs').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-src]');
    if (!b) return;
    st.sources = toggleSource(st.sources, b.dataset.src);
    sync();
    paint();
  });
  $('.k-alerts').addEventListener('click', (ev) => {
    const b = ev.target.closest('#kt-emerg, [data-hazard]');
    if (!b || b.disabled) return;
    const want = b.id === 'kt-emerg' ? 'emergency' : b.dataset.hazard;
    only = only === want ? null : want;
    sync();
    paint();
  });
  // The map asks for the filters once it can take them (map.js KIOSK).
  window.addEventListener('message', (ev) => {
    if (ev.origin === location.origin && ev.data?.type === 'traffic.map.ready' && ev.source === $('#kt-map').contentWindow) sync();
  });
  setInterval(() => { if (on) paint(); }, 5000);                   // the ages
}

/** opts.mode: 'list' (APRS) or 'map' (ADS-B); opts.is: the APRS card shows APRS-IS (no RF device), so does the list. */
export async function show(opts = {}) {
  on = true;
  mode = opts.mode === 'map' ? 'map' : 'list';
  Object.assign(st, { win: 1440, sources: [opts.is ? 'is' : 'rf', 'adsb'] });
  only = null;
  $('.k-cols').hidden = mode === 'map';
  $('#kt-rows').hidden = mode === 'map';
  $('#kt-map').hidden = mode !== 'map';
  $('#kt-map').src = mode === 'map' ? '/plugins/traffic/map/?kiosk' : 'about:blank';
  if (!store) await start();
  badge();
  paint();
}

// LIVE in the title line; the area wears the bus's state.
function badge() {
  if (!link || !on) return;
  const b = box.parentElement.querySelector('#kt-live');
  b.className = `tr-badge con-dot con-badge ${BADGE_CLASS[link] || 'warn'}`;
  b.textContent = t(LINK[link] || LINK.reconnecting);
  const area = box.parentElement;
  ['up', 'warn', 'down'].forEach((c) => area.classList.remove(c));
  area.classList.add(BADGE_CLASS[link] || 'warn');
}

export function hide() {
  on = false;
  $('#kt-map').src = 'about:blank';
}

// The header's filters to the map, in its list's words (list.js set).
function sync() {
  if (mode !== 'map') return;
  $('#kt-map').contentWindow?.postMessage({ type: 'traffic.filter', via: st.sources, ageMin: st.win || ALL_MIN,
    emerg: only === 'emergency', hazard: only && only !== 'emergency' ? only : null }, location.origin);
}

async function start() {
  try {
    await loadPlace();
  } catch (_) {
    $('#kt-rows').textContent = t('kiosk.traffic.none');
    return;
  }
  store = createStore(traffic);
  store.onStatus((s) => { link = s; badge(); });
  let pending = false;
  store.onChange(() => {
    if (pending || !on) return;
    pending = true;
    setTimeout(() => { pending = false; paint(); }, EVERY_MS);     // a burst paints once
  });
  fetch('/api/traffic/hazards', { cache: 'no-store' }).then((r) => r.json())
    .then((d) => { hazards = d.hazards || []; }, () => { hazards = []; }).then(() => paint());
  store.history(72 * 60);                                         // All: the recorder keeps 72 h
}

function paint() {
  if (!store || !on) return;
  const now = Date.now() / 1000;
  const windowS = st.win * 60;
  // The TRAFFIC panel's rows: no incident over (100 % contained), no hazard an operator cleared.
  const cleared = store.cleared();
  const rows = new Map([...store.rows].filter(([, r]) => !contained(r) && !isCleared(r, cleared)));
  const c = counts(rows, now, windowS);                            // the chips: before they narrow
  // The emergency chip and the hazards heard, any age (an incident stands until it is over).
  const all = heard(rows, now, Infinity, 0);
  const emergency = all.filter((r) => kindOf(r) === 'safety' && now - r.heard_at <= EMERGENCY_S);
  const byHazard = {};
  all.forEach((r) => { const k = hazardKeyOf(r, hazards); if (k) (byHazard[k] ||= []).push(r); });
  if (only === 'emergency' && !emergency.length) only = null;
  if (only && only !== 'emergency' && !byHazard[only]) only = null;
  paintAlerts(emergency.length, byHazard);
  const list = only === 'emergency' ? emergency : only ? byHazard[only] : heard(rows, now, Infinity, windowS, st.sources);
  box.parentElement.querySelector('#kt-n').textContent = t('kiosk.traffic.count', { n: list.length });
  $('#kt-win').textContent = t(WIN[st.win]);
  box.querySelectorAll('[data-src]').forEach((b) => {
    const k = b.dataset.src;
    b.textContent = t(CHIP[k], { n: c[k] });
    b.classList.toggle('active', st.sources.includes(k));
    b.setAttribute('aria-pressed', String(st.sources.includes(k)));
  });
  if (mode === 'list') $('#kt-rows').innerHTML = list.slice(0, MAX).map((r) => `<div class="k-row${now - r.heard_at < 60 ? ' fresh' : ''}">`
    + `<span class="k-call">${callHtml(r)}</span><span class="k-sym">${symbolHtml(r)}</span>`
    + `<span class="k-ago">${esc(ago(now - r.heard_at))}</span><span class="k-spd">${r.speed_kt > 0 ? speedCell(r) : ''}</span>`
    + `<span class="k-alt">${typeof r.alt_ft === 'number' ? altHtml(r, r.alt_ft) : ''}</span>`
    + `<span class="k-dist">${esc(distText(r))}</span><span class="k-grid">${esc(gridOf(r))}</span>`
    + `<span class="k-det">${esc(commentOf(r))}</span></div>`).join('');
}

// A glyph and its count each; the words are the chip's label.
function paintAlerts(n, byHazard) {
  const b = $('#kt-emerg');
  b.innerHTML = `&#9888; ${n}`;
  b.setAttribute('aria-label', n ? t('traffic.emerg.count', { n }) : t('traffic.emerg.none'));
  b.classList.toggle('has', n > 0);
  b.classList.toggle('active', only === 'emergency');
  b.setAttribute('aria-pressed', String(only === 'emergency'));
  b.disabled = !n;
  $('#kt-hazards').innerHTML = hazards.filter((h) => byHazard[h.key]).map((h) => {
    const label = HAZARD_TEXT[h.key] ? t(HAZARD_TEXT[h.key]) : h.label || h.key;
    return `<button type="button" class="src-pill${only === h.key ? ' active' : ''}" data-hazard="${esc(h.key)}" aria-pressed="${only === h.key}"`
      + ` aria-label="${esc(`${byHazard[h.key].length} ${label}`)}" style="--src:${esc(h.color || 'var(--red)')}">`
      + `${hazardIcon(h.key)} ${byHazard[h.key].length}</button>`;
  }).join('');
}
