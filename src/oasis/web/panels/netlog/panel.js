// The NET LOGGER panel: who checked into this net, in the order they called.
//
// Written by the operator and the only table an operator edits; the one that
// leaves the station as paper. The decisions live in model.js (pure, tested);
// export, import, print and the toolbar live in io.js. This file is the panel:
// the form, the table, persistence and the callsign lookup.
//
// Every id is namespaced nl- and every lookup goes through q(), scoped to this
// panel, so the module cannot reach another panel's elements even by accident.
// No inline handlers: listeners are delegated off data- attributes.

import * as ADIF from '/js/adif.js';
import { toast } from '/js/form-backup.js';
import { formatDate, t } from '/js/texts.js';
import { confirmPress } from '/js/two-press.js';
import { keepWidest, widest } from '/js/widest.js';
import * as io from './io.js';
import {
  adoptDecision, callPrefix, fccCase, HEADER_IDS, lev, netState, rstText, sortRows,
  startTimeFor, tagText, UPPER_IDS,
} from './model.js';

const RST_DEFAULT = '59';       // what a net check-in gets unless told otherwise
const LOOKUP = '/api/lookup';
const STORE_KEY = 'net-log';
const SAVE_DEBOUNCE_MS = 800;   // typing a net name is one write, not twenty

const st = {
  el: null, rows: [], seq: 0, lastCall: '', found: null, lookup: null,
  sortCol: 'seq', sortDir: 1, version: '',
  // Whether a callsign lookup exists on this station (the US pack's FCC index).
  // Without one the panel never asks, so no row is ever marked "not found".
  canLookup: false,
  // saveOk starts true so the first failure is a transition and toasts once.
  saveTimer: null, saveOk: true,
};

const q = (id) => (st.el ? st.el.querySelector(`#nl-${id}`) : null);
const val = (id) => { const e = q(id); return e ? e.value : ''; };
const x = (s) => String(s === undefined || s === null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const xv = (s) => x(s).replace(/"/g, '&quot;');

// Uppercase a box without moving the caret. Reassigning .value re-homes the
// caret to the end, which makes fixing one letter mid-field maddening; the
// early return means only a keystroke that changes something pays for it.
function forceUpper(el) {
  if (!el) return;
  const up = el.value.toUpperCase();
  if (up === el.value) return;
  const a = el.selectionStart;
  const b = el.selectionEnd;
  el.value = up;
  if (a !== null && a !== undefined && el.setSelectionRange) {
    try { el.setSelectionRange(a, b); } catch (_) { /* not a text input */ }
  }
}

// ── Header ───────────────────────────────────────────────────────────────────

export function headerValues() {
  const header = {};
  HEADER_IDS.forEach((id) => { header[id] = val(id); });
  // Whether Mode is still tracking the frequency travels with the value; store
  // only the value and a derived "FM" comes back looking like a deliberate choice.
  const nm = q('nm');
  header.nmAuto = !!(nm && nm.dataset.auto === '1');
  return header;
}

// Mode is derived from the frequency until the operator types in the box; a net
// on an HF FM or digital frequency is exactly where the derivation is wrong.
function syncMode() {
  const nm = q('nm');
  if (!nm || nm.dataset.auto !== '1') return;
  nm.value = ADIF.modeFor(ADIF.parseFreqMHz(val('nf')));
}

// An older snapshot has no nmAuto: a stored mode was typed, a missing one was not.
function applyHeaderMode(header) {
  const nm = q('nm');
  if (!nm) return;
  nm.dataset.auto = (header.nmAuto !== undefined ? header.nmAuto : !header.nm) ? '1' : '';
  syncMode();
}

// The one place a stored header reaches the boxes (localStorage, the station's
// copy, a CSV import, a snapshot restore). `replace` is for a snapshot restore,
// which brings blanks back too; the others only fill. `rows` is the log arriving
// with the header, so Start resolves against it (startTimeFor).
export function applyHeader(header, replace, rows) {
  const nt = rows ? startTimeFor(header, rows) : header.nt;
  HEADER_IDS.forEach((id) => {
    const el = q(id);
    if (!el) return;
    const v = id === 'nt' ? nt : header[id];
    if (v) el.value = v;
    else if (replace) el.value = '';
  });
  UPPER_IDS.forEach((id) => forceUpper(q(id)));
  applyHeaderMode(header);
}

// Date and Start are stamped on first open of a net and then left alone; an
// operator who opened the panel early retypes them in a few keystrokes.
function stampNet() {
  return [['nd', `${new Date().toISOString().slice(0, 10)} UTC`], ['nt', utcNow()]]
    .filter(([id, value]) => { const box = q(id); if (box.value) return false; box.value = value; return true; }).length > 0;
}

// CLEAR starts a new net: every NET box blank, Mode following the frequency
// again, Date and Start stamped now.
export function newNet() {
  applyHeader({}, true);
  stampNet();
  renderIdentity();
}

export function renderIdentity() {
  const meta = q('identity');
  if (!meta) return;
  const bits = [val('nn'), val('nf'), val('nc')].map((s) => (s || '').trim()).filter(Boolean);
  meta.textContent = bits.length ? bits.join(' · ') : '—';
  paintState();
}

// The bar's first cell: the net's state in its box.
const STATE_CLASS = { ready: 'none', open: 'up', closed: 'plain' };
const STATE_TEXT = { ready: 'netlog.state.ready', open: 'netlog.state.open', closed: 'netlog.state.closed' };
function paintState() {
  const box = q('state');
  if (!box) return;
  const s = netState(st.rows, val('nc'), (time) => t('netlog.closed_note', { time }));
  box.textContent = t(STATE_TEXT[s]);
  box.className = `con-badge con-box ${STATE_CLASS[s]}`;
}

// ── Persistence ──────────────────────────────────────────────────────────────
// Two writes. localStorage is written synchronously on every change, so a lost
// network or a stopped server cannot cost a check-in; the station write is what
// survives a cleared browser and shows on every screen. adoptStation() decides
// which wins at load, the only moment they can disagree.

function saveLocal() {
  const doc = { rows: st.rows, seq: st.seq, header: headerValues() };
  try { localStorage.setItem(STORE_KEY, JSON.stringify(doc)); } catch (_) { /* full or disabled */ }
  return doc;
}

function persist() {
  saveToStation(saveLocal());
}

function saveToStation(doc) {
  if (st.saveTimer) clearTimeout(st.saveTimer);
  st.saveTimer = setTimeout(async () => {
    st.saveTimer = null;
    let ok = false;
    try {
      const r = await fetch('/api/net-log', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
        body: JSON.stringify(doc),
      });
      const d = await r.json().catch(() => ({}));   // read on every path
      ok = r.ok && d.ok !== false;
    } catch (_) { ok = false; }
    // Only on a transition: told once that the station stopped taking the log,
    // and once when it starts again.
    if (ok && !st.saveOk) toast(t('netlog.toast.saving_again'));
    if (!ok && st.saveOk) {
      toast(t('netlog.toast.not_saving'), true);
    }
    st.saveOk = ok;
  }, SAVE_DEBOUNCE_MS);
}

function loadPersisted() {
  let raw;
  try { raw = localStorage.getItem(STORE_KEY); } catch (_) { return; }
  if (!raw) return;
  try {
    const data = JSON.parse(raw);
    if (data.header) applyHeader(data.header, false, data.rows);
    if (data.rows && data.rows.length) {
      st.seq = data.seq || 0;
      st.rows = data.rows.slice();
    }
  } catch (_) { /* a corrupt snapshot is not worth an empty panel */ }
}

// Which copy wins at load. The station is the shared truth: its document is
// adopted, header included, and replaces whatever this browser held. The one
// exception is a browser holding CHECK-INS the station has never seen: those are
// pushed up (the migration path) and the operator is told. A browser holding
// only a header is not a log; it does not reach the station. A divergent local
// log is stashed under net-log:replaced first: nothing else can regenerate it.
// Returns false when the station could not be reached (keep the local copy).
async function adoptStation() {
  let d;
  try {
    const r = await fetch('/api/net-log', { cache: 'no-store' });
    d = await r.json();
  } catch (_) {
    return false;   // unreachable station: the panel already works from localStorage
  }
  if (!d || d.ok === false) return false;
  const theirs = d.rows || [];
  const call = adoptDecision(st.rows.length, theirs.length);
  if (call.action === 'push') {
    persist();
    toast(t('netlog.toast.copied_up', { n: st.rows.length }));
    return true;
  }
  if (call.stash) {
    try {
      localStorage.setItem(`${STORE_KEY}:replaced`,
        JSON.stringify({ rows: st.rows, seq: st.seq, header: headerValues() }));
    } catch (_) { /* the stash is insurance, not a precondition */ }
  }
  st.rows = theirs.slice();
  st.seq = d.seq || 0;
  applyHeader(d.header || {}, true, theirs);
  saveLocal();
  return true;
}

// ── The table ────────────────────────────────────────────────────────────────

const utcNow = () => `${new Date().toISOString().slice(11, 16)}Z`;

// The net's own day as YYYY-MM-DD. A check-in is a clock reading with no day,
// and the only honest day is the net's Date box: today's date is wrong for an
// imported or reloaded net, by exactly an hour across a DST boundary.
export function netDayISO() {
  const ymd = ADIF.parseDate(val('nd'));
  if (!ymd) return new Date().toISOString().slice(0, 10);
  return `${ymd.slice(0, 4)}-${ymd.slice(4, 6)}-${ymd.slice(6, 8)}`;
}

function utcToLocal(utcStr) {
  if (!utcStr) return '';
  const digits = String(utcStr).replace(/\D/g, '');
  if (digits.length !== 4 && digits.length !== 6) return '';
  const d = new Date(`${netDayISO()}T${digits.slice(0, 2)}:${digits.slice(2, 4)}:00Z`);
  if (Number.isNaN(d.getTime())) return '';
  return formatDate(d, { hour: '2-digit', minute: '2-digit', hour12: false });
}

function rowHtml(e) {
  const nofcc = e.fcc === false;
  return `<td>${e.seq}</td><td>${x(e.utc)}</td><td>${x(utcToLocal(e.utc))}</td>`
    + `<td class="nl-c-call${nofcc ? ' nl-nofcc' : ''}">${x(e.call)}`
    + `${nofcc ? `<span class="nl-nofcc-mark" title="${xv(t('netlog.nofcc.title'))}"> ?</span>` : ''}</td>`
    + `<td>${x(e.name)}</td><td>${x(e.city)}</td><td>${x(e.state)}</td><td>${x(e.grid)}</td>`
    + `<td>${x(rstText(e))}</td><td class="nl-notes">${x(e.notes)}</td>`
    + '<td class="nl-acts">'
    + `<button type="button" class="sbtn nav nl-rowbtn" data-act="edit" data-seq="${e.seq}">${x(t('netlog.row.edit'))}</button> `
    + `<button type="button" class="sbtn cancel nl-rowbtn" data-act="del" data-seq="${e.seq}">${x(t('netlog.row.delete'))}</button>`
    + '</td>';
}

function editHtml(e) {
  const inp = (id, v, w, title) => `<input class="nl-edit" data-f="${id}" value="${xv(v)}"`
    + `${w ? ` style="width:${w}"` : ''}${title ? ` title="${title}"` : ''}>`;
  return `<td>${e.seq}</td><td>${inp('utc', e.utc, '62px')}</td>`
    + `<td class="nl-dim">${x(utcToLocal(e.utc))}</td>`
    + `<td>${inp('call', e.call, '75px')}</td><td>${inp('name', e.name, '130px')}</td>`
    + `<td>${inp('city', e.city, '105px')}</td><td>${inp('state', e.state, '32px')}</td>`
    + `<td>${inp('grid', e.grid, '52px')}</td>`
    + `<td class="nl-nowrap">${inp('rstS', e.rstS, '30px', xv(t('netlog.row.rst_sent.title')))} / `
    + `${inp('rstR', e.rstR, '30px', xv(t('netlog.row.rst_rcvd.title')))}</td>`
    + `<td class="nl-notes">${inp('notes', e.notes, '')}</td>`
    + '<td class="nl-acts">'
    + `<button type="button" class="sbtn ok nl-rowbtn" data-act="save" data-seq="${e.seq}">${x(t('netlog.row.save'))}</button> `
    + `<button type="button" class="sbtn cancel nl-rowbtn" data-act="cancel" data-seq="${e.seq}">${x(t('netlog.row.cancel'))}</button>`
    + '</td>';
}

function rebuildTable() {
  const tb = q('tbody');
  if (!tb) return;
  sortRows(st.rows, st.sortCol, st.sortDir);
  tb.innerHTML = st.rows.length
    ? st.rows.map((e) => `<tr data-seq="${e.seq}">${rowHtml(e)}</tr>`).join('')
    : `<tr><td colspan="11" class="nl-empty">${x(t('netlog.empty'))}</td></tr>`;
  // del becomes CONFIRM on its first press: every del as wide as the wider word.
  const del = tb.querySelector('[data-act="del"]');
  if (del) {
    widest(del, ['netlog.row.delete', 'netlog.confirm']);
    tb.querySelectorAll('[data-act="del"]').forEach((b) => { b.style.minWidth = del.style.minWidth; });
  }
}

function renderSortArrows() {
  st.el.querySelectorAll('th[data-sort]').forEach((th) => {
    th.classList.remove('nl-asc', 'nl-desc');
    if (th.getAttribute('data-sort') === st.sortCol) {
      th.classList.add(st.sortDir === 1 ? 'nl-asc' : 'nl-desc');
    }
  });
}

function updateCount() {
  const c = q('count');
  const n = st.rows.length;
  if (c) c.textContent = String(n);
  paintState();
  const tag = document.getElementById('netlog-tab-tag');
  if (tag) tag.textContent = tagText(n);
}

// Redraw the table and the counts without saving anything.
function redraw() {
  rebuildTable();
  updateCount();
}

// Everything that follows a change to the rows, in one call, so a new caller
// cannot save rows and forget the tab tag.
export function afterChange() {
  redraw();
  persist();
}

function sortBy(col) {
  if (st.sortCol === col) st.sortDir *= -1;
  else { st.sortCol = col; st.sortDir = 1; }
  renderSortArrows();
  rebuildTable();
}

// ── Check-in ─────────────────────────────────────────────────────────────────

// Back to the default rather than sticky: a report for one weak station must
// not ride along onto the next twenty check-ins.
function resetRST() {
  const s = q('frs');
  const r = q('frr');
  if (s) s.value = RST_DEFAULT;
  if (r) r.value = RST_DEFAULT;
}

function hideSuggestions() {
  const el = q('suggest');
  if (el) { el.classList.remove('nl-open'); el.innerHTML = ''; }
}

function setStatus(txt, cls) {
  const s = q('lkstat');
  if (!s) return;
  s.textContent = txt;
  s.className = `nl-lkstat ${cls || ''}`;
  if (txt !== t('netlog.lookup.not_found')) hideSuggestions();
}

function clearFill() {
  ['fn', 'fci', 'fs', 'fg'].forEach((id) => {
    const el = q(id);
    if (el) { el.value = ''; el.classList.remove('nl-filled'); }
  });
}

function autoFill(r) {
  const set = (id, v) => {
    const el = q(id);
    if (!el) return;
    el.value = v || '';
    if (v) el.classList.add('nl-filled');
  };
  set('fn', fccCase(r.name));
  set('fci', fccCase(r.city));
  set('fs', r.state);
  set('fg', r.grid);
  const fc = q('fc');
  if (fc) {
    fc.dataset.lat = r.lat === undefined || r.lat === null ? '' : r.lat;
    fc.dataset.lon = r.lon === undefined || r.lon === null ? '' : r.lon;
  }
}

async function lookup(call) {
  const r = await fetch(`${LOOKUP}?callsign=${encodeURIComponent(call)}`);
  return r.json();
}

async function suggestCallsigns(typed) {
  if (typed.length < 2) return;
  try {
    const d = await lookup(`${callPrefix(typed)}*`);
    if (!d.ok || !d.prefix || !d.results || !d.results.length) { hideSuggestions(); return; }
    const ranked = d.results.filter((r) => r.callsign)
      .map((r) => ({ call: r.callsign, name: r.name, dist: lev(typed, r.callsign) }))
      .sort((a, b) => a.dist - b.dist).slice(0, 10);
    const el = q('suggest');
    if (!ranked.length || !el) { hideSuggestions(); return; }
    el.innerHTML = ranked.map((r) => `<div class="nl-sug" data-call="${xv(r.call)}">`
      + `<span class="nl-sug-call">${x(r.call)}</span>`
      + `<span class="nl-sug-name">${x(fccCase(r.name))}</span></div>`).join('');
    el.classList.add('nl-open');
  } catch (_) { hideSuggestions(); }
}

// Held on st so logCheckin() can wait for it: pressing + Log check-in blurs the
// callsign field, which starts a lookup, and the row must not be built before
// the answer arrives.
function doLookup() {
  const fc = q('fc');
  if (!fc || !st.canLookup) return Promise.resolve();
  const call = fc.value.trim();
  if (!call || call === st.lastCall) return Promise.resolve();
  st.lastCall = call;
  st.found = null;
  setStatus(t('netlog.lookup.busy'), '');
  st.lookup = lookup(call).then((d) => {
    if (!d.ok) { setStatus(t('netlog.lookup.error'), 'nl-err'); return; }
    if (d.found) {
      st.found = true;
      autoFill(d.result);
      setStatus(t('netlog.lookup.found'), 'nl-ok');
      const fo = q('fo');
      if (fo) fo.focus();
    } else {
      st.found = false;
      setStatus(t('netlog.lookup.not_found'), 'nl-nf');
      suggestCallsigns(call);
    }
  }).catch(() => setStatus(t('netlog.lookup.unavailable'), 'nl-err'));   // st.found stays null: "could not ask"
  return st.lookup;
}

const nextSeq = () => (st.rows.length ? Math.max(...st.rows.map((r) => r.seq)) + 1 : 1);

// Any callsign goes in the log: a net logs what came over the air, and the
// lookup decorates a row, it never admits or refuses one.
function commitCheckin() {
  const fc = q('fc');
  if (!fc) return;
  const call = fc.value.trim();
  if (!call) { fc.focus(); return; }
  st.seq = nextSeq();
  st.rows.push({
    seq: st.seq, utc: utcNow(), call,
    name: val('fn').trim(), city: val('fci').trim(), state: val('fs').trim(),
    grid: val('fg').trim(), rstS: val('frs').trim(), rstR: val('frr').trim(),
    lat: fc.dataset.lat ? parseFloat(fc.dataset.lat) : null,
    lon: fc.dataset.lon ? parseFloat(fc.dataset.lon) : null,
    notes: val('fo').trim(), fcc: st.found,
  });
  afterChange();
  ['fc', 'fn', 'fci', 'fs', 'fg', 'fo'].forEach((id) => {
    const el = q(id);
    if (el) { el.value = ''; el.classList.remove('nl-filled'); }
  });
  resetRST();
  fc.dataset.lat = '';
  fc.dataset.lon = '';
  setStatus('', '');
  st.lastCall = '';
  st.found = null;
  st.lookup = null;
  fc.focus();
}

function logCheckin() {
  const fc = q('fc');
  if (!fc) return;
  if (!fc.value.trim()) { fc.focus(); return; }
  if (st.lookup) st.lookup.then(commitCheckin); else commitCheckin();
}

// Close the net: net control stamped as an ordinary last row ("Net closed at"),
// so it counts, exports and prints with no special case, and deleting it
// re-opens the net. The stamp lands first; a lookup only decorates it.
function closeNet(btn) {
  const ncs = val('nc').trim().toUpperCase();
  if (!ncs) {
    toast(t('netlog.toast.need_ncs'), true);
    const nc = q('nc');
    if (nc) nc.focus();
    return;
  }
  const time = utcNow();
  // A second press confirms (two-press.js, never a dialog); the first says what it will do.
  if (btn && !confirmPress(btn, t('netlog.confirm'), () => { btn.textContent = t('netlog.close'); })) {
    toast(t('netlog.confirm.close', { ncs, time }));
    return;
  }
  const row = {
    seq: nextSeq(), utc: time, call: ncs, name: '', city: '', state: '', grid: '',
    rstS: '', rstR: '', lat: null, lon: null, notes: t('netlog.closed_note', { time }), fcc: null,
  };
  st.rows.push(row);
  st.seq = row.seq;
  afterChange();
  if (!st.canLookup) return;
  lookup(ncs).then((d) => {
    if (!d.ok) return;
    row.fcc = !!d.found;
    if (d.found) {
      row.name = fccCase(d.result.name);
      row.city = fccCase(d.result.city);
      row.state = d.result.state || '';
      row.grid = d.result.grid || '';
      if (d.result.lat !== undefined && d.result.lat !== null) row.lat = d.result.lat;
      if (d.result.lon !== undefined && d.result.lon !== null) row.lon = d.result.lon;
    }
    afterChange();
  }).catch(() => { /* the stamp is already in the log; fcc stays null */ });
}

// ── Row editing ──────────────────────────────────────────────────────────────

const trFor = (seq) => st.el.querySelector(`#nl-tbody tr[data-seq="${seq}"]`);
const rowFor = (seq) => st.rows.find((r) => r.seq === seq);

function editRow(seq) {
  const e = rowFor(seq);
  const tr = trFor(seq);
  if (!e || !tr) return;
  tr.className = 'nl-editing';
  tr.innerHTML = editHtml(e);
  const first = tr.querySelector('[data-f="call"]');
  if (first) first.focus();
}

function cancelEdit(seq) {
  const e = rowFor(seq);
  const tr = trFor(seq);
  if (!e || !tr) return;
  tr.className = '';
  tr.innerHTML = rowHtml(e);
}

function saveRow(seq) {
  const e = rowFor(seq);
  const tr = trFor(seq);
  if (!e || !tr) return;
  const f = (name) => { const el = tr.querySelector(`[data-f="${name}"]`); return el ? el.value.trim() : ''; };
  const oldCall = e.call;
  const newCall = f('call').toUpperCase();
  Object.assign(e, {
    utc: f('utc'), call: newCall, name: f('name'), city: f('city'), state: f('state'),
    grid: f('grid'), rstS: f('rstS'), rstR: f('rstR'), notes: f('notes'),
  });
  // e.traffic is untouched: a row from an archived CSV can still carry it.
  // A changed callsign is a different station, so its lookup state is re-asked.
  let done = Promise.resolve();
  if (newCall && newCall !== oldCall) {
    e.fcc = null;
    if (st.canLookup) {
      done = lookup(newCall).then((d) => {
        if (!d.ok) return;
        e.fcc = !!d.found;
        if (!d.found) return;
        e.name = d.result.name ? fccCase(d.result.name) : e.name;
        e.city = d.result.city ? fccCase(d.result.city) : e.city;
        e.state = d.result.state || e.state;
        e.grid = d.result.grid || e.grid;
        if (d.result.lat !== undefined && d.result.lat !== null) e.lat = d.result.lat;
        if (d.result.lon !== undefined && d.result.lon !== null) e.lon = d.result.lon;
      }).catch(() => { e.fcc = null; });
    }
  }
  done.then(afterChange);
}

function deleteRow(seq, btn) {
  const e = rowFor(seq);
  if (!e) return;
  if (btn && !confirmPress(btn, t('netlog.confirm'), () => { btn.textContent = t('netlog.row.delete'); })) {
    toast(t('netlog.confirm.delete', { call: e.call }));
    return;
  }
  st.rows.splice(st.rows.indexOf(e), 1);
  // Renumber in arrival order (UTC, then old seq), not in the table's sort order.
  st.rows.sort((a, b) => (a.utc < b.utc ? -1 : a.utc > b.utc ? 1 : a.seq - b.seq));
  st.rows.forEach((r, i) => { r.seq = i + 1; });
  afterChange();
}

// ── Wiring ───────────────────────────────────────────────────────────────────

function wire() {
  HEADER_IDS.forEach((id) => {
    const el = q(id);
    if (!el) return;
    const upper = UPPER_IDS.includes(id);
    el.addEventListener('input', () => {
      if (upper) forceUpper(el);   // before persist(), so what is stored is what is shown
      persist();
      renderIdentity();
    });
  });
  const nm = q('nm');
  nm.dataset.auto = '1';
  nm.addEventListener('input', () => { nm.dataset.auto = ''; });
  q('nf').addEventListener('input', syncMode);

  const fc = q('fc');
  fc.addEventListener('input', () => {
    forceUpper(fc);
    clearFill();          // the previous answer was about a different callsign
    setStatus('', '');
    st.lastCall = '';
    st.found = null;
    st.lookup = null;
    fc.dataset.lat = '';
    fc.dataset.lon = '';
    hideSuggestions();
  });
  fc.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); doLookup(); }
    if (e.key === 'Tab' && fc.value && fc.value !== st.lastCall) doLookup();
  });
  fc.addEventListener('blur', () => {
    // Delayed: a mousedown on a suggestion fires blur first.
    setTimeout(hideSuggestions, 150);
    if (fc.value && fc.value !== st.lastCall) doLookup();
  });
  q('fo').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); logCheckin(); }
  });
  q('log-btn').addEventListener('click', logCheckin);
  q('close-btn').addEventListener('click', (ev) => closeNet(ev.currentTarget));
  keepWidest(q('close-btn'), ['netlog.close', 'netlog.confirm']);
  q('suggest').addEventListener('mousedown', (ev) => {
    const item = ev.target.closest('.nl-sug');
    if (!item) return;
    hideSuggestions();
    fc.value = item.getAttribute('data-call');
    st.lastCall = '';
    doLookup().then(() => { const n = q('fn'); if (n) n.focus(); });
  });
  st.el.querySelector('#nl-table thead').addEventListener('click', (ev) => {
    const th = ev.target.closest('th[data-sort]');
    if (th) sortBy(th.getAttribute('data-sort'));
  });
  const tb = q('tbody');
  // Enter commits a row being edited, Escape abandons it.
  tb.addEventListener('keydown', (ev) => {
    if (ev.key !== 'Enter' && ev.key !== 'Escape') return;
    const tr = ev.target.closest('.nl-edit') && ev.target.closest('tr[data-seq]');
    if (!tr) return;
    ev.preventDefault();
    const seq = parseInt(tr.getAttribute('data-seq'), 10);
    if (ev.key === 'Enter') saveRow(seq); else cancelEdit(seq);
  });
  tb.addEventListener('click', (ev) => {
    const btn = ev.target.closest('button[data-act]');
    if (!btn) return;
    const seq = parseInt(btn.getAttribute('data-seq'), 10);
    ({ edit: editRow, del: deleteRow, save: saveRow, cancel: cancelEdit })[btn.dataset.act](seq, btn);
  });
}

// What io.js needs from the panel: the rows, and the ways to change them.
export const panel = {
  get rows() { return st.rows; },
  set rows(v) { st.rows = v; },
  get seq() { return st.seq; },
  set seq(v) { st.seq = v; },
  get version() { return st.version; },
  get el() { return st.el; },
  val,
};

async function capabilities() {
  try {
    const r = await fetch('/api/layout', { cache: 'no-store' });
    const d = await r.json();
    return new Set(d.capabilities || []);
  } catch (_) { return new Set(); }
}

export async function mount(el) {
  st.el = el;
  resetRST();
  loadPersisted();   // drawn at once from this browser, so a lost network costs nothing
  wire();
  const caps = await capabilities();
  st.canLookup = caps.has('callsign_lookup');
  io.wire(caps);
  renderSortArrows();
  redraw();
  await adoptStation();
  const stamped = stampNet();
  syncMode();
  renderIdentity();
  redraw();
  if (stamped) persist();
  try {
    const r = await fetch('/api/version', { cache: 'no-store' });
    st.version = (await r.json()).version || '';
  } catch (_) { /* the ADIF header simply omits PROGRAMVERSION */ }
}

export function show() { st.el.dataset.visible = '1'; }
export function hide() { st.el.dataset.visible = ''; }
