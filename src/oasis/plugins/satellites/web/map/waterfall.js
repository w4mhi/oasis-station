// AUDIO on the bench: a waterfall of what the radio demodulates, 0..3 kHz,
// newest on top, from the daemon's /audiospec (NDJSON, 10 lines a second),
// read only while the bench is shown and the radio listens. The tones of the
// decoder shown are marked: the AFSK pair, SSTV's sync, black and white.
// Colours are the station's tokens, read when it starts.

import { t } from '/js/texts.js';
import * as D from './data.js';
import { h } from './format.js';

const LO_DB = -100;
const HI_DB = -30;
const REDIAL_MS = 1500;
const MARKS = {
  packets: [[1200, 'satellites.bench.mark.mark', '--green'], [2200, 'satellites.bench.mark.space', '--green']],
  sstv: [[1200, 'satellites.bench.mark.sync', '--blue'], [1500, 'satellites.bench.mark.black', '--blue'], [2300, 'satellites.bench.mark.white', '--blue']],
};
const AXIS = [0, 500, 1000, 1500, 2000, 2500, 3000];

function palette() {
  const css = getComputedStyle(document.documentElement);
  const rgb = (name) => {
    const c = document.createElement('canvas').getContext('2d');
    c.fillStyle = css.getPropertyValue(name).trim() || '#000';
    c.fillRect(0, 0, 1, 1);
    return [...c.getImageData(0, 0, 1, 1).data.slice(0, 3)];
  };
  const stops = [rgb('--bg'), rgb('--blue'), rgb('--green'), rgb('--amber')];
  return Array.from({ length: 256 }, (_, i) => {
    const x = (i / 255) * (stops.length - 1);
    const k = Math.min(stops.length - 2, Math.floor(x));
    const f = x - k;
    return stops[k].map((v, j) => Math.round(v + (stops[k + 1][j] - v) * f));
  });
}

export function createWaterfall(el) {
  el.classList.add('sb-wf');
  const canvas = h('canvas');
  const marks = h('div', 'sb-wf-marks');
  const axis = h('div', 'sb-wf-axis');
  AXIS.forEach((hz) => axis.appendChild(h('span', null, hz === 3000 ? t('satellites.bench.hz', { n: hz }) : String(hz))));
  el.append(canvas, marks, axis);
  const ctx = canvas.getContext('2d');
  let colours = null;
  let abort = null;
  let wanted = false;
  let kind = null;

  function fit() {
    const r = canvas.getBoundingClientRect();
    const w = Math.max(1, Math.round(r.width)), hgt = Math.max(1, Math.round(r.height));
    if (canvas.width !== w || canvas.height !== hgt) { canvas.width = w; canvas.height = hgt; }
  }

  function row(bins) {
    fit();
    const W = canvas.width;
    ctx.drawImage(canvas, 0, 1);                      // the older rows move down one
    const line = ctx.createImageData(W, 1);
    for (let x = 0; x < W; x++) {
      const v = bins[Math.min(bins.length - 1, Math.floor((x / W) * bins.length))];
      const c = colours[Math.max(0, Math.min(255, Math.round(((v - LO_DB) / (HI_DB - LO_DB)) * 255)))];
      line.data.set([c[0], c[1], c[2], 255], x * 4);
    }
    ctx.putImageData(line, 0, 0);
  }

  async function read() {
    abort = new AbortController();
    try {
      const r = await fetch(D.audioSpecUrl(), { signal: abort.signal, cache: 'no-store' });
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      let buf = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let nl;
        while ((nl = buf.indexOf('\n')) >= 0) {
          const line = buf.slice(0, nl);
          buf = buf.slice(nl + 1);
          try { row(JSON.parse(line).bins); } catch (_) { /* a torn line */ }
        }
      }
    } catch (_) { /* stopped, or the daemon went */ }
    abort = null;
    if (wanted) setTimeout(() => { if (wanted && !abort) read(); }, REDIAL_MS);
  }

  /** on: the bench shows and the radio listens. */
  function run(on) {
    wanted = on;
    if (on && !abort) {
      colours = colours || palette();
      read();
    } else if (!on && abort) {
      abort.abort();
    }
  }

  /** The decoder shown: its tones marked. */
  function mark(k) {
    if (k === kind) return;
    kind = k;
    marks.replaceChildren(...(MARKS[k] || []).map(([hz, key, colour]) => {
      const m = h('div', 'sb-wf-mk', t(key));
      m.style.left = `${(hz / 3000) * 100}%`;
      m.style.color = `var(${colour})`;
      return m;
    }));
  }

  return { run, mark };
}
