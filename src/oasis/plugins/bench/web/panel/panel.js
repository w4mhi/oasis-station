// BENCH: SWEEP, TUNE and CALIBRATE on a free SDR (an RTL-SDR or the Pluto). The panel
// is the set-up and the reading; its side column (layout.json "side", overlay(el)) is
// the run, the best and the saved runs. Everything live arrives as bench.run.

import { subscribe } from '/js/events.js';
import { apply, formatDate, t } from '/js/texts.js';
import {
  allPick, axisValues, binAt, defaultPick, deltaSvg, dongleRows, donglesHtml, esc, estimateMin, firText, grids, isLive, loadPick,
  heard, mhz, nonePick, nowText, pickBody, pickCells, pickCount, pickHtml, progress, rank, recordsHtml, recordValues, rowsHtml,
  binText, endNote, signed, sinceView, spectrumSvg, sweepPlan, startSettings, stepCells, stepsHtml, sweepsHtml, togglePick, TUNE_FALLBACK,
  freqHz, identityText, nudgeSetting, radioName, sameSettings, sdrSettings, sdrSig, settingText,
} from './model.js';
import { createCal } from './cal.js';
import { createPackets } from './packets.js';

const KEEPALIVE_MS = 60000;     // tells oasis-bench a screen watches; a LISTEN runs until STOP either way
const TICK_MS = 1000;           // a sweep publishes only its start and end: the clock is ours
const LAST_KEY = 'oasis.bench.tune.last';     // this browser's last vol and FIR
const PICK_KEY = 'oasis.bench.tune.pick';     // this browser's sweep values and step length
const SPEC = { w: 1000, h: 320, pad: { l: 46, r: 10, t: 12, b: 22 } };
const DELTA = { w: 1000, h: 110, pad: { l: 46, r: 10, t: 8, b: 16 } };
const META = { sweep: 'bench.meta.sweep', tune: 'bench.meta.tune', cal: 'bench.meta.cal' };
const STEPPER = { gain: 'bench.step.gain', ppm: 'bench.step.ppm', vol: 'bench.step.vol', fir: 'bench.step.fir', rx: 'bench.step.rx' };
const RTL_SETTINGS = ['gain', 'ppm', 'vol', 'fir'];
const BEST = [['gain', 'bench.field.gain'], ['ppm', 'bench.field.ppm'], ['fir', 'bench.field.fir'],
  ['vol', 'bench.field.vol'], ['per_min', 'bench.field.per_min'], ['level', 'bench.field.level']];

const st = {
  identified: new Set(),         // serials whose tuner this page asked for (identify)
  kept: null,                    // the SDR whose ended run set LIVE SETTINGS (keepHeard)
  el: null, ov: null, tool: 'tune', shown: false, followed: false, keep: null, tick: null,
  info: null, view: null, serial: null,
  sweepSet: { preset: '2m', gain: 32.8, dwell: 20, step_hz: 5000 },
  tuneSet: { freq_hz: null, ...TUNE_FALLBACK }, extraFreq: null, seeded: null,
  sweeps: [], records: [], pick: { a: null, b: null }, docs: new Map(), cmp: null, plot: null, renaming: null,
  sel: null, picking: false,      // the TUNE sweep's picked values; picking: the picker over a finished run
  selKind: null,                  // the kind st.sel was loaded for: the Pluto keeps its own picks
  cal: null,                      // CALIBRATE (cal.js)
  pk: null,                       // TUNE's bar, packets and direwolf's lines (packets.js)
  sdr: { sig: null, values: null },   // SDR SETTINGS: the chosen SDR's, as edited before APPLY
};

const q = (id) => (st.el && st.el.querySelector(`#bench-${id}`)) || (st.ov && st.ov.querySelector(`#bench-${id}`));
const when = (s) => formatDate(new Date(s * 1000), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });
const hms = (s) => formatDate(new Date(s * 1000), { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
const num = (v, d = 1) => (typeof v === 'number' ? v.toFixed(d) : '—');
const view = () => (st.view ? sinceView(st.view, Date.now()) : null);
const tuneView = () => (st.view && st.view.tool === 'tune' ? st.view.tune || null : null);

function readLast() {
  try { return JSON.parse(window.localStorage.getItem(LAST_KEY) || 'null') || {}; } catch (e) { return {}; }
}

function saveLast(name, value) {
  if (name !== 'vol' && name !== 'fir') return;
  try { window.localStorage.setItem(LAST_KEY, JSON.stringify({ ...readLast(), [name]: value })); } catch (e) { /* not fatal */ }
}

const pickKey = (kind) => (kind === 'pluto' ? `${PICK_KEY}.pluto` : PICK_KEY);

function readPick(kind) {
  try { return JSON.parse(window.localStorage.getItem(pickKey(kind)) || 'null'); } catch (e) { return null; }
}

function setPick(sel) {
  st.sel = sel;
  try { window.localStorage.setItem(pickKey(st.selKind), JSON.stringify(sel)); } catch (e) { /* not fatal */ }
  render();
}

// The chosen SDR and its kind; the Pluto has its own gains and no FIR.
const radios = () => { const tn = (st.info || {}).tuners || {}; return [...(tn.free || []), ...(tn.held || [])]; };
const chosen = () => radios().find((d) => d.serial === st.serial) || null;
const kindNow = () => (chosen() || {}).kind || 'rtl-sdr';
const pluto = () => kindNow() === 'pluto';
const tuneGains = () => (pluto() ? ((st.info || {}).pluto || {}).tune_gains : (st.info || {}).tune_gains) || [];
const planFor = (kind) => (kind === 'pluto' ? ((st.info || {}).pluto || {}).plan : (st.info || {}).plan) || [];

// The picks for the chosen kind, loaded when the kind changes.
function pickFor(kind) {
  if (!st.info || st.selKind === kind) return;
  st.selKind = kind;
  st.sel = loadPick(readPick(kind), grids(st.info, kind), defaultPick(planFor(kind), st.info.step_s), st.info.steps_s);
}

// The plan a TUNE sweep runs (or ran): its own, else the server's default.
const runPlan = () => { const tv = tuneView(); return (tv && tv.plan) || (st.info || {}).plan || []; };

// Which dongle and stored params TUNE's settings were last seeded from.
const seedSig = (d) => (d ? `${d.serial}|${JSON.stringify(d.params || {})}` : null);

async function send(url, body, method = 'POST') {
  const init = method === 'GET' ? { cache: 'no-store' } : { method, body: JSON.stringify(body || {}),
    headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' } };
  const r = await fetch(url, init);
  const out = await r.json().catch(() => ({}));
  if (!r.ok || out.ok === false) throw new Error(out.error || `HTTP ${r.status}`);
  return out;
}
const get = (url) => send(url, null, 'GET');

// Only when it changed: TUNE publishes about once a second, and a rebuilt
// button under the pointer swallows the click. Compared with the last string
// written, never innerHTML: the browser re-serialises (disabled="", <line></line>).
const written = new WeakMap();
function html(el, s) {
  if (!el || written.get(el) === s) return;
  written.set(el, s);
  el.innerHTML = s;
}

function say(text) {
  const m = q('msg');
  m.textContent = text || '';
  m.hidden = !text;
}

// A .seg row: <button aria-pressed> per item, as RADIO's seg().
// A <select> of items; rebuilt only when they change, so an open list is not reset.
function select(host, items, value, off = false) {
  if (!host) return;
  const sig = JSON.stringify([items.map((it) => [it.label, it.value]), value, off]);
  if (host.dataset.sig === sig) return;
  host.dataset.sig = sig;
  host.textContent = '';
  for (const it of items) {
    const o = document.createElement('option');
    o.value = String(it.value);
    o.textContent = it.label;
    o.selected = it.value === value;
    host.append(o);
  }
  host.disabled = off;
}

function seg(host, items, isOn, pick, off = false) {
  if (!host) return;
  const sig = JSON.stringify([items.map((it) => [it.label, isOn(it)]), off]);
  if (host.dataset.sig === sig) return;
  host.dataset.sig = sig;
  host.textContent = '';
  for (const it of items) {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = it.label;
    b.setAttribute('aria-pressed', String(isOn(it)));
    b.disabled = off;
    b.addEventListener('click', () => pick(it));
    host.append(b);
  }
}

// ── loading ──────────────────────────────────────────────────────────────────

async function loadInfo() {
  try {
    st.info = await get('/api/bench');
    if (st.tuneSet.freq_hz == null) st.tuneSet.freq_hz = st.info.channels[0] ?? null;
  } catch (e) { say(e.message); }
  render();
  renderLists();
}

async function loadSweeps() {
  try { st.sweeps = (await get('/api/bench/sweeps')).sweeps || []; } catch (e) { say(e.message); }
  const ids = new Set(st.sweeps.map((s) => s.id));
  for (const k of ['a', 'b']) if (st.pick[k] && !ids.has(st.pick[k])) st.pick[k] = null;
  if (!st.pick.a && !st.pick.b && st.sweeps.length) {
    st.pick.b = st.sweeps[0].id;
    st.pick.a = st.sweeps[1] ? st.sweeps[1].id : null;
  }
  await compare();
}

async function loadRecords() {
  try { st.records = ((await get('/api/bench/records')).records || []).slice().reverse(); } catch (e) { say(e.message); }
  renderLists();
}

async function doc(id) {
  if (!id) return null;
  if (!st.docs.has(id)) {
    try { st.docs.set(id, (await get(`/api/bench/sweeps/${encodeURIComponent(id)}`)).sweep); } catch (e) { say(e.message); return null; }
  }
  return st.docs.get(id);
}

async function compare() {
  const { a, b } = st.pick;
  await Promise.all([doc(a), doc(b)]);
  st.cmp = null;
  if (a && b) {
    try {
      const r = await fetch(`/api/bench/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`, { cache: 'no-store' });
      const out = await r.json();
      if (r.ok || out.reason) st.cmp = out;
      else say(out.error);
    } catch (e) { say(e.message); }
  }
  render();
  renderLists();
}

// ── the run ──────────────────────────────────────────────────────────────────

function onView(v) {
  const was = st.view;
  st.view = v;
  // A run holds the board (layout/full.js): CLOSE waits for STOP.
  document.dispatchEvent(new CustomEvent('oasis:busy', { detail: { panel: 'bench', busy: !!(v && isLive(v)) } }));
  paintState();
  if (v && isLive(v) && v.tool === 'tune' && v.tune && v.tune.mode === 'sweep') st.picking = false;
  if (!st.followed && v) {
    st.followed = true;
    if (isLive(v) && v.tool) setTool(v.tool);
    else keepHeard(v);                                // opened after a run: LIVE SETTINGS take what it played
  }
  if (was && isLive(was) && v && !isLive(v)) {
    keepHeard(v);                                     // LIVE SETTINGS keep what was heard: APPLY stores it
    loadInfo();                                       // the dongles may have changed meanwhile
    const note = endNote(v, t);                       // NOW goes back to idle; why it ended stays here
    if (note) say(note);
    if (v.tool === 'sweep' && v.state === 'done' && v.sweep && v.sweep.id) {
      if (st.pick.b && st.pick.b !== v.sweep.id) st.pick.a = st.pick.b;
      st.pick.b = v.sweep.id;
      loadSweeps();
    }
  }
  timers();
  render();
}

// A TUNE run that ended: its values into LIVE SETTINGS, ahead of its SDR's stored ones (renderDongles).
function keepHeard(v) {
  const kept = heard(v);
  if (!kept) return;
  Object.assign(st.tuneSet, kept);
  st.kept = v.serial || null;
  if (!((st.info || {}).channels || []).includes(kept.freq_hz)) st.extraFreq = kept.freq_hz;
}

// LISTEN's keepalive while BENCH is shown; a 1 s clock while a sweep runs.
function timers() {
  const v = st.view;
  const listen = st.shown && !!v && v.tool === 'tune' && v.state === 'listening';
  if (listen && !st.keep) {
    const ping = () => send('/api/bench/keepalive', {}).catch(() => {});
    ping();
    st.keep = setInterval(ping, KEEPALIVE_MS);
  } else if (!listen && st.keep) {
    clearInterval(st.keep);
    st.keep = null;
  }
  const sweeping = st.shown && !!v && (v.state === 'sweeping' || v.state === 'calibrating');
  if (sweeping && !st.tick) st.tick = setInterval(renderNow, TICK_MS);
  else if (!sweeping && st.tick) { clearInterval(st.tick); st.tick = null; }
}

// quiet keeps the status line: a caller that has already said something.
async function act(url, body, quiet = false) {
  try {
    const out = await send(url, body);
    if (!quiet) say('');
    const { ok, ...v } = out;
    if (ok && 'state' in v) onView(v);
    return out;
  } catch (e) { say(e.message); return null; }
}

function startSweep() {
  const s = st.sweepSet;
  const body = { tool: 'sweep', serial: st.serial, gain: s.gain, dwell_s: s.dwell, step_hz: s.step_hz,
    label: q('label').value.trim() };
  if (s.preset) body.preset = s.preset;
  else {
    body.lo_hz = Math.round(Number(q('lo').value) * 1e6);
    body.hi_hz = Math.round(Number(q('hi').value) * 1e6);
  }
  act('/api/bench/start', body);
}

function startTune(mode) {
  const s = st.tuneSet;
  act('/api/bench/start', { tool: 'tune', mode, serial: st.serial, freq_hz: s.freq_hz, gain: s.gain, ppm: s.ppm,
    vol: s.vol, fir: s.fir, ...(mode === 'sweep' && st.sel ? pickBody(st.sel) : {}) });
}

// During LISTEN a change is sent at once (the runner restarts rtl_fm once it settles);
// the reply already carries the chosen value. A TUNE sweep owns all but the volume.
function step(name, dir) {
  const v = st.view;
  const t0 = tuneView();
  const live = !!t0 && isLive(v);
  const cur = live ? t0[name] : st.tuneSet[name];
  const next = nudgeSetting(name, cur, dir, tuneGains());          // gain: AUTO below its lowest rung
  if (next === undefined) return;
  saveLast(name, next);
  if (live) act('/api/bench/set', { [name]: next });
  else { st.tuneSet[name] = next; renderSetup(); }
}

// ── the panel ────────────────────────────────────────────────────────────────

// The bar's first cell: a run going (it holds the board) or none.
function paintState() {
  const live = !!(st.view && isLive(st.view));
  q('state').textContent = t(live ? 'bench.state.running' : 'bench.state.idle');
  q('state').className = `con-badge con-box${live ? ' up' : ''}`;
}

function setTool(tool) {
  st.tool = tool;
  q('tool').querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.tool === tool)));
  for (const root of [st.el, st.ov]) {
    if (root) root.querySelectorAll('[data-for]').forEach((n) => { n.hidden = n.dataset.for !== tool; });
  }
  q('meta').textContent = t(META[tool]);
  render();
}

// The chosen SDR is free (a run takes only a free one).
const chosenFree = () => (((st.info || {}).tuners || {}).free || []).some((d) => d.serial === st.serial);

function renderDongles() {
  const tn = (st.info || {}).tuners || { free: [], held: [] };
  const free = tn.free || [];
  if (!radios().some((d) => d.serial === st.serial)) st.serial = (free[0] || radios()[0] || {}).serial || null;
  pickFor(kindNow());
  // With no run live, TUNE starts from the chosen SDR's own gain and ppm.
  const mine = free.find((d) => d.serial === st.serial);
  if (mine && st.kept && st.kept !== mine.serial) st.kept = null;   // another SDR chosen: its own values
  if (mine && !isLive(st.view) && seedSig(mine) !== st.seeded) {
    st.seeded = seedSig(mine);
    if (st.kept === mine.serial) st.kept = null;      // the run on this SDR just set LIVE SETTINGS: they stay
    else Object.assign(st.tuneSet, startSettings(mine.params, readLast(), tuneGains()));
  }
  const rows = dongleRows(tn, st.serial, t);
  html(q('dongles'), donglesHtml(rows, isLive(st.view)));
  const line = (id, text) => { q(id).textContent = text; q(id).hidden = !text; };
  line('no-free', !st.info ? '' : !free.length ? t('bench.dongle.none_free') : !chosenFree() ? t('bench.dongle.pick_free') : '');
  renderSdr();
}

// SDR SETTINGS: the chosen SDR as it is, read-only (the maintainer, 2026-10-26): what it was
// read as and what its services run with. LOAD copies them into LIVE SETTINGS.
function renderSdr() {
  const d = chosen();
  q('sdr').hidden = !d;
  if (!d) return;
  const id = identityText(d, t);
  q('sdr-id').textContent = id;
  q('sdr-id').hidden = !id;
  identify(d);
  const stored = sdrSettings(d.params);
  const names = pluto() ? ['gain', 'ppm', 'rx'] : RTL_SETTINGS;    // the Pluto: its port, no FIR and no volume
  html(q('sdr-values'), names.map((name) => `<div class="bench-stepper"><span class="bench-k">${esc(t(STEPPER[name]))}</span>`
    + `<span class="bench-v">${esc(settingText(name, stored[name], t))}</span></div>`).join(''));
  q('sdr-load').disabled = !chosenFree() || isLive(st.view);
}

// LOAD: the SDR's stored settings into LIVE SETTINGS, to test from.
function loadSdr() {
  const d = chosen();
  if (!d || !chosenFree() || isLive(st.view)) return;
  Object.assign(st.tuneSet, startSettings(d.params, readLast(), tuneGains()));
  renderSetup();
}

// A free RTL-SDR's tuner not read yet: read it once (oasis-bench opens it for a moment), then the list again.
function identify(d) {
  if (d.kind !== 'rtl-sdr' || d.tuner || !chosenFree() || isLive(st.view) || st.identified.has(d.serial)) return;
  st.identified.add(d.serial);
  send('/api/bench/identify', { serial: d.serial }).then((r) => { if (r && r.tuner) loadInfo(); }).catch(() => {});
}

// APPLY TO <SDR>: LIVE SETTINGS stored on the chosen SDR (what was tested). Only a free SDR,
// no run live: the values heard stay in LIVE SETTINGS when the run ends (heard()).
async function applyTune() {
  const d = chosen();
  if (!d || !applyable()) return;
  const v = st.tuneSet;
  const stored = sdrSettings(d.params);
  try {
    if (pluto()) {
      await send('/api/bench/apply', { serial: st.serial, gain: v.gain, ppm: v.ppm, rx: stored.rx });
      say(t('bench.sdr.saved_pluto', { name: radioName(st.serial, t), gain: settingText('gain', v.gain, t), ppm: settingText('ppm', v.ppm, t),
        rx: settingText('rx', stored.rx, t) }));
    } else {
      await send('/api/bench/apply', { serial: st.serial, gain: v.gain, ppm: v.ppm, fir: v.fir, vol: v.vol });
      say(t('bench.sdr.saved', { serial: st.serial, gain: settingText('gain', v.gain, t), ppm: settingText('ppm', v.ppm, t),
        fir: settingText('fir', v.fir, t), vol: settingText('vol', v.vol, t) }));
    }
    loadInfo();                           // the stored values are these now
  } catch (e) { say(e.message); }
}

// APPLY is possible on a free SDR with no run live, when LIVE SETTINGS differ from what it stores.
function applyable() {
  const d = chosen();
  if (!d || !chosenFree() || isLive(st.view)) return false;
  const stored = sdrSettings(d.params);
  const v = { ...stored, gain: st.tuneSet.gain, ppm: st.tuneSet.ppm, ...(pluto() ? {} : { fir: st.tuneSet.fir, vol: st.tuneSet.vol }) };
  return !sameSettings(v, stored);
}

function renderSetup() {
  const info = st.info || { presets: [], gains: [], dwells: [], channels: [], plan: [] };
  const s = st.sweepSet;
  const bands = [...info.presets.map((p) => ({ label: p.name, value: p.id })), { label: t('bench.band.custom'), value: '' }];
  seg(q('bands'), bands, (it) => it.value === (s.preset || ''), (it) => {
    s.preset = it.value || null;
    const p = info.presets.find((x) => x.id === s.preset);
    if (p) s.step_hz = p.step_hz;                               // the band's bin to start from; any bin may follow
    renderSetup();
  });
  const chosen = info.presets.find((p) => p.id === s.preset);
  q('range').textContent = chosen ? t('bench.range', { lo: mhz(chosen.lo_hz), hi: mhz(chosen.hi_hz) }) : '';
  q('custom').hidden = !!s.preset;
  if (document.activeElement !== q('step')) q('step').value = binText(s.step_hz);
  const [lo, hi] = chosen ? [chosen.lo_hz, chosen.hi_hz] : [Number(q('lo').value) * 1e6, Number(q('hi').value) * 1e6];
  const plan = sweepPlan(lo, hi, s.step_hz, s.dwell, kindNow());
  q('sweep-plan').textContent = plan.ok
    ? t('bench.sweep.plan', { points: plan.points, hops: plan.hops, per: plan.per_s < 1 ? plan.per_s.toFixed(2) : plan.per_s.toFixed(1) })
    : t(`bench.sweep.${plan.reason}`, { bins: plan.points, max: plan.max });
  st.sweepOk = plan.ok;
  const sweepGains = pluto() ? ((info.pluto || {}).gains || []) : info.gains;
  if (sweepGains.length && !sweepGains.includes(s.gain)) s.gain = pluto() ? (info.pluto || {}).gain : 32.8;
  const gains = sweepGains.map((g) => ({ label: g.toFixed(1), value: g }));
  const pickGain = (it) => { s.gain = it.value; renderSetup(); };
  seg(q('gains-1'), gains.slice(0, 5), (it) => it.value === s.gain, pickGain);
  seg(q('gains-2'), gains.slice(5), (it) => it.value === s.gain, pickGain);
  seg(q('dwells'), info.dwells.map((d) => ({ label: t('bench.dwell.s', { n: d }), value: d })),
    (it) => it.value === s.dwell, (it) => { s.dwell = it.value; renderSetup(); });

  const tv = tuneView();
  const live = !!tv && isLive(st.view);
  const ts = live ? tv : st.tuneSet;
  const freqs = [...info.channels];
  if (st.extraFreq && !freqs.includes(st.extraFreq)) freqs.push(st.extraFreq);
  if (live && !freqs.includes(tv.freq_hz)) freqs.push(tv.freq_hz);
  const names = info.channel_names || {};                       // 'EU 144.800': configuration/core/channels.json
  select(q('channels'), freqs.map((hz) => ({ label: names[String(hz)] || mhz(hz), value: hz })), ts.freq_hz, live);
  q('freq').disabled = live;
  const shown = { gain: settingText('gain', ts.gain, t), ppm: signed(ts.ppm), vol: Number(ts.vol).toFixed(2), fir: firText(ts.fir, t) };
  const tuneNames = pluto() ? ['gain', 'ppm', 'vol'] : RTL_SETTINGS;     // no FIR on the Pluto
  html(q('steppers'), tuneNames.map((name) => {
    const owned = live && st.view.state === 'tuning' && name !== 'vol';
    const end = (dir) => owned || nudgeSetting(name, ts[name], dir, tuneGains()) === undefined;
    return `<div class="bench-stepper"><span class="bench-k">${esc(t(STEPPER[name]))}</span>`
      + `<button type="button" class="nudge bench-stepbtn" data-name="${name}" data-dir="-1"${end(-1) ? ' disabled' : ''}>−</button>`
      + `<span class="bench-v">${esc(shown[name])}</span>`
      + `<button type="button" class="nudge bench-stepbtn" data-name="${name}" data-dir="1"${end(1) ? ' disabled' : ''}>+</button></div>`;
  }).join(''));
  const sdr = radios().find((d) => d.serial === st.serial);       // chosen() is shadowed here by the sweep preset
  q('tune-apply').hidden = !sdr;
  if (sdr) q('tune-apply').textContent = t('bench.apply.to', { serial: radioName(st.serial, t) });
  q('tune-apply').disabled = !applyable();

  const sel = st.sel || defaultPick(planFor(kindNow()));
  seg(q('step-lens'), (info.steps_s || [sel.step_s]).map((n) => ({ label: t('bench.dwell.s', { n }), value: n })),
    (it) => it.value === sel.step_s, (it) => setPick({ ...sel, step_s: it.value }), live && st.view.state === 'tuning');
  const hint = info.decoder
    ? `${t('bench.tune.hint', { gains: sel.gain.length, ppms: sel.ppm.length, firs: sel.fir.length, vols: (sel.vol || []).length, s: sel.step_s })} ${t('bench.tune.decoder', { name: info.decoder })}`
    : (st.info ? t('error.bench.no_decoder') : '');
  const listenOnly = (info.listen_only || []).includes(ts.freq_hz);   // the ISS: LISTEN, never a sweep
  const lead = [listenOnly ? t('bench.tune.listen_only') : ''].filter(Boolean);
  q('tune-hint').textContent = lead.join(' ');                 // warnings stay visible; the help is a tooltip
  q('tune-hint').hidden = !lead.length;
  q('listen').title = q('tune-sweep').title = hint;
  q('tune-sweep').textContent = t('bench.tune.sweep', { min: estimateMin(sel) });

  const running = isLive(st.view);
  const none = !st.serial || !chosenFree();
  q('sweep-start').hidden = running;
  q('sweep-start').disabled = none || !st.sweepOk;
  q('sweep-stop').hidden = !running;
  q('listen').hidden = q('tune-sweep').hidden = running;
  q('listen').disabled = q('tune-sweep').disabled = none || !info.decoder;
  if (!pickCount(sel) || listenOnly) q('tune-sweep').disabled = true;
  q('tune-stop').hidden = !running;
}

function renderSweep() {
  const A = st.pick.a ? st.docs.get(st.pick.a) : null;
  const B = st.pick.b ? st.docs.get(st.pick.b) : null;
  const label = (d) => (d ? d.label || when(d.at) : '—');
  q('la').textContent = label(A);
  q('lb').textContent = label(B);
  const together = A && B && st.cmp && st.cmp.ok;
  const [a, b] = together ? [A, B] : [B ? null : A, B];
  const src = a || b;
  const marks = (together ? st.cmp.marks : src && src.marks) || [];          // configuration/core/channels.json's, for this range
  const { c, svg } = spectrumSvg(a, b, marks, SPEC);
  st.plot = c.n ? { c, a, b } : null;
  html(q('spec'), svg || `<text class="bench-ax" x="50%" y="${SPEC.h / 2}" text-anchor="middle">${esc(t('bench.chart.empty'))}</text>`);
  html(q('delta'), together ? deltaSvg(A, B, DELTA, st.cmp) : '');

  const cmp = st.cmp;
  const warn = cmp && (cmp.ok ? cmp.gain_warning : cmp.reason);
  q('warn').hidden = !warn;
  q('warn').textContent = warn ? t(warn.key, warn.vars) : '';
  html(q('rows'), rowsHtml(cmp, t)
    || `<tr><td colspan="6" class="bench-empty">${esc(t(st.sweeps.length > 1 ? 'bench.chart.pick' : 'bench.chart.empty'))}</td></tr>`);
}

function readout(ev) {
  const p = st.plot;
  const out = q('cross');
  const cx = q('cx');
  if (!p || !cx) return;
  if (!ev) { cx.setAttribute('opacity', '0'); out.textContent = t('bench.chart.hover'); return; }
  const r = q('spec').getBoundingClientRect();
  const i = binAt((ev.clientX - r.left) / r.width, p.c.n, SPEC);
  cx.setAttribute('x1', p.c.x(i));
  cx.setAttribute('x2', p.c.x(i));
  cx.setAttribute('opacity', '.55');
  const src = p.a || p.b;
  const va = p.a ? p.a.bins[i] : null;
  const vb = p.b ? p.b.bins[i] : null;
  out.textContent = t('bench.chart.readout', { mhz: mhz(src.lo_hz + src.step_hz * i, 4), a: num(va), b: num(vb),
    d: va !== null && vb !== null ? num(vb - va) : '—' });
}

function renderTune() {
  const tv = tuneView() || {};
  const info = st.info || { plan: [] };
  // A sweep shows its step grid; a LISTEN its packets. With no run yet the grid is the picker.
  const sweep = !tuneView() || tv.mode === 'sweep';
  st.pk.render(tv, isLive(st.view), sweep);
  q('grid').hidden = !sweep;

  // Before a sweep (and over a finished one, on request) the grid is the picker.
  const run = tv.mode === 'sweep';
  const picking = !!st.sel && !(run && isLive(st.view)) && (!run || st.picking);
  const g = grids(info, kindNow());
  const results = run ? tv.results || [] : [];
  const best = tv.best ? { gain: tv.best.gain, ppm: tv.best.ppm, fir: tv.best.fir, vol: tv.best.vol } : rank(results);
  const cells = picking ? [] : stepCells(results, runPlan(), best, (st.view || {}).state === 'tuning');
  const row = (stage) => (picking ? pickCells(st.sel, stage, g[stage]) : cells.filter((c) => c.stage === stage));
  const gains = row('gain');
  const ppms = row('ppm');
  const firs = row('fir');
  const vols = row('vol');
  const n = (list) => (picking ? list.filter((c) => c.on).length : list.length);
  const label = (stage, v) => (stage === 'ppm' ? signed(v) : stage === 'fir' ? firText(v, t) : v.toFixed(1));
  const draw = (stage, list) => html(q(`${stage}-steps`), picking ? pickHtml(list, label) : stepsHtml(list));
  const axis = (list, fmt) => axisValues(list).map((v) => `<span>${esc(fmt(v))}</span>`).join('');
  q('gain-title').textContent = t('bench.steps.gain', { n: n(gains) });
  q('ppm-title').textContent = t('bench.steps.ppm', { n: n(ppms) });
  q('fir-title').textContent = t('bench.steps.fir', { n: n(firs) });
  q('vol-title').textContent = t('bench.steps.vol', { n: n(vols) });
  // Each stage's best, large, as the audio level shows its reading; none while picking.
  const big = (stage) => (picking || !best || !(stage in best) || (stage !== 'fir' && best[stage] == null) ? '—'
    : stage === 'gain' ? t('bench.unit.db', { v: best.gain.toFixed(1) }) : label(stage, best[stage]));
  for (const stage of ['gain', 'ppm', 'fir', 'vol']) q(`${stage}-best`).textContent = big(stage);
  // The legend and the picker's help are the card's tooltip.
  q('grid').title = picking ? `${t('bench.pick.legend', { min: estimateMin(st.sel) })}. ${t('bench.pick.hint')} ${t('bench.pick.fir_hint')}`
    : t('bench.steps.legend', { s: tv.step_s || 60, min: 3 });
  q('pick-edit').hidden = !run || isLive(st.view);
  q('pick-edit').textContent = t(st.picking ? 'bench.pick.results' : 'bench.pick.edit');
  st.el.querySelectorAll('.bench-pick-acts').forEach((el) => { el.hidden = !picking; });
  draw('gain', gains);
  q('gain-steps').style.gridTemplateColumns = `repeat(${gains.length || 1}, minmax(0, 1fr))`;
  draw('ppm', ppms);
  q('ppm-steps').style.gridTemplateColumns = `repeat(${ppms.length || 1}, minmax(0, 1fr))`;
  html(q('gain-axis'), picking ? '' : axis(gains, (v) => v.toFixed(1)));
  html(q('ppm-axis'), picking ? '' : axis(ppms, signed));
  q('fir-steps').closest('.bench-stage').hidden = pluto();
  draw('fir', firs);
  q('fir-steps').style.gridTemplateColumns = `repeat(${firs.length || 1}, minmax(0, 1fr))`;
  html(q('fir-axis'), picking ? '' : firs.map((c) => `<span>${esc(firText(c.value, t))}</span>`).join(''));
  q('fir-axis').style.gridTemplateColumns = q('fir-steps').style.gridTemplateColumns;
  q('vol-steps').closest('.bench-stage').hidden = pluto();                // APPLY stores no volume on the Pluto
  draw('vol', vols);
  q('vol-steps').style.gridTemplateColumns = `repeat(${vols.length || 1}, minmax(0, 1fr))`;
  html(q('vol-axis'), picking ? '' : vols.map((c) => `<span>${esc(c.value.toFixed(1))}</span>`).join(''));
  q('vol-axis').style.gridTemplateColumns = q('vol-steps').style.gridTemplateColumns;
}

// ── the overlay ──────────────────────────────────────────────────────────────

function renderNow() {
  if (!st.ov) return;
  const v = view();
  const now = nowText(v, runPlan(), t);
  q('now').textContent = now.line;
  q('now').classList.toggle('bad', now.bad);
  q('prog').style.width = `${Math.round(progress(v) * 100)}%`;
  q('now-sub').textContent = now.sub;
}

// A TUNE sweep's best, or LISTEN's settings as tuned by hand (recordValues).
const currentBest = () => recordValues(st.view, runPlan());

function renderBest() {
  if (!st.ov) return;
  renderNow();
  const best = currentBest();
  q('best-title').textContent = t(best && best.source === 'live' ? 'bench.ov.current' : 'bench.ov.best');
  html(q('best'), best ? BEST.map(([k, key]) => {
    const v = best[k];
    const shown = k === 'fir' ? firText(v, t) : v === null || v === undefined ? '—'
      : k === 'ppm' ? signed(v) : k === 'gain' ? (v === 'auto' ? t('bench.sdr.auto') : v.toFixed(1)) : k === 'vol' ? v.toFixed(2) : v;
    return `<div><small>${esc(t(key))}</small><b>${esc(shown)}</b></div>`;
  }).join('') : '');
  q('best-none').textContent = best ? '' : t(tuneView() && tuneView().mode === 'sweep' ? 'bench.best.none' : 'bench.best.idle', { min: 3 });
  q('rec-save').disabled = !best || best.gain == null || best.ppm == null || best.fir === undefined;     // fir null is OFF
}

// The saved runs: rebuilt when they load, not per view.
function renderLists() {
  if (!st.ov) return;
  q('sweeps').innerHTML = sweepsHtml(st.sweeps, st.pick, st.renaming, t, when)
    || `<p class="bench-hint">${esc(t('bench.saved.none'))}</p>`;
  q('records').innerHTML = recordsHtml(st.records, t, when) || `<p class="bench-hint">${esc(t('bench.records.none'))}</p>`;
}

function render() {
  if (!st.el) return;
  renderDongles();
  renderSetup();
  if (st.tool === 'sweep') renderSweep();
  else if (st.tool === 'cal') st.cal.render();
  else renderTune();
  renderBest();
}

// ── overlay actions ──────────────────────────────────────────────────────────

function load(rec) {
  Object.assign(st.tuneSet, { freq_hz: rec.freq_hz, gain: rec.gain, ppm: rec.ppm, vol: rec.vol, fir: rec.fir });
  if (!((st.info || {}).channels || []).includes(rec.freq_hz)) st.extraFreq = rec.freq_hz;
  const free = (((st.info || {}).tuners || {}).free || []).some((d) => d.serial === rec.serial);
  if (free) {
    st.serial = rec.serial;
    st.seeded = seedSig((((st.info || {}).tuners || {}).free || []).find((d) => d.serial === rec.serial));
  }
  let text = t(free ? 'bench.records.loaded' : 'bench.records.other_dongle', { serial: rec.serial });
  const v = st.view;
  if (v && v.tool === 'tune' && v.state === 'listening') {
    act('/api/bench/set', { gain: rec.gain, ppm: rec.ppm, vol: rec.vol, fir: rec.fir }, true);
    if (v.tune.freq_hz !== rec.freq_hz) text += ` ${t('bench.records.freq_later')}`;
  }
  setTool('tune');
  say(text);
}

async function saveRecord(rec) {
  const tn = (st.info || {}).tuners || {};
  const dongle = [...(tn.free || []), ...(tn.held || [])].find((d) => d.serial === rec.serial) || {};
  const { source, ...values } = rec;
  const body = { ...values, label: q('rec-label').value.trim(), environment: q('rec-env').value.trim(), model: dongle.model || '' };
  try {
    await send('/api/bench/records', body);
    say(t('bench.record.saved'));
    q('rec-label').value = q('rec-env').value = '';
    loadRecords();
  } catch (e) { say(e.message); }
}

async function rename(input) {
  st.renaming = null;
  try {
    await send(`/api/bench/sweeps/${encodeURIComponent(input.dataset.id)}/label`, { label: input.value.trim() });
    st.docs.delete(input.dataset.id);
    await loadSweeps();
  } catch (e) { say(e.message); renderLists(); }
}

function wireOverlay() {
  q('sweeps').addEventListener('click', async (ev) => {
    const b = ev.target.closest('button');
    if (!b) return;
    const id = b.dataset.id;
    if (b.dataset.pick) {
      const other = b.dataset.pick === 'a' ? 'b' : 'a';
      st.pick[b.dataset.pick] = id;
      if (st.pick[other] === id) st.pick[other] = null;
      compare();
    } else if (b.classList.contains('bench-rename')) {
      st.renaming = id;
      renderLists();
      const input = q('sweeps').querySelector('.bench-rename-in');
      if (input) input.focus();
    } else if (b.classList.contains('bench-del-sweep')) {
      try {
        await send(`/api/bench/sweeps/${encodeURIComponent(id)}/delete`, {});
        st.docs.delete(id);
        loadSweeps();
      } catch (e) { say(e.message); }
    }
  });
  q('sweeps').addEventListener('keydown', (ev) => {
    if (!ev.target.classList.contains('bench-rename-in')) return;
    if (ev.key === 'Enter') rename(ev.target);
    if (ev.key === 'Escape') { st.renaming = null; renderLists(); }
  });
  q('sweeps').addEventListener('focusout', (ev) => {
    if (ev.target.classList.contains('bench-rename-in') && st.renaming) rename(ev.target);
  });
  q('records').addEventListener('click', async (ev) => {
    const b = ev.target.closest('button');
    if (!b) return;
    const rec = st.records.find((r) => r.id === b.dataset.id);
    if (b.classList.contains('bench-load') && rec) load(rec);
    else if (b.classList.contains('bench-del-record')) {
      try { await send(`/api/bench/records/${encodeURIComponent(b.dataset.id)}/delete`, {}); loadRecords(); } catch (e) { say(e.message); }
    }
  });
  q('import').addEventListener('click', () => q('import-file').click());
  q('import-file').addEventListener('change', async (ev) => {
    const file = ev.target.files[0];
    ev.target.value = '';
    if (!file) return;
    let doc;
    try { doc = JSON.parse(await file.text()); } catch (_) { say(t('error.bench.bad_import')); return; }
    try {
      say(t('bench.records.imported', { n: (await send('/api/bench/records/import', doc)).imported }));
      loadRecords();
    } catch (e) { say(e.message); }
  });
  q('rec-save').addEventListener('click', () => { const best = currentBest(); if (best) saveRecord(best); });
}

// ── the module contract (layout/panels.js) ───────────────────────────────────

export async function mount(el) {
  st.el = el;
  paintState();
  q('tool').addEventListener('click', (ev) => {
    const b = ev.target.closest('button[data-tool]');
    if (b) setTool(b.dataset.tool);
  });
  q('sweep-start').addEventListener('click', startSweep);
  q('step').addEventListener('input', () => { st.sweepSet.step_hz = Number(q('step').value); renderSetup(); });
  for (const id of ['lo', 'hi']) q(id).addEventListener('input', () => renderSetup());
  q('listen').addEventListener('click', () => startTune('listen'));
  q('tune-sweep').addEventListener('click', () => startTune('sweep'));
  q('channels').addEventListener('change', (ev) => { st.tuneSet.freq_hz = Number(ev.target.value); renderSetup(); });
  // Any frequency the radio takes, typed in MHz: it joins the list and is chosen.
  q('freq').addEventListener('change', (ev) => {
    const hz = freqHz(ev.target.value, pluto());
    ev.target.classList.toggle('bad', hz == null && ev.target.value.trim() !== '');
    if (hz == null) return;
    st.extraFreq = hz;
    st.tuneSet.freq_hz = hz;
    ev.target.value = '';
    renderSetup();
  });
  for (const id of ['sweep-stop', 'tune-stop']) q(id).addEventListener('click', () => act('/api/bench/stop', {}));
  q('steppers').addEventListener('click', (ev) => {
    const b = ev.target.closest('.bench-stepbtn');
    if (b) step(b.dataset.name, Number(b.dataset.dir));
  });
  q('sdr-load').addEventListener('click', loadSdr);
  q('tune-apply').addEventListener('click', applyTune);
  q('dongles').addEventListener('click', (ev) => {
    const b = ev.target.closest('button[data-serial]');
    if (b && !isLive(st.view)) { st.serial = b.dataset.serial; render(); }
  });
  q('grid').addEventListener('click', (ev) => {
    const b = ev.target.closest('button');
    if (!b || !st.sel) return;
    const g = grids(st.info || {}, kindNow());
    const acts = b.closest('.bench-pick-acts');
    const stage = b.dataset.stage || (acts && acts.dataset.stage);
    if (b.id === 'bench-pick-edit') { st.picking = !st.picking; render(); }
    else if (b.classList.contains('bench-pick')) setPick(togglePick(st.sel, stage, g[stage][Number(b.dataset.i)], g[stage]));
    else if (b.dataset.act === 'all') setPick(allPick(st.sel, stage, g[stage]));
    else if (b.dataset.act === 'none') setPick(nonePick(st.sel, stage));
  });
  st.cal = createCal({ q, st, send, act, say, loadInfo, chosen, select, seg, html });
  st.cal.wire();
  st.pk = createPackets({ q, act, t, hms, html, seg });
  q('spec').addEventListener('mousemove', readout);
  q('spec').addEventListener('mouseleave', () => readout(null));
  setTool('tune');
  subscribe('bench.run', (env) => onView(env.data || null));
  // An SDR plugged in or out, or freed or taken in STATION (hardware.devices): the list is read again.
  subscribe('hardware.devices', (env) => {
    const sig = sdrSig(env.data);
    if (st.sdrSig != null && sig !== st.sdrSig) loadInfo();
    st.sdrSig = sig;
  });
  await loadInfo();
  loadSweeps();
  loadRecords();
}

export function overlay(el) {
  el.append(st.el.querySelector('#bench-ov-tpl').content.cloneNode(true));
  st.ov = el.querySelector('.bench-ov');
  apply(st.ov);
  st.ov.querySelectorAll('[data-for]').forEach((n) => { n.hidden = n.dataset.for !== st.tool; });
  wireOverlay();
  renderBest();
  renderLists();
}

export function show() {
  st.shown = true;
  timers();
  render();
}

export function hide() {
  st.shown = false;
  if (st.pk) st.pk.stop();               // this screen's sound goes with the panel
  timers();
}
