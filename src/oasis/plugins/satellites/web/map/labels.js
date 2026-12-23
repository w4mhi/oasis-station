// Where each satellite's name goes, pure, in screen pixels: round its bird,
// above first, then below, beside, the corners; the first place that hits no
// name already placed and no other bird. The most important names are placed
// first (the caller's order); a name keeps last second's place while it still
// fits, so names do not hop as the birds move. Nothing fits: above, overlapping.

const GAP = 3;
export const CHAR_W = 0.62;            // a monospace character's width, in font sizes

/** The candidate places for a name of width w round a bird of size s:
 *  [name, x of the text's anchor, y of its baseline, text-anchor]. */
export function candidates(s, w, fs) {
  const r = s / 2 + GAP;
  const mid = fs * 0.35;
  return [
    ['above', 0, -r, 'middle'],
    ['below', 0, r + fs * 0.8, 'middle'],
    ['right', r, mid, 'start'],
    ['left', -r, mid, 'end'],
    ['above-right', r * 0.7, -r * 0.7, 'start'],
    ['above-left', -r * 0.7, -r * 0.7, 'end'],
    ['below-right', r * 0.7, r * 0.7 + fs * 0.8, 'start'],
    ['below-left', -r * 0.7, r * 0.7 + fs * 0.8, 'end'],
  ];
}

function box(x, y, anchor, w, fs) {
  const left = anchor === 'middle' ? x - w / 2 : anchor === 'end' ? x - w : x;
  return { l: left, r: left + w, t: y - fs * 0.8, b: y + fs * 0.2 };
}

const hits = (a, b) => a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b;

/** items: [{id, x, y, size, text}] in placing order (px); birds: [{x, y, size}]
 *  every bird on the map; previous: {id: place name} from last time.
 *  Returns {id: {place, x, y, anchor}}. */
export function placeLabels(items, birds, fs, previous = {}) {
  const placed = [];
  const out = {};
  const obstacles = birds.map((b) => ({ l: b.x - b.size / 2, r: b.x + b.size / 2, t: b.y - b.size / 2, b: b.y + b.size / 2, x: b.x, y: b.y }));
  for (const it of items) {
    const w = it.text.length * fs * CHAR_W;
    const all = candidates(it.size, w, fs);
    const order = previous[it.id] ? [all.find((c) => c[0] === previous[it.id]), ...all].filter(Boolean) : all;
    let pick = null;
    for (const [name, dx, dy, anchor] of order) {
      const bx = box(it.x + dx, it.y + dy, anchor, w, fs);
      const blocked = placed.some((p) => hits(p, bx))
        || obstacles.some((o) => !(o.x === it.x && o.y === it.y) && hits(o, bx));
      if (!blocked) { pick = { place: name, x: it.x + dx, y: it.y + dy, anchor, bx }; break; }
    }
    if (!pick) {
      const [name, dx, dy, anchor] = all[0];
      pick = { place: name, x: it.x + dx, y: it.y + dy, anchor, bx: box(it.x + dx, it.y + dy, anchor, w, fs) };
    }
    placed.push(pick.bx);
    out[it.id] = { place: pick.place, x: pick.x, y: pick.y, anchor: pick.anchor };
  }
  return out;
}
