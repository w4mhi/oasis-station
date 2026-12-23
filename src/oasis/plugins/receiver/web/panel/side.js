// The console's side column: the memories as RADIO has them (MEMORY, the
// operator's; PRE-SET, the CHIRP plan), each line its frequency, mode and band,
// name and the live occupancy while inside the scope's window, and SCAN
// (heard.js), whoever transmitted in the window; under them the radio's facts.
// LOAD and SAVE are RADIO's, on the same files.
import * as formBackup from '/js/form-backup.js';
import { t } from '/js/texts.js';
import * as M from './model.js';
import * as sdr from './sdr.js';
import * as draw from './draw.js';
import { COLUMNS } from './monitor-model.js';
import { stampedName } from '/js/stamped.js';
import { confirmPress } from '/js/two-press.js';
import * as heard from './heard.js';

const MARKUP = `
  <div class="con-side cs-side">
    <section class="con-card con-mem cs-mem">
      <div class="con-card-h"><b data-text="receiver.section.memories"></b><span class="cs-here" id="cs-here"></span></div>
      <div class="cs-b cs-mem-tools">
        <span class="seg con-seg cs-tabs"><button type="button" data-bank="stored" data-text="receiver.console.memory"></button><button type="button" data-bank="presets" data-text="receiver.console.preset"></button><button type="button" data-bank="scan" data-text="receiver.heard.title"></button></span>
        <input class="con-mem-find cs-find" id="cs-find" type="search" autocomplete="off" spellcheck="false" data-placeholder="receiver.find" data-aria-label="receiver.aria.find">
      </div>
      <div class="con-mem-list cs-list" id="cs-list"></div>
      <div class="con-mem-body con-mem-keep cs-keep"><button type="button" class="sbtn ok cs-store" id="cs-store"></button></div>
      <div class="con-mem-body con-mem-foot cs-foot">
        <button type="button" class="ctl-btn nav" id="cs-load" data-text="receiver.load"></button>
        <button type="button" class="ctl-btn nav" id="cs-save" data-text="receiver.save"></button>
      </div>
      <div class="con-mem-body con-mem-foot cs-foot cs-scan-foot">
        <button type="button" class="ctl-btn cancel" id="cs-scan-clear" data-text="receiver.heard.clear" data-title="receiver.heard.clear_tip"></button>
      </div>
    </section>
    <section class="con-card con-facts-card cs-facts-card">
      <div class="con-card-h"><b id="cs-facts-title"></b></div>
      <div class="cs-b"><dl class="con-facts cs-facts" id="cs-facts"></dl></div>
    </section>
  </div>`;

const BANK_KEY = 'oasis_console_bank';
const banks = { stored: [], presets: [] };
let bank = 'stored', memFile = null, ctx = null, editing = null, column = null, picked = null;
// Inside the column first: the kiosk's panel is not on the page when it is built.
const $ = (id) => (column && column.querySelector(`#${id}`)) || document.getElementById(id);
// RADIO's pencil, drawn: no emoji on the station.
const PENCIL = '<svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true" focusable="false"><path d="M11.4 1.6 14.4 4.6 5.4 13.6H2.4v-3z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M9.4 3.6 12.4 6.6" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>';

const read = (k, d) => { try { return localStorage.getItem(k) || d; } catch { return d; } };
const write = (k, v) => { try { localStorage.setItem(k, v); } catch { /* private window: per page only */ } };

// ctx: {state(), recall(m)} from panel.js.
export function mount(side, context) {
  ctx = context;
  column = side;
  side.insertAdjacentHTML('beforeend', MARKUP);
  bank = ['presets', 'scan'].includes(read(BANK_KEY, 'stored')) ? read(BANK_KEY, 'stored') : 'stored';
  side.querySelector('.cs-tabs').addEventListener('click', (e) => {
    const b = e.target.closest('[data-bank]');
    if (!b) return;
    bank = b.dataset.bank; write(BANK_KEY, bank); render();
    if (ctx.changed) ctx.changed();                 // ON THE DIAL names from the list shown
  });
  side.querySelector('#cs-find').addEventListener('input', render);
  side.querySelector('#cs-list').addEventListener('click', (e) => {
    const it = e.target.closest('.cs-it');
    if (!it || e.target.closest('input') || bank === 'scan') return;     // SCAN's lines answer for themselves
    const m = banks[bank][Number(it.dataset.i)];
    if (e.target.closest('.cs-mem-edit')) { editing = m; render(); return; }
    picked = m;                                     // its name is the one its frequency's flag shows
    ctx.recall(m);
    if (ctx.changed) ctx.changed();
  });
  side.querySelector('#cs-store').addEventListener('click', storeHere);
  side.querySelector('#cs-load').addEventListener('click', () => (bank === 'presets' ? loadChirp() : loadStations()));
  side.querySelector('#cs-save').addEventListener('click', () => (bank === 'presets' ? saveBank('presets', true) : saveStations()));
  const clear = side.querySelector('#cs-scan-clear');
  clear.addEventListener('click', () => {
    // Pressed twice, as FORGET: the list is every screen's, and nothing brings it back.
    if (!confirmPress(clear, t('receiver.stop_confirm'), () => { clear.textContent = t('receiver.heard.clear'); })) return;
    clear.textContent = t('receiver.heard.clear');
    heard.clear();
  });
  reload();
}

export async function reload() {
  const j = await sdr.memories();
  if (j && j.ok !== false) { banks.stored = j.stored || []; banks.presets = j.presets || []; }
  render();
}

// Every list line, rebuilt when the list or the window changes.
export function render() {
  const list = $('cs-list');
  if (!list || !ctx || (editing && list.querySelector('.cs-rename'))) return;     // a rename open: left alone
  const s = ctx.state(), q = $('cs-find').value;
  (column || document).querySelectorAll('.cs-tabs [data-bank]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.bank === bank)));
  list.closest('.cs-mem').classList.toggle('cs-scan-on', bank === 'scan');
  if (bank === 'scan') { $('cs-here').textContent = t('receiver.console.in_scope', { n: heard.paint(list, q) }); return; }
  // On a stored memory the button forgets it (as RADIO's); anywhere else it stores the dial.
  // No receiver running: plain STORE, disabled, as RADIO's with no CAT.
  const on = M.runs(s.state) && s.tuned > 0;
  const kept = on && keptAt(s.tuned), store = $('cs-store');
  if (kept && store.dataset.armed) return void paintList(s, q);       // FORGET armed: its CONFIRM stays
  delete store.dataset.armed;
  store.disabled = !on;
  store.textContent = !on ? t('receiver.mem.store_none') : kept ? t('receiver.mem.forget', { mhz: M.mhz(kept.f) })
    : t('receiver.mem.store', { mhz: M.mhz(s.tuned), mode: M.fromReceiver(s.mode) });
  store.className = `sbtn ${kept ? 'cancel' : 'ok'} cs-store`;
  paintList(s, q);
}

function paintList(s, q) {
  const list = $('cs-list');
  let inScope = 0;
  list.replaceChildren(...banks[bank].map((m, i) => [m, i]).filter(([m]) => M.matches(m, q)).map(([m, i]) => {
    const here = M.xOf(m.f, s.center, s.span) != null;
    if (here) inScope++;
    const it = document.createElement('div');
    it.className = `con-mem-it cs-it${here ? ' here' : ''}${Math.abs(m.f - s.tuned) < M.MEM_MATCH_HZ ? ' on' : ''}`;
    it.dataset.i = String(i); it.dataset.f = String(m.f); it.dataset.mode = m.mode;
    const f = document.createElement('span'); f.className = 'f'; f.textContent = `${M.mhz(m.f)} `;
    const meta = document.createElement('span'); meta.className = 'm';
    meta.textContent = [M.fromReceiver(m.mode), M.bandOf(s.plan, m.f)].filter(Boolean).join(' · ');
    f.append(meta);
    const tools = document.createElement('span'); tools.className = 'con-mem-end cs-it-tools';
    const edit = document.createElement('button');
    edit.type = 'button'; edit.className = 'cs-mem-edit'; edit.innerHTML = PENCIL;
    edit.title = t('receiver.mem.rename'); edit.setAttribute('aria-label', t('receiver.mem.rename_aria', { name: m.label }));
    const mark = document.createElement('input');
    mark.type = 'checkbox'; mark.className = 'ring-box cs-mon-ring';
    mark.checked = !!(ctx.marks && ctx.marks().includes(m.f));
    mark.title = t('receiver.monitor.ring_tip'); mark.setAttribute('aria-label', t('receiver.monitor.ring_aria', { name: m.label }));
    mark.addEventListener('change', () => toggleMark(m.f, mark.checked, mark));
    tools.append(mark, edit);
    if (M.channel(m)) {           // CHIRP's Location, under the ring and the pencil (the maintainer, 2026-10-22)
      const ch = document.createElement('span'); ch.className = 'con-mem-ch ch'; ch.textContent = M.channel(m);
      ch.title = t('receiver.mem.channel_tip');
      tools.append(ch);
    }
    let nm;
    if (editing === m) {
      nm = document.createElement('input');
      nm.className = 'cs-rename'; nm.value = m.label || ''; nm.setAttribute('aria-label', t('receiver.mem.rename_aria', { name: m.label }));
      nm.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') commitRename(m, nm.value);
        if (e.key === 'Escape') { editing = null; render(); }
      });
      nm.addEventListener('blur', () => { if (editing === m) commitRename(m, nm.value); });
      setTimeout(() => { nm.focus(); nm.select(); }, 0);
    } else {
      nm = document.createElement('span'); nm.className = 'nm'; nm.textContent = m.label || '';
    }
    const l = document.createElement('span'); l.className = `cs-lamps${here ? '' : ' cs-out'}`;
    it.append(f, tools, nm, l);
    return it;
  }));
  $('cs-here').textContent = t('receiver.console.in_scope', { n: inScope });
  occupancy();
}

// The live lamps of the lines inside the window, from the last scope frame.
export function occupancy() {
  if (!ctx || bank === 'scan') return;              // SCAN's lamps are its own lines'
  const s = ctx.state(), lv = ctx.levels();
  (column || document).querySelectorAll('#cs-list .cs-it.here').forEach((it) => {
    // oasis-receiver's measure (MONITOR's); its scope's lines until the first arrives.
    const db = lv ? lv[Number(it.dataset.f)] ?? null
      : M.occupancy(s.bins, s.center, s.span, Number(it.dataset.f), M.BANDWIDTH[it.dataset.mode] || 12500, s.floor);
    draw.lamps(it.querySelector('.cs-lamps'), M.SIG_LAMPS, M.occLamps(db), M.overZone);
  });
}

// MON: a ring on a memory marks it for MONITOR, station-wide (oasis-receiver keeps the marks).
async function toggleMark(f, on, box) {
  const now = new Set(ctx.marks ? ctx.marks() : []);
  if (on && !now.has(f) && now.size >= COLUMNS) {           // MONITOR draws 15: the 16th is refused
    if (box) box.checked = false;
    formBackup.toast(t('receiver.monitor.too_many', { n: COLUMNS }), true);
    return;
  }
  if (on) now.add(f); else now.delete(f);
  try { await sdr.marks([...now].sort((a, b) => a - b)); } catch { /* the stream says the truth */ }
}

// THE PLUTO / THE RTL-SDR: what the radio is, read, not asked.
export function facts(s) {
  const title = $('cs-facts-title'), dl = $('cs-facts');
  if (!title || !dl) return;
  const pluto = s.pluto;                  // the SDR connected, known with the receiver stopped too
  title.textContent = t(pluto ? 'receiver.console.the_pluto' : 'receiver.console.the_rtl');
  const live = s.state === null;
  const rows = [
    [t('receiver.console.fact_stream'), live ? t('receiver.console.streaming') : t('receiver.console.not_streaming'), live ? 'up' : 'warn'],
    [t('receiver.console.fact_source'), pluto ? 'pluto.local' : (s.serial || '—')],
    [t('receiver.console.fact_rate'), s.span ? `${(s.span / 1e6).toFixed(2)} MS/s` : '—'],
    [t('receiver.console.fact_ppm'), s.ppm == null ? '—' : String(s.ppm)],
  ];
  rowsInto(dl, rows);
}

function rowsInto(dl, rows) {
  dl.replaceChildren(...rows.flatMap(([k, v, dot]) => {
    const dt = document.createElement('dt'); dt.textContent = k;
    const dd = document.createElement('dd');
    if (dot) { const d = document.createElement('span'); d.className = `con-dot ${dot}`; d.textContent = v; dd.append(d); } else dd.textContent = v;
    return [dt, dd];
  }));
}

// -- the banks: RADIO's rules and files ---------------------------------------------
async function saveBank(which, say = false) {
  const j = await sdr.saveBank(which, banks[which]);
  if (j.ok && Array.isArray(j.memories)) banks[which] = j.memories;
  if (say) formBackup.toast(j.ok ? t('receiver.mem.saved', { n: banks[which].length }) : t('receiver.mem.save_failed'), !j.ok);
  render();
  return j.ok;
}

// RADIO's rules: MEMORY writes itself through; PRE-SET waits for SAVE (LOAD replaces it from a file).
function commitRename(m, value) {
  const v = String(value || '').trim();
  m.label = v || M.mhz(m.f);
  editing = null;
  if (bank === 'stored') saveBank('stored'); else render();
}

// STORE writes to the tab shown (the maintainer, 2026-10-22): MEMORY at once, PRE-SET by its SAVE;
// from SCAN, into MEMORY. On a memory of that bank it is FORGET, and drops it.
const into = () => (bank === 'presets' ? 'presets' : 'stored');
const keptAt = (hz) => banks[into()].find((m) => Math.abs(m.f - hz) < M.MEM_MATCH_HZ) || null;

function storeHere(e) {
  const s = ctx.state(), which = into(), kept = keptAt(s.tuned);
  // FORGET is pressed twice (a memory lost in a drill is lost when it is needed): CONFIRM, then it goes.
  if (kept && !confirmPress(e.currentTarget, t('receiver.stop_confirm'), () => render())) return;
  if (bank === 'scan') { bank = 'stored'; write(BANK_KEY, bank); }
  const done = () => (which === 'stored' ? saveBank('stored') : (formBackup.toast(t('receiver.mem.preset_unsaved')), render()));
  if (kept) { banks[which].splice(banks[which].indexOf(kept), 1); done(); return; }
  const next = M.store(banks[which], s.tuned, s.mode, which === 'presets');
  if (next) { banks[which] = next; done(); } else render();
}

function loadChirp() {
  const s = ctx.state(), [lo, hi] = M.tuneRange(s.source, s.range);
  formBackup.openBrowser((path) => {
    formBackup.readTree('chirp', path).then((text) => {
      const r = window.OasisChirp ? window.OasisChirp.importCsv(text, lo, hi) : null;
      if (!r || r.error) { formBackup.toast(r ? r.error : t('receiver.chirp.missing'), true); return; }
      banks.presets = r.memories;
      formBackup.toast(r.skipped ? t('receiver.mem.loaded_skipped', { n: r.memories.length, skipped: r.skipped })
        : t('receiver.mem.loaded', { n: r.memories.length }));
      render();
    }).catch((err) => formBackup.toast(t('receiver.file.read_failed', { error: (err && err.message) || '' }), true));
  }, { title: t('receiver.chirp.title'), root: 'chirp', accept: '.csv' });
}

function loadStations() {
  const s = ctx.state(), [lo, hi] = M.tuneRange(s.source, s.range), S = window.OasisStationsCsv;
  if (!S) { formBackup.toast(t('receiver.file.no_picker'), true); return; }
  formBackup.openBrowser((path) => {
    formBackup.readTree('radio-memory', path).then(async (text) => {
      const r = S.importCsv(text, lo, hi);
      if (r.error) { formBackup.toast(r.error, true); return; }
      memFile = String(path).split('/').pop();
      banks.stored = r.memories;
      await saveBank('stored');
      formBackup.toast(r.skipped ? t('receiver.stations.loaded_skipped', { n: r.memories.length, skipped: r.skipped, file: memFile })
        : t('receiver.stations.loaded', { n: r.memories.length, file: memFile }), !!r.skipped);
    }).catch((err) => formBackup.toast(t('receiver.file.read_failed', { error: (err && err.message) || '' }), true));
  }, { title: t('receiver.stations.title'), root: 'radio-memory', accept: '.csv' });
}

async function saveStations() {
  const S = window.OasisStationsCsv;
  if (!S) return;
  // A new file each time, its name stamped: the file loaded keeps its own (the maintainer, 2026-10-18).
  const j = await sdr.saveFile(stampedName(memFile, 'radio-memory'), S.exportCsv(banks.stored));
  formBackup.toast(j.ok ? t('receiver.stations.saved', { n: banks.stored.length, file: j.saved }) : (j.error || t('receiver.unreachable')), !j.ok);
}

export const marks = () => shown().map((m) => m.f);

// HEARD: a memory's name on hz, in either list (ACTIVITY's "known" reads both, within its MATCH_HZ).
const HEARD_MATCH_HZ = 6250;
export function heardName(hz) {
  const m = memoryAt(hz);
  return m ? m.label : null;
}
export const memoryAt = (hz) => [...banks.stored, ...banks.presets].find((x) => x.label && Math.abs(x.f - hz) <= HEARD_MATCH_HZ) || null;

// The list shown (MONITOR's ALL reads it; on SCAN, SCAN's lines).
export const shown = () => (bank === 'scan' ? heard.lines() : banks[bank]);
// MON's memories: the list shown, or both banks while SCAN is (its rings are on them).
export const monList = () => (bank === 'scan' ? [...banks.stored, ...banks.presets] : banks[bank]);

// Who is on the dial: the name of the shown list's memory on hz (the one picked when
// several share it), or null.
export function nameAt(hz) {
  if (bank === 'scan') return heardName(hz);
  const at = M.oneFlagEach(banks[bank].filter((m) => m.label && Math.abs(m.f - hz) < M.MEM_MATCH_HZ), picked);
  return at.length ? at[0].label : null;
}

// The plan's channel on hz: the picked pre-set's, else the first pre-set there (a MEMORY line has none).
export function channelAt(hz) {
  const at = banks.presets.filter((m) => M.channel(m) && Math.abs(m.f - hz) < M.MEM_MATCH_HZ);
  return M.channel(at.includes(picked) ? picked : at[0]);
}

// The flags over the scope: the shown list's named memories inside the window, one per frequency (on SCAN, its ringed lines).
export const flags = (center, span) => M.oneFlagEach((bank === 'scan' ? heard.kept() : banks[bank]).filter((m) => m.label && M.xOf(m.f, center, span) != null), picked);
