// Card 7: SATELLITES (spec 6.1; its middle as ADS-B's, the maintainer 2026-10-24):
// the very next pass of a monitored satellite, name and when in one colour (its
// kind's until within 10 min, then amber, green overhead), AOS (LOS while overhead) and its
// highest elevation; the other monitored satellites, each once at its next pass
// in the order they rise, as many rows as the card fits, each name in its kind's
// colour (the satellites page's kinds.css); the foot how passes
// are heard: the device connected, or offline (predictions only). Orbits are
// computed by the station's predictor (oasis-satpredict, :8091), never on a bus:
// read every 10 min as the satellites page does, counted down on the kiosk's beat.
// The satellites page's own words (format.js, roster-model.js), read only while
// the plugin is installed.
import { t } from '/js/texts.js';
import { ICONS } from '/layout/icons.js';
import { fitRows } from '../../core/rows.js';
import { open as openArea } from '../../core/area.js';
import { installFace } from '../../core/install-face.js';

export const id = 'satellites';
export const topics = ['hardware.services', 'hardware.devices', 'satellites.settings'];

const EVERY_MS = 10 * 60 * 1000;       // the satellites page's PASSES_EVERY_MS
const RETRY_MS = 30 * 1000;
const SOON_S = 10 * 60;                // its tag's SOON_S: amber
const seen = { passes: [], watched: null, svc: null, devices: [], ready: false, ok: false, answered: false };
let el;
let S = null;                          // the satellites page's format.js and roster-model.js
let R = null;

export function mount(slot) {
  el = slot;
  el.classList.add('k-heard', 'k-sat', 'svc-card', 'k-tap');
  // The passes in the display area, MON and ALL; loaded on the tap.
  el.addEventListener('click', () => import('../../views/satellites/view.js').then((v) => openArea(v)).catch(() => {}));
  el.innerHTML = `<div class="top">${ICONS.rf}<span class="n"></span><span class="badge"></span></div>
    <div class="last"><span class="call">—</span><span class="when"></span></div>
    <div class="row aos"><span class="aw">—</span></div>
    <div class="half acs"><div class="sep"></div></div>
    <div class="half foot"><div class="sep"></div><div class="src from"></div></div>`;
  el.querySelector('.n').textContent = t('kiosk.sat.title');
  el.querySelector('.badge').textContent = t('kiosk.sat.next');
  fitRows(el.querySelector('.acs'), () => paint());
  start();
}

// The satellites page's modules, once installed: a kiosk opened before SATELLITES was
// installed tries again every RETRY_MS rather than staying empty until a reload.
async function start() {
  try {
    [S, R] = await Promise.all([import('/plugins/satellites/map/format.js'), import('/plugins/satellites/map/roster-model.js')]);
  } catch (_) {
    S = null;
    seen.ready = true;
    paint();
    setTimeout(start, RETRY_MS);
    return;
  }
  // The kinds' colours, the satellites page's own sheet (a row's name in its kind's).
  document.head.append(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: '/plugins/satellites/map/kinds.css' }));
  await load();
  setInterval(load, EVERY_MS);
  setInterval(() => { if (!seen.ok) load(); }, RETRY_MS);           // no position or predictor yet: soon again
  seen.ready = true;
  paint();
}

// Every satellite's passes for the next day, earliest first, each with its name and kind;
// which are monitored is chosen when drawn (satellites.settings follows a change at once).
async function load() {
  try {
    const base = `${location.protocol}//${location.hostname}:8091`;
    const get = (u) => fetch(u, { cache: 'no-store' }).then((r) => r.json());
    const [settings, roster, passes] = await Promise.all([get('/api/satellites/settings'), get(`${base}/roster`), get(`${base}/passes?hours=24`)]);
    const names = new Map((roster.satellites || []).map((s) => [String(s.norad), s.designator || s.name]));
    const kinds = new Map((roster.satellites || []).map((s) => [String(s.norad), R.kindOf(s)]));
    if (!seen.watched) seen.watched = new Set((settings.monitored || []).map(String));
    seen.passes = Object.entries(passes.passes || {})
      .flatMap(([norad, list]) => list.map((p) => ({ ...p, norad, name: names.get(norad) || norad, kind: kinds.get(norad) || 'data' })))
      .sort((a, b) => a.aos - b.aos);
    seen.ok = passes.ok !== false;
  } catch (_) { seen.ok = false; }
  seen.answered = true;
  paint();
}

export function update(topic, data) {
  if (topic === 'satellites.settings') { seen.watched = new Set((data?.monitored || []).map(String)); paint(); return; }
  if (topic === 'hardware.services') seen.svc = (data || []).find((s) => s.id === 'satellites') || null;
  else seen.devices = data || [];
  paint();
}

export function tick() { if (S) paint(); }

// How long until AOS, short enough beside a name on the 4.3": "44 min", "2h05".
function until(sec) {
  const m = Math.max(0, Math.ceil(sec / 60));
  return m < 60 ? t('kiosk.sat.min', { n: m }) : t('kiosk.sat.hm', { h: Math.floor(m / 60), m: String(m % 60).padStart(2, '0') });
}

function paint() {
  if (!el) return;
  ['up', 'absent'].forEach((c) => el.classList.remove(c));
  // Predictions answer: up. Until the first answer, no state: a cold predictor takes ~15 s (.46,
  // .31 2026-10-25), and a dashed card then read as a missing device.
  if (S && seen.ok) el.classList.add('up');
  else if (!S || seen.answered) el.classList.add('absent');
  installFace(el, 'kiosk.install.satellites', seen.ready && !S);
  const now = Date.now() / 1000;
  const ahead = seen.passes.filter((p) => p.los > now && seen.watched?.has(p.norad));
  // Overhead first (the one setting last), else the next to rise.
  const up = ahead.filter((p) => p.aos <= now).sort((a, b) => b.los - a.los)[0];
  const next = up || ahead[0];
  // Its kind's colour until within 10 min, then amber, green overhead (the maintainer: never dim).
  const state = !next ? '' : up ? 'g' : next.aos - now <= SOON_S ? 'a' : `k-${next.kind}`;
  const top = el.querySelector('.last');
  top.className = `last ${state}`;
  top.querySelector('.call').textContent = next ? next.name : (seen.ready && !S ? t('state.not_installed') : '—');
  top.querySelector('.when').textContent = !next ? '' : up ? t('kiosk.sat.overhead') : until(next.aos - now);
  el.querySelector('.aw').textContent = !next ? '—' : t(up ? 'kiosk.sat.los' : 'kiosk.sat.aos', {
    time: S.hhmm(up ? next.los : next.aos), el: Math.round(next.max_el), dir: R.compass(next.max_az) });
  // The three after it, in time order.
  const rows = el.querySelectorAll('.ac');                // as many as the card fits (core/rows.js)
  // Each monitored satellite once, at its next pass, in the order they rise; the top's left out.
  const once = new Set(next ? [next.name] : []);
  const rest = ahead.filter((p) => !once.has(p.name) && once.add(p.name)).slice(0, rows.length);
  rows.forEach((row, i) => {
    const p = rest[i];
    row.className = `ac${p ? ` k-${p.kind}` : ''}`;                      // its kind's colour (kinds.css)
    row.querySelector('.c').textContent = p ? p.name : '';
    row.querySelector('.a').textContent = p ? S.hhmm(p.aos) : '';
    row.querySelector('.d').textContent = p ? t('kiosk.sat.deg', { el: Math.round(p.max_el) }) : '';
  });
  // How passes are heard: the device connected to SATELLITES, else predictions only.
  const feeder = seen.svc?.feeder;
  const dev = feeder ? seen.devices.find((d) => d.id === feeder.device) : null;
  el.querySelector('.from').textContent = dev ? (dev.label || dev.identity || dev.kind) : t('kiosk.sat.offline');
}
