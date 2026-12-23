// MONITOR's SCRIBE window (the receiver.scribe option), in D's spot left of the scope
// (the DMR card's in DMR): oasis-scribe's /events on 8086. One line a transmission,
// growing while it goes on; any word corrected by a click (still talking too), a whole
// line by the pencil once it ends, on the station for every screen (decided 2026-10-22).
// Two things apart (the maintainer, 2026-10-22): the bar's one button, OPEN/CLOSE, shows
// the window, this screen's own choice; START/STOP inside writes, the station's. STOP
// leaves the lines to correct and SAVE; closed while writing it goes on writing. What
// SCRIBE is doing is the window's word (LISTENING, HEARING, WRITING), never the bar's.
// Text from the air and from screens is set as text, never markup.

import { toast } from '/js/form-backup.js';
import { t } from '/js/texts.js';
import { confirmPress } from '/js/two-press.js';
import * as S from './scribe-model.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const STATE = { off: 'receiver.scribe.state.off', paused: 'receiver.scribe.state.paused',
  listening: 'receiver.scribe.state.listening', hearing: 'receiver.scribe.state.hearing',
  writing: 'receiver.scribe.state.writing' };
const PENCIL = '<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true" focusable="false"><path d="M11.4 1.6 14.4 4.6 5.4 13.6H2.4v-3z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M9.4 3.6 12.4 6.6" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>';
const OPEN_KEY = 'oasis_scribe_open';
const st = { root: null, port: 8086, installed: false, monitor: false, show: false, es: null, on: false, writing: false,
  open: (() => { try { return localStorage.getItem(OPEN_KEY) === '1'; } catch { return false; } })(),
  lines: [], growing: new Map(), live: null, ended: new Set(), tick: null, editing: null, pop: null, words: null };
const $ = (id) => (st.root && st.root.querySelector(`#${id}`)) || document.getElementById(id);

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

export function mount(root) {
  st.root = root;
  const power = $('cs-scribe-power');
  power.addEventListener('click', () => {
    if (st.on && !confirmPress(power, t('receiver.scribe.stop_confirm'), paintPower)) return;
    send('/api/receiver/scribe', { on: !st.on });
  });
  $('cs-scribe-save').addEventListener('click', () => { location.href = '/api/receiver/scribe/save'; });
  $('cs-scribe-view').addEventListener('click', () => view(!st.open));
  const clear = $('cs-scribe-clear');
  clear.addEventListener('click', () => {
    if (!confirmPress(clear, t('receiver.scribe.stop_confirm'), () => { clear.textContent = t('receiver.scribe.clear'); })) return;
    clear.textContent = t('receiver.scribe.clear');
    send('/api/receiver/scribe/clear', {});
  });
  $('cs-scribe-list').addEventListener('click', onList);
  $('cs-scribe-list').addEventListener('input', (e) => { if (e.target.matches('[data-ed]')) fit(e.target); });
}

/** From the receiver's status: the option installed (the bar's cell, the stream), and
 *  whether MONITOR is in a mode SCRIBE has the spot in (any but DMR). */
export function show(installed, port, monitorWrites) {
  if (port) st.port = port;
  st.monitor = monitorWrites;
  if (installed !== st.installed) {
    st.installed = installed;
    $('cs-scribe-cell').hidden = !installed;
    if (installed) connect(); else disconnect();
  }
  place();
}

// OPEN / CLOSE: this screen's window, remembered here; writing is left as it is.
function view(open) {
  st.open = open;
  try { localStorage.setItem(OPEN_KEY, open ? '1' : '0'); } catch { /* private window: this page only */ }
  place();
}

// The window takes half of the scope's row while open here, in any mode but DMR (DMR's card has it).
function place() {
  const show = st.installed && st.open && st.monitor;
  if (show !== st.show) {
    st.show = show;
    $('cs-scribe').hidden = !show;
    window.dispatchEvent(new Event('resize'));          // the scope redraws at its new width
  }
  paintPower();
}

async function send(url, body) {
  try {
    const r = await fetch(url, { method: 'POST', headers: HEADERS, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.ok === false) throw new Error(d.error || `HTTP ${r.status}`);
    return d;
  } catch (e) {
    toast(e.message, true);             // seen even with the card hidden (a START that failed)
    return null;
  }
}

function connect() {
  disconnect();
  const es = new EventSource(`${location.protocol}//${location.hostname}:${st.port}/events`);
  st.es = es;
  es.onmessage = (m) => { try { take(JSON.parse(m.data)); } catch { /* a bad event: the next one */ } };
}

function disconnect() {
  if (st.es) st.es.close();
  st.es = null;
}

function take(e) {
  if (e.kind === 'hello') {
    st.on = e.on; st.writing = e.writing; st.words = e.words || null;
    st.lines = e.lines || [];
    st.growing = new Map((e.growing || []).map((g) => [g.id, g]));
    st.ended = new Set(e.ended || []);
    hearing(e.heard ? { id: e.heard, t0: Date.now() } : null);
  } else if (e.kind === 'state') {
    st.on = e.on; st.writing = e.writing;
    if (!st.writing) hearing(null);
  } else if (e.kind === 'words') {
    st.words = e.words;                                  // read again at START
    return;
  } else if (e.kind === 'open') {
    hearing({ id: e.id, t0: Date.now() });
    return;
  } else if (e.kind === 'end') {                          // the squelch, a tone or STOP: written next
    st.ended.add(e.id);
    if (st.live && st.live.id === e.id) hearing(null); else paintLive();
    return;
  } else if (e.kind === 'piece') {
    st.growing.set(e.line.id, e.line);
  } else if (e.kind === 'line') {
    const id = e.line ? e.line.id : e.id;
    st.ended.delete(id);
    if (st.live && st.live.id === id) hearing(null); else paintLive();   // never the next over's word
    if (e.line) { st.growing.delete(e.line.id); st.lines.push(e.line); } else st.growing.delete(e.id);
  } else if (e.kind === 'clear') {
    st.lines = [];                                       // deleted on the station too: all or nothing
    st.growing.clear();
    st.ended.clear();
    hearing(null);
  } else if (e.kind === 'gone') {
    st.lines = st.lines.filter((l) => l.id !== e.id);
  } else if (e.kind === 'fix') {
    const i = st.lines.findIndex((l) => l.id === e.line.id);
    if (i >= 0) st.lines[i] = e.line;
  } else {
    return;
  }
  place();
  paint();
}

// HEARING while an over goes on (counting), else WRITING while an ended one is with Whistle: the window's word.
function hearing(h) {
  st.live = h;
  clearInterval(st.tick);
  if (h) st.tick = setInterval(paintLive, 500);
  paintLive();
}

function paintLive() {
  const el = $('cs-scribe-state');
  if (!el) return;
  const word = S.state(st.on, st.writing, Boolean(st.live), st.ended.size > 0);
  el.textContent = word === 'hearing' ? t('receiver.scribe.hearing', { s: Math.round((Date.now() - st.live.t0) / 1000) })
    : t(STATE[word]);
  el.className = `cs-read cs-scr-state ${word === 'hearing' ? 'a' : word === 'listening' || word === 'writing' ? 'g' : ''}`;
}

function paintPower() {
  const v = $('cs-scribe-view');
  if (v) {
    v.textContent = t(st.show ? 'receiver.scribe.close' : 'receiver.scribe.open');
    v.className = `sbtn ${st.show ? 'close' : 'nav'}`;
    v.disabled = st.show && st.on;                       // not closed while it writes: STOP first
  }
  const b = $('cs-scribe-power');
  if (!b || b.dataset.armed) return;
  b.textContent = t(st.on ? 'receiver.scribe.stop' : 'receiver.scribe.start');
  b.className = `sbtn ${st.on ? 'cancel' : 'ok'}`;
}

function rowOf(l) {
  const row = el('div', `cs-scr-row${l.weak ? ' cs-scr-weak' : ''}`);
  row.dataset.id = l.id;
  row.append(el('span', 'cs-scr-m', l.t), el('span', 'cs-scr-m', Number(l.hz).toFixed(3)), el('span', 'cs-scr-m', S.dur(l.dur)),
    el('span', `cs-scr-m cs-scr-db${l.db >= 30 ? ' g' : l.db < 15 ? ' a' : ''}`, `+${Math.round(l.db || 0)} dB`));
  if (!l.more) {
    const tools = el('span', 'cs-scr-tools');
    const pen = el('button', 'cs-mem-edit cs-scr-pen');
    pen.type = 'button'; pen.innerHTML = PENCIL; pen.dataset.pen = l.id;
    pen.title = t('receiver.scribe.edit_tip'); pen.setAttribute('aria-label', t('receiver.scribe.edit_tip'));
    const x = el('button', 'cs-scan-ignore cs-scr-del', '×');      // SCAN's ×: deleted, two presses
    x.type = 'button'; x.dataset.del = l.id;
    x.title = t('receiver.scribe.delete_tip'); x.setAttribute('aria-label', t('receiver.scribe.delete_tip'));
    tools.append(pen, x);
    row.append(tools);
  }
  if (st.editing === l.id) {
    const box = el('div', 'cs-scr-ed');
    const ta = el('textarea');
    ta.value = S.plain(l.text); ta.spellcheck = false; ta.dataset.ed = l.id;
    ta.setAttribute('aria-label', t('receiver.scribe.edit_tip'));
    const btns = el('span', 'cs-scr-btns');
    const save = el('button', 'sbtn ok', t('receiver.scribe.edit_save')); save.type = 'button'; save.dataset.edK = 'save';
    const cancel = el('button', 'sbtn close', t('receiver.scribe.edit_cancel')); cancel.type = 'button'; cancel.dataset.edK = 'cancel';
    btns.append(save, cancel);
    box.append(ta, btns);
    row.append(box);
    return row;
  }
  const txt = el('div', 'cs-scr-txt');
  if (l.weak) txt.append(el('span', 'cs-scr-tag', t('receiver.scribe.weak')));
  if (l.edited || /\^/.test(l.text || '')) {
    const ed = el('span', 'cs-scr-tag cs-scr-edited', t('receiver.scribe.edited'));
    if (l.heard_marked) ed.title = t('receiver.scribe.as_heard', { text: S.plain(l.heard_marked) });
    txt.append(ed);
  }
  if (l.more) txt.append(el('span', 'cs-scr-tag', t('receiver.scribe.still')));
  (l.calls || []).forEach((c) => {
    const b = el('span', `cs-scr-call${c.speaker ? ' cs-scr-de' : ''}`, c.call);
    if (c.speaker) b.title = t('receiver.scribe.speaking');
    txt.append(b);
  });
  S.words(l.text).forEach((w, i) => {
    const span = el('span', `cs-scr-w${w.unsure ? ' cs-scr-u' : ''}${w.fixed ? ' cs-scr-fix' : ''}${w.heard != null ? ' cs-scr-gl' : ''}`, w.word);
    if (w.heard != null) { span.dataset.heard = w.heard; span.title = t('receiver.scribe.glossary_tip', { heard: w.heard }); }
    span.dataset.line = l.id; span.dataset.w = String(i);      // still talking too: the next pieces go after it
    txt.append(span, document.createTextNode(' '));
  });
  row.append(txt);
  return row;
}

// The list is drawn again on every event: a line being corrected keeps what was typed.
function paint() {
  const list = $('cs-scribe-list');
  if (!list) return;
  const ta = list.querySelector('[data-ed]');
  const kept = ta && { v: ta.value, a: ta.selectionStart, b: ta.selectionEnd, focus: document.activeElement === ta };
  const rows = S.merged(st.lines, [...st.growing.values()]).map(rowOf);
  list.replaceChildren(...rows);
  if (!rows.length) list.append(el('div', 'cs-scr-empty', t(st.on ? 'receiver.scribe.nothing' : 'receiver.scribe.off')));
  paintLive();
  const again = kept && list.querySelector('[data-ed]');
  if (again) {
    again.value = kept.v;
    if (kept.focus) { again.focus(); again.setSelectionRange(kept.a, kept.b); }
  }
  const box = list.querySelector('[data-ed]');
  if (box) fit(box);
}

// The edit box as tall as its text, growing as it is typed (the maintainer, 2026-10-22).
function fit(ta) {
  ta.style.height = 'auto';
  ta.style.height = `${ta.scrollHeight + 2}px`;
}

async function correct(id, text, word = null) {
  const d = await send('/api/receiver/scribe/correct', { id, text, word });
  if (d && d.line) {
    const i = st.lines.findIndex((l) => l.id === d.line.id);
    if (i >= 0) st.lines[i] = d.line;
    else if (st.growing.has(d.line.id)) st.growing.set(d.line.id, d.line);
  }
}

function onList(e) {
  const del = e.target.closest('[data-del]');
  if (del) {
    if (!confirmPress(del, t('receiver.scribe.stop_confirm'), () => { del.textContent = '×'; })) return;
    del.textContent = '×';                               // refused (the toast says why), it is a × again
    send('/api/receiver/scribe/delete', { id: del.dataset.del });
    return;
  }
  const pen = e.target.closest('[data-pen]');
  if (pen) { closePop(); st.editing = pen.dataset.pen; paint(); $('cs-scribe-list').querySelector('[data-ed]')?.focus(); return; }
  const k = e.target.closest('[data-ed-k]');
  if (k) {
    const ta = $('cs-scribe-list').querySelector('[data-ed]');
    const id = st.editing;
    st.editing = null;
    if (k.dataset.edK === 'save' && ta) correct(id, ta.value).then(paint); else paint();
    return;
  }
  const w = e.target.closest('[data-w]');
  if (w) openPop(w);
}

function closePop() { if (st.pop) st.pop.hidden = true; }

// A word: type the right one, or take a phonetic it may have been.
function openPop(span) {
  const id = span.dataset.line;
  const wi = Number(span.dataset.w);
  const word = span.textContent.replace(/[.,!?;:]+$/, '');
  if (!st.pop) {
    st.pop = el('div', 'cs-scr-pop');
    document.body.append(st.pop);
    document.addEventListener('mousedown', (e) => {
      if (st.pop && !st.pop.hidden && !st.pop.contains(e.target) && !e.target.closest('[data-w]')) closePop();
    });
  }
  const pop = st.pop;
  pop.replaceChildren();
  pop.append(el('span', 'cs-scr-pl', t('receiver.scribe.heard', { word })));
  const input = el('input');
  input.type = 'text'; input.value = word; input.spellcheck = false; input.setAttribute('aria-label', t('receiver.scribe.heard', { word }));
  pop.append(input);
  const apply = (v) => { closePop(); if (v.trim() && v.trim() !== word) correct(id, v.trim(), wi).then(paint); };
  if (span.dataset.heard != null) {                      // the glossary's: the heard word back in one press
    const back = el('button', 'sbtn nav', t('receiver.scribe.heard_back', { word: span.dataset.heard })); back.type = 'button';
    back.addEventListener('click', () => apply(span.dataset.heard));
    pop.append(back);
  }
  const lic = el('span', 'cs-scr-pl cs-scr-lic');
  pop.append(lic);
  const check = () => licence(S.callOf(input.value), lic);
  input.addEventListener('input', () => { clearTimeout(st.licT); st.licT = setTimeout(check, 400); });
  check();
  const sug = S.suggest(word, st.words);
  if (sug.length) {
    pop.append(el('span', 'cs-scr-pl', t('receiver.scribe.spelled_like')));
    const row = el('span', 'cs-scr-btns');
    sug.forEach((x) => {
      const b = el('button', 'sbtn nav', x.toUpperCase()); b.type = 'button';
      b.addEventListener('click', () => apply(x));
      row.append(b);
    });
    pop.append(row);
  }
  const row = el('span', 'cs-scr-btns');
  const ok = el('button', 'sbtn ok', t('receiver.scribe.correct')); ok.type = 'button';
  ok.addEventListener('click', () => apply(input.value));
  const add = el('button', 'sbtn nav', t('receiver.scribe.add_glossary')); add.type = 'button';
  add.title = t('receiver.scribe.add_glossary_tip');
  add.addEventListener('click', async () => {
    const v = input.value.trim();
    if (await send('/api/receiver/scribe/glossary/add', { term: v })) apply(v);
  });
  const close = el('button', 'sbtn close', t('receiver.scribe.edit_cancel')); close.type = 'button';
  close.addEventListener('click', closePop);
  row.append(ok, add, close);
  pop.append(row);
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') apply(input.value);
    if (e.key === 'Escape') closePop();
  });
  const r = span.getBoundingClientRect();
  pop.hidden = false;
  pop.style.left = `${Math.max(8, Math.min(r.left, document.documentElement.clientWidth - pop.offsetWidth - 8))}px`;
  pop.style.top = `${r.bottom + 4 + pop.offsetHeight > document.documentElement.clientHeight ? r.top - pop.offsetHeight - 4 : r.bottom + 4}px`;
  input.focus();
  input.select();
}

// A call typed in a word's pop-up, checked in the station's licence database (a
// country pack's /api/lookup) on edit only, never while hearing (decided 2026-10-23).
async function licence(call, out) {
  out.textContent = '';
  if (!call) return;
  let status = 0, answer = null;
  try {
    const r = await fetch(`/api/lookup?callsign=${encodeURIComponent(call)}`, { cache: 'no-store' });
    status = r.status;
    answer = await r.json().catch(() => null);
  } catch { /* no answer: no database here */ }
  const l = S.licence(call, status, answer);
  out.textContent = t(l.key, l.vars);
}

// Ctrl+Enter keeps a line being corrected, Escape leaves it.
document.addEventListener('keydown', (e) => {
  if (!e.target.matches || !e.target.matches('#cs-scribe-list [data-ed]')) return;
  if (e.key === 'Escape') { st.editing = null; paint(); }
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
    const id = st.editing;
    st.editing = null;
    correct(id, e.target.value).then(paint);
  }
});
