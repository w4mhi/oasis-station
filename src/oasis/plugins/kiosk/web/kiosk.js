// The kiosk (specs/2026-10-23-kiosk-spec.md): the station at a glance on its own
// small screen. This module is the frame's: the one stream, the screen's states
// (NO LINK, TAKEOVER, OLD VALUE) and the cards, each its own module in
// cards/<id>/ (D15), each placed and mounted only when its window is shown (core/layout.js).

import * as access from '/js/access.js';
import { onStatus, subscribe } from '/js/events.js';
import { apply as applyTexts, load as loadTexts, t } from '/js/texts.js';
import * as versionMark from '/js/version-mark.js';
import { getJson, sendJson } from '/layout/api.js';
import { install as installControl } from './core/control-view.js';
import { auto, parse, place } from './core/layout.js';
import { isOld, quiet, takeover } from './core/screen.js';
import * as time from './cards/time/card.js';
import * as aprs from './cards/aprs/card.js';
import * as monitor from './cards/monitor/card.js';
import * as network from './cards/network/card.js';
import * as adsb from './cards/adsb/card.js';
import * as satellites from './cards/satellites/card.js';
import * as weather from './cards/weather/card.js';

const CARDS = [time, aprs, monitor, network, adsb, satellites, weather];
// What takes the screen, by safety's reason (common/safety.py, battery.py).
const TAKE = {
  temp_c: 'kiosk.take.temp_c', cpu_pct: 'kiosk.take.cpu_pct', mem_pct: 'kiosk.take.mem_pct',
  disk_pct: 'kiosk.take.disk_pct', battery: 'kiosk.take.battery', battery_floor: 'kiosk.take.battery_floor',
};
const $ = (id) => document.getElementById(id);
const heard = new Map();               // topic -> ms its last value arrived
let lostAt = null;
let newer = null;                      // the station's version, when it is not this page's

const slot = (card) => document.querySelector(`[data-card="${card.id}"]`);
const reads = (card, topic) => card.topics.some((p) => topic === p || topic.startsWith(`${p}.`));

const BOARD = parse(new URLSearchParams(location.search).get('board'));   // ?board=10110: a fixed board (checks)
const FALLBACK_MS = 5000;              // no state.plugins by then (no link): today's full board
const mounted = new Set();
// What lays the board: AUTO (the installed features) or the operator's flags (Setup, LAYOUT).
const seen = { installed: null, choice: null };

function relay() {
  if (!seen.installed || !seen.choice) return;
  lay(seen.choice.auto ? auto(seen.installed) : parse(seen.choice.flags) || auto(seen.installed));
}

function mountCard(card) {
  card.mount(slot(card));
  card.topics.forEach((topic) => subscribe(topic, (env) => {
    if (quiet(env.topic, env.data)) heard.delete(env.topic);
    else heard.set(env.topic, Date.now());
    card.update(env.topic, env.data);
  }));
  mounted.add(card);
}

// The board for these flags. A mounted card cannot unsubscribe, so one that must go
// starts the page again (only while the server answers, as LIVE's refresh).
function lay(flags) {
  const { cols, slots, stack } = place(flags);
  if (CARDS.some((card) => mounted.has(card) && !slots[card.id])) { versionMark.reload(); return; }
  const board = document.querySelector('.k-board');
  board.style.setProperty('--k-cols', cols);
  CARDS.forEach((card) => {
    const s = slots[card.id];
    const el = slot(card);
    el.hidden = !s;
    if (!s) return;
    el.style.gridColumn = `${s.col} / span ${s.w}`;
    el.style.gridRow = `${s.row} / span ${s.h}`;
    el.dataset.h = String(s.h);                    // a card's shape, for what it shows (spec §4)
    el.dataset.w = String(s.w);
    if (!mounted.has(card)) mountCard(card);
  });
  weather.shape({ ...stack, w: slots.weather.w });
  board.classList.add('laid');
}

// OLD VALUE (spec 4.3): a card whose topic went quiet past its age greys.
function markOld(now) {
  mounted.forEach((card) => {
    const old = [...heard].some(([topic, at]) => reads(card, topic) && isOld(topic, (now - at) / 1000));
    slot(card).classList.toggle('old', old);
  });
}

function link(status) {
  const lost = status !== 'live';
  if (lost && lostAt == null) lostAt = Date.now();
  if (!lost) lostAt = null;
  document.body.classList.toggle('nolink', lost);
  $('k-nolink').hidden = !lost;
  live();
}

// LIVE (or OFF LINK, or NEW VERSION x.y.z): the bar's lamp, and the page's refresh.
function live() {
  const lost = document.body.classList.contains('nolink');
  $('k-live').textContent = lost ? t('kiosk.offlink') : newer ? t('version.new', { version: newer }) : t('kiosk.live');
  $('k-live').classList.toggle('new', !lost && !!newer);
}

// Reload only while the server answers (version-mark.js): a kiosk has no way back
// from the browser's error page.
async function refresh() {
  const b = $('k-live');
  b.disabled = true;
  if (await versionMark.reload()) return;
  b.textContent = t('version.wait');
  setTimeout(() => { b.disabled = false; live(); }, 3000);
}

function showTakeover(s) {
  const on = takeover(s);
  $('k-take').hidden = !on;
  if (!on) return;
  $('k-take-what').textContent = t(TAKE[on.reason] || 'kiosk.take.unknown');
  $('k-take-left').textContent = String(on.secondsLeft ?? '');
  $('k-take-why').textContent = t(on.hard ? 'kiosk.take.hard' : 'kiosk.take.cancellable');
  $('k-take-cancel').hidden = on.hard;
}

// SOUND and Jenny, as on the dashboard: the layout's "clock" masthead items (the speech
// plugin's speaker) as a lamp in the bar, before LIVE; its controls in control mode's SOUND.
// Jenny takes TIME (data-voice-place) while she speaks.
// Its announcers (TRAFFIC, NWR) share the traffic bus the APRS and ADS-B cards open;
// kiosk: passes are the monitored satellites' (satellites speak.js).
async function speaker() {
  const doc = await (await fetch('/api/layout', { cache: 'no-store' })).json();
  (doc.masthead || []).filter((item) => item.slot === 'clock').forEach((item) => {
    if (item.css) document.head.append(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: item.css }));
    import(item.module).then((m) => m.mount($('k-items'), { ...doc, kiosk: true })).catch(() => {});
  });
}

async function boot() {
  await loadTexts();
  applyTexts(document);
  access.install();                    // a write the station refuses for its PIN asks for it here, then goes again
  const control = installControl();
  if (BOARD) lay(BOARD);
  else {
    subscribe('state.plugins', (env) => { seen.installed = env.data?.installed || []; relay(); });
    subscribe('kiosk.layout', (env) => { seen.choice = env.data; relay(); });
    getJson('/api/kiosk/layout').then((d) => { seen.choice ||= d; relay(); }).catch(() => { seen.choice ||= { auto: true }; relay(); });
    setTimeout(() => { if (!mounted.size) lay(parse('11111')); }, FALLBACK_MS);
  }
  speaker().catch(() => {});           // no speech plugin, or no layout: a silent kiosk
  subscribe('state.version', (env) => { $('k-ver').textContent = `v${env.data.version}`; });
  subscribe('safety.status', (env) => showTakeover(env.data));
  $('k-take-cancel').addEventListener('click', () => sendJson('POST', '/api/safety/cancel', {}).catch(() => {}));
  onStatus(link);
  $('k-live').addEventListener('click', refresh);
  import('/js/osk.js').then((m) => m.enable()).catch(() => {});      // no keyboard on a kiosk: ours
  versionMark.follow((version) => { newer = version; live(); }, subscribe);
  setInterval(() => {
    const now = Date.now();
    mounted.forEach((card) => card.tick?.(now));
    control.tick(now);
    markOld(now);
    if (lostAt != null) $('k-nolink-age').textContent = t('kiosk.nolink.age', { s: Math.round((now - lostAt) / 1000) });
  }, 1000);
}

boot();
