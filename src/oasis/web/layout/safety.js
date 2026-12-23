// The safety service on the masthead (decided 2026-09-30): what oasis-safety
// is doing, from its retained safety.status on oasis-state's events. Nothing
// is polled; while a countdown runs, the seconds are counted down here, once
// a second, from the value oasis-safety sent.
//
//   armed     the hazard, its reading, the seconds left, and CANCEL
//   cooldown  cancelled: it warns again in 10 s while the hazard is there
//   tripped   every service stopped; only a human starts them again (START)
//   warnings  disk filling, undervoltage: said, never a stop
//
// The slot is the System Health card's text: a clean report says the station is
// operational; before any report it keeps its placeholder (no report is no claim).
// The card wears it: green clean, amber a warning or a countdown, red a stop, none
// before the first report.
//
// The battery (safety.battery, battery-model.js), only while a battery feature is
// installed: its lamps and volts on the marker, LOW and CRITICAL in the big word
// and the colour, and a drawer with the rest. With none, the tile is as it was.

import { subscribe } from '/js/events.js';
import { armedKey, reading } from '/js/guardian.js';
import { t } from '/js/texts.js';
import { sendJson } from './api.js';
import * as battery from './battery.js';
import { health } from './health-model.js';
import { blip } from './leds.js';
import { cardState } from './state.js';

const st = { slot: null, placeholder: '', data: null, left: null, timer: null };

function paint() {
  const slot = st.slot;
  slot.replaceChildren();
  slot.className = 'masthead-warnings';
  // The face (what it says, its colour, its marker): health-model.js, the kiosk's too.
  const h = health(st.data, battery.face(), st.left);
  if (h.tone) slot.classList.add({ armed: 'sf-armed', tripped: 'sf-tripped', warn: 'sf-warn' }[h.tone]);
  h.says.forEach((w) => {
    const span = document.createElement('span');
    span.className = 'sf-msg';
    span.textContent = t(w.key, { what: reading(w.reason, w.value), n: w.n });
    slot.append(span);
  });
  if (h.cancel) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'sbtn cancel sf-cancel';
    b.textContent = t('safety.cancel');
    b.addEventListener('click', async () => {
      b.disabled = true;
      try { await sendJson('POST', '/api/safety/cancel', {}); } catch (_) { b.disabled = false; }
    });
    slot.append(b);
  }
  if (!slot.childElementCount) slot.textContent = st.placeholder;
  const mark = document.getElementById('health-mark');
  if (h.mark) battery.paintMark(mark, h.mark);
  else mark.textContent = '—';
  const line = document.querySelector('#warn-card .tile-face .tile-line');
  if (line) line.textContent = t(h.line);
  const card = slot.closest('.card');
  if (card) cardState(card, h.state);
  battery.sync(st.data, st.left);
}


function countdown() {
  clearInterval(st.timer);
  st.timer = null;
  st.left = null;
  const d = st.data || {};
  if (d.mode !== 'armed' || d.seconds_left == null) return;
  const end = Date.now() + d.seconds_left * 1000;
  st.left = d.seconds_left;
  st.timer = setInterval(() => {
    st.left = Math.max(0, Math.round((end - Date.now()) / 1000));
    // Only the words: rebuilding the pill every second would rebuild CANCEL
    // under the operator's finger, and lose the click.
    const msg = st.slot.querySelector('.sf-msg');
    if (msg) msg.textContent = t(armedKey(d.reason), { what: reading(d.reason, d.value), n: st.left });
    if (d.reason === 'battery') battery.tick(st.data, st.left);
    if (!st.left) { clearInterval(st.timer); st.timer = null; }
  }, 1000);
}

export function start() {
  st.slot = document.getElementById('masthead-warnings');
  if (!st.slot) return;
  st.placeholder = st.slot.textContent;
  subscribe('safety.status', (env) => {
    st.data = env.data || {};
    countdown();
    paint();
    blip(document.getElementById('warn-card'));
  });
  battery.start(paint);
}
