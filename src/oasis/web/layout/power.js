// A service card's START / STOP: STOP while the operator wants it running,
// START while not or PAUSED; no RESTART. START with nothing to run it from is
// dimmed. The same intent STATION sets: kept across a reboot. STOP takes a
// second press (js/two-press.js): a slip must not stop a service.

import { sendJson } from './api.js';
import { t } from '/js/texts.js';
import { confirmPress, isArmed } from '/js/two-press.js';

export function paintPower(b, svc) {
  if (!b) return;
  b.hidden = !svc || !svc.installed || svc.automatic;
  if (b.hidden || isArmed(b)) return;            // armed: its question stays until answered or timed out
  const stop = svc.running && svc.state !== 'paused';
  b.textContent = t(stop ? 'layout.service.stop' : 'layout.service.start');
  b.classList.toggle('ok', !stop);
  b.classList.toggle('cancel', stop);
  b.disabled = !stop && !svc.feeder && !svc.runs_alone;
  b.dataset.running = stop ? '' : '1';
}

export async function power(b, service, repaint) {
  const start = Boolean(b.dataset.running);
  if (!start && !confirmPress(b, t('layout.service.stop_confirm'), repaint)) return;
  b.disabled = true;
  try {
    await sendJson('POST', '/api/hardware/intent', { service, running: start });
  } catch (_) {
    b.disabled = false;                     // the stream repaints it either way
  }
}
