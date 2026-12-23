// The rail at the board's left (decided with the maintainer, 2026-10-12): one
// button per group of panels and per section of page links, each a glyph over
// its word; a button's list comes out as a drawer over the panel's left edge
// and goes when something in it is picked, on Escape, or on a click elsewhere.
// The lists are always in the page (hidden), so a panel's tag is written
// before its drawer is ever opened.

import { railIcon } from './rail-icons.js';

const st = { open: null, parts: new Map() };       // key -> { btn, box, dot }
const $ = (id) => document.getElementById(id);

function paint() {
  st.parts.forEach(({ btn, box }, key) => {
    btn.setAttribute('aria-expanded', key === st.open ? 'true' : 'false');
    box.hidden = key !== st.open;
  });
  const drawer = $('drawer');
  if (drawer) { drawer.hidden = st.open === null; drawer.dataset.open = st.open || ''; }
}

/** A rail button and its list. kind: "group" or "pages"; into: the id of the
 *  element in the drawer that holds the list. Returns { btn, list }. */
export function part(key, label, kind, into, onPress) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = `rail-btn rail-${kind}`;
  btn.dataset.rail = key;
  const ico = document.createElement('span');
  ico.className = 'rail-glyph';
  ico.innerHTML = railIcon(key);
  const word = document.createElement('span');
  word.className = 'rail-word';
  word.textContent = label;
  const dot = document.createElement('span');
  dot.className = 'rail-mark';
  dot.hidden = true;
  btn.append(ico, word, dot);
  btn.addEventListener('click', () => onPress(key));
  $(kind === 'group' ? 'rail-groups' : 'rail-pages').append(btn);
  const box = document.createElement('div');
  box.className = 'drawer-sec';
  box.hidden = true;
  const head = document.createElement('div');
  head.className = 'drawer-h';
  head.textContent = label;
  const list = document.createElement('div');
  list.className = 'drawer-list';
  box.append(head, list);
  $(into).append(box);
  st.parts.set(key, { btn, box, dot });
  return { btn, list };
}

export const isOpen = (key) => st.open === key;
export function open(key) { st.open = key; paint(); }
export function close() { if (st.open !== null) { st.open = null; paint(); } }
export function toggle(key) { st.open = st.open === key ? null : key; paint(); }

/** Which button is the panel shown's: it wears the accent. */
export function here(key) {
  st.parts.forEach(({ btn }, k) => btn.classList.toggle('here', k === key));
}

/** A group's mark: lit while one of its panels' tags says something (state: "fault", "alert", "up" or "note"), with what they say as its tooltip. */
export function mark(key, state, title) {
  const p = st.parts.get(key);
  if (!p) return;
  p.dot.hidden = !state;
  p.dot.className = `rail-mark${state ? ` ${state}` : ''}`;
  p.btn.title = title || '';
}

// Escape closes the drawer first (before a full panel's CLOSE hears it); a click outside the rail and the drawer too.
document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape' && st.open !== null) { ev.stopPropagation(); close(); }
}, true);
document.addEventListener('click', (ev) => {
  const t = ev.target;
  if (st.open !== null && t && t.closest && !t.closest('#drawer, #rail')) close();
});
