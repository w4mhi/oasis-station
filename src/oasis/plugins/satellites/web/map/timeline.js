// The pass timeline under the map (a Gantt): one lane per monitored
// satellite, from half an hour back to six hours ahead, the hours marked and
// now a green line. A bar per pass: faint from horizon to horizon, solid while it is clear
// of the floor (the skyline or the minimum elevation), the stronger the
// higher the pass; its max written when it reaches 30 degrees. A lane
// chooses its satellite.

import { t } from '/js/texts.js';
import * as R from './roster-model.js';
import { h, hhmm } from './format.js';

export const FROM_S = -30 * 60;
export const TO_S = 6 * 3600;
const SPAN = TO_S - FROM_S;
const NAMED_EL = 30;

/** Where t falls on the lane, 0 to 1. */
export const along = (t0, now) => (t0 - now - FROM_S) / SPAN;

export function createTimeline(el, { onPick }) {
  const pct = (f) => `${(f * 100).toFixed(3)}%`;

  /** rows: the monitored rows to draw; passes: {norad: [pass]}. */
  function render(rows, passes, now, chosen) {
    el.replaceChildren();
    if (!rows.length) { el.appendChild(h('p', 'sm-none', t('satellites.map.timeline_none'))); return; }
    const axis = h('div', 'sm-tl-row sm-tl-axis');
    const marks = h('div', 'sm-tl-track');
    // On the UTC hour: the local one too, except in a half-hour zone.
    const hour = Math.ceil((now + FROM_S) / 3600) * 3600;
    for (let k = hour; k < now + TO_S - 1200; k += 3600) {
      const m = h('div', 'sm-tl-hr');
      m.style.left = pct(along(k, now));
      m.appendChild(h('span', null, hhmm(k)));
      marks.appendChild(m);
    }
    axis.append(h('span'), marks);
    el.appendChild(axis);
    const body = h('div', 'sm-tl-body');
    for (const r of rows) {
      const lane = h('div', `sm-tl-row sm-tl-lane k-${R.kindOf(r.sat)}${r.norad === chosen ? ' chosen' : ''}`);
      const track = h('div', 'sm-tl-track');
      for (const p of passes[r.norad] || []) {
        if (p.los < now + FROM_S || p.aos > now + TO_S) continue;
        const a = Math.max(0, along(p.aos, now)), b = Math.min(1, along(p.los, now));
        const bar = h('div', 'sm-tl-bar');
        bar.style.left = pct(a);
        bar.style.width = pct(b - a);
        bar.style.setProperty('--strength', `${Math.round(30 + 70 * Math.min(1, p.max_el / 75))}%`);
        bar.title = t('satellites.map.timeline_bar', { name: r.name, aos: hhmm(p.aos), los: hhmm(p.los), el: Math.round(p.max_el) });
        if (p.clear_aos != null) {
          const clear = h('i', 'sm-tl-clear');
          clear.style.left = pct((p.clear_aos - p.aos) / (p.los - p.aos));
          clear.style.width = pct((p.clear_los - p.clear_aos) / (p.los - p.aos));
          bar.appendChild(clear);
        }
        if (p.max_el >= NAMED_EL) bar.appendChild(h('span', null, `${Math.round(p.max_el)}°`));
        track.appendChild(bar);
      }
      lane.append(h('span', 'sm-tl-name', r.name), track);
      lane.addEventListener('click', () => onPick(r.norad));
      body.appendChild(lane);
    }
    const line = h('div', 'sm-tl-now');
    line.style.setProperty('--at', along(now, now).toFixed(4));
    body.appendChild(line);
    el.appendChild(body);
  }

  return { render };
}
