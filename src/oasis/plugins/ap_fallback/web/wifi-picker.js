// The Wi-Fi picker: the current link (SSID, coloured by signal, with bars) on the
// network tile's first line and, on click, the list of networks in range with join and forget.
//
// One radio: joining a network takes the OASIS access point offline, and
// forgetting the current one makes the watcher raise it again.

import { subscribe } from '/js/events.js';
import { attach as revealPassword } from '/js/password-reveal.js';
import { load as loadTexts, t } from '/js/texts.js';
import { confirmPress } from '/js/two-press.js';
import { keepWidest } from '/js/widest.js';
import { wifiBars, wifiPill } from '/js/wifi-pill.js';
import { cardState } from '/layout/state.js';

// No polling (since 2026-10-02): oasis-netwatch publishes the link
// (ap_fallback.wifi: client and its SSID, the AP, or none) to oasis-state when
// it changes, and the signal rides the masthead's 5 s sample (system.status,
// system.wifi_signal, read from /proc). The pill asked /api/wifi/status every
// 30 s before, a sudo nmcli each time. Only the open picker asks the server,
// and only to scan.
const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };

// The padlock as inline SVG: the Pi has no emoji font (old oasis used U+1F512
// here, which rendered as an empty box on the station's own screen).
const LOCK = '<svg viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" '
  + 'stroke-width="1.5" aria-hidden="true"><rect x="3" y="7" width="10" height="7" rx="1"/>'
  + '<path d="M5 7V5a3 3 0 0 1 6 0v2"/></svg>';

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');

// The network tile wears the link (decided with the maintainer, 2026-10-08):
// green connected, amber a weak or middling signal, red no network, blue while
// OASIS is the access point (up, and .ap). No answer is never coloured.
const TILE_STATE = { strong: 'up', unknown: 'up', med: 'warn', weak: 'warn', none: 'down', ap: 'up' };

let pill;
let modal;
let currentSsid = null;
let wifi = null;          // ap_fallback.wifi: what oasis-netwatch last said
let signal = null;        // system.wifi_signal: the link quality, 0-100

async function getJson(url) {
  const r = await fetch(url, { cache: 'no-store' });
  return r.json().catch(() => ({}));
}

function paintBars(el, lit) {
  el.innerHTML = Array.from({ length: 4 }, (_, i) => (i < lit ? '<i></i>' : '<i class="off"></i>')).join('');
}

// The picker's bars as text; the ladder is the shared one.
function barsText(sig) {
  const n = Math.max(1, wifiBars(sig));
  return '▂▄▆█'.slice(0, n) + '·'.repeat(4 - n);
}

function paintPill() {
  if (!pill) return;                 // the kiosk opens the picker without the pill
  const d = { ...(wifi || {}), signal: wifi && wifi.mode === 'client' ? signal : null };
  const p = wifiPill(d, typeof d.signal === 'number' ? d.signal : null);
  const card = pill.closest('.card');
  if (card) {
    cardState(card, p ? TILE_STATE[p.tone] || null : null);
    card.classList.toggle('ap', !!p && p.tone === 'ap');
  }
  if (!p) { pill.hidden = true; return; }
  pill.hidden = false;
  pill.className = `core-wifi mast-pill wtone-${p.tone}`;
  pill.querySelector('.core-wifi-txt').textContent = p.text;
  // Bars carry the magnitude, the tone carries it again as colour; only where
  // there is a magnitude. Hosting the AP or no link: no bars.
  const bars = pill.querySelector('.sig-bars');
  const graded = p.tone !== 'ap' && p.tone !== 'none';
  bars.hidden = !graded;
  if (graded) paintBars(bars, wifiBars(d.signal));
  pill.title = p.tone === 'ap' ? t('ap_fallback.pill.ap.title', { ip: d.ap_ip })
    : p.tone === 'none' ? t('ap_fallback.pill.none.title')
      : t('ap_fallback.pill.client.title', { ssid: d.ssid,
        signal: d.signal == null ? '' : t('ap_fallback.pill.signal', { signal: d.signal }) });
}

function buildModal() {
  modal = document.createElement('div');
  modal.className = 'wifi-modal-backdrop';
  modal.style.display = 'none';
  modal.innerHTML = `<div class="wifi-modal" role="dialog" aria-label="${esc(t('ap_fallback.dialog.aria'))}">`
    + '<div class="wifi-modal-hdr"><span class="wifi-modal-title">Wi-Fi</span>'
    + `<button type="button" class="wifi-x" aria-label="${esc(t('ap_fallback.close'))}">&times;</button></div>`
    + `<div class="wifi-modal-status">${esc(t('ap_fallback.status.checking'))}</div>`
    + '<div class="wifi-list"></div>'
    + `<div class="wifi-modal-note">${esc(t('ap_fallback.note'))}</div>`
    + '<div class="wifi-modal-actions">'
    + `<button type="button" class="sbtn cancel wifi-forget" style="display:none">${esc(t('ap_fallback.forget'))}</button>`
    + `<button type="button" class="sbtn ok wifi-rescan">${esc(t('ap_fallback.rescan'))}</button></div></div>`;
  document.body.append(modal);
  modal.addEventListener('click', (e) => { if (e.target === modal) modal.style.display = 'none'; });
  modal.querySelector('.wifi-x').addEventListener('click', () => { modal.style.display = 'none'; });
  modal.querySelector('.wifi-rescan').addEventListener('click', scan);
  modal.querySelector('.wifi-forget').addEventListener('click', forget);
  keepWidest(modal.querySelector('.wifi-forget'), ['ap_fallback.forget', 'ap_fallback.confirm']);
}

function statusLine(c) {
  const status = modal.querySelector('.wifi-modal-status');
  currentSsid = null;
  if (!c || !c.supported) { status.textContent = ''; return; }
  if (c.mode === 'ap') {
    status.innerHTML = `<span class="ap">${esc(t('ap_fallback.status.ap', { ip: c.ap_ip }))}</span>`;
  } else if (c.mode === 'client' && c.ssid) {
    currentSsid = c.ssid;
    status.innerHTML = `<span class="ok">${esc(t('ap_fallback.status.connected', { ssid: c.ssid }))}</span>`;
  } else {
    status.textContent = t('ap_fallback.status.none');
  }
}

async function scan() {
  const list = modal.querySelector('.wifi-list');
  const rescan = modal.querySelector('.wifi-rescan');
  modal.querySelector('.wifi-modal-status').textContent = t('ap_fallback.status.scanning');
  list.innerHTML = '';
  rescan.disabled = true;
  try {
    const s = await getJson('/api/wifi/scan');
    statusLine(wifi);
    modal.querySelector('.wifi-forget').style.display = currentSsid ? '' : 'none';
    if (!s || !s.scanned) {
      const reason = s && s.reason === 'no-privilege' ? t('ap_fallback.scan.no_privilege') : t('ap_fallback.scan.failed');
      list.innerHTML = `<div class="wifi-msg err">${esc(reason)}</div>`;
      return;
    }
    if (!s.networks.length) { list.innerHTML = `<div class="wifi-msg">${esc(t('ap_fallback.scan.none'))}</div>`; return; }
    s.networks.forEach((net) => {
      const row = document.createElement('div');
      row.className = `wifi-row${net.in_use ? ' current' : ''}`;
      row.innerHTML = `<span class="wifi-row-name">${esc(net.ssid)}</span><span class="wifi-row-meta">`
        + (net.in_use ? `<span class="wifi-cur-tag">${esc(t('ap_fallback.connected_tag'))}</span>` : '')
        + (net.secure ? `<span class="wifi-lock">${LOCK}</span>` : '')
        + `<span title="${esc(t('ap_fallback.signal.title', { signal: net.signal }))}">${barsText(net.signal)}</span></span>`;
      row.addEventListener('click', () => connectForm(row, net));
      list.append(row);
    });
  } catch (e) {
    list.innerHTML = `<div class="wifi-msg err">${esc(t('ap_fallback.scan.error', { error: e.message }))}</div>`;
  } finally {
    rescan.disabled = false;
  }
}

function connectForm(row, net) {
  modal.querySelectorAll('.wifi-connect-form').forEach((f) => f.remove());
  if (net.in_use) return;
  const form = document.createElement('div');
  form.className = 'wifi-connect-form';
  form.innerHTML = net.secure
    ? `<input type="password" class="wifi-pw" placeholder="${esc(t('ap_fallback.password.placeholder'))}" autocomplete="off" maxlength="63">`
      + `<div class="wifi-connect-row"><button type="button" class="sbtn ok wifi-go">${esc(t('ap_fallback.connect'))}</button>`
      + `<button type="button" class="sbtn cancel wifi-cancel">${esc(t('ap_fallback.cancel'))}</button></div>`
      + '<div class="wifi-msg wifi-form-msg"></div>'
    : `<div class="wifi-msg err">${esc(t('ap_fallback.open_unsupported'))}</div>`
      + `<div class="wifi-connect-row"><button type="button" class="sbtn close wifi-cancel">${esc(t('ap_fallback.close'))}</button></div>`;
  row.insertAdjacentElement('afterend', form);
  form.querySelector('.wifi-cancel').addEventListener('click', () => form.remove());
  const pw = form.querySelector('.wifi-pw');
  if (!pw) return;
  revealPassword(pw);
  pw.focus();
  const go = () => join(net.ssid, pw.value, form);
  form.querySelector('.wifi-go').addEventListener('click', go);
  pw.addEventListener('keydown', (e) => { if (e.key === 'Enter') go(); });
}

async function join(ssid, password, form) {
  const msg = form.querySelector('.wifi-form-msg');
  const go = form.querySelector('.wifi-go');
  const say = (cls, text) => { msg.className = `wifi-msg wifi-form-msg ${cls}`; msg.textContent = text; };
  if ((password || '').length < 8 || password.length > 63) { say('err', t('ap_fallback.password.length')); return; }
  say('', t('ap_fallback.join.connecting'));
  go.disabled = true;
  try {
    const r = await fetch('/api/wifi/connect', { method: 'POST', headers: HEADERS, body: JSON.stringify({ ssid, password }) });
    const d = await r.json().catch(() => ({}));
    if (r.ok && d.ok) {
      say('ok', t('ap_fallback.join.connected', { ssid }));
      setTimeout(scan, 1500);
    } else {
      say('err', d.error || `HTTP ${r.status}`);
      go.disabled = false;
    }
  } catch (_) {
    // Losing the page mid-join is expected when it was reached over the AP.
    say('', t('ap_fallback.join.sent', { ssid }));
  }
}

async function forget() {
  const ssid = currentSsid;
  const btn = modal.querySelector('.wifi-forget');
  const status = modal.querySelector('.wifi-modal-status');
  if (!ssid) return;
  // A second press within 4 s (two-press.js, never a dialog); the first says what it does.
  if (!confirmPress(btn, t('ap_fallback.confirm'), () => { btn.textContent = t('ap_fallback.forget'); })) {
    status.textContent = t('ap_fallback.confirm.forget', { ssid });
    return;
  }
  btn.textContent = t('ap_fallback.forget');
  btn.disabled = true;
  status.textContent = t('ap_fallback.forgetting', { ssid });
  try {
    const r = await fetch('/api/wifi/forget', { method: 'POST', headers: HEADERS, body: '{}' });
    const d = await r.json().catch(() => ({}));
    if (!(r.ok && d.ok)) status.textContent = t('ap_fallback.error.forget', { error: d.error || `HTTP ${r.status}` });
  } catch (_) { /* the link may drop as the radio switches to AP: expected */ }
  btn.disabled = false;
  setTimeout(scan, 2000);
}

// The link as oasis-netwatch says it, heard once whoever opens the picker first.
let listening = false;
function listen() {
  if (listening) return;
  listening = true;
  subscribe('ap_fallback.wifi', (env) => {
    wifi = env.data || null;
    paintPill();
    if (modal && modal.style.display === 'flex' && !modal.querySelector('.wifi-connect-form')) statusLine(wifi);
  });
  subscribe('system.status', (env) => {
    const next = ((env.data || {}).system || {}).wifi_signal;
    signal = typeof next === 'number' ? next : null;
    if (wifi) paintPill();
  });
}

/** The list of networks, scanned now: the pill's click, and the kiosk's NETWORK card. */
export async function open() {
  if (!modal) { await loadTexts(); buildModal(); }
  listen();
  modal.style.display = 'flex';
  scan();
}

export async function mount(slot) {
  await loadTexts();
  pill = document.createElement('button');
  pill.type = 'button';
  pill.className = 'core-wifi mast-pill';
  pill.hidden = true;
  pill.innerHTML = '<span class="core-wifi-txt">—</span><span class="sig-bars" aria-hidden="true"></span>';
  pill.addEventListener('click', open);
  slot.append(pill);
  buildModal();
  listen();
}
