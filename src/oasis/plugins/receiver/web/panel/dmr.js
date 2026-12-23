// MONITOR's DMR card, in D's spot left of the scope (dmr-model.js decides what it says).
// Shown while the mode is DMR: it reads oasis-dmr's /events (8085) and nothing else;
// AUDIO's LISTEN plays audioUrl(). Names come from the operator's ID file and are text,
// never markup.

import { t } from '/js/texts.js';
import * as D from './dmr-model.js';

const HEAR_KEY = 'oasis_dmr_hear';
const SLOT = { 1: 'receiver.dmr.ts1', 2: 'receiver.dmr.ts2', both: 'receiver.dmr.both' };
const STATE = { off: 'receiver.dmr.state.off', listening: 'receiver.dmr.state.listening', voice: 'receiver.dmr.state.voice',
  encrypted: 'receiver.dmr.state.encrypted', emergency: 'receiver.dmr.state.emergency' };
const st = { root: null, port: 8085, on: false, es: null, decoding: false, slots: {}, calls: [], names: null,
  hear: 'both', onHear: null };
const $ = (id) => (st.root && st.root.querySelector(`#${id}`)) || document.getElementById(id);
const read = () => { try { return localStorage.getItem(HEAR_KEY) || 'both'; } catch { return 'both'; } };

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

export function mount(root, { onHear } = {}) {
  st.root = root;
  st.onHear = onHear;
  st.hear = D.HEAR.includes(read()) ? read() : 'both';
  $('cs-dmr-hear').addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b || b.dataset.v === st.hear) return;
    st.hear = b.dataset.v;
    try { localStorage.setItem(HEAR_KEY, st.hear); } catch { /* private window */ }
    paint();
    if (st.onHear) st.onHear();
  });
}

export const hear = () => st.hear;
/** What HEAR chose, in words (AUDIO's state says it). */
export const hearWord = () => t(SLOT[st.hear]);
export const audioUrl = () => `${location.protocol}//${location.hostname}:${st.port}/audio?ts=${st.hear}`;

/** In DMR or not: the card and the dial line show, and the stream runs, only in DMR. */
export function show(on, port) {
  if (port) st.port = port;
  if (on === st.on) return;
  st.on = on;
  $('cs-dmr').hidden = !on;
  $('cs-dmr-dial').hidden = !on;
  window.dispatchEvent(new Event('resize'));          // the scope redraws at its new width
  if (on) connect(); else disconnect();
  paint();
}

function connect() {
  disconnect();
  const es = new EventSource(`${location.protocol}//${location.hostname}:${st.port}/events`);
  st.es = es;
  es.onmessage = (m) => {
    let e;
    try { e = JSON.parse(m.data); } catch { return; }
    if (e.kind === 'hello') Object.assign(st, { decoding: e.decoding, slots: e.slots || {}, calls: e.calls || [], names: e.names });
    else if (e.kind === 'slots') st.slots = e.slots || {};
    else if (e.kind === 'call') { st.calls = [e.call, ...st.calls].slice(0, 50); st.fresh = e.call; }
    else if (e.kind === 'decoding') st.decoding = e.decoding;
    else if (e.kind === 'names') st.names = e.names;
    paint();
  };
  es.onerror = () => { st.decoding = false; paint(); };   // EventSource dials again by itself
}

function disconnect() {
  if (st.es) st.es.close();
  st.es = null;
}

function whoCell(c) {
  const w = D.who(c), cell = el('span', 'cs-dmr-who');
  cell.append(el('span', 'cs-dmr-call', w.call || t('receiver.dmr.id', { id: w.src })));
  const line = w.call ? [w.name, w.country].filter(Boolean).join(' · ') : (st.names && st.names.ids ? t('receiver.dmr.not_in_file') : '');
  cell.append(el('span', 'cs-dmr-name', line));
  return cell;
}

function tgCell(c) {
  const cell = el('span', 'cs-dmr-tg', t('receiver.dmr.tg', { tg: c.tg }));
  if (c.tg_name) cell.append(el('span', 'cs-dmr-tgname', ` ${c.tg_name}`));
  return cell;
}

function tags(c) {
  return [c.emergency && 'receiver.dmr.emergency', c.encrypted && 'receiver.dmr.encrypted', c.private && 'receiver.dmr.private']
    .filter(Boolean).map((k) => el('span', 'cs-dmr-tag', t(k)));
}

function slotRow(n) {
  const c = st.slots[String(n)];
  const row = el('div', `cs-dmr-slot${c ? ' on' : ''}${c && (c.encrypted || c.emergency) ? ' warn' : ''}${D.muted(st.hear, n) ? ' mute' : ''}`);
  row.append(el('span', 'cs-dmr-ts', t(SLOT[n])));
  if (!c) {
    const last = D.lastOn(st.calls, n);
    row.append(el('span', 'cs-dmr-idle', last ? t('receiver.dmr.idle_last', { time: D.clock(last.start) }) : t('receiver.dmr.idle')), el('span'));
    return row;
  }
  const who = whoCell(c);
  who.firstChild.append(...tags(c));
  const right = el('span', 'cs-dmr-r');
  right.append(tgCell(c), el('br'), document.createTextNode(`${D.dur(c.dur)} · ${t('receiver.dmr.cc', { cc: c.cc ?? '—' })}`));
  row.append(who, right);
  return row;
}

function callRow(c) {
  const row = el('div', `cs-dmr-row${c === st.fresh ? ' cs-dmr-new' : ''}`);
  const who = whoCell(c);
  who.className = 'cs-dmr-c';
  who.prepend(...tags(c));
  row.append(el('span', 'cs-dmr-m', D.clock(c.start)), el('span', 'cs-dmr-m', t(SLOT[c.slot])), tgCell(c), who,
    el('span', 'cs-dmr-m', D.dur(c.dur)));
  return row;
}

function paint() {
  if (!st.on) return;
  const word = D.state(st.decoding, st.slots);
  const sw = $('cs-dmr-state');
  sw.textContent = t(STATE[word]);
  sw.className = `cs-read cs-dmr-state ${{ voice: 'g', encrypted: 'a', emergency: 'r', off: 'a' }[word] || ''}`;
  $('cs-dmr-names').textContent = st.names && st.names.ids ? t('receiver.dmr.names', { n: st.names.ids }) : t('receiver.dmr.no_names');
  $('cs-dmr-hear').querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === st.hear)));
  $('cs-dmr-slots').replaceChildren(slotRow(1), slotRow(2));
  const list = $('cs-dmr-list');
  list.replaceChildren(...(st.calls.length ? st.calls.map(callRow) : [el('div', 'cs-dmr-empty', t('receiver.dmr.none'))]));
  st.fresh = null;
  const dial = $('cs-dmr-dial'), busy = D.dial(st.slots);
  dial.replaceChildren(...(busy.length ? busy.flatMap((b) => [el('span', 'cs-dmr-ts', t(SLOT[b.slot])),
    el('span', 'cs-dmr-tg', t('receiver.dmr.tg', { tg: b.tg })), document.createTextNode(` · ${b.call || t('receiver.dmr.id', { id: b.src })}  `)])
    : [el('span', 'cs-dmr-idle', t('receiver.dmr.no_call'))]));
}
