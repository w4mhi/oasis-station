// Card 1, TIME + GPS (spec 6.1): UTC and the station's zone, each with its date
// (a tap cycles a clock's colour, as on the dashboard); under it the GPS as a card
// of its own (the maintainer, 2026-10-24), as the dashboard's tile shows it
// (layout/gps-face.js: one set of rules), in line with card 2's last third.
import { COLOURS, KEYS, stored, wear } from '/js/clock-colour.js';
import { latLonToGrid } from '/js/maidenhead.js';
import { formatDate, language, t } from '/js/texts.js';
import { getJson, store } from '/layout/api.js';
import { face } from '/layout/gps-face.js';
import { ICONS } from '/layout/icons.js';
import { two } from '../../core/format.js';
import { GLYPHS } from '../../core/control-view.js';
import { installFace } from '../../core/install-face.js';

export const id = 'time';
export const topics = ['gps.fix', 'state.plugins', 'hardware.devices'];

// The date as the dashboard's clock writes it (layout/clock.js): weekday, day,
// month, in that order in every language, without the abbreviations' dots.
const part = (d, opts) => formatDate(d, opts).replace(/\.$/, '');
const cap = (s) => s.charAt(0).toLocaleUpperCase(language()) + s.slice(1);
const day = (d, timeZone) => `${cap(part(d, { weekday: 'short', timeZone }))} ${formatDate(d, { day: 'numeric', timeZone })} ${part(d, { month: 'short', timeZone })}`;
const gps = { fix: null, installed: false, present: false, listed: false };
let el;

export function mount(slot) {
  el = slot;
  el.classList.add('stack');
  el.innerHTML = `<div class="card k-mini clk"><span class="ttl"></span>
      <div class="utc"><div class="t"></div><div class="d"></div></div>
      <div class="zone"></div><div class="time"></div><div class="date"></div>
      <div class="cs"><span class="cs-call">N0CALL</span><span class="sep-dot"></span><span class="cs-grid">—</span></div></div>
    <div class="card k-mini gps absent">
      <div class="top">${ICONS.gps}<span class="n">GPS</span><span class="badge"></span></div>
      <div class="mark"></div>
      <div class="src gpsline"><span class="iface"></span><b class="grid"></b></div></div>
    <button type="button" class="k-opener" id="k-opener"></button>`;
  el.querySelector('.ttl').textContent = t('kiosk.time.title');
  const opener = el.querySelector('#k-opener');
  opener.innerHTML = GLYPHS.opener;
  opener.title = t('kiosk.control.open');
  opener.setAttribute('aria-label', opener.title);
  el.querySelector('.zone').textContent = zone();
  // A tap cycles a clock's colour, as on the dashboard's TIME card (js/clock-colour.js).
  const cycleUtc = colourable(el.querySelector('.utc'), 'utc');
  const cycleLocal = colourable(el.querySelector('.time'), 'local');
  el.querySelector('.utc').addEventListener('click', (e) => { e.stopPropagation(); cycleUtc(); });
  el.querySelector('.clk').addEventListener('click', cycleLocal);
  station();
  tick(Date.now());
  paint();
}

// The station's callsign and grid under the date, as on the dashboard's TIME card.
async function station() {
  try {
    const { values } = await getJson('/api/station');
    el.querySelector('.cs-call').textContent = values.callsign || 'N0CALL';
    el.querySelector('.cs-grid').textContent = values.grid || '—';
  } catch (_) { /* not installed yet: N0CALL stays */ }
}

// The station's zone by its city (America/Los_Angeles: LOS ANGELES), else LOCAL.
function zone() {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (tz && tz.includes('/')) return tz.split('/').pop().replace(/_/g, ' ');
  } catch (_) { /* no zone name */ }
  return t('kiosk.time.local');
}

function colourable(target, which) {
  let colour = stored(which);
  wear(target, colour);
  return () => {
    colour = COLOURS[(COLOURS.indexOf(colour) + 1) % COLOURS.length];
    wear(target, colour);
    store(KEYS[which], colour);
  };
}

export function tick(now) {
  const d = new Date(now);
  el.querySelector('.utc .t').innerHTML = `${two(d.getUTCHours())}:${two(d.getUTCMinutes())}<small>UTC</small>`;
  el.querySelector('.utc .d').textContent = day(d, 'UTC');
  el.querySelector('.time').innerHTML = `${two(d.getHours())}:${two(d.getMinutes())}<span class="s">:${two(d.getSeconds())}</span>`;
  el.querySelector('.date').textContent = day(d, undefined);
}

export function update(topic, data) {
  if (topic === 'gps.fix') gps.fix = data;
  if (topic === 'state.plugins') { gps.installed = (data?.installed || []).includes('gps'); gps.listed = true; }
  if (topic === 'hardware.devices') gps.present = (data || []).some((r) => r.kind.startsWith('gps-') && r.present === true);
  paint();
}

function paint() {
  const f = gps.fix || {};
  const k = face(f, gps.installed, gps.present);
  const foot = el.querySelector('.gps');
  foot.className = `card k-mini gps${k.state ? ` ${k.state}` : ''}`;   // the tile's state class (css/cards.css)
  foot.querySelector('.badge').textContent = k.badge ? t(k.badge) : '—';
  foot.querySelector('.mark').textContent = k.mark ? t(k.mark.key, k.mark.vars) : '—';
  const src = foot.querySelector('.iface');
  src.textContent = k.iface ? t(k.iface) : '';
  if (k.sync) src.append(k.iface ? ' · ' : '', Object.assign(document.createElement('span'), { className: `gps-sync ${k.sync[0]}`, textContent: t(k.sync[1]) }));
  foot.querySelector('.grid').textContent = k.fixed ? latLonToGrid(f.lat, f.lon, 6) : '';
  installFace(foot, 'kiosk.install.gps', gps.listed && !gps.installed);
}
