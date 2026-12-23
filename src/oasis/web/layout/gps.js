// The GPS card, from oasis-state's stream: gps.fix (the gps plugin's reader,
// in oasis-detect) and hardware.devices (whether a receiver is plugged in).
// The reading's rules (hdop 0.0, a position from a dead fix, the satellite
// counts' age) are the reader's: this paints only what it is given.

import { subscribe } from '/js/events.js';
import { latLonToGrid } from '/js/maidenhead.js';
import { t } from '/js/texts.js';
import { getJson } from './api.js';
import { face } from './gps-face.js';
import { blip } from './leds.js';
import { cardState } from './state.js';

// HDOP graded the same way: amber from 5, red from 10.
const hdopLevel = (h) => (h >= 10 ? 'hot' : h >= 5 ? 'warn' : 'ok');
const CLOCK_TEXT = { pps: 'layout.gps.clock.pps', gps: 'layout.gps.clock.gps', ntp: 'layout.gps.clock.ntp',
  holdover: 'layout.gps.clock.holdover', none: 'layout.gps.clock.none' };
// The status line: is the receiver alive, and doing what. Worst first.
function status(f) {
  if (f.gpsd === false) return ['crit', t('layout.gps.status.no_gpsd')];
  if (f.gpsd !== true) return ['', '\u2014'];                    // no answer yet
  if (!f.device) return ['crit', t('layout.gps.status.no_receiver')];
  if (!f.fix) return ['crit', t('layout.gps.status.silent')];      // open, no reports for 10 s
  // Hears no satellite at all: the antenna, and waiting will not fix it (the
  // reader's hears_nothing). Red, unlike SCANNING, which is only patience.
  if (f.fix === 'none' && f.hears_nothing) return ['crit', t('layout.gps.status.no_sats')];
  if (f.fix === 'none') {
    return ['warn', f.sats_seen != null ? t('layout.gps.status.scanning_seen', { seen: f.sats_seen })
      : t('layout.gps.status.scanning')];
  }
  return ['ok', f.sats_used != null && f.sats_seen != null
    ? t('layout.gps.status.tracking_of', { used: f.sats_used, seen: f.sats_seen }) : t('layout.gps.status.tracking')];
}

const st = { installed: false, present: false, fix: {}, units: 'imperial' };
const $ = (id) => document.getElementById(id);
const cell = (id, v) => { $(`gps-${id}`).textContent = v == null ? '—' : v; };
const deg = (v) => (v == null ? null : `${v.toFixed(5)}°`);
const alt = (m) => (st.units === 'metric' ? `${Math.round(m)} m` : `${Math.round(m * 3.28084)} ft`);

function paint() {
  const f = st.fix;
  // The face (badge, state, marker, source, grid): layout/gps-face.js, the kiosk's too.
  const k = face(f, st.installed, st.present);
  cardState($('gps-card'), k.state);
  $('gps-badge').textContent = k.badge ? t(k.badge) : '—';
  const live = st.installed && (st.present || f.receivers > 0);
  // The source: which receiver, then what syncs the clock (DRAWS · PPS SYNC);
  // the device gpsd reads it on in the tooltip.
  const src = $('gps-iface');
  src.textContent = k.iface ? t(k.iface) : '';
  if (k.sync) src.append(k.iface ? ' · ' : '', Object.assign(document.createElement('span'), { className: `gps-sync ${k.sync[0]}`, textContent: t(k.sync[1]) }));
  src.title = live && f.device ? f.device : '';
  // The marker: the satellites used of those seen, and the HDOP (7 of 22 SAT · HDOP 0.9).
  $('gps-mark').textContent = k.mark ? t(k.mark.key, k.mark.vars) : '—';
  const [level, words] = live ? status(f) : ['', '\u2014'];
  // Only the level classes: the line's own classes place it (css/cards.css).
  ['ok', 'warn', 'crit'].forEach((c) => $('gps-status').classList.toggle(c, c === level));
  $('gps-status-val').textContent = words;
  cell('sats', live && f.sats_used != null ? `${f.sats_used}/${f.sats_seen}` : null);
  cell('hdop', live && f.hdop != null ? f.hdop.toFixed(1) : null);
  $('gps-hdop').className = `gps-val${live && f.hdop != null ? ` ${hdopLevel(f.hdop)}` : ''}`;
  cell('alt', live && f.alt_m != null ? alt(f.alt_m) : null);
  // The grid square it is in, at the bottom right, while it has a position (2D or 3D).
  $('gps-grid').textContent = k.fixed ? latLonToGrid(f.lat, f.lon, 6) : '';
  cell('lat', live ? deg(f.lat) : null);
  cell('lon', live ? deg(f.lon) : null);
  // What keeps the clock is chrony's answer, with or without a receiver.
  cell('clock', st.installed && CLOCK_TEXT[f.time_source] ? t(CLOCK_TEXT[f.time_source]) : null);
}

export async function start(capabilities) {
  st.installed = (capabilities || []).includes('gps');
  // Installed or removed while the page is open: oasis-state says so live.
  subscribe('state.plugins', (env) => {
    st.installed = ((env.data || {}).installed || []).includes('gps');
    paint();
  });
  try { st.units = (await getJson('/api/station')).values.units; } catch (_) { /* imperial */ }
  document.addEventListener('oasis:units', (e) => { st.units = e.detail; paint(); });
  subscribe('hardware.devices', (env) => {
    st.present = (env.data || []).some((r) => r.kind.startsWith('gps-') && r.present === true);
    paint();
  });
  subscribe('gps.fix', (env) => { st.fix = env.data || {}; paint(); blip($('gps-card')); });
  paint();
}
