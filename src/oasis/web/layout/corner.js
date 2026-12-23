// The masthead's corner (decided with the maintainer, 2026-10-12): the last
// column of the tiles as they are drawn, every row of it (the dashboard: DATA
// over Web SSH; the kiosk's grid: NETWORK over Winlink RF). Measured, never
// assumed. An announcement may take it for as long as it lasts (the speech
// plugin: Jenny). Any other page offers a place by marking one element
// data-voice-place, covered whole. Either way the words are written over the
// picture, along its foot: one look on every page.
// On the masthead it is never given while it would hide a fault: one of its
// tiles in red, or System Health in amber or red. An amber DATA is a standing
// fact, not news. The voice speaks all the same.

const st = { box: null, words: null };
const is = (el, state) => el.classList.contains(state);

/** Whether the corner may be taken, from the tiles it would hide and System Health:
 *  never over System Health itself, a red tile, or while Health warns. Pure. */
export function mayTake(hidden, health) {
  return hidden.length > 0 && !hidden.includes(health) && !hidden.some((el) => is(el, 'down'))
    && (!health || (!is(health, 'warn') && !is(health, 'down')));
}

/** Which of the boxes ({left, right, top, bottom}; null for a tile not drawn) are the last column: the indexes. Pure. */
export function lastColumn(boxes) {
  const shown = boxes.map((b, i) => [b, i]).filter(([b]) => b && b.right > b.left);
  const edge = Math.max(...shown.map(([b]) => b.right));
  return shown.filter(([b]) => edge - b.right < 2).map(([, i]) => i);
}

// The tiles of the last column, and the corner's place over them, in the tiles' own box.
function measure(tiles) {
  const all = [...tiles.querySelectorAll(':scope > .tile')];
  const boxes = all.map((el) => (el.offsetParent === null ? null : el.getBoundingClientRect()));
  const mine = lastColumn(boxes);
  if (!mine.length) return { hidden: [], place: null };
  const base = tiles.getBoundingClientRect();
  const left = Math.min(...mine.map((i) => boxes[i].left)), top = Math.min(...mine.map((i) => boxes[i].top));
  return { hidden: mine.map((i) => all[i]),
    place: { left: left - base.left, top: top - base.top, width: Math.max(...mine.map((i) => boxes[i].right)) - left,
      height: Math.max(...mine.map((i) => boxes[i].bottom)) - top } };
}

/** The announcement's words, over the picture. */
export function say(text) {
  if (st.words) st.words.textContent = text;
}

/** Give the corner back. */
export function release() {
  const box = st.box;
  st.box = null;
  st.words = null;
  if (!box) return;
  box.classList.remove('on');
  setTimeout(() => box.remove(), 400);                  // after its fade
}

/** Put node in the corner with its words. False when the corner is not to be had: nothing is shown. */
export function take(node, text) {
  release();
  const tiles = document.getElementById('tiles');
  const marked = tiles ? null : document.querySelector('[data-voice-place]');
  if (!tiles && !marked) return false;
  st.box = document.createElement('div');
  st.box.className = 'corner';
  st.box.append(node);
  if (tiles) {
    const { hidden, place } = measure(tiles);
    if (!mayTake(hidden, document.getElementById('warn-card'))) { st.box = null; return false; }
    Object.entries(place).forEach(([k, v]) => { st.box.style[k] = `${v}px`; });
    tiles.append(st.box);
  } else {
    st.box.classList.add('corner-whole');
    marked.append(st.box);
  }
  st.words = document.createElement('div');
  st.words.className = 'corner-words';
  st.box.append(st.words);
  const box = st.box;
  requestAnimationFrame(() => box.classList.add('on'));
  say(text);
  return true;
}
