// SETUP's lock (station access, 2026-10-22): with a station PIN, Setup shows a
// locked card until this browser holds a master session; LOCK in the bar ends
// it. With no PIN yet, only the station's own screen gets in, and the card says
// how to set one. The server refuses the writes either way; this is the face.

import * as access from '/js/access.js';
import { closed } from '/js/access-model.js';
import { t } from '/js/texts.js';

const SET_PIN = 'sudo oasis-pin --set';

function paint(el, s) {
  const shut = closed(s);
  el.querySelector('.su-body').hidden = shut;
  const card = el.querySelector('#su-lock');
  card.hidden = !shut;
  el.querySelector('#su-lock-cell').hidden = !(s && s.pin_set && s.master);
  if (!shut) return;
  const box = el.querySelector('#su-state');           // the bar's first cell: SETUP over LOCKED (queue.js paints it once open)
  box.className = 'con-badge con-box';
  box.textContent = t('access.box.locked');
  box.title = '';
  const noPin = !s.pin_set;
  card.querySelector('[data-lock="title"]').textContent = t(noPin ? 'access.no_pin.title' : 'access.locked.title');
  card.querySelector('[data-lock="why"]').textContent = t(noPin ? 'access.no_pin.why' : 'access.locked.why');
  const cmd = card.querySelector('[data-lock="cmd"]');
  cmd.textContent = SET_PIN;
  cmd.hidden = !noPin;
  card.querySelector('[data-lock="open"]').hidden = noPin;
}

/** Read and paint: true when Setup is open to this browser. */
export async function check(el) {
  const s = await access.status();
  paint(el, s);
  return !closed(s);
}

export function wire(el, opened) {
  el.querySelector('[data-lock="open"]').addEventListener('click', async () => {
    if (await access.askPin() && await check(el)) opened();
  });
  el.querySelector('#su-lock-btn').addEventListener('click', async () => {
    await access.lock();
    await check(el);
  });
}
