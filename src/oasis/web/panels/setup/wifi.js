// SETUP's Wi-Fi, top right where it is always seen: the network joined now
// (FORGET, asked first) and OFFLINE ACCESS, the feature that raises the
// station's own hotspot when no known network is in range (its tick is the
// list's, its name and password public by design). SCAN opens the networks in
// range in the middle (JOIN with the password in place). Core's /api/wifi; no
// polling: read on load and after a join or a forget, a scan only on SCAN.

import { attach as revealPassword } from '/js/password-reveal.js';
import { t } from '/js/texts.js';
import { wifiBars } from '/js/wifi-pill.js';
import { word } from './list.js';
import { offlineAccess, tick } from './setup-model.js';
import { post } from './queue.js';

const REASONS = { 'not-linux': 'setup.wifi.reason.not_linux', 'controls-not-installed': 'setup.wifi.reason.not_installed',
                  'no-privilege': 'setup.wifi.reason.no_privilege', 'scan-failed': 'setup.wifi.reason.scan_failed' };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const $ = (id) => document.getElementById(id);
let status = null;
let networks = null;           // null until scanned
let scanMsg = { text: '', cls: '' };
let joining = null;            // the SSID whose password field is open
let joinMsg = { text: '', cls: '' };
let forgetting = false;        // the FORGET question is open
let onChange = () => {};

const kv = (rows) => `<dl class="su-kv">${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join('')}</dl>`;

function bars(signal) {
  const lit = wifiBars(signal);
  return `<span class="su-bars" aria-hidden="true">${[1, 2, 3, 4].map((i) => `<i${i > lit ? ' class="off"' : ''}></i>`).join('')}</span>`;
}

/** The bar's cell. */
export function cell() {
  if (!status || !status.supported) return '—';
  if (status.mode === 'client') return status.signal == null ? status.ssid : `${status.ssid} · ${status.signal} %`;
  return t(status.mode === 'ap' ? 'setup.wifi.cell.ap' : 'setup.wifi.mode.none');
}

function drawNow() {
  const s = status;
  const el = $('su-wifi-now');
  $('su-wifi').querySelector('[data-wifi="forget"]').hidden = !(s && s.mode === 'client');
  $('su-wifi').querySelector('[data-wifi="scan"]').disabled = !(s && s.supported);
  if (!s) { el.innerHTML = ''; return; }
  if (!s.supported) { el.innerHTML = `<p class="su-help su-pad">${esc(t(REASONS[s.reason] || 'setup.wifi.reason.not_installed'))}</p>`; return; }
  const rows = s.mode === 'client'
    ? [[t('setup.wifi.network'), `<b class="su-ssid">${esc(s.ssid)}</b> ${bars(s.signal)}`],
      [t('setup.wifi.signal_h'), s.signal == null ? '—' : esc(`${s.signal} %`)], [t('setup.wifi.address'), esc(s.address || '—')]]
    : [[t('setup.wifi.network'), esc(t(s.mode === 'ap' ? 'setup.wifi.mode.ap' : 'setup.wifi.mode.none'))]];
  const ask = forgetting ? `<div class="su-ask"><span>${esc(t('setup.wifi.forget.ask', { ssid: s.ssid }))}</span>`
    + `<button type="button" class="sbtn cancel" data-wifi="forget-yes">${esc(t('setup.wifi.forget'))}</button>`
    + `<button type="button" class="sbtn close" data-wifi="forget-no">${esc(t('setup.wifi.cancel'))}</button></div>` : '';
  el.innerHTML = kv(rows) + ask;
}

// OFFLINE ACCESS: the hotspot feature's tick and state, and how to reach the station through it.
function drawOffline(st) {
  const el = $('su-offline');
  const f = offlineAccess(st.rows);
  if (!f) { el.innerHTML = ''; return; }
  const k = tick(f, st);
  const w = word(f, st);
  const live = status && status.mode === 'ap';
  const state = !f.installed || w.state === 'drop' ? w.text : live ? t('setup.offline.on_air') : t('setup.offline.standing_by');
  const s = status || {};
  const how = f.installed && k.on && s.ap_ssid
    ? kv([[t('setup.offline.hotspot'), esc(t('setup.offline.hotspot.v', { ssid: s.ap_ssid, password: s.ap_password }))],
      [t('setup.offline.open'), `${esc(`http://${s.ap_ip || '10.42.0.1'}:8083`)}<br>${esc(`http://${s.hostname}.local:8083`)}`]])
    : `<p class="su-help su-pad">${esc(t(k.on ? 'setup.offline.after_install' : 'setup.offline.off'))}</p>`;
  el.innerHTML = `<div class="con-sec su-sec su-sec-in"><span>${esc(t('setup.cell.offline'))}</span></div>`
    + `<div class="su-line su-ap" data-state="${live && k.on ? 'add' : w.state}" title="${esc(f.summary)}">`
    + `<button type="button" class="su-tick" role="checkbox" aria-checked="${k.on}" aria-label="${esc(f.title)}"`
    + `${k.locked ? ' disabled' : ''} data-tick="${esc(f.id)}"></button>`
    + `<span class="su-name">${esc(t('setup.offline.line'))}</span><span class="su-tag">${esc(state)}</span></div>${how}`;
  $('su-c-offline').innerHTML = f.installed ? `<span class="su-ok">${esc(t('setup.offline.ready'))}</span>`
    : `<span class="su-warn">${esc(t('setup.offline.off_cell'))}</span>`;
}

export function render(st) {
  drawNow();
  drawOffline(st);
  $('su-c-wifi').textContent = cell();
}

/** The networks in range, in the middle (the view's own element). */
export function drawRange() {
  const el = $('su-nets');
  if (!el) return;
  const rows = (networks || []).map((n) => {
    const act = n.in_use ? `<span class="su-help">${esc(t('setup.wifi.in_use'))}</span>`
      : n.secure ? `<button type="button" class="sbtn ok" data-join="${esc(n.ssid)}">${esc(t('setup.wifi.join'))}</button>`
        : `<span class="su-help" title="${esc(t('setup.wifi.open_unsupported'))}">${esc(t('setup.wifi.open'))}</span>`;
    const form = joining === n.ssid ? `<div class="su-join"><input type="password" id="su-psk" autocomplete="off" minlength="8" maxlength="63"`
      + ` placeholder="${esc(t('setup.wifi.password'))}" aria-label="${esc(t('setup.wifi.password'))}">`
      + `<button type="button" class="sbtn ok" data-wifi="connect">${esc(t('setup.wifi.connect'))}</button>`
      + `<button type="button" class="sbtn close" data-wifi="join-no">${esc(t('setup.wifi.cancel'))}</button>`
      + `<span class="su-warn">${esc(t('setup.wifi.join.warn'))}</span><span class="su-msg ${joinMsg.cls}">${esc(joinMsg.text)}</span></div>` : '';
    return `<div class="su-net"><span class="${n.in_use ? 'su-ssid' : ''}">${esc(n.ssid)}</span>${bars(n.signal)}`
      + `<span class="su-help">${esc(t(n.secure ? 'setup.wifi.secure' : 'setup.wifi.open'))}</span>${act}${form}</div>`;
  }).join('');
  el.innerHTML = `<div class="su-actions"><button type="button" class="sbtn ok" data-wifi="scan">${esc(t('setup.wifi.scan'))}</button>`
    + `<span class="su-msg ${scanMsg.cls}">${esc(scanMsg.text)}</span></div>${rows}`;
  const psk = $('su-psk');
  if (psk) { revealPassword(psk); psk.focus(); }
}

export async function load() {
  const r = await fetch('/api/wifi/status', { cache: 'no-store' });
  status = await r.json().catch(() => null);
}

async function scan() {
  scanMsg = { text: t('setup.wifi.scanning'), cls: '' };
  drawRange();
  const r = await fetch('/api/wifi/scan', { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  networks = d.scanned ? d.networks : null;
  scanMsg = !d.scanned ? { text: t(REASONS[d.reason] || 'setup.wifi.reason.scan_failed'), cls: 'err' }
    : { text: networks.length ? t('setup.wifi.found', { n: networks.length }) : t('setup.wifi.none'), cls: '' };
  drawRange();
}

async function connect() {
  const ssid = joining;
  joinMsg = { text: t('setup.wifi.connecting', { ssid }), cls: '' };
  const password = $('su-psk').value;
  drawRange();
  try {
    await post('/api/wifi/connect', { ssid, password });
    joining = null;
    networks = null;
    joinMsg = { text: '', cls: '' };
    await load();
    onChange();
  } catch (err) {
    // The page may simply have lost the station: the join took the old link away.
    joinMsg = { text: err.message, cls: 'err' };
    drawRange();
  }
}

async function forget() {
  forgetting = false;
  try { await post('/api/wifi/forget', {}); } catch (_) { /* read below what it is now */ }
  await load();
  onChange();
}

/** showRange(): the middle shows the networks; changed(): the status moved, redraw. */
export function wire(el, { showRange, changed }) {
  onChange = changed;
  el.addEventListener('click', (ev) => {
    const j = ev.target.closest('[data-join]');
    if (j) { joining = j.dataset.join; joinMsg = { text: '', cls: '' }; drawRange(); return; }
    const b = ev.target.closest('[data-wifi]');
    if (!b) return;
    const act = b.dataset.wifi;
    if (act === 'scan') { showRange(); scan(); }
    else if (act === 'connect') connect();
    else if (act === 'join-no') { joining = null; drawRange(); }
    else if (act === 'forget') { forgetting = true; drawNow(); }
    else if (act === 'forget-no') { forgetting = false; drawNow(); }
    else if (act === 'forget-yes') forget();
  });
  el.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' && ev.target.id === 'su-psk') connect(); });
}
