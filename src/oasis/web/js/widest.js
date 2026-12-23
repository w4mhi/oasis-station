// A button whose word changes (START, STOP, CONFIRM, STOPPING...) keeps one width:
// its longest word's, measured in the station's language and the button's own font,
// so the box never moves when the word does (the maintainer, 2026-10-18: a rule).
import { t } from '/js/texts.js';

/** Fix el's min-width to the widest of these texts, each a key or [key, vars] (call once its texts are loaded). */
export function widest(el, keys) {
  if (!el) return;
  const was = el.textContent;
  el.style.minWidth = '';
  let w = 0;
  for (const key of keys) {
    el.textContent = Array.isArray(key) ? t(key[0], key[1]) : t(key);
    w = Math.max(w, el.getBoundingClientRect().width);
  }
  el.textContent = was;
  if (w > 0) el.style.minWidth = `${Math.ceil(w)}px`;
}

/** As widest() (keys as there), again once the station's fonts have loaded (a width measured before is short). */
export function keepWidest(el, keys) {
  widest(el, keys);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => widest(el, keys));
}
