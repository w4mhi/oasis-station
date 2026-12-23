// Station access in the browser (server/access.py): the station PIN's dialog,
// REQUEST ACCESS for a device that may not transmit yet, and a fetch that, when
// the station answers access.needs_pin or access.needs_device, asks and tries
// the same request once more. Installed once by the layout, so no
// panel's own fetch needs to know; a refused request is never sent twice
// without the operator's PIN in between.

import { wrapFetch } from '/js/access-model.js';
import { t } from '/js/texts.js';

const WRITE = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
let asking = null;                  // one dialog at a time: every refused request waits on it
const WAIT_POLL_MS = 3000;          // while a device's request waits, and only then

/** {pin_set, master, here} for this browser, or null when the station does not answer. */
export async function status(get = fetch) {
  try {
    const r = await get('/api/access', { cache: 'no-store' });
    return r.ok ? await r.json() : null;
  } catch (_) {
    return null;
  }
}

/** {ok, error}: the station's own words when it refuses. */
export async function unlock(pin, post = fetch) {
  try {
    const r = await post('/api/access/unlock', { method: 'POST', headers: WRITE, body: JSON.stringify({ pin }) });
    const d = await r.json().catch(() => ({}));
    return { ok: r.ok && d.ok !== false, error: d.error || `HTTP ${r.status}` };
  } catch (_) {
    return { ok: false, error: t('access.pin.ask') };
  }
}

// Every THIS DEVICE cell repaints after a dialog or LOCK (js/access-cell.js).
const changed = () => globalThis.dispatchEvent?.(new Event('oasis-access'));

export async function lock(post = fetch) {
  try { await post('/api/access/lock', { method: 'POST', headers: WRITE }); } catch (_) { /* locked or gone: the same */ }
  changed();
}

const KEYS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', 'clear', '0', 'delete'];
const WORDS = { clear: 'access.pin.clear', delete: 'access.pin.delete' };
const MAX_DIGITS = 12;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

// B (the maintainer, 2026-10-22): its own keypad, for the station's touch screen
// (no field, so the on-screen keyboard stays down), and a keyboard's digits too.
function dialog(resolve) {
  let pin = '';
  const wrap = el('div', 'pin-dlg');
  const form = el('form', 'pin-box con-card');
  const head = el('div', 'con-card-h');
  head.append(el('b', null, t('access.pin.label')));
  const dots = el('div', 'pin-dots');
  dots.setAttribute('role', 'status');
  dots.setAttribute('aria-label', t('access.pin.label'));
  const pad = el('div', 'pin-pad');
  const err = el('p', 'pin-err');
  const row = el('div', 'pin-row');
  const ok = el('button', 'sbtn ok', t('access.pin.ok'));
  ok.type = 'submit';
  const cancel = el('button', 'sbtn cancel', t('access.pin.cancel'));
  cancel.type = 'button';
  row.append(ok, cancel);
  const paint = () => {
    dots.replaceChildren(...Array.from({ length: Math.max(6, pin.length) }, (_, i) => el('i', i < pin.length ? '' : 'e')));
  };
  const press = (key) => {
    if (key === 'clear') pin = '';
    else if (key === 'delete') pin = pin.slice(0, -1);
    else if (pin.length < MAX_DIGITS) pin += key;
    err.textContent = '';
    paint();
  };
  KEYS.forEach((key) => {
    const b = el('button', WORDS[key] ? 'pin-key pin-word' : 'pin-key', WORDS[key] ? t(WORDS[key]) : key);
    b.type = 'button';
    b.addEventListener('click', () => press(key));
    pad.append(b);
  });
  form.append(head, el('p', null, t('access.pin.ask')), dots, pad, err, row);
  wrap.append(form);
  const onKey = (ev) => {
    if (/^[0-9]$/.test(ev.key)) press(ev.key);
    else if (ev.key === 'Backspace') press('delete');
    else if (ev.key === 'Escape') done(false);
    else if (ev.key === 'Enter') form.requestSubmit();
    else return;
    ev.preventDefault();
  };
  const done = (opened) => { document.removeEventListener('keydown', onKey, true); wrap.remove(); resolve(opened); };
  cancel.addEventListener('click', () => done(false));
  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    if (!pin || ok.disabled) return;
    ok.disabled = true;
    const r = await unlock(pin);
    ok.disabled = false;
    if (r.ok) { done(true); return; }
    err.textContent = r.error;
    pin = '';
    paint();
  });
  document.addEventListener('keydown', onKey, true);
  document.body.append(wrap);
  paint();
  ok.focus();
}

/** The PIN dialog: true once the station opened a master session for this browser. */
export function askPin() {
  if (!asking) asking = new Promise((resolve) => dialog(resolve)).finally(() => { asking = null; changed(); });
  return asking;
}

// REQUEST ACCESS: the device names itself and shows the code the station gave
// it; the master approves it in Setup › DEVICES, checking the same code there.
function requestDialog(resolve, mine) {
  let timer = null;
  const wrap = el('div', 'pin-dlg');
  const form = el('form', 'pin-box con-card');
  const head = el('div', 'con-card-h');
  head.append(el('b', null, t('access.device.title')));
  const say = el('p', null, t('access.device.why'));
  const name = el('input', 'dev-name');
  Object.assign(name, { type: 'text', autocomplete: 'off', maxLength: 40, required: true });
  name.setAttribute('aria-label', t('access.device.name'));
  name.placeholder = t('access.device.name');
  const code = el('div', 'dev-code');
  code.hidden = true;
  const err = el('p', 'pin-err');
  const row = el('div', 'pin-row');
  const ok = el('button', 'sbtn ok', t('access.device.ask'));
  ok.type = 'submit';
  const cancel = el('button', 'sbtn cancel', t('access.pin.cancel'));
  cancel.type = 'button';
  row.append(ok, cancel);
  form.append(head, say, name, code, err, row);
  wrap.append(form);
  const done = (given) => { clearInterval(timer); wrap.remove(); resolve(given); };
  const waiting = (digits) => {
    name.hidden = true;
    ok.hidden = true;
    code.hidden = false;
    code.textContent = digits;
    say.textContent = t('access.device.show');
    err.textContent = '';
    clearInterval(timer);
    timer = setInterval(async () => {
      const s = await status();
      if (s && s.device) { done(true); return; }
      if (s && s.request && s.request.state === 'refused') {
        clearInterval(timer);
        say.textContent = t('access.device.refused');
        code.hidden = true;
      }
    }, WAIT_POLL_MS);
  };
  cancel.addEventListener('click', () => done(false));
  form.addEventListener('submit', async (ev) => {
    ev.preventDefault();
    ok.disabled = true;
    try {
      const r = await fetch('/api/access/request', { method: 'POST', headers: WRITE, body: JSON.stringify({ name: name.value }) });
      const d = await r.json().catch(() => ({}));
      if (d.approved) { done(true); return; }
      if (r.ok && d.code) waiting(d.code); else err.textContent = d.error || `HTTP ${r.status}`;
    } finally {
      ok.disabled = false;
    }
  });
  document.body.append(wrap);
  if (mine && mine.state === 'pending') waiting(mine.code); else name.focus();
}

/** REQUEST ACCESS: true once the station approved this device. */
export function askDevice() {
  if (!asking) {
    asking = status().then((s) => (s && s.device ? true : new Promise((resolve) => requestDialog(resolve, s && s.request))))
      .finally(() => { asking = null; changed(); });
  }
  return asking;
}

/** Wrap the page's fetch once: a request refused for the PIN or for an approved
 *  device asks for it, then goes again. */
export function install(win = window) {
  wrapFetch(win, (code) => (code === 'access.needs_pin' ? askPin() : askDevice()));
}
