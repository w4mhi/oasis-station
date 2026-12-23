// The battery on System Health (decided 2026-10-19): what oasis-safety's
// retained safety.battery says (battery-model.js decides), drawn on the tile
// layout/safety.js paints, and the drawer it brings while a battery feature is
// installed. System Health has no drawer of its own.

import { subscribe } from '/js/events.js';
import { ask } from '/js/panel-ask.js';
import { t } from '/js/texts.js';
import { getJson } from './api.js';
import * as clock from './battery-clock.js';
import * as bm from './battery-model.js';
import { blip } from './leds.js';

const bt = { view: null, heardAt: null, units: null, html: null, status: null, left: null };

/** What the tile shows of the battery (battery-model.face). */
export const face = () => bm.face(bt.view);

/** safety.status and the countdown's seconds, as the tile has them: the drawer follows. */
export function sync(status, left) {
  bt.status = status;
  bt.left = left;
  drawer();
}

/** Only the moving words (the countdown each second). */
export function tick(status, left) {
  bt.status = status;
  bt.left = left;
  live();
}

export function paintMark(mark, m) {
  mark.replaceChildren();
  if (m.lamps) {
    const leds = document.createElement('span');
    leds.className = 'pips';                     // dots, as HW ASSIGN's: a state each, never a gauge
    leds.setAttribute('aria-hidden', 'true');
    m.lamps.forEach((c) => { const i = document.createElement('i'); i.className = c; leds.append(i); });
    mark.append(leds);
  }
  const k = document.createElement('span');
  k.className = `mark-k${m.amber ? ' sf-amber' : ''}`;
  k.textContent = t(m.key, m.time ? { ...m.vars, time: t(m.time.key, m.time.vars) } : m.vars);
  mark.append(k);
}

// The drawer: System Health has none of its own; the battery brings one while it is installed.
function drawer() {
  const card = document.getElementById('warn-card');
  if (!card) return;
  let more = card.querySelector('.tile-more');
  if (!bm.shown(bt.view)) {
    if (more) more.remove();
    bt.html = null;
    ['role', 'tabindex', 'aria-expanded', 'title'].forEach((a) => card.removeAttribute(a));
    return;
  }
  if (!more) {
    more = document.createElement('div');
    more.className = 'tile-more';
    card.append(more);
    card.setAttribute('role', 'button');
    card.tabIndex = 0;
    card.setAttribute('aria-expanded', 'false');
    card.title = t('layout.battery.tip');
  }
  const v = bt.view;
  const d = bt.status || {};
  const b = v.battery || null;
  const cell = (label, value, cls = '') => `<div class="gps-cell"><span class="gps-lbl">${esc(t(label))}</span>`
    + `<span class="gps-val ${cls}">${esc(value ?? '—')}</span></div>`;
  const status = (label, value, cls = '') => `<div class="card-status ${cls}"><span class="pwr-lbl">${esc(t(label))}</span>`
    + `<span class="pwr-val">${esc(value)}</span></div>`;
  const parts = [`<div class="sf-bat-title">${esc(t('layout.battery.title'))}</div>`];
  if (v.state === 'unset') {
    parts.push(status('layout.battery.setup', t('layout.battery.setup_what'), 'warn'));
  } else {
    const volts = v.volts != null ? t('safety.value.volts', { value: v.volts.toFixed(2) }) : null;
    parts.push(`<div class="gps-card-grid">${cell('layout.battery.volts_lbl', volts, bm.voltsClass(v))}`
      + `${cell('layout.battery.temp', bm.temp(v.temp_c, bt.units))}`
      + `${cell('layout.battery.signal', v.rssi != null ? t('layout.battery.dbm', { n: v.rssi }) : null)}`
      + `${cell('layout.battery.kind', b ? b.name : null)}`
      + `${cell('layout.battery.low_lbl', b ? t('safety.value.volts', { value: b.low.toFixed(1) }) : null)}`
      + `${cell('layout.battery.critical_lbl', b ? t('safety.value.volts', { value: b.critical.toFixed(1) }) : null)}</div>`);
    const counting = d.mode === 'armed' && d.reason === 'battery';
    parts.push(`<div class="card-status ${counting || v.state === 'critical' ? 'hot' : v.state === 'low' ? 'warn' : 'ok'}">`
      + `<span class="pwr-lbl">${esc(t('layout.battery.safety'))}</span><span class="pwr-val" data-live="safety"></span></div>`);
    parts.push(clock.rows(v, esc));                   // read only: set in Setup (the Victron's section)
    parts.push(`<div class="card-status"><span class="pwr-lbl">${esc(t('layout.battery.sensor'))}</span>`
      + `<span class="pwr-val">${esc(v.model || t('layout.battery.sensor_unknown'))}<span data-live="ago"></span></span></div>`);
  }
  parts.push(`<div class="sf-bat-btns"><button type="button" class="sbtn nav" data-bat-settings>${esc(t('layout.battery.settings'))}</button></div>`);
  // Rebuilt only when what it shows changed: the seconds are written in place, never under a finger.
  const html = parts.join('');
  if (html !== bt.html) { more.innerHTML = html; bt.html = html; }
  live();
}

// The drawer's moving words: the countdown, and when the sensor was last heard.
function live() {
  const more = document.querySelector('#warn-card .tile-more');
  if (!more || !bm.shown(bt.view)) return;
  const d = bt.status || {};
  const b = bt.view.battery;
  const safetyEl = more.querySelector('[data-live="safety"]');
  if (safetyEl) {
    safetyEl.textContent = d.mode === 'armed' && d.reason === 'battery'
      ? t('layout.battery.counting', { n: bt.left ?? d.seconds_left ?? 0 })
      : b ? t('layout.battery.rule', { critical: b.critical.toFixed(1), floor: b.floor.toFixed(1) }) : '—';
  }
  const agoEl = more.querySelector('[data-live="ago"]');
  const heard = bt.heardAt != null ? bm.ago((Date.now() - bt.heardAt) / 1000) : null;
  if (agoEl) agoEl.textContent = heard ? ` · ${t(heard.key, heard.vars)}` : '';
}

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/** Listens to safety.battery; repaint() redraws the tile when it changes. */
export function start(repaint) {
  getJson('/api/station').then((d) => { bt.units = d.values.units; repaint(); }).catch(() => {});
  document.addEventListener('oasis:units', (ev) => { bt.units = ev.detail; repaint(); });
  subscribe('safety.battery', (env) => {
    const v = env.data || {};
    if (v.heard != null && (!bt.view || v.heard !== bt.view.heard)) bt.heardAt = Date.now();
    bt.view = v;
    repaint();
    if (v.heard != null) blip(document.getElementById('warn-card'));
  });
  // "n s ago" moves while the drawer is open; the rest waits for the bus.
  setInterval(() => {
    const card = document.getElementById('warn-card');
    if (card && card.getAttribute('aria-expanded') === 'true') live();
  }, 1000);
  document.getElementById('warn-card')?.addEventListener('click', (ev) => {
    if (!ev.target.closest('[data-bat-settings]')) return;
    ev.stopPropagation();
    if (bt.view && bt.view.feature) ask('setup', { open: bt.view.feature });
  });
}
