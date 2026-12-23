// The station the voice is announcing now (the speech plugin's oasis:speaking,
// its subject the station's topic), for its card to wear while it is said.

const PREFIX = 'traffic.';
const fns = [];
let key = null;

/** The row key in an oasis:speaking detail, or null. Pure. */
export function keyOf(detail) {
  const s = detail && detail.subject;
  return typeof s === 'string' && s.startsWith(PREFIX) ? s.slice(PREFIX.length) : null;
}

if (globalThis.document && document.addEventListener) {
  document.addEventListener('oasis:speaking', (ev) => { key = keyOf(ev.detail); fns.forEach((fn) => fn(key)); });
}

export const spoken = () => key;
/** fn(key or null) when the announced station changes. */
export const onSpoken = (fn) => { fns.push(fn); };

/** Mark, among root's [data-key] elements, the one being announced. */
export function mark(root) {
  root.querySelectorAll('[data-key]').forEach((el) => el.classList.toggle('speaking', key !== null && el.dataset.key === key));
}
