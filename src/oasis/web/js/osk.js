// The on-screen keyboard (decided 2026-10-09): the kiosk's, and a page opened
// from it, have no keyboard. A sheet slides up from the bottom when a text field
// takes focus, over the page, never resizing it (the OS's squeekboard would
// shrink the kiosk to half its height); the station's look. Its keys never take
// the focus (pointerdown is prevented), so the field keeps its caret; a key types
// at the caret and fires `input`, so the page reacts as to a real key. OK sends
// Enter (keydown) and submits the field's form; the hide key closes it.
// A password shows no key's character on screen beyond the field itself.

import { t } from '/js/texts.js';
import { LAYERS, back, insert, isCommand, shifted, takes } from '/js/osk-model.js';

const LABEL = { '{shift}': '⇧', '{back}': '⌫', '{123}': '123', '{abc}': 'abc', '{sym}': '#+=' };
const WORD = { '{space}': 'osk.space', '{ok}': 'osk.ok' };
const ARIA = { '{shift}': 'osk.shift', '{back}': 'osk.backspace', '{hide}': 'osk.hide', '{123}': 'osk.numbers',
  '{abc}': 'osk.letters', '{sym}': 'osk.symbols', '{space}': 'osk.space', '{ok}': 'osk.ok' };
const HIDE = '<svg viewBox="0 0 16 16" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"'
  + ' aria-hidden="true"><rect x="1.5" y="2" width="13" height="8" rx="1"/><path d="M4 5h1M7 5h2M11 5h1M5 7.5h6M6 12.5l2 2 2-2"/></svg>';
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');

const st = { el: null, field: null, layer: 'abc', shift: false };

function keyHtml(key) {
  const cmd = isCommand(key);
  const cls = cmd ? `osk-key osk-${key.slice(1, -1)}` : 'osk-key';
  const text = key === '{hide}' ? HIDE : esc(cmd ? (WORD[key] ? t(WORD[key]) : LABEL[key]) : shifted(key, st.shift));
  const aria = ARIA[key] ? ` aria-label="${esc(t(ARIA[key]))}"` : '';
  const on = key === '{shift}' && st.shift ? ' aria-pressed="true"' : '';
  return `<button type="button" class="${cls}" data-key="${esc(key)}"${aria}${on} tabindex="-1">${text}</button>`;
}

function draw() {
  st.el.innerHTML = LAYERS[st.layer].map((row) => `<div class="osk-row">${row.map(keyHtml).join('')}</div>`).join('');
}

function apply(result) {
  const f = st.field;
  f.value = result.value;
  try { f.setSelectionRange(result.caret, result.caret); } catch (_) { /* number fields have no selection */ }
  f.dispatchEvent(new Event('input', { bubbles: true }));
}

function press(key) {
  const f = st.field;
  if (!f) return;
  const start = f.selectionStart ?? f.value.length;
  const end = f.selectionEnd ?? f.value.length;
  if (!isCommand(key)) {
    apply(insert(f.value, start, end, shifted(key, st.shift), f.maxLength ?? -1));
    if (st.shift) { st.shift = false; draw(); }          // one letter, as a phone's shift
    return;
  }
  if (key === '{space}') apply(insert(f.value, start, end, ' ', f.maxLength ?? -1));
  else if (key === '{back}') apply(back(f.value, start, end));
  else if (key === '{shift}') { st.shift = !st.shift; draw(); }
  else if (key === '{123}') { st.layer = 'num'; draw(); }
  else if (key === '{abc}') { st.layer = 'abc'; draw(); }
  else if (key === '{sym}') { st.layer = 'sym'; draw(); }
  else if (key === '{ok}') {
    const ev = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true });
    if (f.dispatchEvent(ev) && f.form) f.form.requestSubmit();
    hide(true);
  } else if (key === '{hide}') hide(true);
}

function show(field) {
  st.field = field;
  field.setAttribute('inputmode', 'none');               // the OS's keyboard stays down: ours is up
  st.el.hidden = false;
  document.body.classList.add('osk-open');
  draw();
  // The field above the sheet: scrolled into the part of the page still seen.
  requestAnimationFrame(() => field.scrollIntoView({ block: 'center', behavior: 'smooth' }));
}

function hide(blur) {
  if (!st.el) return;
  st.el.hidden = true;
  document.body.classList.remove('osk-open');
  if (blur && st.field) st.field.blur();
  st.field = null;
  st.shift = false;
}

/** Turn the keyboard on for this page (the kiosk; a page opened from it). */
export function enable() {
  if (st.el) return;
  document.head.append(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: '/css/osk.css' }));
  st.el = document.createElement('div');
  st.el.className = 'osk';
  st.el.hidden = true;
  st.el.setAttribute('role', 'group');
  st.el.setAttribute('aria-label', t('osk.aria'));
  document.body.append(st.el);
  // The keys never take the focus: the field keeps its caret.
  st.el.addEventListener('pointerdown', (ev) => {
    ev.preventDefault();
    const b = ev.target.closest('[data-key]');
    if (b) press(b.dataset.key);
  });
  // A field shows it when it takes the focus, and on a tap (a finger is how the
  // kiosk is used; focus events skip a window that does not have the focus).
  document.addEventListener('focusin', (ev) => { if (takes(ev.target)) show(ev.target); });
  document.addEventListener('pointerup', (ev) => { if (takes(ev.target) && st.field !== ev.target) show(ev.target); });
  if (takes(document.activeElement)) show(document.activeElement);
  // A field taken off the page (a form closed) fires no focusout: the keyboard goes with it.
  new MutationObserver(() => { if (st.field && !st.field.isConnected) hide(false); })
    .observe(document.body, { childList: true, subtree: true });
  document.addEventListener('focusout', (ev) => {
    if (ev.target !== st.field) return;
    // Focus moving to another field shows it there; anywhere else hides.
    setTimeout(() => { if (!takes(document.activeElement)) hide(false); }, 0);
  });
}
