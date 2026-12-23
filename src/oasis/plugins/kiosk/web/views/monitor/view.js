// MONITOR in the display area (the maintainer, 2026-10-25: the card maximized, "basic
// listen", no DMR, no SCAN, RDS in it too). The dial: the frequency, the mode, MEMORY and MODE (each a sheet over the view); the RDS line (MONITOR's own rds.js; the PS name is not shown:
// stations scroll it a word at a time, MONITOR's decision of 2026-10-20);
// the scope (MONITOR's trace: dB over the noise, the passband, the squelch dashed; a tap tunes
// there); SIGNAL · SQUELCH (a lamp tapped sets the squelch); TUNE − / + by the step chosen;
// at the side LISTEN and two tall sliders, SQL and VOL. The spectrum stream only while the
// view is open; controls through oasis-web as MONITOR's (sdr.js). Listening and the volume
// are core/receiver-audio.js's, shared with the card.
import { t } from '/js/texts.js';
import { ICONS } from '/layout/icons.js';
import * as audio from '../../core/receiver-audio.js';

export const id = 'monitor';

const BASE = '/plugins/receiver/panel/';
const STEPS = [1e6, 1e5, 25e3, 12.5e3, 5e3, 1e3];
const STEP_KEY = 'oasis.kiosk.monitor.step';
const STEP_TEXT = { 1e6: '1M', 1e5: '100k', 25e3: '25k', 12.5e3: '12.5k', 5e3: '5k', 1e3: '1k' };
const SIG_LAMPS = 30, DB_PER_LAMP = 2, SQL_MAX_DB = 40, VOL_STEP = 5;
const PENDING_MS = 1500;               // a dial just set wins over the frames that still say the old one
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

let box;
let on = false;
let M = null, draw = null, sdr = null, rds = null;   // MONITOR's own modules; rds: its RDS line
let stopStream = null;
const st = { source: '', range: null, tuned: 0, mode: 'NFM', center: 0, span: 0, sql: 0, over: null, open: false,
  offset: null, noise: null, floor: null, peakEma: null, recent: [], pendingTo: 0, step: null, memories: null };
let tuneWant = null, tuneTimer = null;
const $ = (sel) => box.querySelector(sel);

export function mount(body, head) {
  box = body;
  head.innerHTML = `${ICONS.rf}<span class="n">${esc(t('layout.panel.sigint'))}</span><span class="panel-meta" id="mv-n"></span>`;
  body.classList.add('k-mv');
  const SPK = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 6h2.5l3.5-3v10l-3.5-3h-2.5z" fill="currentColor" stroke="none"/><path d="M10.8 5.6a3.2 3.2 0 0 1 0 4.8M12.6 3.8a5.8 5.8 0 0 1 0 8.4"/></svg>';
  body.innerHTML = `<div class="mv-dial"><span class="mv-fq">—</span><span class="mv-mode"></span>
      <span class="mv-keys"><span class="mv-key" role="button" tabindex="0" data-sheet="memory"><em>${esc(t('kiosk.mon.memory'))}</em><b class="mv-mem">—</b></span>
      <span class="mv-key" role="button" tabindex="0" data-sheet="mode"><em>${esc(t('kiosk.mon.mode'))}</em><b class="mv-mk">—</b></span></span></div>
    <div class="mv-rds"><div class="cs-rds" hidden></div></div>
    <div class="mv-scope"><canvas></canvas><span class="mv-hint">${esc(t('kiosk.mon.tap_tune'))}</span><span class="mv-edge lo"></span><span class="mv-edge hi"></span></div>
    <div class="mv-sig"><span class="mv-sig-k">${esc(t('kiosk.mon.sig_sql'))}</span>
      <span class="mv-sig-l" role="slider" aria-label="${esc(t('kiosk.mon.sql_set'))}">${'<i></i>'.repeat(SIG_LAMPS)}<s class="mv-sqmk"></s></span><b class="mv-sig-v">—</b></div>
    <div class="mv-tune"><span class="mv-pm" role="button" tabindex="0" data-by="-1">−</span>
      ${STEPS.map((s) => `<span class="mv-step" role="button" tabindex="0" data-step="${s}">${STEP_TEXT[s]}</span>`).join('')}
      <span class="mv-pm" role="button" tabindex="0" data-by="1">+</span></div>
    <div class="mv-side"><button type="button" class="ctl-btn ok mv-listen" aria-pressed="false">${SPK}${esc(t('kiosk.mon.listen'))}</button>
      <div class="mv-sls">${slider('sql', t('kiosk.mon.sql'))}${slider('vol', t('kiosk.mon.volume'))}</div></div>
    <div class="mv-sheet" hidden><div class="mv-sheet-h"><b></b><button type="button" class="sbtn close">${esc(t('layout.panel.close'))}</button></div><div class="mv-sheet-b"></div></div>`;
  // The controls.
  $('.mv-scope canvas').addEventListener('click', tapTune);
  $('.mv-sig-l').addEventListener('click', (ev) => {
    const r = ev.currentTarget.getBoundingClientRect();
    const k = Math.max(0, Math.min(SIG_LAMPS - 1, Math.floor(((ev.clientX - r.left) / r.width) * SIG_LAMPS)));
    setSquelch(Math.min(SQL_MAX_DB, k * DB_PER_LAMP));
  });
  $('.mv-tune').addEventListener('click', (ev) => {
    const s = ev.target.closest('[data-step]');
    if (s) { st.step = Number(s.dataset.step); try { localStorage.setItem(STEP_KEY, String(st.step)); } catch (_) { /* this page */ } paintTune(); return; }
    const pm = ev.target.closest('[data-by]');
    if (pm) dial(M.snap(st.tuned, step()) + Number(pm.dataset.by) * step());
  });
  $('.mv-listen').addEventListener('click', () => audio.toggle(st.mode));
  $('.mv-dial').addEventListener('click', (ev) => { const k = ev.target.closest('[data-sheet]'); if (k) sheet(k.dataset.sheet); });
  $('.mv-sheet .sbtn').addEventListener('click', () => { $('.mv-sheet').hidden = true; });
  $('.mv-sheet-b').addEventListener('click', pick);
  drag($('[data-sl="sql"] .mv-tr'), (f) => Math.round((f * SQL_MAX_DB) / DB_PER_LAMP) * DB_PER_LAMP, (db) => { st.sql = db; paintSide(); }, setSquelch);
  drag($('[data-sl="vol"] .mv-tr'), (f) => Math.max(VOL_STEP, Math.round((f * 100) / VOL_STEP) * VOL_STEP), (v) => audio.setVolume(v), () => {});
  audio.watch(() => { if (on) paintSide(); });
  try { st.step = Number(localStorage.getItem(STEP_KEY)) || null; } catch (_) { st.step = null; }
}

function slider(name, label) {
  return `<div class="mv-sl" data-sl="${name}"><span class="mv-sl-k">${esc(label)}</span><div class="mv-tr" role="slider" aria-label="${esc(label)}">`
    + '<div class="mv-f"></div><div class="mv-k"></div></div><b class="mv-sl-v"></b></div>';
}

// A tall slider: a tap or a drag sets it; snap() makes the place a value, live() shows it, done() sends it.
function drag(track, snap, live, done) {
  let v = null;
  const at = (ev) => { const r = track.getBoundingClientRect(); return Math.max(0, Math.min(1, (r.bottom - ev.clientY) / r.height)); };
  track.addEventListener('pointerdown', (ev) => { track.setPointerCapture(ev.pointerId); v = snap(at(ev)); live(v); });
  track.addEventListener('pointermove', (ev) => { if (v == null) return; const n = snap(at(ev)); if (n !== v) { v = n; live(v); } });
  const end = () => { if (v != null) { done(v); v = null; } };
  track.addEventListener('pointerup', end);
  track.addEventListener('pointercancel', end);
}

export async function show() {
  on = true;
  if (!M) {
    try {
      let R;
      [M, draw, sdr, R] = await Promise.all(['model.js', 'draw.js', 'sdr.js', 'rds.js'].map((f) => import(BASE + f)));
      rds = R.createRds($('.cs-rds'));
    } catch (_) {
      $('.mv-dial .mv-fq').textContent = t('kiosk.mon.none');
      return;
    }
  }
  const s = await sdr.status();
  adopt(s);
  box.parentElement.classList.toggle('up', Boolean(s && s.running));
  if (s && s.running && on) open();
  if (!st.memories) sdr.memories().then((d) => { st.memories = d; paintDial(); });
  paintAll();
}

export function hide() {
  on = false;
  $('.mv-sheet').hidden = true;
  rds?.stop();
  if (stopStream) { stopStream(); stopStream = null; }
}

function open() {
  if (stopStream) return;
  stopStream = sdr.spectrum(frame, () => { stopStream = null; });
}

// The daemon's status (and each control's answer): what the dial and the side say.
function adopt(s) {
  if (!s || !s.ok) return;
  if (s.source != null) st.source = s.source;
  if (s.range_hz !== undefined) st.range = s.range_hz;
  if (Date.now() > st.pendingTo && s.tuned_hz) st.tuned = s.tuned_hz;
  if (s.mode) st.mode = s.mode;
  if (Number.isFinite(s.squelch_db)) st.sql = s.squelch_db;
  paintAll();
}

// A spectrum frame, as MONITOR's onFrame: the bins in the meter's units, the noise, the trace.
function frame(f) {
  if (!on) return;
  st.center = f.center_hz; st.span = f.span_hz;
  if (Date.now() > st.pendingTo && f.tuned_hz) st.tuned = f.tuned_hz;
  if (f.mode && f.mode !== st.mode) { st.mode = f.mode; audio.setMode(st.mode); }
  st.over = Number.isFinite(f.over_db) ? f.over_db : null;
  st.open = Boolean(f.squelch_open);
  rds.paint({ hz: st.tuned, mode: st.mode, rds: f.rds });
  if (Array.isArray(f.bins) && f.bins.length) {
    const bw = M.BANDWIDTH[st.mode] || 12500, x = M.xOf(st.tuned, st.center, st.span);
    if (x != null && Number.isFinite(f.channel_dbfs)) {
      const n = f.bins.length, c = Math.round(x * (n - 1)), half = Math.max(1, Math.round((bw / 2) / (st.span / n)));
      let best = -Infinity;
      for (let i = Math.max(0, c - half); i <= Math.min(n - 1, c + half); i++) best = Math.max(best, f.bins[i]);
      if (Number.isFinite(best)) st.offset = M.ema(st.offset, f.channel_dbfs - best, 0.05);
    }
    const off = st.offset || 0;
    st.noise = Number.isFinite(f.floor_db) ? f.floor_db + off : null;
    const bins = f.bins.map((v) => v + off);
    st.floor = M.ema(st.floor, M.percentile(bins, M.FLOOR_PCT), M.FLOOR_TAU);
    const top = Math.max(...bins);
    st.peakEma = st.peakEma == null || top > st.peakEma ? top : M.ema(st.peakEma, top, M.PEAK_TAU);
    st.recent.push(bins);
    while (st.recent.length > M.TRACE_FRAMES || (st.recent.length && st.recent[0].length !== bins.length)) st.recent.shift();
    draw.trace($('.mv-scope canvas'), M.smooth(st.recent), M.scopeRange(st.floor, st.peakEma), M.xOf(st.tuned, st.center, st.span),
      bw / st.span, 'fill', { noise: st.noise, sqlDb: st.sql });
    text('.mv-edge.lo', M.mhz(st.center - st.span / 2));
    text('.mv-edge.hi', M.mhz(st.center + st.span / 2));
  }
  paintDial();
  paintSignal();
}

function text(sel, v) { const n = $(sel); if (n && n.textContent !== v) n.textContent = v; }

// The step: the one chosen, else 100k on the FM band's WFM, else 12.5k.
const step = () => st.step || (st.mode === 'WFM' ? 1e5 : 12.5e3);

// The dial at once, the receiver at most every DIAL_MS (MONITOR's).
function dial(hz) {
  if (!M) return;
  st.tuned = M.clampHz(hz, st.source, st.range);
  st.pendingTo = Date.now() + PENDING_MS;
  tuneWant = st.tuned;
  if (!tuneTimer) tuneTimer = setTimeout(sendTune, 0);
  paintDial();
}
function sendTune() {
  const hz = tuneWant;
  tuneWant = null;
  sdr.tune(hz).then(adopt);
  tuneTimer = setTimeout(() => { tuneTimer = null; if (tuneWant != null) sendTune(); }, M.DIAL_MS);
}

// A tap on the scope: that frequency, on the step (a WFM station's 100k at most).
function tapTune(ev) {
  if (!st.span) return;
  const r = ev.currentTarget.getBoundingClientRect();
  dial(M.snap(st.center - st.span / 2 + ((ev.clientX - r.left) / r.width) * st.span, Math.min(step(), 1e5)));
}

async function setSquelch(db) {
  st.sql = db;
  paintSide();
  paintSignal();
  adopt(await sdr.squelch(db));
}

// MEMORY and MODE: a sheet over the view; a row tapped is chosen and the sheet closes.
function sheet(kind) {
  const sh = $('.mv-sheet');
  sh.dataset.kind = kind;
  sh.querySelector('.mv-sheet-h b').textContent = t(kind === 'mode' ? 'kiosk.mon.mode' : 'kiosk.mon.memory');
  const body = sh.querySelector('.mv-sheet-b');
  if (kind === 'mode') {
    body.innerHTML = `<div class="mv-modes">${M.sdrModes(false).map((m) => `<span class="mv-row mv-modebtn${M.toReceiver(m) === st.mode ? ' on' : ''}" role="button" tabindex="0"`
      + ` data-mode="${M.toReceiver(m)}">${esc(m)}</span>`).join('')}</div>`;
  } else {
    const d = st.memories || {};
    const group = (key, list) => (list && list.length ? `<div class="mv-group">${esc(t(key))}</div>` + list.map((m) => `<div class="mv-row mv-mem-row${m.f === st.tuned ? ' on' : ''}"`
      + ` role="button" tabindex="0" data-f="${m.f}" data-mode="${esc(m.mode || '')}"><b>${esc(M.mhz(m.f))}</b><span>${esc(m.label || '')}</span><i>${esc(M.fromReceiver(m.mode || ''))}</i></div>`).join('') : '');
    body.innerHTML = group('kiosk.mon.mem_stored', d.stored) + group('kiosk.mon.mem_presets', d.presets)
      || `<div class="k-empty">${esc(t('kiosk.mon.mem_none'))}</div>`;
  }
  sh.hidden = false;
  body.querySelector('.on')?.scrollIntoView({ block: 'center' });
}

async function pick(ev) {
  const r = ev.target.closest('[data-mode], [data-f]');
  if (!r) return;
  $('.mv-sheet').hidden = true;
  if (r.dataset.mode && r.dataset.mode !== st.mode) { st.mode = r.dataset.mode; audio.setMode(st.mode); adopt(await sdr.mode(st.mode)); }
  if (r.dataset.f) dial(Number(r.dataset.f));
  paintAll();
}

function paintAll() { paintDial(); paintSignal(); paintTune(); paintSide(); }

function paintDial() {
  if (!M) return;
  text('.mv-fq', st.tuned ? M.mhz(st.tuned) : '—');
  text('.mv-mode', M.fromReceiver(st.mode || ''));
  text('.mv-mk', M.fromReceiver(st.mode || '') || '—');
  const all = [...(st.memories?.stored || []), ...(st.memories?.presets || [])];
  const here = all.find((m) => m.f === st.tuned);
  text('.mv-mem', here ? here.label : '—');
}

function paintSignal() {
  const n = Number.isFinite(st.over) ? Math.max(0, Math.min(SIG_LAMPS, Math.round(st.over / DB_PER_LAMP))) : 0;
  const gate = Math.max(3, st.sql || 0);
  box.querySelectorAll('.mv-sig-l > i').forEach((lamp, k) => {
    const mid = k * DB_PER_LAMP + DB_PER_LAMP / 2;
    const c = k < n ? `${mid < 10 ? 'b' : mid <= 20 ? 'g' : 'a'}${(k + 1) * DB_PER_LAMP <= gate ? ' q' : ''}` : '';
    if (lamp.className !== c) lamp.className = c;
  });
  $('.mv-sqmk').style.left = `${(Math.round(st.sql / DB_PER_LAMP) / SIG_LAMPS) * 100}%`;
  $('.mv-sig').classList.toggle('open', st.open);
  text('.mv-sig-v', t('kiosk.mon.sig_sql_db', { sig: Number.isFinite(st.over) ? Math.round(st.over) : '—', sql: Math.round(st.sql) }));
}

function paintTune() {
  box.querySelectorAll('[data-step]').forEach((s) => s.classList.toggle('on', Number(s.dataset.step) === step()));
}

function paintSide() {
  const b = $('.mv-listen');
  b.setAttribute('aria-pressed', String(audio.isListening()));
  const set = (name, frac, label) => {
    const sl = box.querySelector(`[data-sl="${name}"]`);
    sl.querySelector('.mv-f').style.height = `${frac * 100}%`;
    sl.querySelector('.mv-k').style.bottom = `calc(${frac * 100}% - var(--kh) / 2)`;
    sl.querySelector('.mv-sl-v').textContent = label;
  };
  set('sql', st.sql / SQL_MAX_DB, t('kiosk.mon.db', { n: Math.round(st.sql) }));
  set('vol', audio.volume() / 100, `${audio.volume()}%`);
}
