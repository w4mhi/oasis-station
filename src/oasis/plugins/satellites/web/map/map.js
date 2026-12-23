// The satellites console: wiring only; each part is its own module. Orbits
// come from the station's predictor (data.js); a one-second tick moves the
// birds between its computed points and runs the countdowns.

import { subscribe } from '/js/events.js';
import { ready as textsReady, t } from '/js/texts.js';
import * as A from '../alerts.js';
import * as D from './data.js';
import * as G from './geo.js';
import * as R from './roster-model.js';
import { createWorld } from './world.js';
import { createRoster } from './roster.js';
import { createTimeline } from './timeline.js';
import { createSky, WINDOW_S } from './sky.js';
import { createReadouts } from './readouts.js';
import { createFilters } from './filters.js';
import { createStrip } from './strip.js';
import { createListen } from './listen.js';
import { createListenCard } from './listen-card.js';
import { createBench } from './bench.js';
import { h } from './format.js';

const TICK_MS = 1000;
const WAIT_MS = 30 * 1000;
const TIMELINE_EVERY_S = 10;
const ZOOM_DEG = 110;                  // the station's surroundings: degrees of longitude
const FILTERS_KEY = 'oasis.satellites.filters';
const ZOOM_KEY = 'oasis.satellites.zoom';
const CENTRE_KEY = 'oasis.satellites.centre';
const MIN_EL_SAVE_MS = 700;            // the strip's − / +: saved once the presses stop
const $ = (id) => document.getElementById(id);
const kept = (key, fallback) => { try { const v = window.localStorage.getItem(key); return v == null ? fallback : JSON.parse(v); } catch (_) { return fallback; } };
const keep = (key, v) => { try { window.localStorage.setItem(key, JSON.stringify(v)); } catch (_) { /* not kept */ } };

await textsReady();
const page = {
  roster: [], byNorad: new Map(), passes: {}, positions: {}, monitored: [], minEl: 10, metric: false,
  station: { call: '', grid: '' }, status: null, online: true, speech: false,
  filters: kept(FILTERS_KEY, {}), zoomed: kept(ZOOM_KEY, true) !== false,
  rows: [], chosen: null, paths: new Map(), roSig: '', tlAt: 0,
  hz: null, mask: null, useMask: true,  // the horizon mask's answer, the mask when it is for here and used, MASK
  centre: kept(CENTRE_KEY, 'map') === 'bench' ? 'bench' : 'map',
};
const HORIZON_POLL_MS = 2000;           // only while a mask is being built

function note(key) {
  page.waiting = Boolean(key);                 // something missing: asked again every WAIT_MS, not every 10 min
  const el = $('sm-note');
  el.hidden = !key;
  el.textContent = key ? t(key) : '';
}

const world = createWorld($('sm-svg'), { onPick: choose });
const roster = createRoster({ el: $('sm-roster'), onChange: refresh, onPick: choose, onMonitor: monitor });
const timeline = createTimeline($('sm-tl'), { onPick: choose });
const sky = createSky($('sm-sky'), { onPick: choose });
const strip = createStrip($('sm-strip'));
const listen = createListen({ onChange: () => { tick(); centreName(); } });
const listenCard = createListenCard({ listen, onShow: (norad) => choose(norad) });
const bench = createBench($('sb-bench'), { listen, target: () => listenCard.target(chosenRow()),
  place: () => ({ home: page.station.lat != null ? { lat: page.station.lat, lon: page.station.lon } : null, metric: page.metric }) });
const readouts = createReadouts($('sm-ro'), { onMonitor: monitor, onAnnounce: announce,
  onListenSlot: (places, row) => listenCard.render(places, row) });
const filters = createFilters($('sm-fbar'), { onChange: (f) => { page.filters = f; keep(FILTERS_KEY, f); refresh(); } });

/** MIN EL's − / + in the strip: shown at once, saved (station-wide) once the presses stop. */
let minElTimer = null;
function minElPress(step) {
  page.minEl = Math.min(60, Math.max(0, Math.round(page.minEl) + step));
  tick();
  clearTimeout(minElTimer);
  minElTimer = setTimeout(async () => {
    try { page.minEl = (await D.saveSettings({ min_elev: page.minEl })).min_elev; } catch (_) { await loadSettings(); }
    await loadSky();
  }, MIN_EL_SAVE_MS);
}
/** The mask the page draws with: built for here, and not turned off. */
function maskNow() {
  const hz = page.hz;
  page.mask = hz && hz.doc && !hz.stale && page.useMask ? hz.doc : null;
}

/** MASK: a mask built for here is turned on or off (station-wide); otherwise Setup, where it is built. */
$('sm-mask').addEventListener('click', async () => {
  const hz = page.hz;
  if (!(hz && hz.doc && !hz.stale && hz.job.state !== 'building')) { window.open('/?panel=setup&open=satellites', '_blank', 'noopener'); return; }
  page.useMask = !page.useMask;
  maskNow();
  refresh();
  try { page.useMask = (await D.saveSettings({ use_mask: page.useMask })).use_mask; } catch (_) { await loadSettings(); }
  maskNow();
  await loadSky();
});
$('sm-minel-less').addEventListener('click', () => minElPress(-1));
$('sm-minel-more').addEventListener('click', () => minElPress(1));
const floorOf = (az) => G.floorAt(page.mask, az, page.minEl);

/** The horizon mask (built in Setup); asked again every 2 s while one is being built, the passes after. */
async function loadHorizon() {
  const was = page.hz && page.hz.job.state;
  let got;
  try { got = await D.horizon(); } catch (_) { return; }
  page.hz = { doc: got.horizon, stale: got.stale, job: got.job };
  maskNow();
  if (page.hz.job.state === 'building') setTimeout(loadHorizon, HORIZON_POLL_MS);
  if (was === 'building' && page.hz.job.state !== 'building') await loadSky();
  refresh();
}

function zoom() {
  const b = $('sm-zoom');
  b.setAttribute('aria-pressed', String(page.zoomed));
  b.title = t(page.zoomed ? 'satellites.map.zoom_out' : 'satellites.map.zoom_in');
  b.setAttribute('aria-label', b.title);
  world.setSpan(page.zoomed ? ZOOM_DEG : G.W);
}
$('sm-zoom').addEventListener('click', () => { page.zoomed = !page.zoomed; keep(ZOOM_KEY, page.zoomed); zoom(); });

async function station() {
  try {
    const v = (await (await fetch('/api/station', { cache: 'no-store' })).json()).values || {};
    page.metric = v.units === 'metric';
    page.station = { call: v.callsign || '', grid: v.grid || '',
      lat: typeof v.latitude === 'number' ? v.latitude : null, lon: typeof v.longitude === 'number' ? v.longitude : null };
    world.setHome(typeof v.latitude === 'number' ? v.latitude : null, typeof v.longitude === 'number' ? v.longitude : null);
  } catch (_) { /* no home marker */ }
}

async function loadSettings() {
  try {
    const s = await D.settings();
    page.monitored = s.monitored;
    page.minEl = s.min_elev;
    page.useMask = s.use_mask !== false;
    maskNow();
  } catch (_) { /* the defaults */ }
}

/** The predictor answered (or not): the strip says which. */
async function ask(fn) {
  try { const v = await fn(); page.online = true; return v; } catch (err) { page.online = false; throw err; }
}

async function loadSky() {
  try {
    page.status = await ask(D.status);
    if (!page.status.present) { note('satellites.map.no_roster'); return; }
    if (!page.status.station) { note('satellites.map.no_station'); return; }
    note(null);
    page.roster = await ask(D.roster);
    page.byNorad = new Map(page.roster.map((s) => [s.norad, s]));
    page.passes = (await ask(() => D.passes(24))).passes;
    page.paths = new Map();          // the passes are new: so are their paths
    refresh();
  } catch (_) {
    note('satellites.map.no_predictor');
  }
}

async function loadPositions() {
  try { page.positions = await ask(D.positions); } catch (_) { /* the birds stay where they were */ }
}

/** A pass's path on the sky, once fetched (cached by satellite and AOS); null until then. */
function pathOf(row) {
  if (!row.pass) return null;
  const key = `${row.norad}:${row.pass.aos}`;
  if (!page.paths.has(key)) {
    page.paths.set(key, null);
    D.sky(row.norad, row.pass.aos, row.pass.los).then((p) => { page.paths.set(key, p); refresh(); }).catch(() => { /* drawn without it */ });
  }
  return page.paths.get(key);
}

const here = (norad, now) => (page.positions[norad] ? G.between(page.positions[norad], now) : null);

/** Rebuild the rows (view, filters, search) and everything drawn from them. */
function refresh() {
  const now = Date.now() / 1000;
  page.rows = R.rows({ roster: page.roster, passes: page.passes, monitored: page.monitored, now,
    view: roster.state.view, search: roster.state.search, filters: page.filters });
  roster.render(page.rows, { total: page.roster.length, now, chosen: page.chosen, minEl: page.minEl, floorOf,
    maskSig: page.mask ? page.mask.built_at : '', pathOf,
    announced: new Set(page.speech ? A.armed() : []) });
  filters.render(page.filters, R.present(page.roster));
  page.tlAt = 0;
  page.roSig = '';
  tick();
}

function chosenRow() {
  const sat = page.byNorad.get(page.chosen);
  if (!sat) return null;
  return { sat, norad: sat.norad, name: R.nameOf(sat), pass: R.nextPass(page.passes[sat.norad], Date.now() / 1000), monitored: page.monitored.includes(sat.norad) };
}

/** Every monitored satellite's track; one that fails is left out. */
async function loadTracks() {
  const got = await Promise.all(page.monitored.map(async (norad) => {
    try { return { tr: await D.track(norad), kind: R.kindOf(page.byNorad.get(norad) || {}) }; } catch (_) { return null; }
  }));
  world.setTracks(got.filter(Boolean));
}

/** The centre's header names the selected satellite; the bench, the one being heard. */
function centreName() {
  const s = listen.state.status;
  const sat = page.byNorad.get(page.chosen);
  const name = page.centre === 'bench' && s && s.listening ? s.name : sat ? R.nameOf(sat) : '';
  $('sm-chosen-name').textContent = name ? `· ${name}` : '';
}

async function choose(norad) {
  page.chosen = norad;
  const sat = page.byNorad.get(norad);
  centreName();
  refresh();
  let track = null;
  try { track = await D.track(norad); } catch (_) { /* no track */ }
  if (page.chosen === norad) world.setTrack(track, R.kindOf(sat || {}));
}

async function monitor(norad, on) {
  const set = new Set(page.monitored);
  if (on) set.add(norad); else set.delete(norad);
  try { page.monitored = (await D.saveSettings({ monitored: [...set] })).monitored; } catch (_) { /* unchanged */ }
  refresh();
  loadTracks();
}

function announce(norad, on) { A.arm(norad, on); page.roSig = ''; refresh(); tick(); }   // the roster's ring says it too

/** MAP or BENCH in the centre (this browser's choice). In BENCH the timeline's room is the bench's,
 *  and under 1700 px wide the right column's too (map.css). */
function centre(v) {
  page.centre = v;
  keep(CENTRE_KEY, v);
  const benching = v === 'bench';
  $('sm-map').hidden = benching;
  $('sb-bench').hidden = !benching;
  document.body.classList.toggle('sm-benching', benching);
  $('sm-centre-title').textContent = t(benching ? 'satellites.bench.title' : 'satellites.map.ground');
  for (const b of $('sm-centre').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.centre === v));
  page.roSig = '';
  bench.show(benching);
  centreName();
  tick();
}
$('sm-centre').addEventListener('click', (ev) => { const b = ev.target.closest('[data-centre]'); if (b) centre(b.dataset.centre); });

/** Every second: the strip, the countdowns, the birds, the sky and the readouts. */
function tick() {
  const now = Date.now() / 1000;
  const mon = page.rows.filter((r) => r.monitored);
  strip.update(now, { rows: mon, minEl: page.minEl, hz: page.hz, useMask: page.useMask, tleDays: page.status && page.status.tle_age_days, online: page.online, metric: page.metric, station: page.station });
  roster.update(now, (n) => here(n, now));
  const shown = [];
  for (const r of page.rows) {
    const at = here(r.norad, now);
    if (at) shown.push({ norad: r.norad, name: r.name, lat: at[0], lon: at[1], alt: at[2], el: at[4], kind: R.kindOf(r.sat), mon: r.monitored });
  }
  world.setSats(shown, page.chosen);
  world.setFootprints(shown.filter((s) => s.el > 0 && s.norad !== page.chosen), shown.find((s) => s.norad === page.chosen) || null, page.minEl);
  if (now - page.tlAt >= TIMELINE_EVERY_S) { page.tlAt = now; timeline.render(mon, page.passes, now, page.chosen); }
  const inSky = page.rows.filter((r) => r.pass && r.pass.aos - now <= WINDOW_S && r.pass.los > now && (r.monitored || r.norad === page.chosen))
    .sort((a, b) => (a.norad === page.chosen) - (b.norad === page.chosen));
  sky.render(inSky.map((r) => ({ row: r, pass: r.pass, path: pathOf(r), here: here(r.norad, now) })), now, page.chosen, page.mask, page.minEl);
  const row = chosenRow();
  const announced = page.speech && row ? A.armed().includes(row.norad) : null;
  const sig = [page.chosen, row && row.pass && row.pass.aos, row && row.monitored, announced, page.metric, page.minEl, page.mask && page.mask.built_at,
    listen.state.available].join('|');
  if (sig !== page.roSig) {
    page.roSig = sig;
    readouts.render({ row, metric: page.metric, floorOf, announce: announced });
  }
  const at = row ? here(row.norad, now) : null;
  const rate = row && page.positions[row.norad] ? G.rangeRate(page.positions[row.norad], now) : null;
  const level = readouts.update(now, at, rate);
  if (row && readouts.slot()) listenCard.update(readouts.slot(), row, at, rate, level);
  bench.update();
}

async function speech() {
  try {
    const caps = (await (await fetch('/api/layout', { cache: 'no-store' })).json()).capabilities || [];
    page.speech = caps.includes('speech');
    listen.state.lrpt = caps.includes('lrpt');      // the satellites.lrpt option: SatDump
  } catch (_) { /* no ANNOUNCE, no LRPT */ }
}

await Promise.all([station(), loadSettings(), speech()]);
zoom();
centre(page.centre);
await Promise.all([loadSky(), loadPositions(), loadHorizon()]);
const first = page.rows.find((r) => r.monitored && r.pass) || page.rows.find((r) => r.pass);
if (first) choose(first.norad); else refresh();
loadTracks();
setInterval(tick, TICK_MS);
setInterval(refresh, 30 * 1000);
setInterval(loadPositions, D.POSITIONS_EVERY_MS);
setInterval(async () => { await loadSettings(); await loadSky(); loadTracks(); loadHorizon(); }, D.PASSES_EVERY_MS);
// Another screen's MONITOR (the kiosk, another dashboard): oasis-state says it at once.
subscribe('satellites.settings', (env) => {
  const mon = env.data && env.data.monitored;
  if (!Array.isArray(mon) || String(mon) === String(page.monitored)) return;
  page.monitored = mon;
  refresh();
  loadTracks();
});
// No position, roster or predictor yet (a station just set up, .28 2026-10-24): the grid saved in
// Setup reaches the predictor within a minute; the page asks again soon, the station too.
setInterval(async () => { if (page.waiting) { await station(); await loadSky(); } }, WAIT_MS);
