// Control mode's keys (spec 4.2): GPS's card gives way to LAYOUT | SCREEN; the
// NETWORK/CPU/HEALTH stack to SOUND when speech draws there. The cards keep running beneath.
import { t } from '/js/texts.js';
import { getJson, sendJson } from '/layout/api.js';
import { open as openArea } from './area.js';
import { createControl } from './control.js';

const svg = (body) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
export const GLYPHS = {
  opener: svg('<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>'),
  layout: svg('<rect x="3" y="3" width="7.5" height="7.5" rx="1"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1"/>'),
  screen: svg('<rect x="2" y="3" width="20" height="13" rx="1.5"/><path d="M12 16v4M7.5 20.5h9"/>'),
};
const slot = (id) => document.querySelector(`[data-card="${id}"]`);
let control;
let keys;
let sound;
let screen = { present: false, open: false };

function paintScreen() {
  const b = keys.querySelector('[data-act="screen"]');
  b.disabled = !screen.present && !screen.open;
  b.classList.toggle('on', screen.open);
  b.querySelector('span').textContent = t(screen.open ? 'kiosk.control.close' : 'kiosk.control.screen');
}

async function readScreen() {
  try { screen = await getJson('/api/kiosk/screen'); } catch (_) { screen = { present: false, open: false }; }
  paintScreen();
}

function show(on) {
  document.getElementById('k-opener')?.classList.toggle('on', on);
  const time = slot('time');
  const stack = slot('network');
  if (!on) {
    keys.remove();
    sound.remove();
    sound.querySelector('.sound-inline')?.remove();
    time?.classList.remove('k-ctl-on');
    stack?.classList.remove('k-ctl-on');
    return;
  }
  time?.classList.add('k-ctl-on');
  time?.append(keys);
  paintScreen();
  readScreen();
  const detail = { host: sound, taken: false };
  document.dispatchEvent(new CustomEvent('oasis:sound-host', { detail }));
  if (detail.taken && stack && !stack.hidden) {
    stack.classList.add('k-ctl-on');
    stack.append(sound);
  }
}

async function act(name) {
  if (name === 'layout') {
    control.close(Date.now());
    import('../views/layout/view.js').then((v) => openArea(v)).catch(() => {});
  } else if (name === 'screen') {
    try { screen = { ...screen, ...await sendJson('POST', '/api/kiosk/screen', { open: !screen.open }) }; } catch (_) { /* refused: as it was */ }
    paintScreen();
  }
}

/** The opener's and the keys' handlers; returns the mode for the page's 1 s tick. */
export function install() {
  control = createControl(show);
  keys = Object.assign(document.createElement('div'), { className: 'card k-mini k-ctl k-ctl-keys' });
  keys.innerHTML = `<button type="button" class="k-ctl-key" data-act="layout">${GLYPHS.layout}<span></span></button>`
    + `<button type="button" class="k-ctl-key" data-act="screen">${GLYPHS.screen}<span></span></button>`;
  keys.querySelector('[data-act="layout"] span').textContent = t('kiosk.layout.open');
  sound = Object.assign(document.createElement('div'), { className: 'card k-mini k-ctl k-ctl-sound' });
  sound.innerHTML = '<div class="top"><span class="n"></span></div>';
  sound.querySelector('.n').textContent = t('kiosk.control.sound');
  document.addEventListener('click', (ev) => {
    if (ev.target.closest('#k-opener')) { control.toggle(Date.now()); return; }
    const key = ev.target.closest('.k-ctl-key');
    if (key && !key.disabled) act(key.dataset.act);
  });
  // Any touch inside the mode keeps it open (the SOUND card's own clicks stop at speech).
  document.addEventListener('pointerdown', (ev) => { if (ev.target.closest('.k-ctl, #k-opener')) control.touch(Date.now()); }, true);
  return control;
}
