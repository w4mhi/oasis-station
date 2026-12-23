// WINLINK (the winlink plugin): Pat's own web UI framed from Pat's port (its
// WebSocket answers only its own origin), and on the rail Pat's connection
// log, Pat's flashes and status, and the radio port's audio (audio.js). The log, the
// flashes, the status and the inbox counts come from the overlay inside Pat's page
// by postMessage: only from Pat's origin, only text. Pat's state from
// hardware.services, the path from winlink.link. Nothing is polled.

import * as accessCell from '/js/access-cell.js';
import { subscribe } from '/js/events.js';
import { t, serviceName } from '/js/texts.js';
import { accepts, flashes, logLines, pathKey, radioOf } from './model.js';
import { feederName } from '/js/devices.js';
import { hideAudio, mountAudio, showAudio } from './audio.js';
import { follow, gatewayView } from './gateway.js';
import { mountRequests, refreshSoon as refreshRequests } from './requests.js';

const PORT = 8082;
const WHY = { stopped: 'winlink.panel.stopped', paused: 'winlink.panel.stopped', waiting: 'winlink.panel.waiting', updating: 'winlink.panel.updating',
  retrying: 'winlink.panel.retrying',
  not_installed: 'winlink.panel.not_installed', unknown: 'winlink.panel.unknown', starting: 'winlink.panel.starting' };

// Pat's state in the bar's box: the masthead card's word and colour.
const STATE_TEXT = { active: 'state.active', stopped: 'state.stopped', paused: 'state.paused', waiting: 'state.waiting', retrying: 'state.retrying',
  updating: 'state.updating', starting: 'state.starting', not_installed: 'state.not_installed' };
const STATE_CLASS = { active: 'up', retrying: 'warn', starting: 'warn', waiting: 'warn', updating: 'warn', stopped: '', paused: '' };

const st = { el: null, service: null, devices: [], internet: null, framed: false, shown: false, log: null, mail: null, flash: [], gw: null };
const q = (id) => st.el.querySelector(`#wl-${id}`);
const patOrigin = () => `${location.protocol}//${location.hostname}:${PORT}`;

function renderLog() {
  const body = q('log');
  const rows = logLines(st.log ?? '');
  const stuck = body.scrollHeight - body.scrollTop - body.clientHeight < 4;   // reading back: stay put
  body.textContent = '';
  if (!rows.length) {
    const p = document.createElement('div');
    p.className = 'wl-log-empty';
    p.textContent = t(st.log === null ? 'winlink.log.waiting' : 'winlink.log.empty');
    body.append(p);
  }
  rows.forEach((l) => {
    const row = document.createElement('div');
    row.className = 'wl-log-line';
    row.textContent = l;
    body.append(row);
  });
  q('log-n').textContent = st.log === null ? '—' : String(rows.length);
  if (stuck) body.scrollTop = body.scrollHeight;
}

function render() {
  if (!st.el) return;
  const s = st.service;
  const up = !!s && s.state === 'active';
  const frame = q('frame');
  // Framed once Pat is up, and kept: reloading it would drop a session in progress.
  if (up && !st.framed && st.shown) {
    frame.src = `${patOrigin()}/ui`;
    st.framed = true;
  }
  if (!up) { st.framed = false; st.mail = null; }
  frame.hidden = !up;
  q('note').hidden = up;
  q('note').textContent = up ? '' : t(WHY[s ? s.state : 'not_installed'] || 'winlink.panel.unknown');
  const state = s ? s.state : 'not_installed';
  q('pat').textContent = t(STATE_TEXT[state] || 'state.unknown', { service: s && s.needs ? serviceName(s.needs.service) : '' });
  q('pat').className = `con-badge con-box ${STATE_CLASS[state] || ''}`;
  const m = st.mail;
  // Unread mail in amber: a warning that it waits to be read; none unread stays dim.
  const meta = q('meta');
  meta.textContent = !up || !m ? '—' : `${t('winlink.mail.total', { n: m.total })} — `;
  if (up && m) {
    const unread = document.createElement('span');
    unread.className = m.unread ? 'wl-unread' : 'wl-none-unread';
    unread.textContent = m.unread ? t('winlink.mail.unread', { n: m.unread }) : t('winlink.mail.none_unread');
    meta.append(unread);
  }
  const path = q('path');
  path.textContent = pathText(s, st.internet);
  path.classList.toggle('warn', st.internet === false && !(s && s.chain));
  // On a CAT radio, the RMS gateway beside Pat: followed only while shown.
  follow(st.shown && !!(s && s.chain && s.chain.plugin === 'cat'), (gw) => { st.gw = gw; paintGateway(); }, st.catSlot || 0);
  paintGateway();
}

function paintGateway() {
  const view = gatewayView(st.gw);
  q('gw-cell').hidden = !view;
  if (!view) return;
  const mhz = (st.gw.rest_hz / 1e6).toFixed(3);
  q('gw').textContent = t(view[0], { mhz });
  q('gw').title = t(view[1], { mhz });
  q('gw').className = `con-badge con-box ${view[2]}`;
}

// The path: the radio port Winlink is on (its AX.25 port), else telnet while there is internet.
function pathText(s, internet) {
  const [key, port] = pathKey(s, internet);
  return t(key, { port, radio: radioOf(s, st.devices, feederName) || '' });
}

function renderStatus() {
  const body = q('flash');
  body.textContent = '';
  if (!st.flash.length) {
    const p = document.createElement('div');
    p.className = 'wl-flash-empty';
    p.textContent = t('winlink.status.none');
    body.append(p);
  }
  st.flash.forEach((f, i) => {
    const row = document.createElement('div');
    row.className = `wl-flash${i === 0 ? ' new' : ''}`;
    const at = document.createElement('span');
    at.className = 'wl-flash-at';
    at.textContent = new Date(f.at).toTimeString().slice(0, 8);
    const text = document.createElement('span');
    text.textContent = f.text;                       // Pat's words, as text
    row.append(at, text);
    body.append(row);
  });
}

function onMessage(ev) {
  const d = accepts(ev, patOrigin());
  if (!d) return;
  if (d.type === 'oasis-winlink-console') { st.log = d.text; renderLog(); }
  if (d.type === 'oasis-winlink-mailbox') { st.mail = { total: d.total, unread: d.unread }; render(); refreshRequests(); }
  if (d.type === 'oasis-winlink-flash') { st.flash = flashes(st.flash, d.text, Date.now()); renderStatus(); }
  if (d.type === 'oasis-winlink-session') { st.flash = []; renderStatus(); }      // a new connect: the last one's lines go
  if (d.type === 'oasis-winlink-state') q('state').textContent = d.text || '—';
}

export function mount(el) {
  st.el = el;
  window.addEventListener('message', onMessage);
  subscribe('hardware.services', (env) => {
    st.service = (env.data || []).find((r) => r.id === 'winlink') || null;
    // The CAT radio Winlink is on (its own oasis-cat, numbered by its slot).
    const need = st.service && st.service.needs ? st.service.needs.service : null;
    st.catSlot = ((env.data || []).find((r) => r.id === need) || {}).slot || 0;
    render();
  });
  subscribe('hardware.devices', (env) => { st.devices = env.data || []; render(); });
  subscribe('winlink.link', (env) => {
    st.internet = env.data && typeof env.data.internet === 'boolean' ? env.data.internet : null;
    render();
  });
  // Pat's own screen (another port) cannot ask: the bar does.
  st.access = accessCell.mount(el.querySelector('.con-bar'), ['approved'], el.querySelector('.wl-path-cell'));
  mountAudio(el);
  mountRequests(el, () => pathKey(st.service, st.internet)[0] === 'winlink.path.radio');
  render();
  renderLog();
  renderStatus();
}

export function show() {
  st.shown = true;
  showAudio();
  render();
  st.access?.();
}

export function hide() {
  st.shown = false;
  hideAudio();
  follow(false, () => {});
}
