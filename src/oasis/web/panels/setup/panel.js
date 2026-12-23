// SETUP: what this station has and how it is set, on one screen. The features
// as one ticked list (the queue is the difference; nothing runs until INSTALL), the
// station's own settings in the middle (or the chosen feature's, the networks
// in range, the factory reset) over what the station can run, and Wi-Fi with
// OFFLINE ACCESS and the queue's log at the right. Other pages land here with
// /setup/?open=<feature> (the dashboard's ?panel=setup&open=).

import { asked } from '/js/panel-ask.js';
import { t } from '/js/texts.js';
import { confirmPress } from '/js/two-press.js';
import { keepWidest } from '/js/widest.js';
import * as canrun from './canrun.js';
import * as devices from './devices.js';
import * as list from './list.js';
import * as lock from './lock.js';
import * as middle from './middle.js';
import * as queue from './queue.js';
import * as reset from './reset.js';
import { flatten, press } from './setup-model.js';
import * as station from './station.js';
import * as updates from './updates.js';
import * as wifi from './wifi.js';

const BUSY_POLL_MS = 3000;           // only while a job this panel did not start holds the worker
const st = {
  el: null,
  rows: [],
  want: new Map(),          // feature id -> on / off, only those the operator moved
  choices: {},              // need -> the provider the operator picked
  plan: queue.EMPTY,
  reboot: [],               // features waiting for a reboot, this boot
  busy: false,
  sync: false,              // the root worker's copy is not this version: nothing runs
  running: null,            // { jobs, i } while the queue runs
  now: null,
  failed: new Set(),
  last: null,               // the queue the last INSTALL ran, listed with outcome until CLEAR
  outcome: new Map(),       // feature id -> its job ended ok (true) or failed (false)
  reload: null,             // loadFeatures, read again after each job
  view: { kind: 'station', id: null },   // the middle card
  shown: false,
};
const parts = { station, wifi, reset, devices };

function cells() {
  const c = station.cells();
  st.el.querySelector('#su-c-station').textContent = c.station;
  st.el.querySelector('#su-c-region').textContent = c.region;
  const top = st.rows.filter((r) => !r.parent && !r.future);
  st.el.querySelector('#su-c-features').innerHTML = `${top.filter((r) => r.installed).length} <span class="su-of">`
    + `${t('setup.cell.of', { total: top.length })}</span>`;
}

function redraw() {
  list.render(st, st.el);
  queue.render(st);
  wifi.render(st);
  updates.render(st, st.el);
  cells();
}

function drawMiddle() { middle.render(st, st.el, parts); }

async function loadFeatures() {
  const r = await fetch('/api/setup/features', { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) { queue.log(d.error || `HTTP ${r.status}`, 'err'); return; }
  const before = new Set(st.rows.filter((f) => f.installed).map((f) => f.id));
  st.rows = flatten(d.features);
  middle.forget([...before].filter((id) => !st.rows.some((f) => f.id === id && f.installed)));
  st.reboot = d.reboot || [];
  st.busy = Boolean(d.busy);
  st.sync = Boolean(d.sync);
  // A tick the operator moved stays where they put it, unless that is now the fact.
  st.want.forEach((on, id) => {
    const row = st.rows.find((f) => f.id === id);
    if (!row || row.installed === on) st.want.delete(id);
  });
}

async function replan() {
  await queue.plan(st);
  redraw();
  if (st.view.kind === 'feature') drawMiddle();
}

async function refresh() {
  await Promise.all([loadFeatures(), canrun.load(), wifi.load(), devices.load()]);
  await replan();
  canrun.render();
  drawMiddle();
  watchBusy();
}

// Jobs this panel did not start (the refreshes oasis-web queues when it starts)
// hold REBOOT: read again until the worker is idle.
let busyTimer = null;
function watchBusy() {
  if (!st.busy || busyTimer || !st.shown) return;
  busyTimer = setTimeout(async () => {
    busyTimer = null;
    await loadFeatures();
    redraw();
    watchBusy();
  }, BUSY_POLL_MS);
}

async function runJobs(jobs) {
  await queue.runJobs(st, jobs, redraw);
  await refresh();
}

function choose(view) {
  st.view = view;
  list.render(st, st.el);
  drawMiddle();
}

function wire(el) {
  el.addEventListener('click', (ev) => {
    const tk = ev.target.closest('[data-tick]');
    if (tk) {
      const row = st.rows.find((r) => r.id === tk.dataset.tick);
      if (row && !st.running) { press(row, st.want); replan(); }
      return;
    }
    const x = ev.target.closest('[data-untick]');
    if (x) { st.want.delete(x.dataset.untick); replan(); return; }
    const go = ev.target.closest('[data-go]');
    if (go) { choose({ kind: go.dataset.go, id: null }); return; }
    const pick = ev.target.closest('[data-pick]');
    if (pick) choose(st.view.id === pick.dataset.pick ? { kind: 'station', id: null } : { kind: 'feature', id: pick.dataset.pick });
  });
  el.addEventListener('change', (ev) => {
    const fs = ev.target.closest('[data-need]');
    if (fs) { st.choices[fs.dataset.need] = ev.target.value; replan(); }
  });
  el.querySelector('#su-run').addEventListener('click', async () => {
    if (st.running) return;
    await queue.run(st, redraw);
    st.choices = {};
    await refresh();
  });
  el.querySelector('#su-clear').addEventListener('click', () => {
    st.want.clear(); st.choices = {}; st.last = null; st.outcome = new Map(); replan();
  });
  // REBOOT at any time, pressed twice like a STOP (the server refuses it while a job runs).
  const rb = el.querySelector('#su-reboot');
  rb.addEventListener('click', () => {
    if (!confirmPress(rb, t('setup.reboot.confirm'), () => { rb.textContent = t('setup.reboot'); })) return;
    rb.textContent = t('setup.reboot');
    queue.reboot();
  });
  station.wire(el, (jobs) => {
    cells();
    replan();                     // a callsign and grid just saved free INSTALL (queue.js: unnamed)
    if (jobs.length) runJobs(jobs.map((job) => ({ job, feature: null, action: 'country', title: '' })));
  });
  updates.wire(el, st, runJobs);
  wifi.wire(el, { showRange: () => choose({ kind: 'networks', id: null }), changed: () => redraw() });
  canrun.wire();
  // A plugin saved its settings (refresh what they lack), or queued a job (a config.txt block): followed in the log.
  document.addEventListener('setup:changed', () => { if (st.shown) refresh(); });
  document.addEventListener('oasis:setup-job', (ev) => {
    const { job, feature } = ev.detail || {};
    if (!job) return;
    const title = (st.rows.find((f) => f.id === feature) || {}).title || feature;
    runJobs([{ job, feature, action: 'settings', title }]);
  });
}

export async function mount(el) {
  st.el = el;
  st.reload = loadFeatures;
  const logEl = el.querySelector('#su-log');
  logEl.textContent = t('setup.log.empty');
  logEl.dataset.empty = '1';
  wire(el);
  lock.wire(el, () => { if (st.shown && !st.running) refresh(); });
  devices.wire(el, () => st.shown && st.view.kind === 'devices');
  keepWidest(el.querySelector('#su-reboot'), ['setup.reboot', 'setup.reboot.confirm']);
  asked('setup', (what) => { if (what && what.open) choose({ kind: 'feature', id: what.open }); });
  await station.load();
}

export async function show() {
  st.shown = true;
  if (await lock.check(st.el) && !st.running) refresh();
}

export function hide() {
  st.shown = false;
  clearTimeout(busyTimer);
  busyTimer = null;
}
