// Bluetooth's section of Setup (mounted by the Setup panel's middle into the
// markup of setup.html once the plugin is installed). Everything shown comes
// from oasis-state's event
// stream (retained, so a page opened mid-pairing sees where it is):
//   bluetooth.bonds     the paired devices (an audio one with CONNECT / DISCONNECT)
//   bluetooth.scan      a scan running, or its result
//   bluetooth.pairing   the pairing in progress, and what the radio is asking
// The buttons only start or answer something (POST /api/bluetooth/<action>);
// the answer to "what happened" always arrives as an event.

import { onStatus, subscribe } from '/js/events.js';
import { t } from '/js/texts.js';
import { confirmPress } from '/js/two-press.js';
import { keepWidest } from '/js/widest.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const BADGE = { live: ['bluetooth.badge.live', 'up'], reconnecting: ['bluetooth.badge.reconnecting', 'warn'],
  offline: ['bluetooth.badge.offline', 'down'] };
const STAGE_TEXT = {
  starting: 'bluetooth.stage.starting', searching: 'bluetooth.stage.searching', pairing: 'bluetooth.stage.pairing',
  asking: 'bluetooth.stage.pairing', showing: 'bluetooth.stage.pairing', trusting: 'bluetooth.stage.trusting',
};
// The question, and for typed answers the hint under the field.
const ASK_TEXT = { accept: 'bluetooth.ask.accept', authorize: 'bluetooth.ask.authorize',
  pin: 'bluetooth.ask.pin', passkey: 'bluetooth.ask.passkey' };
const HINT_TEXT = { pin: 'bluetooth.ask.pin.hint', passkey: 'bluetooth.ask.passkey.hint' };
// Why it failed: the event names its text (pairing.py REASON_TEXT); BlueZ's
// own words fill it when the reason is one oasis does not know.
const reasonText = (key, detail) => t(key || 'bluetooth.reason.bluez_error', { detail: detail || '' });
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');

const st = { bonds: [], scan: {}, pairing: {}, pairingSeq: 0, dismissed: 0, outcome: null };
// The outcome the operator closed, by its envelope (seq and when): the bus keeps the last
// pairing's outcome (retained) and replays it on every load, so the page's memory alone
// let a closed one come back (.46, 2026-10-19, the Victron's). Per browser.
const CLOSED = 'oasis.bluetooth.closed';
const closedOutcome = () => { try { return localStorage.getItem(CLOSED); } catch (_) { return null; } };
const closeOutcome = (id) => { try { localStorage.setItem(CLOSED, id); } catch (_) { /* this page still hides it */ } };

// What the name does not say: a known model's tag would only repeat its name (Mobilinkd, TH-D75).
function modelTag(d) {
  if (d.model) return '';
  if (d.serial_port) return t('bluetooth.serial_port');
  if (d.audio) return t('bluetooth.audio');
  return '';
}

function showError(text) {
  const el = $('bt-error');
  el.textContent = text || '';
  el.hidden = !text;
}

async function act(action, body = {}) {
  showError('');
  const r = await fetch(`/api/bluetooth/${action}`, { method: 'POST', headers: HEADERS, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) showError(d.error || `HTTP ${r.status}`);
  return r.ok && d.ok;
}

// ── Paired ──────────────────────────────────────────────────────────────────

// An audio device connects (the station's sound plays there) or disconnects; REMOVE is pressed twice.
function audioButton(b) {
  if (!b.audio) return '';
  return b.connected
    ? `<button type="button" class="sbtn cancel" data-disconnect="${esc(b.mac)}">${esc(t('bluetooth.disconnect'))}</button>`
    : `<button type="button" class="sbtn ok" data-connect="${esc(b.mac)}">${esc(t('bluetooth.connect'))}</button>`;
}

function renderBonds() {
  $('bt-bonds').innerHTML = st.bonds.length
    ? `<div class="bt-list">${st.bonds.map((b) => `<div class="bt-row">
        <span class="bt-info"><span class="bt-name">${esc(b.name)}</span>
          <span class="bt-sub"><span class="bt-dim">${esc(b.mac)}</span>
          <span class="bt-on">${b.connected && b.audio ? esc(t('bluetooth.connected')) : ''}</span>
          <span class="bt-tag">${esc(modelTag(b))}</span></span></span>
        <span class="bt-btns">${audioButton(b)}<button type="button" class="sbtn cancel" data-remove="${esc(b.mac)}"
          >${esc(t('bluetooth.remove'))}</button></span></div>`).join('')}</div>`
    : `<p class="bt-empty">${esc(t('bluetooth.paired.none'))}</p>`;
  $('bt-bonds').querySelectorAll('[data-remove]').forEach((b) => keepWidest(b, ['bluetooth.remove', 'bluetooth.remove.confirm']));
}

// ── Nearby ──────────────────────────────────────────────────────────────────

function renderScan() {
  const s = st.scan;
  const running = s.stage === 'running';
  $('bt-scan').disabled = running;
  $('bt-scan').textContent = t(running ? 'bluetooth.scanning' : 'bluetooth.scan');
  const msg = $('bt-scan-msg');
  msg.className = `bt-msg${s.stage === 'failed' ? ' err' : ''}`;
  msg.textContent = running ? t('bluetooth.scan.running', { n: s.seconds || 10 })
    : s.stage === 'failed' ? reasonText(s.reason_text)
      : s.stage === 'done' ? t('bluetooth.scan.found', { n: (s.devices || []).length }) : '';
  const devices = s.devices || [];
  const pairingNow = st.pairing.stage && !['done', 'failed'].includes(st.pairing.stage);
  $('bt-nearby').innerHTML = devices.length
    ? `<div class="bt-list">${devices.map((d) => `<div class="bt-row">
        <span class="bt-info"><span class="bt-name">${esc(d.name)}</span>
          <span class="bt-sub"><span class="bt-dim">${esc(d.mac)}</span>
          <span class="bt-dim">${d.rssi == null ? '' : esc(t('bluetooth.rssi', { dbm: d.rssi }))}</span>
          <span class="bt-tag">${esc(modelTag(d))}</span></span></span>
        <span class="bt-btns">${d.paired ? `<span class="bt-dim">${esc(t('bluetooth.already_paired'))}</span>`
    : `<button type="button" class="sbtn ok" data-pair="${esc(d.mac)}"${pairingNow ? ' disabled' : ''}
          >${esc(t('bluetooth.pair'))}</button>`}</span></div>`).join('')}</div>`
    : '';
}

// ── The pairing ─────────────────────────────────────────────────────────────

// CANCEL sits on the answer's own row, set apart by a divider: answering and
// giving up are different acts.
const cancelHtml = () => `<span class="bt-sep" aria-hidden="true"></span>
  <button type="button" class="sbtn cancel" id="bt-cancel">${esc(t('bluetooth.cancel'))}</button>`;

// The question the radio asks, with its answers and CANCEL on one row. Returns
// '' when the radio asks nothing that takes an answer.
function question(p, name) {
  switch (p.prompt) {
    case 'confirm':
      return `<p class="bt-question">${esc(t('bluetooth.ask.confirm', { name }))}</p>
        <div class="bt-passkey">${esc(p.passkey)}</div>
        <div class="bt-answer">
          <button type="button" class="sbtn ok" data-answer="yes">${esc(t('bluetooth.ask.matches'))}</button>
          <button type="button" class="sbtn cancel" data-answer="no">${esc(t('bluetooth.ask.differs'))}</button>
          ${cancelHtml()}</div>`;
    case 'accept':
    case 'authorize':
      return `<p class="bt-question">${esc(t(ASK_TEXT[p.prompt], { name }))}</p>
        <div class="bt-answer">
          <button type="button" class="sbtn ok" data-answer="yes">${esc(t('bluetooth.ask.yes'))}</button>
          <button type="button" class="sbtn cancel" data-answer="no">${esc(t('bluetooth.ask.no'))}</button>
          ${cancelHtml()}</div>`;
    case 'pin':
    case 'passkey':
      return `<p class="bt-question">${esc(t(ASK_TEXT[p.prompt], { name }))}</p>
        <form class="bt-answer" id="bt-typed" autocomplete="off">
          <input id="bt-value" ${p.prompt === 'passkey' ? 'inputmode="numeric" maxlength="6"' : 'maxlength="16"'}
            autocapitalize="off" autocorrect="off" spellcheck="false">
          <button type="submit" class="sbtn ok">${esc(t('bluetooth.ask.send'))}</button>
          ${cancelHtml()}</form>
        <p class="bt-hint">${esc(t(HINT_TEXT[p.prompt]))}</p>`;
    case 'show':
      return `<p class="bt-question">${esc(t('bluetooth.ask.show', { name }))}</p>
        <div class="bt-passkey">${esc(p.passkey)}</div>`;
    default: return '';
  }
}

function renderPairing() {
  const p = st.pairing;
  const box = $('bt-pairing');
  const ended = p.stage === 'done' || p.stage === 'failed';
  // Nothing pairing, or the operator closed the last outcome (here, or on an earlier load).
  if (!p.stage || st.dismissed === st.pairingSeq || (ended && st.outcome && st.outcome === closedOutcome())) {
    box.hidden = true; box.innerHTML = ''; renderScan(); return;
  }
  const name = p.name || p.mac;
  let stage;
  if (p.stage === 'failed') {
    stage = t('bluetooth.stage.failed', { name, reason: reasonText(p.reason_text, p.detail) });
  } else if (p.stage === 'done') {
    stage = t(p.trusted ? 'bluetooth.stage.done' : 'bluetooth.stage.done_untrusted', { name });
  } else {
    stage = t(STAGE_TEXT[p.stage] || 'bluetooth.stage.pairing', { name });
  }
  const typing = document.activeElement && document.activeElement.id === 'bt-value'
    && box.dataset.prompt === (p.prompt || '');
  if (typing) return;           // never wipe what the operator is typing
  box.hidden = false;
  box.className = `bt-pairing${p.stage === 'failed' ? ' failed' : ''}`;
  box.dataset.prompt = p.prompt || '';
  const asked = p.stage === 'asking' || p.stage === 'showing' ? question(p, name) : '';
  // A question with answers carries CANCEL on its row; otherwise it gets a
  // row of its own (or CLOSE, once it has ended).
  const ownRow = ended ? `<button type="button" class="sbtn close" id="bt-dismiss">${esc(t('bluetooth.close'))}</button>`
    : (asked.includes('id="bt-cancel"') ? ''
      : `<button type="button" class="sbtn cancel" id="bt-cancel">${esc(t('bluetooth.cancel'))}</button>`);
  box.innerHTML = `<div class="bt-stage">${esc(stage)}</div>${asked}${ownRow ? `<div class="bt-answer">${ownRow}</div>` : ''}`;
  const input = $('bt-value');
  if (input) input.focus();
  renderScan();
}

// ── Wiring ──────────────────────────────────────────────────────────────────

// Setup has loaded the texts and filled the markup before mount.
export function mount() {
  $('bt-scan').addEventListener('click', () => act('scan'));
  $('bt-nearby').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-pair]');
    if (b) act('pair', { mac: b.dataset.pair });
  });
  $('bt-bonds').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-remove]');
    if (b && confirmPress(b, t('bluetooth.remove.confirm'), renderBonds)) act('remove', { mac: b.dataset.remove });
    const c = ev.target.closest('[data-connect]');
    if (c) { c.disabled = true; act('connect', { mac: c.dataset.connect }); }
    const d = ev.target.closest('[data-disconnect]');
    if (d) { d.disabled = true; act('disconnect', { mac: d.dataset.disconnect }); }
  });
  $('bt-pairing').addEventListener('click', (ev) => {
    const a = ev.target.closest('[data-answer]');
    if (a) act('answer', { value: a.dataset.answer === 'yes' });
    if (ev.target.closest('#bt-cancel')) act('cancel');
    if (ev.target.closest('#bt-dismiss')) {
      st.dismissed = st.pairingSeq;
      if (st.outcome) closeOutcome(st.outcome);
      renderPairing();
    }
  });
  $('bt-pairing').addEventListener('submit', (ev) => {
    ev.preventDefault();
    const v = $('bt-value').value.trim();
    if (v) act('answer', { value: v });
  });

  onStatus((s) => {
    const [key, cls] = BADGE[s];
    const b = $('bt-badge');
    b.textContent = t(key);
    b.className = `bt-badge con-badge ${cls}`;
  });
  renderBonds();
  renderScan();
  // Connected or not changes on the headphones' own switch: read again, quietly.
  fetch('/api/bluetooth/refresh', { method: 'POST', headers: HEADERS, body: '{}' }).catch(() => {});
  subscribe('bluetooth', (env) => {
    const d = env.data;
    if (env.topic === 'bluetooth.bonds') { st.bonds = Array.isArray(d) ? d : []; renderBonds(); renderScan(); }
    if (env.topic === 'bluetooth.scan') { st.scan = d || {}; renderScan(); }
    if (env.topic === 'bluetooth.connect_failed') showError(t('bluetooth.syslog.connect_failed', d || {}));
    if (env.topic === 'bluetooth.pairing') {
      // A new pairing starts a new outcome; the one closed stays closed.
      if ((d || {}).stage === 'starting' || !st.pairing.stage) st.pairingSeq = env.seq;
      st.pairing = d || {};
      st.outcome = ['done', 'failed'].includes(st.pairing.stage) ? `${env.seq}|${env.at}` : null;
      renderPairing();
    }
  });
}
