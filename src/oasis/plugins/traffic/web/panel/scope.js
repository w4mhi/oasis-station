// HEARD FROM HERE, the TRAFFIC panel's side column: the stations the list
// shows that this station's own radios heard (RF and ADS-B), by bearing and
// distance from the station, north up. An aircraft is an arrow on its course,
// anything else a dot, each in its source's colour. A click opens its records.
// While the list shows a hazard or the emergency POIs alone, the scope shows
// those, every source and age, in that view's colour. A tracked station is
// always there, ringed in blue and named, where it was last heard.

import { t } from '/js/texts.js';
import { SOURCES, dir, esc, metric, place } from '../list/format.js';
import { R, RINGS, blips, radius } from './scope-model.js';

const NAMED_MAX = 12;          // with more than this on the scope, only an emergency is named
const HTML = `<div class="tr-around-card"><div class="tr-side-h con-card-h"><b data-text="traffic.around.title"></b><span class="tr-side-sub"></span></div>
<div class="tr-scopebox"><svg class="tr-around" viewBox="-126 -126 252 252" role="img" data-aria-label="traffic.around.aria"></svg></div>
<p class="tr-side-note" data-text="traffic.around.none" hidden></p></div>`;

export function createScope(el, { onPick }) {
  el.classList.add('tr-side');
  el.innerHTML = HTML;
  const svg = el.querySelector('.tr-around'), note = el.querySelector('.tr-side-note'), sub = el.querySelector('.tr-side-sub');
  svg.addEventListener('click', (ev) => {
    const g = ev.target.closest('[data-key]');
    if (g) onPick(g.dataset.key);
  });

  function draw(rows, now, alone = null, tracked = []) {
    const unit = metric() ? 'km' : 'mi';
    sub.textContent = alone ? t('traffic.around.sub_alone') : t('traffic.around.sub');
    note.hidden = place.lat != null;
    let s = '';
    RINGS.forEach((d, i) => {
      const rr = radius(d).toFixed(1);
      s += `<circle class="tr-ring${i === RINGS.length - 1 ? ' tr-ring-edge' : ''}" r="${rr}"/><text class="tr-ring-l" x="2" y="${(7 - rr).toFixed(1)}">${d} ${unit}</text>`;
    });
    for (let a = 0; a < 180; a += 45) {
      const x = (R * Math.sin((a * Math.PI) / 180)).toFixed(1), y = (R * Math.cos((a * Math.PI) / 180)).toFixed(1);
      s += `<line class="tr-spoke" x1="${-x}" y1="${y}" x2="${x}" y2="${-y}"/>`;
    }
    // The cardinal points, and the quarter points smaller and dimmer (the satellites sky's).
    for (let deg = 0; deg < 360; deg += 45) {
      const x = (118 * Math.sin((deg * Math.PI) / 180)).toFixed(1), y = (-118 * Math.cos((deg * Math.PI) / 180)).toFixed(1);
      s += `<text class="tr-card${deg % 90 ? ' tr-card-q' : ''}" x="${x}" y="${y}">${esc(dir(deg).toUpperCase())}</text>`;
    }
    s += '<path class="tr-home" d="M-4 3V-1L0 -5L4 -1V3Z"/>';
    const list = blips(rows, place, unit, now, !!alone, tracked);
    for (const b of list) {
      const cls = `tr-blip${b.emergency ? ' tr-blip-alert' : ''}`;
      const shape = b.aircraft && b.course != null ? `<path class="${cls}" d="M0 -5L3.5 4L0 2L-3.5 4Z" transform="rotate(${Math.round(b.course)})"/>`
        : `<circle class="${cls}" r="2.6"/>`;
      const named = b.tracked || b.emergency || (b.section === 'now' && list.length <= NAMED_MAX);
      s += `<g data-key="${esc(b.key)}" transform="translate(${b.x.toFixed(1)} ${b.y.toFixed(1)})" style="--src:${alone && !b.tracked ? esc(alone.colour) : (SOURCES[b.via] || {}).color || 'var(--text)'}">`
        + `<title>${esc(b.call)}</title>${b.tracked ? '<circle class="tr-blip-ring" r="7"/>' : ''}${shape}${named ? `<text class="tr-blip-l" x="${b.tracked ? 9 : 7}" y="2.5">${esc(b.call)}</text>` : ''}</g>`;
    }
    svg.innerHTML = s;
    svg.setAttribute('aria-label', t('traffic.around.aria'));
  }

  return { draw };
}
