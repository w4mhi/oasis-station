// The station's sky, the next 30 minutes: the horizon the rim, the zenith
// the centre, north up; the terrain (the horizon mask) shaded in from the
// rim, and the floor a pass must clear (the skyline or the minimum
// elevation, the higher) dashed amber. Each pass in the
// window as an arc in its kind's colour, dashed before AOS, solid under way;
// the chosen one thick, a dot each minute, its AOS and LOS times; the birds
// up now where they are. Drawn again every second, so a choice is taken on
// pointerdown (a click would be lost when its node is replaced).

import * as G from './geo.js';
import * as R from './roster-model.js';
import { BOX, PATH as BIRD } from './bird.js';
import { t } from '/js/texts.js';
import { hhmm, mmss, svg } from './format.js';

export const WINDOW_S = 30 * 60;
const SKY_R = 100;
const CARDINALS = [['N', 0], ['E', 90], ['S', 180], ['W', 270]];
const QUARTERS = [['NE', 45], ['SE', 135], ['SW', 225], ['NW', 315]];
const OUTSIDE = 13;                    // the compass points: this far outside the horizon

const MASK_STEP = 2;
const ring = (fn) => {
  const pts = [];
  for (let az = 0; az < 360; az += MASK_STEP) pts.push(G.skyXY(az, fn(az), SKY_R).map((v) => v.toFixed(1)).join(' '));
  return `M${pts.join('L')}Z`;
};

function frame(root, mask, minEl) {
  if (mask) {
    svg('path', { class: 'sm-terrain', 'fill-rule': 'evenodd',
      d: `M${-SKY_R} 0A${SKY_R} ${SKY_R} 0 1 0 ${SKY_R} 0A${SKY_R} ${SKY_R} 0 1 0 ${-SKY_R} 0Z${ring((az) => G.skyline(mask, az))}` }, root);
  }
  for (const e of [0, 30, 60]) svg('circle', { class: e ? 'sm-ring' : 'sm-ring sm-horizon', r: (SKY_R * (90 - e)) / 90 }, root);
  svg('path', { class: 'sm-ring sm-floor', d: ring((az) => G.floorAt(mask, az, minEl)) }, root);
  for (let a = 0; a < 360; a += 30) {
    const [x, y] = G.skyXY(a, 0, SKY_R);
    svg('line', { class: 'sm-ring', x1: 0, y1: 0, x2: x.toFixed(1), y2: y.toFixed(1) }, root);
  }
  for (const [cls, points] of [['sm-card', CARDINALS], ['sm-card sm-quarter', QUARTERS]]) {
    for (const [label, az] of points) {
      const [x, y] = G.skyXY(az, 0, SKY_R + OUTSIDE);
      svg('text', { class: cls, x: x.toFixed(1), y: y.toFixed(1) }, root, label);
    }
  }
  for (const e of [30, 60]) svg('text', { class: 'sm-elab', x: 2, y: (-(SKY_R * (90 - e)) / 90 - 1.5).toFixed(1) }, root, `${e}°`);
}

/** A label beside a point on the rim, pushed inwards. */
function rimText(g, cls, az, text, dy = 0) {
  const [x, y] = G.skyXY(az, 0, SKY_R);
  svg('text', { class: cls, x: (x + (x > 0 ? -4 : 4)).toFixed(1), y: (y + (y > 0 ? -4 : 7) + dy).toFixed(1),
    'text-anchor': x > 0 ? 'end' : 'start' }, g, text);
}

export function createSky(root, { onPick }) {
  /** items: [{row, pass, path, here}], the chosen last (drawn on top); mask: the horizon mask or null. */
  function render(items, now, chosen, mask, minEl) {
    root.replaceChildren();
    frame(root, mask, minEl);
    for (const { row, pass, path, here } of items) {
      const isChosen = row.norad === chosen, up = pass.aos <= now;
      const g = svg('g', { class: `sm-pass k-${R.kindOf(row.sat)}${up ? ' up' : ''}${isChosen ? ' chosen' : ''}` }, root);
      g.addEventListener('pointerdown', () => onPick(row.norad));
      if (path && path.length) {
        svg('path', { class: 'sm-arc', d: `M${path.map(([, az, el]) => G.skyXY(az, el, SKY_R).map((v) => v.toFixed(1)).join(' ')).join('L')}` }, g);
        if (isChosen) {
          for (const [k, az, el] of path) {
            if (k % 60 >= 10 || k < pass.aos + 20 || k > pass.los - 20) continue;
            const [x, y] = G.skyXY(az, el, SKY_R);
            svg('circle', { class: 'sm-minute', cx: x.toFixed(1), cy: y.toFixed(1), r: 1 }, g);
          }
        }
      }
      const [ax, ay] = G.skyXY(pass.aos_az, 0, SKY_R);
      svg('circle', { class: 'sm-aos', cx: ax.toFixed(1), cy: ay.toFixed(1), r: 2.4 }, g);
      if (isChosen) {
        rimText(g, 'sm-tag', pass.aos_az, t('satellites.map.aos_at', { time: hhmm(pass.aos) }));
        rimText(g, 'sm-tag', pass.los_az, t('satellites.map.los_at', { time: hhmm(pass.los) }));
      }
      if (here && here[4] > 0) {
        const [x, y] = G.skyXY(here[3], here[4], SKY_R);
        const k = (isChosen ? 13 : 10) / BOX;
        svg('path', { class: 'sm-bird', d: BIRD, transform: `translate(${x.toFixed(1)} ${y.toFixed(1)}) scale(${k.toFixed(4)}) translate(${-BOX / 2} ${-BOX / 2})` }, g);
        svg('text', { class: 'sm-name', x: (x + 8).toFixed(1), y: (y + 2.5).toFixed(1) }, g, `${row.name} ${Math.round(here[4])}°`);
      } else if (!up) {
        rimText(g, 'sm-tag', pass.aos_az, `${row.name} ${t('satellites.map.t_minus', { t: mmss(pass.aos - now) })}`, isChosen ? 8 : 0);
      }
    }
  }
  return { render };
}
