// Card 6: ADS-B (spec 6.1): the nearest aircraft heard in the last minute (the
// newest changes every second), its distance, its altitude and speed; the middle
// the newest arrivals, as many as the card fits (the maintainer, 2026-10-24): an aircraft takes the top
// row at its first report and keeps updating as the next ones push it down, never
// re-sorted; how far the farthest aircraft of the last 24 h was, the messages meter and
// the source, as ADS-B's dashboard tile. Aircraft from TRAFFIC's record and its bus,
// in TRAFFIC's own words (format.js), read only while the traffic plugin is
// installed. Blue while dump1090 runs, as its tile.
import { t } from '/js/texts.js';
import { ICONS } from '/layout/icons.js';
import { MAX, fitRows } from '../../core/rows.js';
import { paint as paintLeds } from '/layout/leds.js';
import { levelOf } from '/layout/service-model.js';
import { open as openArea } from '../../core/area.js';
import { installFace } from '../../core/install-face.js';

export const id = 'adsb';
export const topics = ['hardware.services', 'adsb.flow'];

const WINDOW_MIN = 24 * 60;
const NOW_S = 60;                      // "nearest now": heard in the last minute; a row dims after it
const NEW_S = 600;                     // an aircraft not heard for 10 min arrives again
const ARRIVALS = MAX;                  // kept; as many shown as the card fits (core/rows.js)
const SMALL = window.matchMedia('(max-height: 520px)');            // kiosk.css's small screen
const rows = new Map();
let arrivals = [];                     // keys, the newest first
const seen = { svc: null, flow: null, ready: false };
let el;
let F = null;

export function mount(slot) {
  el = slot;
  el.classList.add('k-heard', 'k-adsb', 'svc-card', 'k-tap');
  // TRAFFIC's map in the display area; loaded on the tap (it needs the traffic plugin).
  el.addEventListener('click', () => import('../../views/traffic/view.js').then((v) => openArea(v, { mode: 'map' })).catch(() => {}));
  el.innerHTML = `<div class="top">${ICONS.plane}<span class="n"></span><span class="badge"></span></div>
    <div class="last"><span class="call">—</span><span class="age dist"></span></div>
    <div class="row mv"><span class="mvw">—</span></div>
    <div class="half acs"><div class="sep"></div></div>
    <div class="half foot"><div class="sep"></div>
      <div class="row far"><span class="fr">—</span></div>
      <div class="mark"><span class="leds"></span><span class="msgs"></span></div>
      <div class="src from"></div></div>`;
  el.querySelector('.n').textContent = t('kiosk.adsb.title');
  fitRows(el.querySelector('.acs'), () => paint());
  start();
}

async function start() {
  try {
    const [fmt, bus] = await Promise.all([import('/plugins/traffic/list/format.js'), import('/plugins/traffic/bus.js')]);
    F = fmt;
    await F.loadPlace();
    const d = await (await fetch(`/api/traffic?minutes=${WINDOW_MIN}&type=aircraft`, { cache: 'no-store' })).json();
    (d.stations || []).forEach((r) => keep({ ...r, heard_at: r.last_heard }));
    // Before any arrival is seen here: the record's latest first heard.
    arrivals = [...rows.values()].filter((r) => r.first_heard != null).sort((a, b) => b.first_heard - a.first_heard)
      .slice(0, ARRIVALS).map((r) => r.key);
    bus.traffic.subscribe('traffic.adsb', (env) => {
      if (!env.data || env.data.gone) return;
      const key = env.topic.slice(8);
      const had = rows.get(key);
      if ((!had || env.data.heard_at - (had.heard_at || 0) > NEW_S) && !arrivals.includes(key)) {
        arrivals = [key, ...arrivals].slice(0, ARRIVALS);           // its first report: the top row
      }
      keep({ ...env.data, key });
    });
  } catch (_) { /* no traffic plugin, or no record yet */ }
  seen.ready = true;
  paint();
}

function keep(r) {
  const had = rows.get(r.key);
  if (!had || (had.heard_at || 0) <= (r.heard_at || 0)) rows.set(r.key, { ...had, ...r });
}

export function update(topic, data) {
  if (topic === 'hardware.services') { seen.svc = (data || []).find((s) => s.id === 'adsb') || null; seen.listed = true; }
  else seen.flow = data;
  paint();
}

export function tick() { paint(); }                 // aircraft move every second: drawn on the kiosk's beat

const nowS = () => Date.now() / 1000;
const flight = (r) => r.call || r.hex || r.id || r.key.slice(5);

function paint() {
  if (!el) return;
  const svc = seen.svc;
  ['up', 'warn', 'down', 'absent'].forEach((c) => el.classList.remove(c));
  const lv = !svc || !svc.installed || svc.state === 'no_device' ? 'absent' : levelOf(svc);
  if (lv) el.classList.add(lv);
  installFace(el, 'kiosk.install.adsb', (seen.ready && !F) || (seen.listed && !svc?.installed));
  const f = seen.flow;
  // Installed without its device: NO DEVICE, as WEATHER and MONITOR (the maintainer, 2026-10-24).
  el.querySelector('.badge').textContent = svc?.installed && svc.state === 'no_device' ? t('state.no_device')
    : f?.aircraft != null ? t('kiosk.adsb.now', { n: f.aircraft }) : (seen.ready && !F ? t('state.not_installed') : '—');
  const now = nowS();
  const placed = [...rows.values()].filter((r) => r.lat != null && r.lon != null);
  const near = F ? placed.filter((r) => now - (r.heard_at || 0) <= NOW_S)
    .map((r) => [F.km(r.lat, r.lon), r]).filter(([k]) => k != null).sort((a, b) => a[0] - b[0])[0]?.[1] : null;
  el.querySelector('.call').textContent = near ? flight(near) : '—';
  el.querySelector('.dist').textContent = near ? F.distText(near) : '';
  el.querySelector('.mvw').textContent = near ? [F.alt(near.alt_ft), near.speed_kt > 0
    ? `${F.speed(near.speed_kt)}${typeof near.course === 'number' ? ` ${F.dir(near.course)}` : ''}` : null].filter(Boolean).join(' · ') : '—';
  // The arrivals, in the order they came; a row gone quiet a minute dims.
  el.querySelectorAll('.ac').forEach((row, i) => {
    const r = F ? rows.get(arrivals[i]) : null;
    row.classList.toggle('old', Boolean(r) && now - (r.heard_at || 0) > NOW_S);
    row.querySelector('.c').textContent = r ? flight(r) : '';
    // Compact on every screen ("30.9k ft", "12.1 mi"): the full figures and the direction are the nearest's, above.
    row.querySelector('.a').textContent = !r || typeof r.alt_ft !== 'number' ? ''
      : F.metric() ? t('kiosk.adsb.km_alt', { n: (r.alt_ft * 0.0003048).toFixed(1) }) : t('kiosk.adsb.kft', { n: (r.alt_ft / 1000).toFixed(1) });
    const k = r && r.lat != null ? F.km(r.lat, r.lon) : null;
    row.querySelector('.d').textContent = k == null ? '' : F.dist(k);
  });
  // The farthest of the day, by its last position.
  const far = F ? placed.filter((r) => now - (r.heard_at || 0) <= WINDOW_MIN * 60)
    .map((r) => [F.km(r.lat, r.lon), r]).filter(([k]) => k != null).sort((a, b) => b[0] - a[0])[0] : null;
  el.querySelector('.fr').textContent = far ? t('kiosk.adsb.farthest', { dist: F.dist(far[0]) }) : '—';
  // The messages meter and reading (589 msg/min), and the source (the dongle · 1090.000 MHz), as the tile.
  const running = svc && ['active', 'silent'].includes(svc.state) && f;
  paintLeds(el.querySelector('.leds'), running ? f.level : null, { tone: 's' });
  // The 4.3": "1020/min" beside the lamps; the dashboard's "1020 msg/min" does not fit.
  el.querySelector('.msgs').textContent = !running || !f.reading ? ''
    : SMALL.matches && f.reading.vars?.msgs != null ? t('kiosk.adsb.per_min', { n: f.reading.vars.msgs }) : t(f.reading.key, f.reading.vars);
  el.querySelector('.from').textContent = [f?.device, f?.tuned_hz ? t('layout.service.mhz', { mhz: (f.tuned_hz / 1e6).toFixed(3) }) : '']
    .filter(Boolean).join(' · ');
}
