// SETUP's station card, the middle's default: the station (callsign, grid, its
// position) and its region (country, language, units, the APRS frequency),
// from the station template (/api/station). Only what the operator changed is
// sent, so a grid change alone lets the server recompute the position.

import { gridToLatLon } from '/js/maidenhead.js';
import { t } from '/js/texts.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const ORDER = ['callsign', 'grid', 'latitude', 'longitude', 'country', 'language', 'units', 'aprs_frequency', 'map_zoom'];
const ROW_STARTS = new Set(['country', 'aprs_frequency']);     // the form's rows: station, region, radio and map
const ELSEWHERE = new Set(['voice']);     // Speech's, in its settings
const HINTS = { grid: 'setup.station.hint.grid', latitude: 'setup.station.hint.from_grid',
                longitude: 'setup.station.hint.from_grid', country: 'setup.station.hint.country',
                language: 'setup.station.hint.language' };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const $ = (id) => document.getElementById(id);

let fields = {};
let values = {};
let msg = { text: '', cls: '' };
const edited = new Set();
const draft = {};                // what was typed, kept across redraws until saved

const name = (key) => ((fields[key] || {}).choice_names || {})[values[key]] || values[key];

function status(text, cls = '') {
  msg = { text, cls };
  const el = $('su-st-msg');
  if (el) { el.textContent = text; el.className = `su-msg ${cls}`; }
}

function fieldHtml(key, spec, value) {
  const id = `su-st-${key}`;
  const hint = HINTS[key] ? ` title="${esc(t(HINTS[key]))}"` : '';
  let control;
  if (spec.choices) {
    // The value is the code or a listed number; a stored value the list no longer has stays shown.
    const choices = value == null || spec.choices.includes(value) ? spec.choices : [value, ...spec.choices];
    control = `<select id="${id}" data-key="${key}">${choices.map((c) => `<option value="${esc(c)}"${String(c) === String(value) ? ' selected' : ''}>`
      + `${esc((spec.choice_names || {})[c] || c)}</option>`).join('')}</select>`;
  } else {
    const type = spec.type === 'number' ? ' type="number" step="any"' : ' type="text"';
    const caps = key === 'callsign' ? ' autocapitalize="characters" autocorrect="off" spellcheck="false"' : '';
    control = `<input id="${id}" data-key="${key}"${type}${caps} value="${esc(value ?? '')}">`;
  }
  return `<label class="su-fld${ROW_STARTS.has(key) ? ' su-row' : ''}${edited.has(key) ? ' changed' : ''}" for="${id}"${hint}><span>${esc(spec.label)}</span>${control}</label>`;
}

/** The bar's two cells: the station and its region. */
export function cells() {
  return {
    station: [values.callsign || t('setup.station.no_callsign'), values.grid].filter(Boolean).join(' · '),
    region: [name('country'), name('language'), name('units')].filter(Boolean).join(' · '),
  };
}

export async function load() {
  const r = await fetch('/api/station', { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) { status(d.error || `HTTP ${r.status}`, 'err'); return; }
  fields = d.fields;
  values = d.values;
  edited.clear();
  Object.keys(draft).forEach((k) => delete draft[k]);
}

export function draw(top) {
  // A field the list does not name yet comes last, never vanishes.
  const keys = [...ORDER, ...Object.keys(fields).filter((k) => !ORDER.includes(k) && !ELSEWHERE.has(k))].filter((k) => fields[k]);
  top.innerHTML = `<div class="con-card-h"><b>${esc(t('setup.cell.station'))}</b><span class="su-dim">${esc(t('setup.station.scope'))}</span>`
    + `<span class="su-sp"></span><span class="su-msg ${msg.cls}" id="su-st-msg">${esc(msg.text)}</span>`
    + `<button type="button" class="sbtn ok" id="su-st-save">${esc(t('setup.station.save'))}</button></div>`
    + `<div class="su-scroll"><form class="su-form" id="su-st-form" autocomplete="off">`
    + `${keys.map((k) => fieldHtml(k, fields[k], k in draft ? draft[k] : values[k])).join('')}</form>`
    + `<p class="su-help su-pad">${esc(t('setup.station.foot'))}</p></div>`;
}

// Uppercase as typed without moving the caret (reassigning .value moves it).
function forceUpper(el) {
  const up = el.value.toUpperCase();
  if (up === el.value) return;
  const a = el.selectionStart;
  const b = el.selectionEnd;
  el.value = up;
  el.setSelectionRange(a, b);
}

// The position follows the grid unless the operator typed one; the server applies the same rule on save.
function previewPosition() {
  if (edited.has('latitude') || edited.has('longitude')) return;
  const ll = gridToLatLon($('su-st-grid').value);
  if (!ll) return;
  draft.latitude = $('su-st-latitude').value = ll[0].toFixed(4);
  draft.longitude = $('su-st-longitude').value = ll[1].toFixed(4);
}

// onSaved(jobs): a new country installs its pack (and removes the old one's).
async function save(onSaved) {
  const changes = {};
  edited.forEach((key) => {
    let v = String(draft[key] ?? '').trim();
    if (fields[key].type === 'number') v = v === '' ? null : Number(v);
    changes[key] = v;
  });
  if (!Object.keys(changes).length) { status(t('setup.station.nothing_changed')); return; }
  const r = await fetch('/api/station', { method: 'PUT', headers: HEADERS, body: JSON.stringify(changes) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) { status(d.error || `HTTP ${r.status}`, 'err'); return; }
  // A new language is the whole dashboard's: reload it in that language.
  if ('language' in changes) { location.reload(); return; }
  await load();
  status(t('setup.station.saved'), 'ok');
  onSaved(d.jobs || []);
}

export function wire(el, onSaved) {
  el.addEventListener('click', (ev) => { if (ev.target.closest('#su-st-save')) save(onSaved); });
  el.addEventListener('input', (ev) => {
    const key = ev.target.closest('#su-st-form') && ev.target.dataset.key;
    if (!key) return;
    edited.add(key);
    ev.target.closest('.su-fld').classList.add('changed');
    if (key === 'callsign') forceUpper(ev.target);
    draft[key] = ev.target.value;
    status(t('setup.station.not_saved'));
    if (key === 'grid') previewPosition();
  });
}
