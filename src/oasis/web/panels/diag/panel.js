// DIAG: why a service is or is not running, and the evidence. /api/diag gives
// every service's gates and verdict (common/diag.py); the chosen one's journal,
// settings and host files are asked for when it is chosen. No timer: the rows
// are feed.js's, read again when the bus says a service, an intent or safety changed;
// the journal's new lines come by themselves while FOLLOW is on (follow.js).

import { subscribe, onStatus } from '/js/events.js';
import { deviceName, eventWords } from '/js/event-words.js';
import { linkBox } from '/js/link-box.js';
import { ask, asked } from '/js/panel-ask.js';
import { formatDate, t, serviceName } from '/js/texts.js';
import * as feed from './feed.js';
import * as tail from './follow.js';
import * as host from './host.js';
import * as installs from './installs.js';
import * as station from './station.js';
import { LADDER_MIN, clock, fileWord, firstDown, firstRow, gateLamps, ladderLamps, rowClass, sections, stateKey, timeline,
  unitClass, withLines } from './model.js';
import { answer as answerOf, day, name, say as sayOf } from './reading.js';
import { DEVICE_TEXT, FILE_TEXT, GATE_TEXT, GROUP_TEXT, HANDED_TEXT, KIND_TEXT, OWNER_TEXT,
  SECTION_TEXT, SHORT_TEXT } from './words.js';

// Each question's group (common/diag.py GROUP): by the question, never by its place (2.278.6: a ninth
// question shifted every heading after it).
const GATE_GROUP = { installed: 'setup', connected: 'hardware', present: 'hardware', operator: 'operator', safety: 'system',
  with: 'system', human: 'system', units: 'service', data: 'service' };
const FILE_CLASS = { as_started: 'up', as_generated: 'up', changed: 'warn', differs: 'warn', missing: 'down', unreadable: 'none' };
const MARK_CLASS = { '-': ' dg-minus', '+': ' dg-plus' };

const st = { el: null, rows: [], key: null, unit: null, file: null, level: 'all', since: 'start', shown: false, stale: true,
  boot: null, live: false, detail: null, journal: null, text: null, devices: new Map(),
  follow: true, tail: [], paint: null, view: 'services' };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const q = (id) => st.el.querySelector(`#dg-${id}`);
const row = () => st.rows.find((r) => r.key === st.key) || null;
const bare = (unit) => unit.replace(/\.service$/, '');
const hms = (unix) => formatDate(new Date(unix * 1000), { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });

async function get(path) {
  try {
    const r = await fetch(path, { cache: 'no-store' });
    const d = await r.json();
    return d.ok ? d : null;
  } catch (_) { return null; }
}

// -- the list ----------------------------------------------------------------------

function short(r) {
  if (r.verdict === 'running') return r.units.map((u) => (r.core ? u.unit : bare(u.unit))).join(' · ');
  if (r.verdict === 'down') {
    const u = firstDown(r);
    const retry = r.ladder && r.ladder.attempts ? ` · ${t('diag.ladder.attempt', { n: r.ladder.attempts })}` : '';
    return u ? `${bare(u.unit)} ${u.active}${retry}` : t('diag.short.down');
  }
  return t(SHORT_TEXT[r.verdict]);
}

function renderList() {
  const { groups, counts } = sections(st.rows, name);
  q('list').innerHTML = groups.map((g) => `<div class="dg-sec con-sec${g.owner === 'nothing' ? ' dg-dim' : ''}">`
    + `<span>${esc(t(SECTION_TEXT[g.owner]))}</span><span>${g.rows.length}</span></div>`
    + g.kinds.map((k) => `<div class="dg-kind">${esc(t(KIND_TEXT[k.kind]))}</div>`
      + k.rows.map((r) => `<div class="dg-row ${rowClass(r)}" role="option" tabindex="0" data-key="${esc(r.key)}"`
        + ` aria-selected="${r.key === st.key}"><b>${esc(name(r))}</b>`
        + `<i>${esc(t(stateKey(r)))}</i><span>${esc(short(r))}</span></div>`).join('')).join('')).join('');
  Object.entries(counts).forEach(([owner, n]) => { q(`n-${owner}`).textContent = n; });
  q('count').textContent = t('diag.count', { n: st.rows.length });
}

// -- WHY ---------------------------------------------------------------------------

const answer = (r, g) => answerOf(r, g, st.devices);
const say = (r) => sayOf(r, st.devices);

function ladder(r) {
  if (!r.ladder || !r.ladder.attempts || r.owner === 'running') return '';
  const next = r.ladder.next_s == null ? '' : ` · ${esc(t('diag.ladder.next', { next: clock(r.ladder.next_s) }))}`;
  return `<div class="dg-ladder"><div class="dg-lab">${esc(t('diag.ladder'))} <b>${esc(t('diag.ladder.attempt', { n: r.ladder.attempts }))}</b>${next}</div>`
    + ladderLamps(r.ladder.attempts).map((on, i) => `<div><div class="dg-lamp${on ? ' on' : ''}"></div>`
      + `<small>${LADDER_MIN[i]}${i === LADDER_MIN.length - 1 ? '+' : ''}</small></div>`).join('') + '</div>';
}

function renderWhy() {
  const r = row();
  if (!r) { q('why').innerHTML = ''; return; }
  const cls = rowClass(r);
  q('chosen').textContent = name(r);
  q('chosen-state').textContent = t(stateKey(r));
  q('chosen-state').className = `dg-k ${cls}`;
  q('why-h').innerHTML = r.held ? `${esc(t('diag.held'))} <span class="dg-k ${cls}">${esc(t(OWNER_TEXT[r.owner]))}</span>`
    : esc(t('diag.held.none'));
  const lamps = gateLamps(r);
  const groups = lamps.map((l) => GATE_GROUP[l.gate]);
  const heldGroup = r.held ? GATE_GROUP[r.held] : null;
  const heads = groups.map((g, i) => `<div class="dg-grp ${cls}${heldGroup === g ? ' hit' : ''}">`
    + `${i && groups[i - 1] === g ? '&nbsp;' : esc(t(GROUP_TEXT[g]))}</div>`).join('');
  const cells = lamps.map((g) => `<div class="dg-gate ${g.lamp} ${g.gone ? 'warn' : cls}"><div class="dg-lamp"></div>`
    + `<div class="dg-lab">${esc(t(GATE_TEXT[g.gate]))}</div><div class="dg-ans" title="${esc(answer(r, g))}">${esc(answer(r, g))}</div></div>`).join('');
  const j = st.journal;
  const first = j && j.key === r.key && j.first != null && j.lines[j.first]
    ? `<div class="dg-first">${esc(t('diag.first'))} <em>${esc(j.lines[j.first].msg)}</em></div>` : '';
  q('why').innerHTML = `<div class="dg-gates">${heads}${cells}</div>`
    + `<div class="dg-verdict ${cls}"><div><p>${say(r)}</p>${first}</div>${ladder(r)}</div>`;
}

// -- CHAIN -------------------------------------------------------------------------

function deviceBox(r) {
  if (r.core || r.base) return '';
  const feeders = r.feeder ? [{ ...r.feeder, present: undefined }] : (r.feeders || []);
  if (!feeders.length && r.automatic) return '';
  if (!feeders.length) {
    return `<div class="dg-unit dg-dev none"><b>${esc(t('diag.device.none'))}</b><i>&nbsp;</i><span>&nbsp;</span></div><span class="dg-link"></span>`;
  }
  const present = (st.devices.get(feeders[0].device) || {}).present;
  const word = present === true ? 'present' : present === false ? 'absent' : 'unknown';
  return `<div class="dg-unit dg-dev ${present === true ? 'up' : 'none'}"><b>${esc(deviceName(st.devices, feeders[0].device))}</b>`
    + `<i>${esc(t(DEVICE_TEXT[word]))}</i><span>${esc(feeders[0].port || '')}${r.via ? ` · ${esc(serviceName(r.via))}` : ''}</span></div>`
    + `<span class="dg-link${present === true ? ' live' : ''}"></span>`;
}

function unitNote(u) {
  if (u.missing) return t('diag.unit.no_file');
  const bits = [];
  if (u.result && u.result !== 'success') bits.push(u.result);
  if (u.status && u.status !== '0') bits.push(t('diag.unit.exit', { status: u.status }));
  if (u.since) bits.push(day(new Date(u.since * 1000)));
  return bits.join(' · ');
}

function renderChain() {
  const r = row();
  if (!r) return;
  q('chain-h').textContent = r.units.length ? t('diag.chain.hint', { n: r.units.length }) : '';
  q('chain').innerHTML = r.units.length ? deviceBox(r) + r.units.map((u, i) => (i ? `<span class="dg-link${
    unitClass(r.units[i - 1]) === 'up' && unitClass(u) === 'up' ? ' live' : ''}"></span>` : '')
    + `<button type="button" class="dg-unit ${unitClass(u)}" data-unit="${esc(u.unit)}" aria-pressed="${st.unit === u.unit}">`
    + `<b title="${esc(u.unit)}">${esc(bare(u.unit).replace(/^oasis-/, ''))}</b><i>${esc(u.active || t('diag.state.unknown'))}${u.sub && u.sub !== u.active ? ` (${esc(u.sub)})` : ''}</i>`
    + `<span>${esc(unitNote(u)) || '&nbsp;'}</span></button>`).join('') : `<div class="dg-note">${esc(t('diag.chain.none'))}</div>`;
}

// -- JOURNAL, or a host file in its place -------------------------------------------

function journalHtml() {
  const j = st.journal;
  if (!j || j.key !== st.key) return '';
  if (!j.available) return `<div class="dg-note">${esc(t('diag.journal.unavailable'))}</div>`;
  const items = timeline(j.lines, j.events, { unit: st.unit, level: st.level, first: j.first });
  const note = j.restricted ? `<div class="dg-note dg-k warn">${esc(t('diag.journal.restricted'))}</div>` : '';
  if (!items.length) return `${note}<div class="dg-note">${esc(t('diag.journal.empty'))}</div>`;
  return note + items.map((it) => (it.kind === 'event'
    ? `<div class="dg-jr dg-oasis dg-${it.env.level}"><span>${esc(hms(it.t))}</span><span>OASIS</span><span>${esc(eventWords(it.env, st.devices))}</span></div>`
    : `<div class="dg-jr${it.level !== 'info' ? ` dg-${it.level}` : it.suspect ? ' dg-suspect' : ''}${it.first ? ' dg-firstline' : ''}">`
      + `<span>${esc(hms(it.t))}</span><span>${esc(bare(it.unit))}</span><span>${esc(it.msg)}</span></div>`)).join('');
}

function fileHtml() {
  const f = st.text;
  if (!f) return '';
  const e = f.file;
  const word = fileWord(e);
  const head = `<div class="dg-fhead ${FILE_CLASS[word] || 'none'}">${word ? `<b>${esc(t(FILE_TEXT[word]))}</b>` : ''}`
    + `<span>${esc(fileNote(e))}</span>${e.state === 'changed' ? `<span>${esc(t(e.unit_file ? 'diag.file.reload' : 'diag.file.changed.note'))}</span>` : ''}`
    + `${f.diff ? `<span>${esc(t('diag.file.differs.note'))}</span>` : ''}`
    + `${f.cut ? `<span>${esc(t('diag.file.cut'))}</span>` : ''}</div>`;
  if (!f.lines.length && !f.diff) return `${head}<div class="dg-note">${esc(t('diag.file.empty'))}</div>`;
  // Against what OASIS would write: the file's own lines keep their numbers, a line it would add has its sign alone.
  let n = 0;
  if (f.diff) {
    return head + f.diff.map(([mark, l]) => `<div class="dg-jr dg-fl${MARK_CLASS[mark] || ''}">`
      + `<span>${mark === '+' ? '+' : `${mark === '-' ? '−' : ''}${++n}`}</span><span>${esc(l) || ' '}</span></div>`).join('');
  }
  return head + f.lines.map((l, i) => `<div class="dg-jr dg-fl"><span>${i + 1}</span><span>${esc(l) || ' '}</span></div>`).join('');
}

const TAIL_KEPT = 200;           // followed lines kept to put back after the journal is read again
const PAINT_MS = 250;            // a burst of lines is one repaint

// keep: a followed line arrived. The view stays where the operator scrolled it,
// and goes on to the newest line only if that is what was being read.
function renderView(keep = false) {
  const file = st.file != null;
  q('jctl').hidden = file;
  q('back').hidden = !file;
  q('view-t').textContent = t(file ? 'diag.file' : 'diag.journal');
  const r = row();
  q('view-h').textContent = file ? ((st.text && st.text.file.path) || '') : st.unit
    ? st.unit : r && r.units.length > 1 ? t('diag.journal.every') : '';
  const box = q('view');
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 4;
  const top = box.scrollTop;
  box.innerHTML = file ? fileHtml() : journalHtml();
  if (file) return;
  box.scrollTop = !keep || atEnd ? box.scrollHeight : top;      // the newest line is the one being read
}

function followed(line) {
  st.tail.push(line);
  if (st.tail.length > TAIL_KEPT) st.tail.shift();
  if (!st.journal || st.journal.key !== st.key) return;
  st.journal = withLines(st.journal, [line]);
  if (st.paint) return;
  st.paint = setTimeout(() => { st.paint = null; if (st.shown && st.file == null) renderView(true); }, PAINT_MS);
}

// Follow the chosen service while its journal is what is shown, and nothing otherwise.
function syncFollow() {
  const r = row();
  const want = st.shown && st.view === 'services' && st.follow && st.file == null && r && r.units.length ? r.key : null;
  if (want === tail.following()) return;
  st.tail = [];
  if (want) tail.follow(want, followed); else tail.stop();
}

// -- SETTINGS ------------------------------------------------------------------------

function fileNote(e) {
  if (e.mtime == null) return bare(e.unit);
  return `${e.owner} · ${day(new Date(e.mtime * 1000))}`;
}

function renderSettings() {
  const d = st.detail && st.detail.key === st.key ? st.detail : null;
  const handed = d ? d.handed : [];
  q('kv').innerHTML = handed.length ? handed.map((sec) => `<div class="dg-kv-h">${esc(sec.name || t(HANDED_TEXT[sec.title]))}</div>`
    + sec.rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd title="${esc(v)}">${esc(v)}</dd>`).join('')).join('')
    : `<div class="dg-note dg-kv-none">${esc(d ? t('diag.handed.none') : '')}</div>`;
  const files = d ? d.files : [];
  const words = files.map(fileWord);
  const changed = words.filter((w) => w === 'changed').length;
  const differ = words.filter((w) => w === 'differs').length;
  q('files-h').textContent = [differ ? t('diag.files.differ', { n: differ }) : '', changed ? t('diag.files.changed', { n: changed }) : '']
    .filter(Boolean).join(' · ');
  const refused = d && d.refused ? `<div class="dg-note dg-k warn">${esc(t('diag.generated.refused', { why: d.refused }))}</div>` : '';
  q('files').innerHTML = files.length ? refused + files.map((f, i) => `<button type="button" class="dg-hf ${FILE_CLASS[words[i]] || 'none'}"`
    + ` data-file="${i}" aria-pressed="${st.file === i}"><b title="${esc(f.path)}">&lrm;${esc(f.path)}</b>`
    + `<i>${words[i] ? esc(t(FILE_TEXT[words[i]])) : ''}</i><span>${esc(fileNote(f))}</span></button>`).join('')
    : `<div class="dg-note">${esc(d ? t('diag.files.none') : '')}</div>`;
}

// -- reading -------------------------------------------------------------------------

async function loadJournal() {
  const key = st.key;
  if (!key) return;
  const d = await get(`/api/diag/${encodeURIComponent(key)}/journal?since=${st.since}`);
  if (key !== st.key) return;
  st.journal = withLines(d ? { ...d, key } : { key, lines: [], events: [], first: null, available: true }, st.tail);
  renderWhy();
  if (st.file == null) renderView();
}

async function loadDetail() {
  const key = st.key;
  if (!key) return;
  const d = await get(`/api/diag/${encodeURIComponent(key)}`);
  if (key !== st.key) return;
  st.detail = d ? { ...d, key } : { key, handed: [], files: [] };
  renderSettings();
}

async function loadFile() {
  const key = st.key;
  const n = st.file;
  const d = await get(`/api/diag/${encodeURIComponent(key)}/file/${n}`);
  if (key !== st.key || n !== st.file) return;
  st.text = d || null;
  renderView();
}

function choose(key) {
  st.key = key;
  st.unit = null;
  st.file = null;
  st.text = null;
  renderList(); renderWhy(); renderChain(); renderSettings(); renderView();
  syncFollow();                  // before the read: a line written meanwhile is in one of the two
  loadDetail();
  loadJournal();
}

// The rows as last read: drawn while the panel is shown, kept for when it is.
function load() {
  st.stale = false;
  q('boot').textContent = st.boot ? day(new Date(st.boot * 1000)) : '—';
  if (!row()) { const r = firstRow(st.rows, name); choose(r ? r.key : null); return; }
  renderList(); renderWhy(); renderChain();
  syncFollow();
  loadDetail();
  if (st.file == null) loadJournal();
}

function changed(d) {
  st.rows = d.rows;
  st.boot = d.boot;
  if (st.shown) load(); else st.stale = true;
}

// SERVICES (the console), STATION (verify, storage, the report), HOST (the machine) or INSTALLS
// (the installer's jobs): the bar's cells go with the view.
function setView(view) {
  st.view = view;
  press(q('viewsel'), 'view', view);
  q('services').hidden = view !== 'services';
  q('station').hidden = view !== 'station';
  q('host').hidden = view !== 'host';
  q('installs').hidden = view !== 'installs';
  st.el.querySelectorAll('.dg-sv').forEach((c) => { c.hidden = view !== 'services'; });
  st.el.querySelectorAll('.dg-st').forEach((c) => { c.hidden = view !== 'station'; });
  st.el.querySelectorAll('.dg-ho').forEach((c) => { c.hidden = view !== 'host'; });
  st.el.querySelectorAll('.dg-in').forEach((c) => { c.hidden = view !== 'installs'; });
  syncFollow();
  if (view === 'station') station.load();
  else if (view === 'host') host.load();
  else if (view === 'installs') installs.load();
  else if (st.shown && st.file == null) loadJournal();
}

function press(group, attr, value) {
  [...group.children].forEach((b) => b.setAttribute('aria-pressed', String(b.dataset[attr] === value)));
}

export async function mount(el) {
  st.el = el;
  onStatus((s) => { st.live = s === 'live'; });
  linkBox(q('link'), onStatus);
  subscribe('hardware.devices', (env) => {
    (env.data || []).forEach((d) => st.devices.set(d.id, d));
    if (st.shown && st.rows.length) { renderWhy(); renderChain(); }
  });
  feed.follow(changed);
  station.mount(el);
  host.mount(el);
  installs.mount(el);
  q('viewsel').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-view]');
    if (b && b.dataset.view !== st.view) setView(b.dataset.view);
  });
  const pick = (ev) => {
    const r = ev.target.closest('[data-key]');
    if (r && r.dataset.key !== st.key) choose(r.dataset.key);
  };
  q('list').addEventListener('click', pick);
  q('list').addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(ev); } });
  q('chain').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-unit]');
    if (!b) return;
    st.unit = st.unit === b.dataset.unit ? null : b.dataset.unit;
    st.file = null;
    renderChain(); renderSettings(); renderView();
  });
  q('files').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-file]');
    if (!b) return;
    const n = Number(b.dataset.file);
    st.file = st.file === n ? null : n;
    st.text = null;
    renderSettings(); renderView();
    syncFollow();
    if (st.file != null) loadFile(); else loadJournal();
  });
  q('back').addEventListener('click', () => { st.file = null; renderSettings(); renderView(); syncFollow(); loadJournal(); });
  q('follow').addEventListener('click', () => {
    st.follow = !st.follow;
    q('follow').setAttribute('aria-pressed', String(st.follow));
    syncFollow();
    if (st.follow && st.file == null) loadJournal();        // what was written while it was off
  });
  q('level').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-level]');
    if (!b) return;
    st.level = b.dataset.level;
    press(q('level'), 'level', st.level);
    renderView();
  });
  q('since').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-since]');
    if (!b) return;
    st.since = b.dataset.since;
    press(q('since'), 'since', st.since);
    loadJournal();
  });
  q('reload').addEventListener('click', feed.read);
  q('syslog').addEventListener('click', () => { if (st.key) ask('syslog', { key: st.key }); });
  // SYSLOG's OPEN IN DIAG (a service) and OPEN STORAGE (the STATION view).
  asked('diag', (what) => {
    if (what.view === 'station') { setView('station'); return; }
    if (st.view !== 'services') setView('services');
    if (what.key && what.key !== st.key) choose(what.key);
  });
}

export function show() {
  st.shown = true;
  if (st.stale) load();
  else { syncFollow(); if (st.file == null) loadJournal(); }       // what was written while it was hidden
  if (st.view === 'station') station.load();
  if (st.view === 'host') host.load();
  if (st.view === 'installs') installs.load();
  if (!st.live) feed.read();            // off the stream nothing says a change: read on every look
}

export function hide() {
  st.shown = false;
  syncFollow();
}
