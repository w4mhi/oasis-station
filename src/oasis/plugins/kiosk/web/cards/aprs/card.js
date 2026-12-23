// Card 5: APRS (spec 6.1, the single card the maintainer chose 2026-10-24): what
// the station hears on the air only (RF; APRS-IS stays in TRAFFIC: 95 % of a day's
// stations came over the internet). The last station heard, its distance, its
// comment, and while it moves a pulse and its course; the stations heard before it, each once, the last heard on top
// (callsign, symbol, age; as many as the card fits); the feed's packets meter and
// its source. Stations from TRAFFIC's record (the last 24 h) and its bus as they
// are heard, in TRAFFIC's own words (format.js), read only while the traffic plugin
// is installed. The meter is the APRS feed's flow, as its dashboard tile. Blue
// while GrayWolf runs, as its tile.
import { t } from '/js/texts.js';
import { ICONS } from '/layout/icons.js';
import { open as openArea } from '../../core/area.js';
import { installFace } from '../../core/install-face.js';
import { digipeaters, lastWx, pathText, sourceOf, wxLines } from '../../core/aprs-more.js';
import { fitRows } from '../../core/rows.js';
import { paint as paintLeds } from '/layout/leds.js';
import { levelOf } from '/layout/service-model.js';

export const id = 'aprs';
export const topics = ['hardware.services', 'hardware.devices', 'aprs.flow'];

const WINDOW_MIN = 24 * 60;            // TRAFFIC's window is each browser's own: the kiosk's is a day
// Per source (RF, APRS-IS), key -> the station, newest heard_at kept: a station heard both ways
// stays in each list as it was heard there.
const rows = { rf: new Map(), is: new Map() };
const seen = { gw: null, feed: null, radio: null, flow: null, devices: [], ready: false, listed: false, src: 'rf' };
let el;
let F = null;                          // TRAFFIC's format.js, once loaded

export function mount(slot) {
  el = slot;
  el.classList.add('k-heard', 'k-aprs', 'svc-card', 'k-tap');
  // TRAFFIC's list in the display area; loaded on the tap (it needs the traffic plugin).
  el.addEventListener('click', () => import('../../views/traffic/view.js').then((v) => openArea(v, { mode: 'list', is: seen.src === 'is' })).catch(() => {}));
  el.innerHTML = `<div class="top">${ICONS.rf}<span class="n"></span><span class="badge"></span></div>
    <div class="last"><span class="call">—</span><span class="age"><i class="crs" hidden>&#8593;</i><span class="dist"></span></span></div>
    <div class="cmt">—</div>
    <div class="k-more"><div class="sep"></div><div class="row pathl"></div><div class="row mvl"></div>
      <div class="k-wx"><div class="sep"></div><div class="src wxk"></div><div class="row wx1"></div><div class="src wx2"></div></div></div>
    <div class="half acs"><div class="sep"></div></div>
    <div class="k-more k-digis"><div class="sep"></div><div class="src">${t('kiosk.aprs.digis')}</div><div class="digis"></div></div>
    <div class="half foot"><div class="sep"></div>
      <div class="mark"><span class="leds"></span><span class="pkt"></span></div>
      <div class="src from"></div></div>`;
  el.querySelector('.n').textContent = t('kiosk.aprs.title');
  fitRows(el.querySelector('.acs'), () => paint());
  start();
}

// TRAFFIC's parts, only while the traffic plugin is installed (a missing module would stop the kiosk).
async function start() {
  try {
    const [fmt, bus] = await Promise.all([import('/plugins/traffic/list/format.js'), import('/plugins/traffic/bus.js')]);
    F = fmt;
    await F.loadPlace();
    const d = await (await fetch(`/api/traffic?minutes=${WINDOW_MIN}`, { cache: 'no-store' })).json();
    (d.stations || []).filter((r) => r.source === 'aprs' && rows[r.via]).forEach((r) => keep({ ...r, heard_at: r.last_heard }));
    bus.traffic.subscribe('traffic.aprs', (env) => {
      if (env.data && !env.data.gone && rows[env.data.via]) { keep({ ...env.data, key: env.topic.slice(8) }); paint(); }
    });
  } catch (_) { /* no traffic plugin, or no record yet: the card says so */ }
  seen.ready = true;
  paint();
}

function keep(r) {
  const by = rows[r.via];
  const had = by.get(r.key);
  if (!had || (had.heard_at || 0) <= (r.heard_at || 0)) by.set(r.key, { ...had, ...r });
}

export function update(topic, data) {
  if (topic === 'hardware.services') {
    seen.gw = (data || []).find((s) => s.id === 'aprs') || null;
    seen.feed = (data || []).find((s) => s.id === 'feed') || null;
    seen.radio = (data || []).find((s) => s.id === 'aprs-kiss') || null;
    seen.listed = true;
  } else if (topic === 'hardware.devices') seen.devices = data || [];
  else if (topic === 'aprs.flow') seen.flow = data;
  paint();
}

export function tick() { if (F) paint(); }             // the ages move

const nowS = () => Date.now() / 1000;

function paint() {
  if (!el) return;
  const gw = seen.gw;
  ['up', 'warn', 'down', 'absent'].forEach((c) => el.classList.remove(c));
  const lv = !gw || !gw.installed || gw.state === 'no_device' ? 'absent' : levelOf(gw);
  if (lv) el.classList.add(lv);
  installFace(el, 'kiosk.install.aprs', (seen.ready && !F) || (seen.listed && !gw?.installed));
  // RF while the feed has its dongle or a KISS radio is linked; APRS-IS while neither (the maintainer, 2026-10-28).
  seen.src = sourceOf(gw, seen.radio?.installed && seen.radio.state !== 'no_device' ? seen.radio : seen.feed);
  const is = seen.src === 'is';
  const since = nowS() - WINDOW_MIN * 60;
  const heard = [...rows[seen.src].values()].filter((r) => (r.heard_at || 0) >= since).sort((a, b) => b.heard_at - a.heard_at);
  // Installed without its device: NO DEVICE, as WEATHER and MONITOR (the maintainer, 2026-10-24).
  el.querySelector('.badge').textContent = !F ? (seen.ready ? t('state.not_installed') : '—')
    : gw?.installed && gw.state === 'no_device' ? t('state.no_device')
    : heard.length ? t(is ? 'kiosk.aprs.heard_is' : 'kiosk.aprs.heard', { n: heard.length }) : t('state.silent');
  const [last] = heard;
  // Moving (the maintainer, 2026-10-24): the callsign pulses and an arrow turned to its course
  // stands before the distance; standing still, neither. Under it, its comment.
  const call = el.querySelector('.call');
  const moving = Boolean(last && last.speed_kt > 0);
  call.textContent = last ? (last.call || last.key.slice(5)) : '—';
  call.classList.toggle('moving', moving);
  const arrow = el.querySelector('.crs');
  arrow.hidden = !(moving && typeof last.course === 'number');
  if (!arrow.hidden) arrow.style.transform = `rotate(${Math.round(last.course)}deg)`;
  el.querySelector('.dist').textContent = last && F ? F.distText(last) : '';
  el.querySelector('.cmt').textContent = last ? (last.comment || '') : '—';
  // The stations heard before it, each once, the last heard on top (the maintainer, 2026-10-24):
  // callsign, symbol, age; as many as the card fits (core/rows.js).
  el.querySelectorAll('.ac').forEach((row, i) => {
    const r = F ? heard[i + 1] : null;
    row.querySelector('.c').textContent = r ? (r.call || r.key.slice(5)) : '';
    row.querySelector('.a').innerHTML = r ? F.symbolHtml(r) : '';
    row.querySelector('.d').textContent = r ? F.age(Math.max(0, nowS() - r.heard_at)) : '';
  });
  more(last, heard, is);
  // The feed's meter and reading (7 pkt/min), and its source (the dongle · the frequency), as its tile.
  const f = seen.flow;
  const running = seen.feed && ['active', 'silent'].includes(seen.feed.state) && f;
  paintLeds(el.querySelector('.leds'), running ? f.level : null, { tone: 's' });
  el.querySelector('.pkt').textContent = running && f.reading ? t(f.reading.key, f.reading.vars) : '';
  const dev = seen.feed?.feeder ? seen.devices.find((d) => d.id === seen.feed.feeder.device) : null;
  el.querySelector('.from').textContent = is ? t('kiosk.aprs.is_source')
    : [dev?.identity, f?.tuned_hz ? t('layout.service.mhz', { mhz: (f.tuned_hz / 1e6).toFixed(3) }) : ''].filter(Boolean).join(' · ');
}

// The tall card's extra lines (spec §4 G1, kiosk.css shows them on a full-height slot): how the
// last station came, while it moves its speed and height, the last weather station, the digipeaters.
function more(last, heard, is) {
  if (!F) return;
  const p = last ? pathText(last.path) : null;
  el.querySelector('.pathl').textContent = is ? (last ? t('kiosk.aprs.via_is') : '') : !p ? '' : p.direct ? t('kiosk.aprs.direct') : t('kiosk.aprs.via', { calls: p.via.join(', ') });
  el.querySelector('.mvl').textContent = last && last.speed_kt > 0 ? [F.speed(last.speed_kt), last.alt_ft ? F.alt(last.alt_ft) : ''].filter(Boolean).join(' · ') : '';
  const w = lastWx(heard);
  el.querySelector('.k-wx').hidden = !w;
  if (w) {
    const lines = wxLines(w.wx, F.metric());
    el.querySelector('.wxk').textContent = t('kiosk.aprs.wx', { call: w.call || w.key.slice(5), age: F.age(Math.max(0, nowS() - w.heard_at)) });
    el.querySelector('.wx1').textContent = lines.main;
    el.querySelector('.wx2').textContent = lines.more;
  }
  const d = is ? [] : digipeaters(heard, nowS());     // over the internet no digipeater carried them
  el.querySelector('.k-digis').hidden = !d.length;
  el.querySelector('.digis').innerHTML = d.map(([c, n]) => `<div class="ac"><b class="c">${F.esc(c)}</b><span class="a"></span><span class="d">×${n}</span></div>`).join('');
}
