// SYSLOG: what happened to the station, as it happens. History comes from
// /api/events (state.db, written by oasis-state); live events from the page's
// one stream (/js/events.js). A row is an event oasis-state LOGGED (each
// envelope says so); anything else is live state, and hardware.devices among
// it names the devices. The words are /js/event-words.js's (DIAG reads them too).
// The column at the right is DIAG's reading of what the chosen event is about
// (side.js), from DIAG's own reader of /api/diag: no second poller.

import { subscribe, onStatus } from '/js/events.js';
import { eventWords } from '/js/event-words.js';
import { linkBox } from '/js/link-box.js';
import { ask, asked } from '/js/panel-ask.js';
import * as unseen from '/js/unseen.js';
import { formatDate, t } from '/js/texts.js';
import * as feed from '/panels/diag/feed.js';
import { name } from '/panels/diag/reading.js';
import { about, concerns, only } from './about.js';
import * as side from './side.js';

const MAX_ROWS = 500;
const FAMILY_COLOR = { hardware: 'var(--blue)', state: 'var(--accent)', service: 'var(--green)', safety: 'var(--red)',
  access: 'var(--blue)' };
const PLUGIN_COLOR = 'var(--blue)';
// A plugin's topics start with its id: its filter reads the plugin's title.
// Core's own families are named here (2.278.8: station access's read ACCESS.TITLE, a plugin's fallback).
const FAMILY_TEXT = { hardware: 'syslog.family.hardware', state: 'syslog.family.state', service: 'syslog.family.service',
  safety: 'syslog.family.safety', access: 'syslog.family.access' };
const familyName = (f) => t(FAMILY_TEXT[f] || `${f}.title`);
const familyColor = (f) => FAMILY_COLOR[f] || PLUGIN_COLOR;
// How much an event matters, decided by oasis-state by consequence. History
// from before levels existed reads as info.
const LEVELS = ['error', 'warning', 'info'];
const LEVEL_TEXT = { info: 'syslog.level.info', warning: 'syslog.level.warning', error: 'syslog.level.error' };
const LEVEL_COLOR = { info: 'var(--accent)', warning: 'var(--amber)', error: 'var(--red)' };   // info green (2026-10-09)
const levelOf = (env) => (LEVEL_TEXT[env.level] ? env.level : 'info');
// choice: null (the station), {k, about, key} (an event and the row shown for it), {key} (a row from the station's list).
const st = { el: null, rows: [], seen: new Set(), devices: new Map(), families: new Set(), levels: new Set(),
  diag: [], read: null, choice: null, onlyKey: null, shown: false };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const q = (id) => st.el.querySelector(`#sl-${id}`);
const familyOf = (topic) => topic.split('.', 1)[0];
const key = (env) => `${env.at}|${env.topic}|${JSON.stringify(env.data)}`;
const stamp = (when, opts) => formatDate(when, { hour12: false, ...opts });

// The ONLY filter: the row's own events and its device's (the row as last read).
function onlyFilter() {
  if (!st.onlyKey) return null;
  const r = st.diag.find((x) => x.key === st.onlyKey);
  return r ? only(r) : { key: st.onlyKey, id: st.onlyKey.replace(/^keep:/, ''), device: null };
}

function rowHtml(env) {
  const when = new Date(env.at);
  // The date on every row: a list that spans days is read by when, not only what time.
  const local = stamp(when, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' });
  const fam = familyOf(env.topic);
  const level = levelOf(env);
  const k = key(env);
  return `<tr class="sl-${level}${st.choice && st.choice.k === k ? ' sl-sel' : ''}" data-k="${esc(k)}"><td title="${esc(env.at)}">${esc(local)}</td>`
    + `<td class="sl-level" style="color:${LEVEL_COLOR[level]}">${esc(t(LEVEL_TEXT[level]))}</td>`
    + `<td style="color:${familyColor(fam)}">${esc(env.topic)}</td>`
    + `<td class="sl-dim">${esc(env.source)}</td><td>${esc(eventWords(env, st.devices))}</td></tr>`;
}

function render() {
  const f = onlyFilter();
  const shown = st.rows.filter((e) => (!st.families.size || st.families.has(familyOf(e.topic)))
    && (!st.levels.size || st.levels.has(levelOf(e))) && (!f || concerns(e, f)));
  q('tbody').innerHTML = shown.length ? shown.map(rowHtml).join('')
    : `<tr><td colspan="5" class="sl-empty">${esc(t('syslog.empty'))}</td></tr>`;
  q('count').textContent = String(shown.length);
  const r = f && st.diag.find((x) => x.key === f.key);
  q('only').textContent = f ? t('syslog.only', { name: r ? name(r) : f.id }) : '';
  const oldest = shown[shown.length - 1];
  q('since').innerHTML = oldest ? `${esc(stamp(new Date(oldest.at), { month: 'short', day: 'numeric' }))} <small>${
    esc(stamp(new Date(oldest.at), { hour: '2-digit', minute: '2-digit' }))}</small>` : '&mdash;';
  renderFilters();
  renderSide();
}

// Additive, none pressed means everything, the count on each. A row must pass both.
function renderFilters() {
  const byLevel = {};
  const byFamily = {};
  st.rows.forEach((e) => {
    const l = levelOf(e);
    const fam = familyOf(e.topic);
    byLevel[l] = (byLevel[l] || 0) + 1;
    byFamily[fam] = (byFamily[fam] || 0) + 1;
  });
  // In the level's own colour, TRAFFIC's source pills: filled while chosen.
  q('levels').innerHTML = LEVELS.filter((l) => byLevel[l]).map((l) => `<button type="button" data-level="${l}"`
    + ` class="src-pill${st.levels.has(l) ? ' active' : ''}" style="--src:${LEVEL_COLOR[l]}"`
    + ` aria-pressed="${st.levels.has(l)}">${esc(t(LEVEL_TEXT[l]))} ${byLevel[l]}</button>`).join('');
  q('pills').innerHTML = Object.keys(byFamily).sort().map((fam) => `<button type="button" data-family="${esc(fam)}"`
    + ` aria-pressed="${st.families.has(fam)}">${esc(familyName(fam))} ${byFamily[fam]}</button>`).join('');
}

function renderSide() {
  const { html, act } = side.render({ choice: st.choice, rows: st.diag, devices: st.devices, only: onlyFilter() });
  q('dx').innerHTML = html;
  q('act').innerHTML = act;
  q('act').hidden = !act;
  q('dx-sub').textContent = t(st.choice ? 'syslog.dx.now' : 'syslog.dx.the_station');
  q('dx-when').textContent = st.read ? stamp(st.read, { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '';
}

// An event chosen: the row it is about, the first of a device's services.
function choose(k) {
  const env = st.rows.find((e) => key(e) === k);
  if (!env || (st.choice && st.choice.k === k)) { st.choice = null; render(); return; }
  const a = about(env, st.diag);
  st.choice = { k, about: a, key: a.kind === 'service' ? a.keys[0] : null };
  render();
}

function add(env, render_ = true) {
  if (env.topic === 'hardware.devices') (env.data || []).forEach((row) => st.devices.set(row.id, row));
  if (!env.logged) return;
  const k = key(env);
  if (st.seen.has(k)) return;
  st.seen.add(k);
  st.rows.unshift(env);
  if (st.rows.length > MAX_ROWS) st.seen.delete(key(st.rows.pop()));
  if (st.shown) unseen.seen();                // read as it comes
  if (render_) render();
}

async function history() {
  try {
    const r = await fetch('/api/events?limit=200', { cache: 'no-store' });
    const d = await r.json();
    if (!d.ok) return;
    // Oldest first, so each lands on top of the one before it.
    d.events.reverse().forEach((e) => add(e, false));
  } catch (_) { /* the live stream still fills the table */ }
}

function toggle(set, value) {
  if (set.has(value)) set.delete(value); else set.add(value);
  render();
}

function act(ev) {
  const b = ev.target.closest('button');
  if (!b) return;
  if ('back' in b.dataset) st.choice = null;
  else if (b.dataset.open) { ask('diag', { key: b.dataset.open }); return; }
  else if ('storage' in b.dataset) { ask('diag', { view: 'station' }); return; }
  else if (b.dataset.only) st.onlyKey = b.dataset.only;
  else if ('all' in b.dataset) st.onlyKey = null;
  render();
}

export async function mount(el) {
  st.el = el;
  linkBox(q('badge'), onStatus);
  subscribe('*', (env) => add(env));
  feed.follow((d) => { st.diag = d.rows || []; st.read = new Date(); renderSide(); });
  await history();
  render();
  q('levels').addEventListener('click', (ev) => { const b = ev.target.closest('[data-level]'); if (b) toggle(st.levels, b.dataset.level); });
  q('pills').addEventListener('click', (ev) => { const b = ev.target.closest('[data-family]'); if (b) toggle(st.families, b.dataset.family); });
  q('tbody').addEventListener('click', (ev) => { const r = ev.target.closest('[data-k]'); if (r) choose(r.dataset.k); });
  // A service from the station's list, or one of a device's services.
  const pick = (ev) => {
    const r = ev.target.closest('[data-key]');
    if (!r) return;
    st.choice = st.choice && st.choice.about ? { ...st.choice, key: r.dataset.key } : { key: r.dataset.key };
    render();
  };
  q('dx').addEventListener('click', pick);
  q('dx').addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(ev); } });
  q('act').addEventListener('click', act);
  document.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Escape' || !st.shown || !st.choice) return;
    st.choice = null;
    render();
  });
  // DIAG's SYSLOG: only that service's events and its device's, the service shown.
  asked('syslog', (what) => {
    st.onlyKey = what.key || null;
    st.choice = what.key ? { key: what.key } : null;
    render();
  });
}

export function show() { st.shown = true; unseen.seen(); }
export function hide() { st.shown = false; }
