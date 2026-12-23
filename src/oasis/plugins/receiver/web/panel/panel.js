// SIGINT: the SDRs' console (RADIO until 2.232, the design frozen on 2026-10-16,
// specs/2026-10-16-cat-ic705-spec.md §10): the receiver, an RTL-SDR or the Pluto
// (sdr.js). The station's radios by CAT are RADIO's, the cat plugin's own panel.
import { subscribe } from '/js/events.js';
import { confirmPress } from '/js/two-press.js';
import { apply, t } from '/js/texts.js';
import { keepWidest } from '/js/widest.js';
import * as formBackup from '/js/form-backup.js';
import * as M from './model.js';
import * as sdr from './sdr.js';
import * as draw from './draw.js';
import * as side from './side.js';
import * as heard from './heard.js';
import { createRds } from './rds.js';
import * as dmr from './dmr.js';
import * as scribe from './scribe.js';
import * as mon from './monitor.js';
import * as MM from './monitor-model.js';

const RECEIVER = '/plugins/receiver/panel/';
const OWNER = 'console';                       // this panel's name to the station's player
const POLL_MS = 2000, PENDING_MS = 3000, SQL_HOLD_MS = 2000;
// The scope's message for each state the receiver can be in.
const STATE_TEXT = {
  unassigned: ['receiver.state.unassigned.title', 'receiver.state.unassigned.body'],
  absent: ['receiver.state.absent.title', 'receiver.state.absent.body'],
  stopped: ['receiver.state.stopped.title', 'receiver.state.stopped.body'],
  stalled: ['receiver.state.stalled.title', 'receiver.state.stalled.body'],
  nodata: ['receiver.state.nodata.title', 'receiver.state.nodata.body'],
  unsupported: ['receiver.state.unsupported.title', 'receiver.state.unsupported.body'],
};
const STATE_WORDS = { active: 'receiver.console.state.active', silent: 'receiver.console.state.silent',
  nodevice: 'receiver.console.state.nodevice', stopped: 'receiver.console.state.stopped' };

const read = (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch { return d; } };
const write = (k, v) => { try { localStorage.setItem(k, String(v)); } catch { /* private window */ } };

const s = {
  shown: false,
  status: null, service: null, state: 'stopped', plan: null, ppm: null,
  source: '', serial: '', range: null, radio: null, tuned: 0, center: 0, span: 0, mode: 'NFM', gain: 'auto', rates: [],
  sql: 0, sqlHeldTo: 0, deemph: false, deemphUs: null, over: null, open: false, peak: null, peakAt: 0,
  input: null, inputPeak: null, inputAt: 0, clip: null, clipPeak: null, clipAt: 0, gainDb: null,
  bins: null, recent: [], offset: null, floor: null, peakEma: null, hist: [], qsys: [],
  pendingTo: 0, place: Number(read('oasis_console_place', 4)), vol: Number(read('oasis_console_volume', 70)),
  band: read('oasis_console_band', 'off'), style: read('oasis_console_style', 'fill'), listening: false,
  dmr: false, dmrPort: 8085,                    // the receiver.dmr option, from status
  // The bulbs: the AUDIO lamps and the waterfall drawn or not, per browser (a Pi 400 may want neither).
  eqOn: read('oasis_console_eq', '1') === '1', fallOn: read('oasis_console_fall', '1') === '1', eq: new Array(M.EQ_BANDS).fill(0), peaks: new Array(M.EQ_BANDS).fill(0),
};
let flagWidths = [];
let rds = null;                        // the RDS line under the dial (rds.js)
let root = null, pollTimer = null, eqTimer = null, stopSpectrum = null, tuneTimer = null, tuneWant = null, sqlTimer = null;
// Inside the panel first: the kiosk mounts it before it is on the page.
const $ = (id) => (root && root.querySelector(`#${id}`)) || document.getElementById(id);
const A = () => window.OasisStationAudio;
// Text written only when it changes: the same words set again still replace the node and the layout.
const setText = (el, v) => { if (el && el.textContent !== v) el.textContent = v; };

function script(src) {
  return new Promise((resolve) => {
    const el = document.createElement('script');
    el.src = src; el.onload = resolve; el.onerror = resolve;      // a missing helper: that part only goes
    document.head.append(el);
  });
}

export async function mount(container) {
  root = container;
  if (!window.OasisBandPlan) await script('/js/band-plan.js');
  if (window.OasisBandPlan) window.OasisBandPlan.text = t;
  if (!window.OasisStationAudio) await script('/plugins/radio/station-audio.js');
  if (!window.OasisChirp) await script(`${RECEIVER}chirp.js`);
  if (!window.OasisStationsCsv) await script(`${RECEIVER}stations-csv.js`);
  subscribe('hardware.services', (env) => {
    s.service = (env.data || []).find((r) => r.id === 'receiver') || null;
    paintDevices(); paintState();
  });
  subscribe('hardware.devices', (env) => {
    const id = s.service && s.service.feeder && s.service.feeder.device;
    const row = (env.data || []).find((d) => d.id === id);
    s.ppm = row && row.params ? row.params.ppm ?? null : null;
    s.links = row && row.live && Array.isArray(row.live.links) ? row.live.links : [];     // the Pluto's cables (its detector)
    paintDevices();
    side.facts(view());
  });
  build();
  wire();
  const here = (hz) => M.xOf(hz, s.center, s.span) != null;
  // MON: the memories' rings; SCAN: SCAN's rings; ALL: the list shown.
  mon.mount({ canvas: $('cs-hist'), root, list: (v) => (v === 'mon' ? side.monList() : v === 'scan' ? heard.kept() : side.shown()), here,
    tuned: () => s.tuned, recall, onOver: (db) => { s.over = db; }, onMarks: () => side.render(), onHeard: heard.update,
    onScan: heard.setChoices, scanMarks: heard.keptHz, memoryAt: side.memoryAt });
  heard.mount({ nameOf: side.heardName, tune: (hz) => dial(hz), here, changed: () => side.render() });
  rds?.stop();
  rds = createRds($('cs-rds'));
  scribe.mount(root);
  keepWidest($('cs-scribe-power'), ['receiver.scribe.start', 'receiver.scribe.stop', 'receiver.scribe.stop_confirm']);
  keepWidest($('cs-scribe-view'), ['receiver.scribe.open', 'receiver.scribe.close']);
  keepWidest($('cs-scribe-clear'), ['receiver.scribe.clear', 'receiver.scribe.stop_confirm']);
  dmr.mount(root, { onHear: () => { if (s.listening && s.mode === 'DMR') { stopAudio(); startAudio(); } } });
  paintDevices(); paintListen(); side.render();
  keepWidest($('cs-power'), ['receiver.start', 'receiver.stop', 'receiver.stop_confirm', 'receiver.stopping', 'receiver.starting']);
  keepWidest($('cs-state'), Object.values(STATE_WORDS));
  sdr.bandPlan().then((plan) => { s.plan = plan; paintDial(); side.render(); });
}

export function overlay(column) {
  side.mount(column, { state: view, recall, changed: () => paintDial(), levels: () => mon.levels(), marks: () => mon.marks() });
  apply(column);
  side.facts(view());
}

export function show() {
  if (!$('cs-list')) overlay(root);       // the kiosk has no side column: the memories go in the panel
  s.shown = true;
  startWatching();
  eqTimer = setInterval(paintEq, 1000 / M.EQ_FPS);
}

export function hide() {
  s.shown = false;
  stopWatching();
  clearInterval(eqTimer);                        // the audio plays on, as RADIO's
}

// What the console listens to: the receiver's status and spectrum.
function startWatching() {
  poll();
  pollTimer = setInterval(poll, POLL_MS);
}
function stopWatching() {
  clearInterval(pollTimer); pollTimer = null;
  closeSpectrum();
}

// DEVICE: what STATION connected to the receiver.
// The SDR the receiver is fed by: the station's connection, else what the daemon says it
// reads (with the daemon stopped only the connection knows).
const fedBy = () => String((s.service && s.service.feeder && s.service.feeder.device) || s.source || '');
const isPluto = () => fedBy().startsWith('pluto');

function paintDevices() {
  const dev = $('cs-dev');
  if (!dev) return;
  dev.textContent = t(isPluto() ? 'receiver.console.pluto' : 'receiver.console.rtl');
  // What the radio said it is, and how far it tunes: why a band is refused.
  const [lo, hi] = M.tuneRange(s.source, s.range), r = s.radio, at = { lo: M.rangeMhz(lo), hi: M.rangeMhz(hi) };
  dev.title = r && r.fw ? t('receiver.console.radio_tip', { ...at, fw: r.fw, model: (r.model || '').toUpperCase() })
    : t('receiver.console.range_tip', at);
  // What streams: the cable it comes on, and how wide it hears (the maintainer's choice, 2026-10-18).
  const id = $('cs-dev-id');
  if (id) id.textContent = M.streamWords(isPluto(), s.links, s.span, t);
}

// What the side column reads (the mode in the receiver's names: memories keep those).
function view() {
  return { tuned: s.tuned, mode: s.mode, center: s.center, span: s.span, bins: s.bins, floor: s.floor,
    plan: s.plan, source: s.source, range: s.range, serial: s.serial, state: s.state, ppm: s.ppm, pluto: isPluto() };
}

// -- the controls that never change: built once ---------------------------------------
function seg(el, items, onPick) {
  el.replaceChildren(...items.map(([v, key]) => {
    const b = document.createElement('button');
    b.type = 'button'; b.dataset.v = v; b.textContent = key ? t(key) : v;
    b.addEventListener('click', () => { if (!b.disabled) onPick(v); });
    return b;
  }));
}
const press = (el, v) => el.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.v === String(v))));

function build() {
  seg($('cs-modes'), M.MODES.map((m) => [m]), (m) => setMode(M.toReceiver(m)));
  seg($('cs-aband'), [['off', 'receiver.band.off'], ['voice', 'receiver.band.voice'], ['tight', 'receiver.band.tight']], (v) => {
    s.band = v; write('oasis_console_band', v); applyBand(); paintFilters();
  });
  seg($('cs-styles'), [['line', 'receiver.style.line'], ['fill', 'receiver.style.fill'], ['bars', 'receiver.style.bars']], (v) => {
    s.style = v; write('oasis_console_style', v); press($('cs-styles'), v);
  });
  press($('cs-styles'), s.style);
  seg($('cs-deemph'), [['on', 'receiver.deemph.on'], ['off', 'receiver.deemph.off']], (v) => sdr.deemphasis(v === 'on').then(adopt));
  root.querySelectorAll('.cs-lamps[data-empty]').forEach((el) => draw.lamps(el, Number(el.dataset.empty), 0));
  paintVolume(); paintFilters(); paintListen(); paintBulbs();
}

// A bulb: what it draws on (pressed) or left dark; the cost of drawing it goes with it.
function paintBulbs() {
  $('cs-eq-bulb').setAttribute('aria-pressed', String(s.eqOn));
  $('cs-fall-bulb').setAttribute('aria-pressed', String(s.fallOn));
  $('cs-eq').classList.toggle('cs-dark', !s.eqOn);
  $('cs-fall').classList.toggle('cs-dark', !s.fallOn);
}
function bulb(which) {
  if (which === 'eq') {
    s.eqOn = !s.eqOn; write('oasis_console_eq', s.eqOn ? 1 : 0);
    if (!s.eqOn) draw.eq($('cs-eq'), s.eq.fill(0), s.peaks.fill(0));
  } else {
    s.fallOn = !s.fallOn; write('oasis_console_fall', s.fallOn ? 1 : 0);
    if (!s.fallOn) { const cv = $('cs-fall'); cv.getContext('2d').clearRect(0, 0, cv.width, cv.height); }
  }
  paintBulbs();
}

function wire() {
  $('cs-eq-bulb').addEventListener('click', () => bulb('eq'));
  $('cs-fall-bulb').addEventListener('click', () => bulb('fall'));
  root.addEventListener('click', (e) => {
    const n = e.target.closest('.nudge[data-k]');
    if (!n || n.disabled) return;
    const by = Number(n.dataset.by);
    if (n.dataset.k === 'sql') setSquelch(M.stepSquelch(s.sql, by));
    if (n.dataset.k === 'gain') sdr.gain(M.stepGain(s.source, s.gain, by)).then(adopt);
    if (n.dataset.k === 'vol') { s.vol = M.stepVolume(s.vol, by); write('oasis_console_volume', s.vol); if (A()) A().setVolume(s.vol); paintVolume(); }
  });
  // A knob's lamp, clicked: the coarse way there (SQUELCH, GAIN, VOLUME).
  root.addEventListener('click', (e) => {
    const lamp = e.target.closest('.cs-knob .cs-lamps > i'), row = lamp && lamp.parentElement;
    if (!row || s.state !== null && row.id !== 'cs-vol-lamps') return;
    const i = [...row.children].indexOf(lamp), lit = row.querySelectorAll('i.on').length, to = M.lampClicked(i, lit);
    if (row.id === 'cs-sql-lamps') setSquelch(to * M.SQL_STEP_DB);
    if (row.id === 'cs-gain-lamps') sdr.gain(M.gainAtLamps(s.source, to, row.children.length)).then(adopt);
    if (row.id === 'cs-vol-lamps') { s.vol = to * (100 / M.VOL_LAMPS); write('oasis_console_volume', s.vol); if (A()) A().setVolume(s.vol); paintVolume(); }
  });
  // The squelch by mouse, coarse: an invisible range over the SIGNAL lamps, their scale.
  $('cs-sql-in').addEventListener('input', (e) => setSquelch(M.squelchAt(Number(e.target.value))));
  $('cs-listen').addEventListener('click', () => (s.listening ? stopAudio() : startAudio()));
  $('cs-power').addEventListener('click', power);
  // The digits: a digit steps its own place, its top half up, its bottom half down, or the wheel.
  const freq = $('cs-freq');
  freq.addEventListener('mousedown', (e) => {
    const d = e.target.closest('.d');
    if (!d || !running()) return;
    const r = d.getBoundingClientRect();
    stepPlace(Number(d.dataset.place), e.clientY < r.top + r.height / 2 ? 1 : -1);
  });
  freq.addEventListener('wheel', (e) => {
    const d = e.target.closest('.d');
    if (!d || !running()) return;
    e.preventDefault(); stepPlace(Number(d.dataset.place), e.deltaY < 0 ? 1 : -1);
  }, { passive: false });
  // The slide rule: dragged in 5 kHz steps, the wheel a step.
  const tape = $('cs-tape');
  tape.addEventListener('pointerdown', (e) => {
    if (!running()) return;
    const x0 = e.clientX, hz0 = s.tuned, w = tape.getBoundingClientRect().width;
    tape.setPointerCapture(e.pointerId);
    const move = (m) => dial(M.snap(hz0 - ((m.clientX - x0) / w) * M.TAPE_HZ), false);
    const up = () => { tape.removeEventListener('pointermove', move); tape.removeEventListener('pointerup', up); if (s.tuned !== hz0) qsy(); };
    tape.addEventListener('pointermove', move); tape.addEventListener('pointerup', up);
  });
  tape.addEventListener('wheel', (e) => { e.preventDefault(); if (running()) dial(M.snap(s.tuned) + (e.deltaY < 0 ? 1 : -1) * M.TAPE_STEP); }, { passive: false });
  // A click on the scope tunes there; a flag tunes to its memory.
  $('cs-fall').addEventListener('click', (e) => clickScope(e, $('cs-fall')));
  $('cs-trace').addEventListener('click', (e) => clickScope(e, $('cs-trace')));
  $('cs-flags').addEventListener('click', (e) => { const f = e.target.closest('[data-f]'); if (f) dial(Number(f.dataset.f)); });
  // The scope's lower edge, typed: Enter puts the window there, Escape leaves it.
  const edge = $('cs-edge-lo');
  edge.addEventListener('focus', () => edge.select());
  edge.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') setEdge(M.edgeHz(edge.value));
    if (e.key === 'Enter' || e.key === 'Escape') edge.blur();
  });
}

// The window from lo up, by the span. The daemon keeps the dial if it is still inside, else puts it on lo.
function setEdge(lo) {
  if (lo == null || s.state !== null || !s.span) return;
  if (!M.inRange(lo + s.span / 2, s.source, s.range)) {
    const [a, b] = M.tuneRange(s.source, s.range);
    formBackup.toast(t('receiver.window.out_of_range', { mhz: M.mhz(lo), lo: M.rangeMhz(a), hi: M.rangeMhz(b) }), true);
    return;
  }
  sdr.windowLo(lo).then((j) => {
    if (j.ok) { s.pendingTo = 0; adopt(j); } else if (j.error) formBackup.toast(j.error, true);
  });
}

function clickScope(e, cv) {
  if (!s.span) return;
  const r = cv.getBoundingClientRect();
  dial(M.snap(s.center - s.span / 2 + ((e.clientX - r.left) / r.width) * s.span, 1e3));
}

// -- tuning: the dial at once, the radio at most every DIAL_MS ------------------------------
function dial(hz, mark = true) {
  if (s.state !== null) return;
  s.tuned = M.clampHz(hz, s.source, s.range); s.pendingTo = Date.now() + PENDING_MS;
  tuneWant = s.tuned;
  if (!tuneTimer) tuneTimer = setTimeout(sendTune, 0);
  if (mark) qsy();
  paintDial(); side.render();
}
function sendTune() {
  const hz = tuneWant;
  tuneWant = null;
  sdr.tune(hz).then(adopt);
  tuneTimer = setTimeout(() => { tuneTimer = null; if (tuneWant != null) sendTune(); }, M.DIAL_MS);
}
function stepPlace(place, by) {
  s.place = place; write('oasis_console_place', place);
  dial(s.tuned + by * 10 ** place);
}
function qsy() {
  const last = s.qsys.at(-1);
  if (!last || Math.abs(last.hz - s.tuned) >= M.TAPE_STEP) s.qsys.push({ sec: Math.floor(Date.now() / 1000), hz: s.tuned });
  const keep = Math.floor(Date.now() / 1000) - M.HIST_COLUMNS;
  while (s.qsys.length && s.qsys[0].sec < keep) s.qsys.shift();
}

function recall(m) {
  if (!m) return;
  if (!M.inRange(m.f, s.source, s.range)) {
    const [lo, hi] = M.tuneRange(s.source, s.range);
    formBackup.toast(t('receiver.tune.out_of_range', { mhz: M.mhz(m.f), lo: M.rangeMhz(lo), hi: M.rangeMhz(hi) }), true);
    return;
  }
  if (m.mode && m.mode !== s.mode) setMode(m.mode);
  dial(m.f);
}

function setMode(rxMode) {
  if (!rxMode || s.state !== null) return;
  sdr.mode(rxMode).then((j) => { adopt(j); if (s.listening) { stopAudio(); startAudio(); } });
}

// The squelch in dB over the noise, SIGNAL's scale.
function setSquelch(db) {
  s.sql = db; s.sqlHeldTo = Date.now() + SQL_HOLD_MS;
  paintSquelch();
  clearTimeout(sqlTimer);
  sqlTimer = setTimeout(() => sdr.squelch(db).then(adopt), 300);
}

const running = () => M.runs(s.state);

function power(e) {
  const b = e.currentTarget;
  const intent = sdr.intent, after = poll;
  if (running()) {
    if (!confirmPress(b, t('receiver.stop_confirm'), paintPower)) return;
    b.textContent = t('receiver.stopping');
    if (s.listening) stopAudio();
    intent(false).then(() => setTimeout(after, 1500));
  } else {
    b.textContent = t('receiver.starting');
    intent(true).then(() => setTimeout(after, 4000));
  }
}
function paintPower() {
  const b = $('cs-power');
  if (!b || b.dataset.armed) return;
  const on = running();
  b.hidden = s.state === 'unassigned' || s.state === 'unsupported';
  b.className = `sbtn ${on ? 'cancel' : 'ok'}`;
  b.textContent = t(on ? 'receiver.stop' : 'receiver.start');
  paintListen();
}

// -- the daemon's word ------------------------------------------------------------
async function poll() { adopt(await sdr.status()); }

function adopt(j) {
  if (!j || typeof j.running !== 'boolean') { if (!j) { s.status = null; paintState(); } return; }
  s.status = j;
  s.source = j.source || ''; s.serial = j.serial || ''; s.rates = j.rates || s.rates;
  s.range = j.range_hz || s.range; s.radio = j.radio || null;
  s.center = j.center_hz || s.center; s.span = j.sample_rate || s.span; s.mode = j.mode || s.mode;
  s.gain = j.gain ?? s.gain; s.deemph = !!j.deemphasis; s.deemphUs = j.deemphasis_us;
  if (typeof j.dmr === 'boolean') { s.dmr = j.dmr; s.dmrPort = j.dmr_port || s.dmrPort; }   // status only
  if (typeof j.scribe === 'boolean') { s.scribe = j.scribe; s.scribePort = j.scribe_port || s.scribePort; }
  if (Date.now() > s.pendingTo && j.tuned_hz) s.tuned = j.tuned_hz;
  if (Date.now() > s.sqlHeldTo && Number.isFinite(j.squelch_db)) s.sql = j.squelch_db;
  levelsFrom(j);
  paintState(); paintDial(); paintSquelch(); paintGain(); paintModes(); paintSpans(); paintFilters(); paintIdle();
  dmr.show(s.dmr && s.mode === 'DMR' && running(), s.dmrPort);
  scribe.show(Boolean(s.scribe), s.scribePort, s.mode !== 'DMR');
  // The list's IN SCOPE and STORE follow the window and the dial: drawn again when they move.
  const at = `${s.center}:${s.span}:${s.tuned}:${s.mode}`;
  if (at !== s.listAt) { s.listAt = at; side.render(); }
  side.facts(view());
}

// No receiver running: the cards marked data-idle dimmed, the state's word in their corner,
// their controls off (RADIO's NO CAT); VOLUME and LISTEN are the screen's own.
function paintIdle() {
  if (!root) return;
  const idle = !running(), word = t(STATE_WORDS[M.stateWord(s.state)[0]]);
  root.querySelectorAll('[data-idle]').forEach((card) => {
    card.classList.toggle('cs-off', idle);
    card.querySelectorAll('.cs-idle-word').forEach((w) => setText(w, idle ? word : ''));
    if (idle) card.querySelectorAll('button, input').forEach((b) => { b.disabled = true; });
  });
  if (idle) {
    // Their readings as RADIO's with no CAT: a dash.
    setText($('cs-sql'), '\u2014');
    setText($('cs-gain'), '\u2014');
    return;
  }
  root.querySelectorAll('[data-idle] :is(.cs-knob button, .cs-grab-in, #cs-aband button)').forEach((b) => { b.disabled = false; });
  paintModes();
  paintFilters();                         // the de-emphasis has its own rule
}

function paintState() {
  const was = s.state;
  s.state = M.stateOf(s.status, s.service);
  const [word, cls] = M.stateWord(s.state);
  const box = $('cs-state');
  if (box) { box.textContent = t(STATE_WORDS[word]); box.className = `con-badge con-box cs-state ${cls}`; }
  paintPower();
  paintDevices();
  const msg = $('cs-msg');
  if (msg) {
    msg.hidden = s.state === null;
    if (s.state !== null) { $('cs-msg-title').textContent = t(STATE_TEXT[s.state][0]); $('cs-msg-body').textContent = t(STATE_TEXT[s.state][1]); }
  }
  if (s.state === null && was !== null) openSpectrum();
  if (s.state !== null && was === null) { closeSpectrum(); if (s.listening) stopAudio(); }
  if (s.state === null && !stopSpectrum) openSpectrum();
  paintIdle();
  paintDial();
  if (s.state !== was) side.render();     // STORE follows whether the receiver runs
}

// -- the spectrum: the scope, the meters, the 5-minute band --------------------------------
function openSpectrum() {
  closeSpectrum();
  stopSpectrum = sdr.spectrum(onFrame, () => { stopSpectrum = null; });
  mon.open(sdr.streamBase());
}
function closeSpectrum() { if (stopSpectrum) { stopSpectrum(); stopSpectrum = null; } mon.close(); }

function onFrame(f) {
  const now = Date.now();
  s.center = f.center_hz; s.span = f.span_hz;
  if (now > s.pendingTo && f.tuned_hz && document.activeElement !== $('cs-tape')) s.tuned = f.tuned_hz;
  rds?.paint({ hz: s.tuned, mode: s.mode, rds: f.rds });
  s.open = !!f.squelch_open;
  if (levelsFrom(f)) paintGain();
  if (!Array.isArray(f.bins) || !f.bins.length) return;
  // The bins in the meter's units: offset by the channel's level against its strongest bin.
  const bw = M.BANDWIDTH[s.mode] || 12500, x = M.xOf(s.tuned, s.center, s.span);
  if (x != null && Number.isFinite(f.channel_dbfs)) {
    const n = f.bins.length, c = Math.round(x * (n - 1)), half = Math.max(1, Math.round((bw / 2) / (s.span / n)));
    let best = -Infinity;
    for (let i = Math.max(0, c - half); i <= Math.min(n - 1, c + half); i++) best = Math.max(best, f.bins[i]);
    if (Number.isFinite(best)) s.offset = M.ema(s.offset, f.channel_dbfs - best, 0.05);
  }
  const off = s.offset || 0;
  // The Pi's noise, in the same units as the shifted bins: the scope's 0 dB.
  s.noise = Number.isFinite(f.floor_db) ? f.floor_db + off : null;
  if (s.over != null && (s.peak == null || s.over > s.peak || now - s.peakAt > M.PEAK_HOLD_MS)) { s.peak = s.over; s.peakAt = now; }
  M.pushHistory(s.hist, now, s.over ?? 0);                         // MAIN: the dial over the noise
  drawScope(f.bins.map((v) => v + off), now);
}

// One frame or line on the scope: the floor and the peak tracked, the trace (smoothed),
// the waterfall, SIGNAL · 5 MIN, the flags and the memories' occupancy.
function drawScope(bins, now) {
  s.bins = bins;
  s.floor = M.ema(s.floor, M.percentile(s.bins, M.FLOOR_PCT), M.FLOOR_TAU);
  const top = Math.max(...s.bins);
  s.peakEma = s.peakEma == null || top > s.peakEma ? top : M.ema(s.peakEma, top, M.PEAK_TAU);
  const range = M.scopeRange(s.floor, s.peakEma), tx = M.xOf(s.tuned, s.center, s.span);
  const bwFrac = (M.BANDWIDTH[s.mode] || 12500) / s.span;
  s.recent.push(s.bins);
  while (s.recent.length > M.TRACE_FRAMES || (s.recent.length && s.recent[0].length !== s.bins.length)) s.recent.shift();
  draw.trace($('cs-trace'), M.smooth(s.recent), range, tx, bwFrac, s.style, { noise: s.noise, sqlDb: s.sql });
  if (s.fallOn) draw.fall($('cs-fall'), s.bins, range, tx);
  // The waterfall's depth in seconds, redrawn only when it would look different.
  s.frameMs = M.frameMs(s.frameMs, s.lastLineAt ? now - s.lastLineAt : 0);
  s.lastLineAt = now;
  const fall = $('cs-fall'), [fw, fh] = draw.size(fall), sig = `${Math.round(fh)}x${Math.round(fw)}|${Math.round((s.frameMs || 0) / 10)}`;
  if (s.frameMs && sig !== s.axisSig) { s.axisSig = sig; draw.fallAxis($('cs-fall-axis'), fall, s.frameMs); }
  if (mon.view() === 'main') draw.history($('cs-hist'), s.hist, s.sql, Math.max(MM.MIN_OVER_DB, s.sql), s.qsys, Math.floor(now / 1000));
  else mon.draw();
  mon.paintLast();
  paintSignal();
  paintFlags(); side.occupancy();
  const lo = $('cs-edge-lo'), from = M.mhz(s.center - s.span / 2);
  if (lo && document.activeElement !== lo && lo.value !== from) lo.value = from;      // never under the operator's typing
  setText($('cs-edge-hi'), ` – ${M.mhz(s.center + s.span / 2)}`);
}

// -- painting ------------------------------------------------------------------------
function paintDial() {
  const freq = $('cs-freq');
  if (!freq) return;
  const idle = !running() || !s.tuned;
  if (idle) {
    // 000.000.000, dimmed: never dashes, which read as CW (the maintainer, 2026-10-21).
    freq.replaceChildren(...[...M.digits(0)].flatMap((d, i) => [
      ...(i === 3 || i === 6 ? [Object.assign(document.createElement('span'), { className: 'pt', textContent: '.' })] : []),
      Object.assign(document.createElement('span'), { className: 'd', textContent: d })]),
    Object.assign(document.createElement('span'), { className: 'u', textContent: t('receiver.console.mhz') }));
    draw.tape($('cs-tape-cv'), 0, s.plan, [], true);
    setText($('cs-dial'), '\u2014');
    setText($('cs-dial-band'), '');
    return;
  }
  const ds = M.digits(s.tuned), lead = ds.search(/[1-9]/);
  freq.replaceChildren();
  for (let i = 0; i < ds.length; i++) {
    const place = ds.length - 1 - i;
    if (i > 0 && place % 3 === 2) { const p = document.createElement('span'); p.className = 'pt'; p.textContent = '.'; freq.append(p); }
    const d = document.createElement('span');
    d.className = `d${i < lead && place > 6 ? ' lead' : ''}${place === s.place ? ' last' : ''}`;
    d.dataset.place = String(place); d.textContent = ds[i];
    freq.append(d);
  }
  const u = document.createElement('span'); u.className = 'u'; u.textContent = t('receiver.console.mhz'); freq.append(u);
  draw.tape($('cs-tape-cv'), s.tuned, s.plan, side.marks());
  $('cs-dial').textContent = `${M.mhz(s.tuned)} ${t('receiver.console.mhz_unit')} ${M.fromReceiver(s.mode)}`;
  // Who is on the dial (the memory in the list at the right) and its plan channel, else the band plan's name for it.
  const who = side.nameAt(s.tuned), ch = who && side.channelAt(s.tuned);
  $('cs-dial-band').textContent = (ch ? t('receiver.console.dial_channel', { name: who, ch }) : who || M.bandOf(s.plan, s.tuned)).toUpperCase();
}

// The dial over the noise (SIGNAL, MAIN) and the input's highest sample (GAIN), from a frame or the status.
function levelsFrom(j) {
  const was = s.gainDb;
  if ('gain_db' in j) s.gainDb = Number.isFinite(j.gain_db) ? j.gain_db : null;
  if ('over_db' in j) s.over = Number.isFinite(j.over_db) ? j.over_db : null;
  if (Number.isFinite(j.input_dbfs)) {
    const now = Date.now();
    s.input = j.input_dbfs;
    if (s.inputPeak == null || s.input > s.inputPeak || now - s.inputAt > M.PEAK_HOLD_MS) { s.inputPeak = s.input; s.inputAt = now; }
  }
  if (Number.isFinite(j.input_clip_pct)) {
    const now = Date.now();
    s.clip = j.input_clip_pct;
    if (s.clipPeak == null || s.clip > s.clipPeak || now - s.clipAt > M.PEAK_HOLD_MS) { s.clipPeak = s.clip; s.clipAt = now; }
  }
  return s.gainDb !== was;                // AUTO moved the gain: GAIN repaints
}
function paintSignal() {
  const on = s.state === null, pk = on && s.peak != null ? M.overLamps(s.peak) - 1 : -1, mk = s.sql > 0 ? M.overLamps(s.sql) - 1 : -1;
  draw.lamps($('cs-sig-lamps'), M.SIG_LAMPS, on ? M.overLamps(s.over) : 0, M.overZone, pk, mk);
  setText($('cs-sig'), on && Number.isFinite(s.over) ? `${Math.round(s.over)} ${t('receiver.console.db')}` : '—');
  setText($('cs-open'), t(s.open ? 'receiver.console.open' : 'receiver.console.closed'));
  paintInput();
}
function paintSquelch() {
  draw.lamps($('cs-sql-lamps'), M.KNOB_LAMPS, Math.round(s.sql / M.SQL_STEP_DB));            // a lamp a press, as VOLUME's
  const grab = $('cs-sql-in');
  if (grab && document.activeElement !== grab) grab.value = String(s.sql);
  paintSignal();
  $('cs-sql').textContent = `${s.sql} ${t('receiver.console.db')}`;
}
function paintGain() {
  const auto = String(s.gain) === 'auto', db = auto ? s.gainDb : Number(s.gain);
  draw.lamps($('cs-gain-lamps'), M.KNOB_LAMPS, Number.isFinite(db) ? Math.round((db / M.gainTop(s.source)) * M.KNOB_LAMPS) : 0);
  setText($('cs-gain'), !auto ? `${s.gain} ${t('receiver.console.db')}`
    : Number.isFinite(db) ? t('receiver.console.auto_at', { db }) : t('receiver.console.auto'));
  paintInput();
}
// GAIN's input: dBFS, the one place it is read; red OVERLOAD while samples sit on the rail (held 2 s).
function paintInput() {
  const el = $('cs-input');
  if (!el) return;
  const on = s.state === null, v = on ? s.inputPeak : null, over = on && M.overloaded(s.clipPeak);
  setText(el, over ? t('receiver.console.overload') : Number.isFinite(v) ? t('receiver.console.input', { dbfs: Math.round(v) }) : '');
  el.classList.toggle('cs-over', over);
}
function paintModes() {
  const have = M.sdrModes(s.dmr), cur = M.fromReceiver(s.mode);
  $('cs-modes').querySelectorAll('button').forEach((b) => { b.disabled = !have.includes(b.dataset.v); b.hidden = b.dataset.v === 'DMR' && !s.dmr; });
  press($('cs-modes'), cur);
}
function paintSpans() {
  const el = $('cs-spans');
  const key = s.rates.join(',');
  if (el.dataset.rates !== key) {
    el.dataset.rates = key;
    seg(el, s.rates.map((hz) => [String(hz)]), (hz) => sdr.span(Number(hz)).then((j) => { adopt(j); if (s.listening) { stopAudio(); startAudio(); } }));
    el.querySelectorAll('button').forEach((b) => { b.textContent = M.spanLabel(Number(b.dataset.v)); });
  }
  press(el, s.span);
}
function paintFilters() {
  press($('cs-aband'), s.band);
  const can = Number.isFinite(s.deemphUs) && s.deemphUs > 0;
  $('cs-deemph').querySelectorAll('button').forEach((b) => { b.disabled = !can; });
  press($('cs-deemph'), can ? (s.deemph ? 'on' : 'off') : '');
}
function paintFlags() {
  const el = $('cs-flags');
  const names = side.flags(s.center, s.span);
  const key = names.map((m) => `${m.f}:${m.label}`).join(',');
  // Names that would overlap are left out, the tuned one keeping its place. The flags are
  // measured when they are made, never per frame: a width read after the frame's writes
  // forced the page's layout ten times a second.
  if (el.dataset.key !== key) {
    el.dataset.key = key;
    el.replaceChildren(...names.map((m) => {
      const f = document.createElement('span');
      f.className = 'cs-flag'; f.dataset.f = String(m.f); f.textContent = m.label;
      f.style.left = `${M.xOf(m.f, s.center, s.span) * 100}%`;
      return f;
    }));
    flagWidths = [];
  }
  const flags = [...el.children], W = draw.size(el)[0];
  // Measured once shown (made while the panel was hidden they read 0), before any is hidden.
  if (flagWidths.length !== flags.length && W > 0) { flags.forEach((f) => { f.hidden = false; }); flagWidths = flags.map((f) => f.offsetWidth); }
  const kept = M.placeFlags(flags.map((f, i) => ({ f: Number(f.dataset.f), x: (parseFloat(f.style.left) / 100) * W, w: flagWidths[i] || 0 })), s.tuned);
  flags.forEach((f, i) => {
    if (f.hidden !== !kept.has(i)) f.hidden = !kept.has(i);
    // Centred on its station, but never past the scope's edges: a name at the left edge
    // ran over SCRIBE's or DMR's card beside it (.46, 2026-10-22).
    const x = (parseFloat(f.style.left) / 100) * W, w = flagWidths[i] || 0;
    const dx = w && W ? `${Math.round(Math.max(0, Math.min(W - w, x - w / 2)) - x)}px` : '-50%';
    if (f.dataset.dx !== dx) { f.dataset.dx = dx; f.style.transform = `translateX(${dx})`; }
    f.classList.toggle('on', Math.abs(Number(f.dataset.f) - s.tuned) < M.MEM_MATCH_HZ);
  });
}
function paintVolume() {
  draw.lamps($('cs-vol-lamps'), M.VOL_LAMPS, Math.round((s.vol / 100) * M.VOL_LAMPS), M.volZone);
  $('cs-vol').textContent = String(s.vol);
}

// -- audio: the station's one player ------------------------------------------------------
function heardBand() {
  const [lo, hi] = M.AUDIO_BANDS[s.band] || [0, 0];
  if (hi) return [lo, hi];
  if (s.mode === 'WFM') return [30, 15000];
  return s.mode === 'CW' ? [200, 1500] : [100, 3000];
}
function applyBand() {
  const [lo, hi] = M.AUDIO_BANDS[s.band] || [0, 0];
  if (A() && s.listening) A().setBand(lo, hi, OWNER);
}
function startAudio() {
  if (!A() || s.state !== null) return;
  A().setVolume(s.vol);
  // In DMR the voice oasis-dmr decodes (8085), the slots HEAR chose; never the discriminator's buzz.
  const url = s.mode === 'DMR' && s.dmr ? dmr.audioUrl() : `${sdr.streamBase()}/audio`;
  A().play(url, OWNER, { gainDb: 0, onEnd: () => { if (s.listening) { s.listening = false; paintListen(); } } });
  s.listening = true; applyBand(); paintListen();
}
function stopAudio() {
  if (A() && A().owner() === OWNER) A().stop();
  s.listening = false; paintListen();
}
function paintListen() {
  $('cs-listen').disabled = s.state !== null;
  $('cs-listen').setAttribute('aria-pressed', String(s.listening));
  const dmrOn = s.listening && s.mode === 'DMR' && s.dmr;
  $('cs-aud-state').textContent = dmrOn ? t('receiver.dmr.audio', { ts: dmr.hearWord() })
    : t(s.listening ? 'receiver.console.this_screen' : 'receiver.console.not_playing');
}
window.addEventListener('oasis:audio-owner', (e) => {
  if (s.listening && e.detail && e.detail.owner !== OWNER) { s.listening = false; paintListen(); }
});
function paintEq() {
  if (!s.eqOn) return;
  const [lo, hi] = heardBand();
  const db = s.listening && A() ? A().levels(M.EQ_BANDS, lo, hi) : null;
  for (let b = 0; b < M.EQ_BANDS; b++) {
    s.eq[b] = db ? M.eqLevel(db[b], s.vol) : 0;
    s.peaks[b] = M.eqPeak(s.eq[b], s.peaks[b]);
  }
  draw.eq($('cs-eq'), s.eq, s.peaks);
  // The edges of the columns, so a filter's margins show (2.204.5's axis, back).
  const ax = M.eqAxis(lo, hi, A() && A().streamRate ? A().streamRate() : null);
  const hz = (v) => (v >= 1000 ? t('receiver.console.khz', { n: Math.round(v / 100) / 10 }) : String(v));
  const scale = $('cs-eq-scale');
  if (scale && scale.dataset.at !== ax.join()) {
    scale.dataset.at = ax.join();
    ax.forEach((v, i) => { scale.children[i].textContent = hz(v); });
  }
}
