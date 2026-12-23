// The roster, the console's left column: ALL or MON, the search, then the
// satellites: MON in time order by section; ALL one list by name (the maintainer, 2026-10-25). IN PASS and AOS <= 10 MIN are tiles
// (tiles.js); the next hour, later and none are one line each: the kind's
// colour, the MON box (station-wide: the ring box, its dot; its ring glows in the
// voice's colour when this browser announces the satellite's passes), the name,
// AOS, the countdown, the max.
// Rebuilt when what it lists changes; the countdowns move every second.

import { t } from '/js/texts.js';
import * as R from './roster-model.js';
import * as T from './tiles.js';
import { countdown, h, hhmm } from './format.js';

const VIEW_KEY = 'oasis.satellites.view';
const SECTIONS = { up: 'satellites.map.sec.up', soon: 'satellites.map.sec.soon', hour: 'satellites.map.sec.hour',
  later: 'satellites.map.sec.later', none: 'satellites.map.sec.none' };

export function createRoster({ el, onChange, onPick, onMonitor }) {
  let view = 'mon';
  try { const v = window.localStorage.getItem(VIEW_KEY); if (R.VIEWS.includes(v)) view = v; } catch (_) { /* MON */ }
  const state = { view, search: '' };
  const list = el.querySelector('#sm-rows');
  const views = el.querySelectorAll('#sm-views button');
  let sig = '';
  let tiles = [], counts = [];

  const mark = () => { for (const b of views) b.setAttribute('aria-pressed', String(b.dataset.view === state.view)); };
  for (const b of views) {
    b.addEventListener('click', () => {
      state.view = b.dataset.view;
      try { window.localStorage.setItem(VIEW_KEY, state.view); } catch (_) { /* not kept */ }
      mark();
      onChange();
    });
  }
  el.querySelector('#sm-search').addEventListener('input', (ev) => { state.search = ev.target.value; onChange(); });
  mark();

  function line(r, said) {
    const row = h('div', `sm-row k-${R.kindOf(r.sat)}${r.monitored ? ' mon' : ''}`);
    row.dataset.norad = r.norad;
    const box = h('input');
    box.type = 'checkbox';
    box.className = `ring-box${said ? ' said' : ''}`;
    box.checked = r.monitored;
    box.title = t(said ? 'satellites.map.mon_tip.said' : 'satellites.map.mon_tip');
    box.addEventListener('click', (ev) => ev.stopPropagation());
    box.addEventListener('change', () => onMonitor(r.norad, box.checked));
    const cd = h('span', 'sm-row-cd', r.section === 'up' ? t('satellites.map.sec.up') : '');
    row.append(h('span', 'sm-row-bar'), box, h('span', 'sm-row-name', r.name),
      h('span', 'sm-row-t', r.pass ? hhmm(r.pass.aos) : '—'), cd, h('span', 'sm-row-max', r.pass ? `${Math.round(r.pass.max_el)}°` : ''));
    row.addEventListener('click', () => onPick(r.norad));
    if (r.pass && r.section !== 'up') counts.push({ cd, pass: r.pass });
    return row;
  }

  /** rows: the model's rows (roster-model.js); pathOf(row): its pass on the sky or null;
   *  floorOf(az): what a pass must clear there; maskSig changes when the mask does. */
  function render(rows, { total, now, chosen, minEl, floorOf, maskSig, pathOf, announced = new Set() }) {
    el.querySelector('#sm-count').textContent = t('satellites.map.count', { n: rows.length, total });
    const next = sig;
    sig = [chosen, minEl, maskSig, ...rows.map((r) => `${r.norad}:${r.section}:${r.monitored ? 1 : 0}${announced.has(r.norad) ? 'a' : ''}:${r.pass ? r.pass.aos : ''}:${r.section === 'up' || r.section === 'soon' ? (pathOf(r) ? 1 : 0) : ''}`)].join(',');
    if (sig === next) return;
    tiles = [];
    counts = [];
    const frag = document.createDocumentFragment();
    if (state.view === 'all') {
      for (const r of R.byName(rows)) frag.appendChild(line(r, announced.has(r.norad))).classList.toggle('chosen', r.norad === chosen);
      list.replaceChildren(frag);
      return;
    }
    for (const [sec, key] of Object.entries(SECTIONS)) {
      const these = rows.filter((r) => r.section === sec);
      if (!these.length && sec !== 'soon') continue;
      const head = h('div', `sm-sec con-sec ${sec}`);
      head.append(h('span', null, t(key)), h('span', null, String(these.length)));
      frag.appendChild(head);
      if (sec === 'soon' && !these.length) {
        const nx = rows.find((r) => r.pass && r.pass.aos - now > R.SOON_S);
        frag.appendChild(h('div', 'sm-none', nx ? t('satellites.map.none_soon', { name: nx.name, time: hhmm(nx.pass.aos) }) : t('satellites.map.none_soon_any')));
        continue;
      }
      for (const r of these) {
        if (sec === 'up' || sec === 'soon') {
          const tl = T.tile(r, { path: pathOf(r), minEl, floorOf, chosen, onPick, said: announced.has(r.norad) });
          tiles.push({ el: tl, norad: r.norad });
          frag.appendChild(tl);
        } else {
          const row = line(r, announced.has(r.norad));
          row.classList.toggle('chosen', r.norad === chosen);
          frag.appendChild(row);
        }
      }
    }
    list.replaceChildren(frag);
  }

  /** Every second: the countdowns and the tiles; here(norad) is where it is now. */
  function update(now, here) {
    for (const { el: tl, norad } of tiles) T.update(tl, here(norad), now);
    for (const { cd, pass } of counts) cd.textContent = countdown(pass.aos - now);
  }

  return { state, render, update };
}
