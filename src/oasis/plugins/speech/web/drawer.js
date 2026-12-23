// SOUND's drawer: ON / OFF, the hour bell, which kinds this screen says, and
// the quiet hours (with "speak until they end" while they hold). Everything
// here is this browser's own choice (prefs.js); the quiet hours are Setup's.
// On the kiosk, which cannot reach Setup, TEST says the greeting (Setup's TEST).

import { t } from '/js/texts.js';
import { placement } from './place.js';
import { quietAt, quietEnds } from './quiet.js';

const BELL = { off: 'speech.bell.off', chime: 'speech.bell.chime', voice: 'speech.bell.voice' };
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
const hh = (h) => `${String(h).padStart(2, '0')}:00`;
let open = null;                       // { el, pill, opts }

function html({ prefs, quiet, speakers, state, kiosk, inline }) {
  const on = prefs.on;
  const test = kiosk ? `<button type="button" class="sbtn ok" data-act="test" title="${esc(t('speech.setup.test_tip'))}"${
    on && ['on', 'wait'].includes(state()) ? '' : ' disabled'}>${esc(t('speech.setup.test'))}</button>` : '';
  const kinds = speakers.filter((s) => s.kind !== 'bell');
  const quietNow = quietAt(new Date().getHours(), quiet.quiet_from, quiet.quiet_to);
  const over = prefs.quiet_until > Date.now();
  return `<div class="sound-row">${on
    ? `<button type="button" class="sbtn cancel" data-act="off">${esc(t('speech.drawer.turn_off'))}</button>`
    : `<button type="button" class="sbtn ok" data-act="on">${esc(t('speech.drawer.turn_on'))}</button>`}${test}</div>`
    + (state() === 'wait' ? `<p class="sound-note warn">${esc(t('speech.drawer.wait'))}</p>` : '')
    + (state() === 'none' ? `<p class="sound-note">${esc(t('speech.drawer.none'))}</p>` : '')
    + (speakers.some((s) => s.kind === 'bell')
      ? `<label class="sound-row"><span>${esc(t('speech.drawer.bell'))}</span><select data-act="bell">${
        Object.entries(BELL).map(([v, k]) => `<option value="${v}"${prefs.bell === v ? ' selected' : ''}>${esc(t(k))}</option>`).join('')
      }</select></label>` : '')
    + (kinds.length && !inline ? `<div class="sound-head">${esc(t('speech.drawer.speaks'))}</div>` : '')
    + kinds.map((s) => `<label class="sound-row"><input type="checkbox" data-kind="${esc(s.kind)}"${
      prefs.muted.includes(s.kind) ? '' : ' checked'}> <span>${esc(t(`${s.plugin}.speak.${s.kind}${kiosk && s.kiosk_text ? '.kiosk' : ''}`))}</span></label>`).join('')
    + `<label class="sound-row"><input type="checkbox" data-act="jenny"${prefs.jenny ? ' checked' : ''}> <span>${
      esc(t(kiosk ? 'speech.drawer.jenny.kiosk' : 'speech.drawer.jenny'))}</span></label>`
    // Inline (the kiosk's SOUND card): the quiet hours are Setup's to show.
    + (inline ? '' : `<p class="sound-note">${esc(t('speech.drawer.quiet', { from: hh(quiet.quiet_from), to: hh(quiet.quiet_to) }))}</p>`)
    + (!inline && quietNow ? `<div class="sound-row"><button type="button" class="sbtn ok" data-act="override" aria-pressed="${over}">${
      esc(t('speech.drawer.override', { to: hh(quiet.quiet_to) }))}</button></div>` : '');
}

function wire(el, opts) {
  const { prefs, quiet, save } = opts;
  el.addEventListener('click', (ev) => {
    ev.stopPropagation();
    const act = ev.target.closest('[data-act]')?.dataset.act;
    if (act === 'test') { opts.test(); return; }
    if (act === 'on' || act === 'off') prefs.on = act === 'on';
    else if (act === 'override') prefs.quiet_until = prefs.quiet_until > Date.now() ? 0 : quietEnds(new Date(), quiet.quiet_to);
    else return;
    save();
  });
  el.addEventListener('change', (ev) => {
    const box = ev.target;
    if (box.dataset.act === 'bell') prefs.bell = box.value;
    else if (box.dataset.act === 'jenny') prefs.jenny = box.checked;
    else if (box.dataset.kind) {
      prefs.muted = prefs.muted.filter((k) => k !== box.dataset.kind);
      if (!box.checked) prefs.muted.push(box.dataset.kind);
    }
    save();
  });
}

let shown = null;                      // { el, opts }: drawn into a host a page gave (the kiosk's SOUND card)

/** The controls drawn into host, kept current until the host leaves the page. */
export function inline(host, opts) {
  const el = document.createElement('div');
  el.className = 'sound-inline';
  host.append(el);
  shown = { el, opts: { ...opts, inline: true } };
  el.innerHTML = html(shown.opts);
  wire(el, shown.opts);
}

export function refresh() {
  if (open) open.el.innerHTML = html(open.opts);
  if (shown && shown.el.isConnected) shown.el.innerHTML = html(shown.opts);
  else shown = null;
}

function onKey(ev) {
  if (ev.key === 'Escape') close();
}

function close() {
  if (!open) return;
  open.el.remove();
  open = null;
  document.removeEventListener('click', close);
  document.removeEventListener('keydown', onKey);
}

function place(el, r) {
  const p = placement(r, el.offsetWidth, el.offsetHeight, window.innerWidth, window.innerHeight);
  el.style.left = `${p.left}px`;
  el.style.top = `${p.top}px`;
  el.style.maxHeight = `${p.maxHeight}px`;
}

export function toggle(pill, opts) {
  if (open) { close(); return; }
  const el = document.createElement('div');
  el.className = 'sound-drawer';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-label', t('speech.drawer.aria'));
  document.body.append(el);
  open = { el, pill, opts };
  refresh();
  place(el, pill.getBoundingClientRect());
  wire(el, opts);
  document.addEventListener('click', close);
  document.addEventListener('keydown', onKey);
}
