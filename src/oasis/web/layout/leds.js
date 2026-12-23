// The tiles' signs of life: the icon by each name blinks white once when the
// tile's own data arrives (2026-10-17, the maintainer: it was a lit dot), and the
// ten-segment meters. One blink, never a loop: an endless animation holds a Pi's
// compositor at 60 fps (old oasis measured); a still icon on a live link is a
// tile that stopped hearing.

export const SEGMENTS = 10;
export const PEAK_MS = 60000;

// The tile's icon blinks (restarted: a reflow between removing and adding the class;
// getBoundingClientRect, since an SVG has no offsetWidth and the blink played once).
export function blip(tile) {
  const ico = tile && tile.querySelector('.tile-top .ico');
  if (!ico) return;
  ico.classList.remove('blip');
  ico.getBoundingClientRect();
  ico.classList.add('blip');
}

// How many segments a level (0..1, or null: none) lights.
export const lit = (level) => (level == null ? 0 : Math.max(0, Math.min(SEGMENTS, Math.round(level * SEGMENTS))));

// The segments' classes: lit in tone ('g', 'b'), or by band ('g' then 'a' from
// warnAt, 'r' from hotAt: the CPU's load); the peak outlined when above the lit ones.
export function classes(level, { tone = 'g', peak = null, warnAt = null, hotAt = null } = {}) {
  const n = lit(level);
  const p = peak == null ? -1 : lit(peak) - 1;
  return Array.from({ length: SEGMENTS }, (_, i) => {
    if (i < n) return hotAt != null && i >= hotAt ? 'r' : warnAt != null && i >= warnAt ? 'a' : tone;
    return i === p ? 'pk' : '';
  });
}

export function paint(el, level, opts) {
  if (!el) return;
  if (el.childElementCount !== SEGMENTS) el.innerHTML = '<i></i>'.repeat(SEGMENTS);
  classes(level, opts).forEach((c, i) => { el.children[i].className = c; });
}

// The highest level of the last PEAK_MS: the peak hold.
export function peakHold(windowMs = PEAK_MS) {
  const seen = [];
  return (level, now = Date.now()) => {
    if (level != null) seen.push([now, level]);
    while (seen.length && now - seen[0][0] > windowMs) seen.shift();
    return seen.length ? Math.max(...seen.map(([, v]) => v)) : null;
  };
}
