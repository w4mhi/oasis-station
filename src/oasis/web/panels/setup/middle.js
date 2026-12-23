// SETUP's middle card: the station's own settings by default; a feature (its
// summary, what it needs and its real settings), the networks in range, the
// approved devices or the factory reset when chosen, under STATION › its name, with BACK.

import { mountSettings } from '/js/feature-settings.js';
import { t } from '/js/texts.js';
import { word } from './list.js';
import * as updates from './updates.js';

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const mounted = new Map();          // feature id -> its settings element, mounted once and kept alive

function head(title, extra = '') {
  return `<div class="con-card-h"><button type="button" class="su-crumb" data-go="station">${esc(t('setup.cell.station'))}</button>`
    + `<span class="su-dim su-gt">›</span><b>${esc(title)}</b>${extra}<span class="su-sp"></span>`
    + `<button type="button" class="sbtn nav" data-go="station">${esc(t('setup.back'))}</button></div>`;
}

function settingsOf(f) {
  if (!mounted.has(f.id)) {
    const body = document.createElement('div');
    body.className = 'su-settings';
    mounted.set(f.id, body);
    mountSettings(f, body);
  }
  return mounted.get(f.id);
}

function feature(st, top) {
  const f = st.rows.find((r) => r.id === st.view.id);
  if (!f) return false;
  const w = word(f, st);
  const why = [...st.plan.install, ...st.plan.remove].find((i) => i.id === f.id)?.why;
  const chips = (names) => names.map((n) => `<span class="su-chip">${esc(n)}</span>`).join('');
  const meta = [
    f.caution && [t('setup.row.caution'), `<span class="su-warn">${esc(f.caution)}</span>`],
    (f.needs || []).length && [t('setup.row.needs'), chips(f.needs)],
    f.installed && (f.used_by || []).length && [t('setup.row.used_by'), chips(f.used_by)],
    !f.available && f.unavailable_reason && [t('setup.row.why'), esc(f.unavailable_reason)],
    w.blocked.length && !f.installed && [t('setup.row.why'), esc(t('setup.row.not_with', { names: w.blocked.join(', ') }))],
    f.installed && (f.missing || []).length && [t('setup.row.todo'), esc(f.missing.join(', '))],
    why && [t('setup.row.queued'), esc(why)],
  ].filter(Boolean).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join('');
  const box = `<span class="su-tagbox" data-state="${w.state}">${esc(w.state === 'available' ? t('setup.state.not_installed') : w.text)}</span>`;
  const after = f.setup ? '<div data-slot></div>'
    : `<p class="su-help su-pad">${esc(t(f.installed ? 'setup.feature.nothing_to_set' : 'setup.feature.after_install'))}</p>`;
  top.innerHTML = head(f.title, box) + `<div class="su-scroll"><p class="su-sum">${esc(f.summary)}</p>`
    + `${meta ? `<dl class="su-meta">${meta}</dl>` : ''}${updates.card(f, st)}${after}</div>`;
  updates.fit(top);
  const slot = top.querySelector('[data-slot]');
  if (slot) slot.replaceWith(settingsOf(f));
  return true;
}

/** parts: { station, wifi, reset, devices } each with draw(el) for their own view. */
export function render(st, el, parts) {
  const top = el.querySelector('#su-top');
  const v = st.view;
  if (v.kind === 'feature' && (feature(st, top) || !st.rows.length)) return;    // ?open= before the list is read: wait for it
  if (v.kind === 'networks') { top.innerHTML = head(t('setup.wifi.range')) + '<div class="su-scroll" id="su-nets"></div>'; parts.wifi.drawRange(); return; }
  if (v.kind === 'devices') { top.innerHTML = head(t('access.devices.title')) + '<div class="su-scroll" id="su-devices"></div>'; parts.devices.draw(); return; }
  if (v.kind === 'reset') { top.innerHTML = head(t('setup.reset.title')) + '<div class="su-scroll" id="su-reset"></div>'; parts.reset.draw(); return; }
  st.view = { kind: 'station', id: null };
  parts.station.draw(top);
}

/** A feature's settings are gone with it (removed): mounted again if it comes back. */
export function forget(ids) { ids.forEach((id) => mounted.delete(id)); }
