// The selected satellite, under the sky: its name, orbit, number, state and
// labels; where it is now (azimuth, elevation, range, range rate, altitude,
// subpoint); its pass (AOS, LOS, the highest point, how long); when it is
// clear of the floor; its downlinks (listen-card.js fills that card; LISTEN is
// the bench's). Then two rows: what acts on this satellite, MONITOR and
// ANNOUNCE (speech installed), with the line saying why LISTEN cannot start.
// Live values are green over the floor (the skyline or the minimum elevation),
// white under it, dim below the horizon; the next of AOS and LOS is coloured
// as the roster's tiles are: AOS amber before, LOS green during. Built when
// the choice or its pass changes; update() writes the numbers every second,
// so a button is never replaced under the pointer.

import { t } from '/js/texts.js';
import * as R from './roster-model.js';
import { chip, countdown, distance, duration, h, hhmm, speed } from './format.js';

export function createReadouts(el, { onMonitor, onAnnounce, onListenSlot }) {
  let cells = null;

  function cell(grid, key, wide = false) {
    const c = h('div', `sm-ro${wide ? ' wide' : ''}`);
    const v = h('div', 'sm-ro-v');
    c.append(h('div', 'sm-ro-l', t(key)), v);
    grid.appendChild(c);
    return v;
  }
  const value = (v, big, small) => { v.replaceChildren(big); if (small) v.appendChild(h('small', null, small)); };

  function button(cls, key, pressed, onClick, title = null) {
    const b = h('button', `sbtn ${cls}`, t(key));
    b.type = 'button';
    b.setAttribute('aria-pressed', String(pressed));
    if (title) b.title = title;
    b.addEventListener('click', onClick);
    return b;
  }

  /** ctx: {row, metric, floorOf(az), announce: null | bool}. */
  function render(ctx) {
    el.replaceChildren();
    cells = null;
    const { row } = ctx;
    if (!row) { el.appendChild(h('p', 'sm-none', t('satellites.map.choose'))); return; }
    const { sat, pass } = row;
    el.className = `k-${R.kindOf(sat)}`;
    const head = h('div', 'sm-ro-head');
    const state = h('span', 'sm-ro-state');
    head.append(h('span', 'sm-ro-name', row.name), h('span', 'sm-dim', [sat.designator ? sat.name : null, sat.orbit, `#${sat.norad}`].filter(Boolean).join(' · ')));
    el.appendChild(head);
    // The labels and the state on one line: a long name wraps alone, never pushing the state under it.
    const chips = h('div', 'sm-chips');
    for (const l of sat.labels || []) chips.appendChild(chip(l));
    chips.appendChild(state);
    el.appendChild(chips);
    const grid = h('div', 'sm-ro-grid');
    cells = { state, pass, metric: ctx.metric, floorOf: ctx.floorOf };
    cells.az = cell(grid, 'satellites.map.ro.az');
    cells.el = cell(grid, 'satellites.map.ro.el');
    cells.range = cell(grid, 'satellites.map.ro.range');
    cells.rate = cell(grid, 'satellites.map.ro.rate');
    cells.alt = cell(grid, 'satellites.map.ro.alt');
    cells.sub = cell(grid, 'satellites.map.ro.sub');
    if (pass) {
      cells.aos = cell(grid, 'satellites.map.aos');
      value(cells.aos, hhmm(pass.aos), `${R.compass(pass.aos_az)} ${Math.round(pass.aos_az)}°`);
      cells.los = cell(grid, 'satellites.map.los');
      value(cells.los, hhmm(pass.los), `${R.compass(pass.los_az)} ${Math.round(pass.los_az)}°`);
      value(cell(grid, 'satellites.map.max'), `${Math.round(pass.max_el)}°`, `${hhmm(pass.max_t)} ${R.compass(pass.max_az)}`);
      cells.dur = cell(grid, 'satellites.map.ro.duration');
      if (pass.clear_aos != null) {         // above the floor: the skyline or the minimum elevation
        cells.clear = cell(grid, 'satellites.map.ro.clear', true);
        value(cells.clear, t('satellites.map.clear_span', { from: hhmm(pass.clear_aos), to: hhmm(pass.clear_los) }),
          duration(pass.clear_los - pass.clear_aos));
      }
    } else {
      const c = cell(grid, 'satellites.map.ro.pass', true);
      c.textContent = t('satellites.map.no_pass');
    }
    // The listen card's places (listen-card.js): the downlinks, LISTEN / STOP, why.
    cells.listen = { slot: null, note: h('p', 'sm-listen-note') };
    if ((sat.downlinks || []).length) {
      cells.listen.slot = h('div', 'sm-ro wide sm-listen-slot');
      grid.appendChild(cells.listen.slot);
    }
    el.appendChild(grid);
    const sat1 = h('div', 'sm-ro-btns');
    sat1.append(button('ok', 'satellites.map.btn.monitor', row.monitored, () => onMonitor(row.norad, !row.monitored), t('satellites.map.mon_tip')));
    if (ctx.announce !== null) sat1.appendChild(button('ok', 'satellites.map.btn.announce', ctx.announce, () => onAnnounce(row.norad, !ctx.announce), t('satellites.map.announce')));
    el.append(sat1, cells.listen.note);
    onListenSlot(cells.listen, row);
  }

  /** here: [lat, lon, alt, az, el, range] now, or null; rate: km/s or null. */
  function update(now, here, rate) {
    if (!cells) return;
    const { pass, metric, floorOf } = cells;
    const up = pass && pass.aos <= now;
    cells.state.className = `sm-ro-state ${up ? 'up' : pass && pass.aos - now <= R.SOON_S ? 'soon' : ''}`;
    cells.state.textContent = up ? t('satellites.map.sec.up')
      : pass ? t('satellites.map.aos_at', { time: countdown(pass.aos - now) }) : t('satellites.map.no_pass_short');
    if (!here) {
      for (const k of ['az', 'el', 'range', 'rate', 'alt', 'sub']) cells[k].textContent = '—';
    } else {
      const [lat, lon, alt, az, el] = here;
      value(cells.az, `${az.toFixed(1)}°`, R.compass(az));
      value(cells.el, `${el.toFixed(1)}°`, el <= 0 ? t('satellites.map.below') : rate != null ? t(rate < 0 ? 'satellites.map.rising' : 'satellites.map.setting') : '');
      value(cells.range, distance(here[5], metric));
      cells.rate.textContent = rate == null ? '—' : speed(rate, metric);
      value(cells.alt, distance(alt, metric));
      cells.sub.textContent = `${Math.abs(lat).toFixed(1)}${lat >= 0 ? 'N' : 'S'} ${Math.abs(lon).toFixed(1)}${lon >= 0 ? 'E' : 'W'}`;
    }
    const level = !here || here[4] <= 0 ? 'below' : here[4] >= floorOf(here[3]) ? 'live' : '';
    if (cells.clear) cells.clear.parentElement.dataset.level = now < pass.clear_aos ? 'soon' : now <= pass.clear_los ? 'live' : '';
    for (const k of ['az', 'el', 'range', 'rate']) cells[k].parentElement.dataset.level = level;
    if (cells.aos) cells.aos.parentElement.dataset.level = pass.aos > now ? 'soon' : '';
    if (cells.los) cells.los.parentElement.dataset.level = up && now < pass.los ? 'live' : '';
    if (cells.dur) {                    // the pass's length, counting down while it is under way
      value(cells.dur, duration(up ? pass.los - now : pass.los - pass.aos), up ? t('satellites.map.left') : null);
      cells.dur.parentElement.dataset.level = up && now < pass.los ? 'live' : '';
    }
    return level;
  }

  /** The listen card's places (listen-card.js fills them): {slot | null, note}, or null with no choice. */
  const slot = () => (cells && cells.listen) || null;

  return { render, update, slot };
}
