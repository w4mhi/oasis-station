// The console's status strip: local time and UTC in the TIME card's
// colours (followed, never changed here), the station, the grid the GPS
// finds (oasis-state's gps.fix; how far it is from the station's position when
// over a kilometre: the station moved, so has its sky), how many
// monitored satellites are in a pass, the next AOS among them, the floor,
// the elements' age (amber past a week) and whether the predictor answers.

import { t } from '/js/texts.js';
import * as R from './roster-model.js';
import { follow } from '/js/clock-colour.js';
import { subscribe } from '/js/events.js';
import { latLonToGrid } from '/js/maidenhead.js';
import * as G from './geo.js';
import { countdown, distance, h, hhmm, hhmmss } from './format.js';

const AWAY_KM = 1;
const FIX_LEVEL = { '3d': 'ok', '2d': 'warn' };

export function createStrip(root) {
  const $ = (id) => root.querySelector(`#${id}`);
  follow($('sm-local-cell'), 'local');
  follow($('sm-utc-cell'), 'utc');
  let fix = null;                       // gps.fix, once oasis-state sends it
  subscribe('gps.fix', (env) => { fix = env.data || {}; });

  function gps(ctx) {
    const cell = $('sm-gps');
    cell.replaceChildren();
    const has = fix && FIX_LEVEL[fix.fix] && fix.lat != null && fix.lon != null;
    cell.className = `sm-cell-v con-cell-v ${has ? FIX_LEVEL[fix.fix] : fix && fix.gpsd ? 'bad' : ''}`;
    if (!has) { cell.textContent = fix && fix.gpsd ? t('satellites.map.gps_nofix') : '—'; return; }
    cell.append(latLonToGrid(fix.lat, fix.lon, 6));
    const st = ctx.station;
    if (st.lat == null || st.lon == null) return;
    const km = (G.EARTH_R_KM * Math.PI / 180) * Math.hypot(fix.lat - st.lat, (fix.lon - st.lon) * Math.cos((st.lat * Math.PI) / 180));
    if (km >= AWAY_KM) cell.append(' ', h('small', 'sm-away', t('satellites.map.gps_away', { d: distance(km, ctx.metric) })));
  }

  /** MASK beside MIN EL, a toggle while a mask is built for here (filled: used); otherwise it
   *  opens Setup, where the mask is built (NO MASK, or built for another position). */
  function mask(hz, useMask) {
    const el = $('sm-mask');
    const state = !hz ? null : hz.job.state === 'building' ? 'building' : !hz.doc ? 'none' : hz.stale ? 'stale' : useMask ? 'used' : 'off';
    el.hidden = !state;
    if (!state) return;
    const toggle = state === 'used' || state === 'off';
    el.className = `sbtn ${toggle || state === 'building' ? 'ok' : 'nav'}`;
    el.disabled = state === 'building';
    if (toggle) el.setAttribute('aria-pressed', String(state === 'used')); else el.removeAttribute('aria-pressed');
    el.textContent = t(state === 'none' ? 'satellites.map.mask.none' : 'satellites.map.mask.on');
    el.title = t({ used: 'satellites.map.mask.used_tip', off: 'satellites.map.mask.off_tip', building: 'satellites.map.mask.building_tip',
      stale: 'satellites.map.mask.stale_tip', none: 'satellites.map.mask.none_tip' }[state]);
  }

  /** ctx: {rows (the monitored, the model's), minEl, hz, useMask, tleDays, online, metric, station: {call, grid, lat, lon}}. */
  function update(now, ctx) {
    // As the TIME card: local with its seconds dimmed, UTC to the minute.
    const local = hhmmss(now);
    $('sm-local').replaceChildren(local.slice(0, 5), h('span', 'sm-s', local.slice(5)));
    $('sm-utc').textContent = hhmm(now, true);
    $('sm-station').textContent = [ctx.station.call, ctx.station.grid].filter(Boolean).join(' · ') || '—';
    gps(ctx);
    $('sm-up').textContent = String(ctx.rows.filter((r) => r.section === 'up').length);
    const next = ctx.rows.find((r) => r.pass && r.pass.aos > now);
    const cell = $('sm-next');
    cell.replaceChildren();
    if (next) {
      const p = next.pass;
      cell.append(h('span', `sm-next-who k-${R.kindOf(next.sat)}`, next.name), ` ${countdown(p.aos - now)} `,
        h('small', null, t('satellites.map.geo_soon', { from: R.compass(p.aos_az), el: Math.round(p.max_el), to: R.compass(p.los_az) })));
    } else {
      cell.textContent = t('satellites.map.next_none');
    }
    $('sm-minel').textContent = `${Math.round(ctx.minEl)}°`;
    $('sm-minel-less').disabled = ctx.minEl <= 0;
    $('sm-minel-more').disabled = ctx.minEl >= 60;
    mask(ctx.hz, ctx.useMask);
    const tle = $('sm-tle');
    tle.textContent = ctx.tleDays == null ? '—' : t('satellites.map.tle', { d: ctx.tleDays.toFixed(1) });
    tle.classList.toggle('warn', ctx.tleDays != null && ctx.tleDays > R.STALE_DAYS);
    const pred = $('sm-pred');
    pred.textContent = t(ctx.online ? 'satellites.map.online' : 'satellites.map.offline');
    pred.className = `sm-cell-v con-cell-v ${ctx.online ? 'ok' : 'bad'}`;
  }

  return { update };
}
