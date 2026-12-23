// A pass as a tile, the roster's IN PASS and AOS <= 10 MIN: the name and its
// state, a big countdown (LOS mm:ss green while up, T-mm:ss amber before),
// where it is now or where it rises, peaks and sets, the pass's elevation
// curve with NOW and the floor, the first downlink and the pass's length
// (counting down while it is under way).
// Built once per pass; update() moves what changes every second.

import { t } from '/js/texts.js';
import * as R from './roster-model.js';
import { duration, h, hhmm, mmss, svg } from './format.js';

const PH = 40;                         // the curve's box: 100 by PH, stretched
const Y = (el) => PH - 2 - (Math.max(0, el) / 90) * (PH - 4);

/** The pass's elevation against time; the floor under it follows the
 *  skyline in the direction the satellite is at each moment. */
function profile(pass, path, minEl, floorOf) {
  const box = svg('svg', { viewBox: `0 0 100 ${PH}`, preserveAspectRatio: 'none', class: 'sm-prof', 'aria-hidden': 'true' });
  if (path && path.length) {
    const X = (k) => ((k - pass.aos) / (pass.los - pass.aos)) * 100;
    const d = path.map(([k, , el]) => `${X(k).toFixed(2)} ${Y(el).toFixed(2)}`).join('L');
    svg('path', { class: 'sm-prof-fill', d: `M0 ${PH - 2}L${d}L100 ${PH - 2}Z` }, box);
    svg('path', { class: 'sm-prof-min', d: `M${path.map(([k, az]) => `${X(k).toFixed(2)} ${Y(floorOf(az)).toFixed(2)}`).join('L')}` }, box);
  } else {
    svg('line', { class: 'sm-prof-min', x1: 0, x2: 100, y1: Y(minEl), y2: Y(minEl) }, box);
  }
  return { box, now: svg('line', { class: 'sm-prof-now', y1: 0, y2: PH }, box) };
}

/** row: a roster row in section 'up' or 'soon'; path: its pass on the sky, or null. */
export function tile(row, { path, minEl, floorOf, chosen, onPick, said = false }) {
  const { sat, pass, section } = row;
  const el = h('div', `sm-tile ${section} k-${R.kindOf(sat)}${row.norad === chosen ? ' chosen' : ''}`);
  el.tabIndex = 0;
  const head = h('div', 'sm-tile-h');
  // Announced by this screen: the roster's ring, as a mark (a tile has no box).
  if (said) { const mark = h('span', 'ring-box said sm-said'); mark.title = t('satellites.map.said_tip'); head.append(mark); }
  head.append(h('span', 'sm-tile-name', row.name),
    h('span', 'sm-tile-st', section === 'up' ? t('satellites.map.sec.up') : t('satellites.map.aos_at', { time: hhmm(pass.aos) })));
  const mid = h('div', 'sm-tile-m');
  const cd = h('span', 'sm-tile-cd');
  const geo = h('span', 'sm-tile-geo');
  mid.append(cd, geo);
  const prof = profile(pass, path, minEl, floorOf);
  const foot = h('div', 'sm-tile-f');
  const dl = (sat.downlinks || [])[0];
  const len = h('span', 'sm-tile-len');
  foot.append(h('span', null, dl ? `${dl.freq_mhz.toFixed(3)} ${dl.mode || ''}` : ''), len);
  el.append(head, mid, prof.box, foot);
  el.addEventListener('click', () => onPick(row.norad));
  el.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') onPick(row.norad); });
  el.parts = { cd, geo, len, now: prof.now, pass };
  return el;
}

/** The countdown, the direction and NOW; here is [lat, lon, alt, az, el, range] or null. */
export function update(el, here, now) {
  const { cd, geo, len, now: line, pass } = el.parts;
  const up = pass.aos <= now;
  len.textContent = up ? t('satellites.map.dur_left', { t: duration(pass.los - now) }) : duration(pass.los - pass.aos);
  len.classList.toggle('live', up);
  cd.textContent = up ? t('satellites.map.los_cd', { t: mmss(pass.los - now) }) : t('satellites.map.t_minus', { t: mmss(pass.aos - now) });
  geo.textContent = up && here
    ? t('satellites.map.geo_up', { az: Math.round(here[3]), dir: R.compass(here[3]), el: Math.round(Math.max(0, here[4])) })
    : t('satellites.map.geo_soon', { from: R.compass(pass.aos_az), el: Math.round(pass.max_el), to: R.compass(pass.los_az) });
  const x = ((now - pass.aos) / (pass.los - pass.aos)) * 100;
  line.style.display = up && now <= pass.los ? '' : 'none';
  line.setAttribute('x1', x.toFixed(2));
  line.setAttribute('x2', x.toFixed(2));
}
