// SETUP's DEVICES (station access, step 4): the phones and laptops that asked to
// transmit, and those approved. A request shows the 4-digit code the device
// shows: the master checks they match, then APPROVE or REFUSE. Approvals never
// expire (decided 2026-10-22); DELETE one, or DELETE ALL after a drill. The bar's
// DEVICES cell counts them, and a request arriving (its event) is drawn at once.

import { subscribe } from '/js/events.js';
import { t } from '/js/texts.js';
import { confirmPress } from '/js/two-press.js';

const HEADERS = { 'X-OASIS-Request': '1' };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const $ = (id) => document.getElementById(id);
const st = { requests: [], devices: [], open: false, onChange: null };

const when = (epoch) => (epoch ? new Date(epoch * 1000).toLocaleString([], { dateStyle: 'short', timeStyle: 'short' }) : '—');
const browser = (ua) => (/Firefox/.test(ua) ? 'Firefox' : /Edg\//.test(ua) ? 'Edge' : /Chrome/.test(ua) ? 'Chrome'
  : /Safari/.test(ua) ? 'Safari' : '');

/** Read the list (the master's): false when Setup is locked to this browser. */
export async function load() {
  const r = await fetch('/api/access/requests', { cache: 'no-store' }).catch(() => null);
  const d = r && r.ok ? await r.json().catch(() => null) : null;
  st.open = Boolean(d);
  st.requests = d ? d.requests : [];
  st.devices = d ? d.devices : [];
  cell();
  return st.open;
}

function cell() {
  const v = $('su-c-devices');
  if (!v) return;
  v.textContent = st.open ? String(st.devices.length) : '—';
  const n = st.requests.length;
  const w = $('su-c-devices-wait');
  w.hidden = !n;
  w.textContent = t('access.devices.waiting', { n });
}

function requestRow(r) {
  return `<div class="su-dev su-dev-ask"><span class="su-dev-code">${esc(r.code)}</span>`
    + `<span class="su-dev-name">${esc(r.name)}<small>${esc([r.address, browser(r.browser)].filter(Boolean).join(' · '))}</small></span>`
    + `<span class="su-sp"></span><button type="button" class="sbtn ok" data-dev-approve="${r.id}">${esc(t('access.devices.approve'))}</button>`
    + `<button type="button" class="sbtn cancel" data-dev-refuse="${r.id}">${esc(t('access.devices.refuse'))}</button></div>`;
}

function deviceRow(d) {
  return `<div class="su-dev"><span class="su-dev-name">${esc(d.name)}`
    + `<small>${esc(t('access.devices.seen', { approved: when(d.approved_at), used: when(d.last_used), address: d.address || '—' }))}</small></span>`
    + `<span class="su-sp"></span><button type="button" class="sbtn cancel" data-dev-delete="${d.id}">${esc(t('access.devices.delete'))}</button></div>`;
}

export function draw() {
  const el = $('su-devices');
  if (!el) return;
  el.innerHTML = `<p class="su-sum">${esc(t('access.devices.note'))}</p>`
    + `<div class="su-dev-h">${esc(t('access.devices.asking'))}</div>`
    + (st.requests.length ? st.requests.map(requestRow).join('') : `<p class="su-help su-pad">${esc(t('access.devices.none_asking'))}</p>`)
    + `<div class="su-dev-h">${esc(t('access.devices.approved'))}</div>`
    + (st.devices.length ? st.devices.map(deviceRow).join('') : `<p class="su-help su-pad">${esc(t('access.devices.none'))}</p>`)
    + (st.devices.length ? `<div class="su-actions"><button type="button" class="sbtn cancel" data-dev-all>${esc(t('access.devices.delete_all'))}</button>`
      + `<span class="su-help">${esc(t('access.devices.delete_all_note'))}</span></div>` : '');
}

async function send(method, url) {
  await fetch(url, { method, headers: HEADERS }).catch(() => null);
  await load();
  draw();
}

/** Clicks in the view; a request arriving redraws it (and the bar's count). */
export function wire(el, shown) {
  st.onChange = shown;
  el.addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-dev-approve], [data-dev-refuse], [data-dev-delete], [data-dev-all]');
    if (!b) return;
    if (b.dataset.devApprove) { send('POST', `/api/access/requests/${b.dataset.devApprove}/approve`); return; }
    if (b.dataset.devRefuse) { send('POST', `/api/access/requests/${b.dataset.devRefuse}/refuse`); return; }
    const word = b.textContent;
    if (!confirmPress(b, t('access.devices.confirm'), () => { b.textContent = word; })) return;
    send('DELETE', b.dataset.devDelete ? `/api/access/devices/${b.dataset.devDelete}` : '/api/access/devices');
  });
  subscribe('access', async () => {
    if (!st.open) return;
    await load();
    if (st.onChange()) draw();
  });
}
