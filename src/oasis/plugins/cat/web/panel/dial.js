// RADIO's drawing: lamps and the slide-rule dial (SIGINT's, the band plan along its
// foot, the memories marked). Colours are the station's tokens, read at draw time.
import * as M from './model.js';

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// A row of lamps into el: on lit, pk the peak (outlined), mk the amber mark.
export function lamps(el, n, on, zone = () => 'b', pk = -1, mk = -1) {
  if (!el) return;
  if (el.children.length !== n) el.replaceChildren(...Array.from({ length: n }, () => document.createElement('i')));
  for (let i = 0; i < n; i++) el.children[i].className = `${i < on ? 'on ' : ''}${zone(i)}${i === pk ? ' pk' : ''}${i === mk ? ' mk' : ''}`;
}

function fit(cv) {
  const r = cv.getBoundingClientRect(), w = Math.max(1, Math.round(r.width)), h = Math.max(1, Math.round(r.height));
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  return [w, h];
}

// The plan's strip: its labels as big as the bar's, each use in the plan's own colour;
// a band that is not amateur radio dark green (listen only).
function stripFont() {
  const label = document.querySelector('#radio-panel .con-cell-l');
  return label ? parseFloat(getComputedStyle(label).fontSize) || 11 : 11;
}
function onColour(hex) {
  const m = /^#([0-9a-f]{6})$/i.exec(hex || '');
  if (!m) return css('--text');
  const n = parseInt(m[1], 16), lum = (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255;
  return lum > 0.5 ? css('--bg') : css('--text');
}

/** The dial: TAPE_HZ of scale under a fixed pointer; off, an empty tape (no CAT, no answer). */
export function tape(cv, tunedHz, plan, marks, off = false) {
  if (!cv) return;
  const [W, H] = fit(cv), g = cv.getContext('2d');
  g.clearRect(0, 0, W, H);
  g.fillStyle = css('--bg'); g.fillRect(0, 0, W, H);
  if (off || !Number.isFinite(tunedHz) || tunedHz <= 0) return;
  const lo = tunedHz - M.TAPE_HZ / 2, x = (hz) => ((hz - lo) / M.TAPE_HZ) * W;
  const fs = stripFont(), sh = Math.round(fs + 5), foot = H - sh;
  const BP = window.OasisBandPlan;
  const strip = plan && BP ? BP.strip(plan, lo, lo + M.TAPE_HZ) : null;
  g.font = `${fs}px ${css('--mono')}`; g.textAlign = 'center'; g.textBaseline = 'middle';
  if ('letterSpacing' in g) g.letterSpacing = `${(fs * 0.14).toFixed(1)}px`;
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
