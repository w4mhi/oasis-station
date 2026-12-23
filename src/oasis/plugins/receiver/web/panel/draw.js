// The console's drawing: lamps, the slide-rule dial, MONITOR's MAIN, the trace
// and the waterfall. Colours are the station's tokens, read at draw time.
import * as M from './model.js';

// The tokens, read once a second at most: getComputedStyle after the frame's DOM writes
// recalculates the page's style on the spot (a Pi 400 drawing SIGINT, 2026-10-19).
const tokens = new Map();
let tokensAt = 0;
const css = (name) => {
  const now = Date.now();
  if (now - tokensAt > 1000) { tokens.clear(); tokensAt = now; }
  if (!tokens.has(name)) tokens.set(name, getComputedStyle(document.documentElement).getPropertyValue(name).trim());
  return tokens.get(name);
};

// A lamp's class, written only when it changes: rewriting the same class 2,300 times a second
// changed 13 of them and kept the page's style busy.
const setClass = (el, cls) => { if (el.className !== cls) el.className = cls; };

// A row of lamps into el: on lit, pk the peak (outlined), mk the amber mark.
export function lamps(el, n, on, zone = () => 'b', pk = -1, mk = -1) {
  if (!el) return;
  if (el.children.length !== n) el.replaceChildren(...Array.from({ length: n }, () => document.createElement('i')));
  for (let i = 0; i < n; i++) setClass(el.children[i], `${i < on ? 'on ' : ''}${zone(i)}${i === pk ? ' pk' : ''}${i === mk ? ' mk' : ''}`);
}

// The audio lamps: 20 columns of 10, built once.
export function eq(el, levels, peaks) {
  if (!el) return;
  if (el.children.length !== M.EQ_BANDS) {
    el.replaceChildren(...Array.from({ length: M.EQ_BANDS }, () => {
      const c = document.createElement('span');
      c.append(...Array.from({ length: M.EQ_LAMPS }, () => document.createElement('i')));
      return c;
    }));
  }
  for (let b = 0; b < M.EQ_BANDS; b++) {
    const n = Math.round(levels[b] * M.EQ_LAMPS), pk = Math.round(peaks[b] * M.EQ_LAMPS);
    const col = el.children[b];
    for (let i = 0; i < M.EQ_LAMPS; i++) setClass(col.children[i], `${i < n ? 'on ' : ''}${M.eqZone(i)}${i === pk - 1 ? ' pk' : ''}`);
  }
}

// An element's size, kept by a ResizeObserver: read per frame it forced a layout per frame.
const sizes = new WeakMap();
const watcher = typeof ResizeObserver === 'function'
  ? new ResizeObserver((all) => { for (const e of all) sizes.set(e.target, [e.contentRect.width, e.contentRect.height]); })
  : null;
export function size(el) {
  if (!sizes.has(el)) {
    const r = el.getBoundingClientRect();
    sizes.set(el, [r.width, r.height]);
    if (watcher) watcher.observe(el);
  }
  return sizes.get(el);
}

function fit(cv) {
  const [rw, rh] = size(cv), w = Math.max(1, Math.round(rw)), h = Math.max(1, Math.round(rh));
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  return [w, h];
}

// The slide-rule dial: TAPE_HZ of scale under a fixed pointer, the band plan along its foot,
// the shown list's memories marked.
// The band plan's strip under the scale: its labels as big as the bar's labels (RADIO,
// DEVICE), each use in the plan's own colour (BAND PLAN's, band-plan.js KINDS); a band
// that is not amateur radio (aviation, marine, broadcast...) dark green: listen only.
function stripFont(cv) {
  const label = document.querySelector('#sigint-panel .con-cell-l');
  return label ? parseFloat(getComputedStyle(label).fontSize) || 11 : 11;
}
function onColour(hex) {                       // dark words on a light colour (ATV's yellow), light on a dark one
  const m = /^#([0-9a-f]{6})$/i.exec(hex || '');
  if (!m) return css('--text');
  const n = parseInt(m[1], 16), lum = (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255;
  return lum > 0.5 ? css('--bg') : css('--text');
}

// off: an empty tape (no receiver running), as RADIO's.
export function tape(cv, tunedHz, plan, marks, off = false) {
  if (!cv) return;
  const [W, H] = fit(cv), g = cv.getContext('2d'), lo = tunedHz - M.TAPE_HZ / 2, x = (hz) => ((hz - lo) / M.TAPE_HZ) * W;
  g.clearRect(0, 0, W, H);
  g.fillStyle = css('--bg'); g.fillRect(0, 0, W, H);
  if (off) return;
  const fs = stripFont(cv), sh = Math.round(fs + 5), foot = H - sh;
  const BP = window.OasisBandPlan;
  const strip = plan && BP ? BP.strip(plan, lo, lo + M.TAPE_HZ) : null;
  g.font = `${fs}px ${css('--mono')}`; g.textAlign = 'center'; g.textBaseline = 'middle';
  if ('letterSpacing' in g) g.letterSpacing = `${(fs * 0.14).toFixed(1)}px`;
  // Amateur bands by their uses; every other band whole, in dark green.
  const bands = strip ? strip.bands : [];
  const parts = strip ? [...bands.filter((b) => !b.amateur).map((b) => ({ ...b, listen: true })),
    ...bands.filter((b) => b.amateur && !strip.uses.some((u) => u.band === b.id)).map((b) => ({ ...b, colour: BP.KINDS.none.color })),
    ...strip.uses.map((u) => ({ ...u, colour: (BP.KINDS[u.kind] || BP.KINDS.mixed).color }))] : [];
  for (const u of parts) {
    const a = Math.max(0, x(u.lo)), b = Math.min(W, x(u.hi));
    if (b - a < 1) continue;
    if (u.listen) { g.fillStyle = css('--green'); g.globalAlpha = 0.3; } else g.fillStyle = u.colour;
    g.fillRect(a, foot, b - a, sh); g.globalAlpha = 1;
    g.fillStyle = css('--bg'); g.fillRect(a, foot, 2, sh);
    const label = String(u.label || '').toUpperCase();
    if (label && g.measureText(label).width + 8 < b - a) {
      g.fillStyle = u.listen ? css('--text') : onColour(u.colour);
      g.fillText(label, (a + b) / 2, foot + sh / 2 + 0.5);
    }
  }
  if ('letterSpacing' in g) g.letterSpacing = '0px';
  g.textAlign = 'left'; g.textBaseline = 'alphabetic'; g.font = `10px ${css('--mono')}`;
  for (let hz = Math.ceil(lo / 5e3) * 5e3; hz <= lo + M.TAPE_HZ; hz += 5e3) {
    const xx = Math.round(x(hz)) + 0.5, major = hz % 100e3 === 0, mid = hz % 25e3 === 0;
    g.strokeStyle = css(major ? '--text' : '--text-dim'); g.beginPath();
    g.moveTo(xx, major ? 2 : mid ? 11 : 16); g.lineTo(xx, foot - 3); g.stroke();
    if (major) { g.fillStyle = css('--text-dim'); g.fillText(M.mhz(hz, 1), xx + 3, 10); }
  }
  g.fillStyle = css('--blue');
  for (const hz of marks) if (hz >= lo && hz <= lo + M.TAPE_HZ && Math.abs(hz - tunedHz) > 500) g.fillRect(x(hz) - 2, foot - 8, 4, 6);
  g.strokeStyle = css('--amber'); g.lineWidth = 2; g.beginPath(); g.moveTo(W / 2, 0); g.lineTo(W / 2, foot); g.stroke(); g.lineWidth = 1;
}

// MONITOR's MAIN: the dial a column a second, on SIGNAL's lamps (dB over the noise, its
// colours); a lamp under the gate (the squelch, never under the noise's 3 dB) dimmed, so
// what is lit is what opened the audio; the squelch a blue line, a dim mark where the dial moved.
const ZONES = { b: '--blue', g: '--green', a: '--amber' };
export const HIST_GUTTER = 22;
const drawn = new WeakMap();              // canvas -> what it last showed (history's key)            // MAIN's dB scale at the right, beside NOW (panel.css .cs-hscale follows it)

export function history(cv, hist, squelchDb, gateDb, qsys, nowSec) {
  if (!cv) return;
  const [CW, H] = fit(cv);
  // Redrawn only when what it shows moved: the second, the newest column's lamps, the squelch, a QSY.
  const last = hist.length ? hist[hist.length - 1] : null;
  const key = `${CW}x${H}|${nowSec}|${hist.length}|${last ? M.overLamps(last.db) : ''}|${squelchDb}|${gateDb}|${qsys.length}`;
  if (drawn.get(cv) === key) return;
  drawn.set(cv, key);
  const g = cv.getContext('2d'), W = CW - HIST_GUTTER, cw = W / M.HIST_COLUMNS;
  g.fillStyle = css('--panel'); g.fillRect(0, 0, CW, H);
  const lampH = Math.max(2, Math.floor((H - 4) / M.SIG_LAMPS));          // whole pixels: every gap the same
  const colour = Object.fromEntries(Object.entries(ZONES).map(([k, v]) => [k, css(v)]));
  g.font = `10px ${css('--mono')}`; g.fillStyle = css('--text-dim'); g.textAlign = 'left'; g.textBaseline = 'middle';
  for (const db of M.SIG_SCALE) {
    const y = Math.max(6, Math.min(H - 6, H - 2 - (db / M.DB_PER_LAMP) * lampH));
    g.fillText(String(db), W + 5, y);
  }
  g.textBaseline = 'alphabetic';
  for (const c of hist) {
    const x = W - (nowSec - c.sec + 1) * cw, lit = M.overLamps(c.db);
    if (x < 0) continue;
    for (let i = 0; i < lit; i++) {
      g.globalAlpha = (i + 1) * M.DB_PER_LAMP <= gateDb ? 0.3 : 1;
      g.fillStyle = colour[M.overZone(i)];
      g.fillRect(x + 0.5, H - 2 - (i + 1) * lampH, Math.max(1, cw - 1), lampH - 1);
    }
  }
  g.globalAlpha = 1;
  if (squelchDb > 0) {
    const y = H - 2 - M.overLamps(squelchDb) * lampH;
    g.strokeStyle = css('--blue'); g.setLineDash([4, 4]); g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); g.setLineDash([]);
  }
  g.font = `10px ${css('--mono')}`;
  g.strokeStyle = css('--text-dim'); g.fillStyle = css('--text-dim');
  let roomTo = W;                                 // the newest move keeps its label (off the dB scale); an older one only where it fits
  for (const q of [...qsys].reverse()) {
    const x = W - (nowSec - q.sec) * cw;
    if (x < 0) break;
    g.beginPath(); g.moveTo(x, 0); g.lineTo(x, H); g.stroke();
    const label = M.mhz(q.hz), w = g.measureText(label).width + 6;
    if (x + 3 + w <= roomTo) { g.fillText(label, x + 3, 10); roomTo = x; }
  }
}

// The trace: the frame over the scope's range as a line, filled, or bars (RADIO's three);
// the passband amber round the dial. With the noise known (`level`: {noise, sqlDb}, the
// bins' units) its rules are dB over the noise, labelled at the left as SIGNAL reads,
// and the squelch is MONITOR's dashed blue line.
export function trace(cv, bins, range, tunedX, bwFrac, style = 'fill', level = null) {
  if (!cv) return;
  const [W, H] = fit(cv), g = cv.getContext('2d'), n = bins.length, [lo, hi] = range;
  g.fillStyle = css('--bg'); g.fillRect(0, 0, W, H);
  g.strokeStyle = css('--border'); g.lineWidth = 1;
  const y = (v) => H - Math.max(0, Math.min(1, (v - lo) / (hi - lo))) * (H - 4);
  const ticks = level && Number.isFinite(level.noise) ? M.scopeTicks(level.noise, lo, hi) : null;
  if (ticks) for (const d of ticks) { const ty = Math.round(y(level.noise + d)) + 0.5; g.beginPath(); g.moveTo(0, ty); g.lineTo(W, ty); g.stroke(); }
  else for (let k = 1; k < 4; k++) { g.beginPath(); g.moveTo(0, (H * k) / 4); g.lineTo(W, (H * k) / 4); g.stroke(); }
  const at = (x) => y(bins[Math.min(n - 1, Math.round((x / W) * (n - 1)))]);
  if (style === 'bars') {
    const bx = W / n;
    g.fillStyle = css('--green');
    for (let i = 0; i < n; i++) { const top = y(bins[i]); g.fillRect(i * bx, top, Math.max(1, bx - 1), H - top); }
  } else {
    g.beginPath(); g.moveTo(0, at(0));
    for (let x = 1; x < W; x++) g.lineTo(x, at(x));
    if (style === 'fill') {
      g.lineTo(W, H); g.lineTo(0, H); g.closePath();
      g.fillStyle = css('--accent'); g.globalAlpha = 0.28; g.fill(); g.globalAlpha = 1;      // RADIO's brightness
    }
    g.strokeStyle = css('--accent'); g.lineWidth = Math.max(1, W / 1200); g.stroke(); g.lineWidth = 1;
  }
  if (tunedX != null) {
    const tx = tunedX * W, bw = bwFrac * W;
    g.fillStyle = css('--amber'); g.globalAlpha = 0.12; g.fillRect(tx - bw / 2, 0, bw, H); g.globalAlpha = 1;
    g.strokeStyle = css('--amber'); g.beginPath(); g.moveTo(tx, 0); g.lineTo(tx, H); g.stroke();
  }
  if (!ticks) return;
  if (level.sqlDb > 0) {
    const sy = Math.round(y(level.noise + level.sqlDb)) + 0.5;
    g.strokeStyle = css('--blue'); g.setLineDash([4, 4]); g.beginPath(); g.moveTo(0, sy); g.lineTo(W, sy); g.stroke(); g.setLineDash([]);
  }
  // The labels over the trace on a dark pill (the waterfall axis's way): no gutter, so
  // the trace keeps the waterfall's and the dial's frequencies.
  g.font = `10px ${css('--mono')}`; g.textBaseline = 'middle';
  for (const d of ticks) {
    const ty = Math.max(7, Math.min(H - 7, y(level.noise + d))), label = String(d), tw = g.measureText(label).width;
    g.globalAlpha = 0.72; g.fillStyle = css('--bg'); g.fillRect(2, ty - 6, tw + 6, 12);
    g.globalAlpha = 1; g.fillStyle = css('--text-dim'); g.fillText(label, 5, ty);
  }
  g.textBaseline = 'alphabetic';
}

// The waterfall: a row a frame, scrolled down by copying onto itself; the dial's column white.
let row = null;
export function fall(cv, bins, range, tunedX) {
  if (!cv) return;
  const [W] = fit(cv), g = cv.getContext('2d'), n = bins.length, [lo, hi] = range;
  g.drawImage(cv, 0, 1);
  if (!row || row.width !== W) row = g.createImageData(W, 1);
  const tx = tunedX == null ? -1 : Math.round(tunedX * W);
  let p = 0;
  for (let x = 0; x < W; x++) {
    const c = x === tx ? [255, 255, 255] : M.ramp((bins[Math.min(n - 1, Math.round((x / W) * (n - 1)))] - lo) / (hi - lo));
    row.data[p++] = c[0]; row.data[p++] = c[1]; row.data[p++] = c[2]; row.data[p++] = 255;
  }
  g.putImageData(row, 0, 0);
}

// The waterfall's time down its left edge: -Ns at each nice step, a faint dashed rule
// across (to compare when two transmissions came), a stub at each edge, a dark pill
// behind each label (no one colour reads over the whole ramp). RADIO's.
export function fallAxis(cv, fall, msPerLine) {
  if (!cv || !fall || !msPerLine) return;
  cv.style.top = `${fall.offsetTop}px`; cv.style.height = `${fall.offsetHeight}px`;
  const [W, H] = fit(cv), g = cv.getContext('2d'), secPerPx = msPerLine / 1000;
  g.clearRect(0, 0, W, H);
  g.font = `10px ${css('--mono')}`; g.textBaseline = 'top';
  const step = M.niceSeconds(H * secPerPx, H);
  for (let t = step; t / secPerPx <= H - 2; t += step) {
    const y = Math.round(t / secPerPx) + 0.5;
    g.strokeStyle = css('--text'); g.globalAlpha = 0.2; g.setLineDash([3, 5]);
    g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); g.setLineDash([]);
    g.globalAlpha = 0.55; g.beginPath(); g.moveTo(0, y); g.lineTo(7, y); g.moveTo(W - 7, y); g.lineTo(W, y); g.stroke();
    const label = `-${t}s`, tw = g.measureText(label).width;
    g.globalAlpha = 0.72; g.fillStyle = css('--bg'); g.fillRect(9, y + 1, tw + 6, 14);
    g.globalAlpha = 0.85; g.fillStyle = css('--text'); g.fillText(label, 12, y + 2);
  }
  g.globalAlpha = 1;
}
