// The guardian on every page (P0, the maintainer 2026-10-14: old oasis had it on
// all pages): oasis-safety's countdown before it stops every service, under the
// page's header and across the dashboard, shown only while safety has something
// to say. Red while stopping is under way or done (the hazard, its reading, the
// seconds left and CANCEL; then every service stopped, only a human starts them
// again), as the tile beside it; amber for a warning only (cancelled, warning
// again soon; a standing warning: disk, undervoltage). The maintainer, 2026-10-14. From the retained
// safety.status on oasis-state's events; the seconds are counted here, once a
// second, from the value sent. The dashboard's System Health tile keeps its own.

import { subscribe } from '/js/events.js';
import { t } from '/js/texts.js';
import { armedKey, POWEROFF, REASON, trippedKey } from './safety-words.js';

export { armedKey, REASON, trippedKey };
const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };

/** The hazard and its reading, as the System Health tile says it. */
export function reading(reason, value) {
  if (!reason) return '';
  if (value == null) return t(REASON[reason] || reason);
  const v = reason === 'temp_c' ? t('safety.value.temp', { value: value.toFixed(1) })
    : POWEROFF.has(reason) ? t('safety.value.volts', { value: value.toFixed(2) })
      : t('safety.value.pct', { value: Math.round(value) });
  return `${t(REASON[reason] || reason)} ${v}`;
}

/** What the strip says for a safety.status (left: the seconds counted here):
 *  null when nothing; else {level: warn | down, key, vars, cancel}. Pure, for a test. */
export function describe(d, left = null) {
  if (!d) return null;
  if (d.mode === 'armed') {
    // The battery's floor counts down with no CANCEL: it is never cancelled.
    return { level: 'down', key: armedKey(d.reason), vars: { what: reading(d.reason, d.value), n: left ?? d.seconds_left ?? 0 },
      cancel: !d.hard };
  }
  if (d.mode === 'cooldown') return { level: 'warn', key: 'safety.cooldown', vars: { what: reading(d.reason, d.value) }, cancel: false };
  if (d.mode === 'tripped') {
    return { level: 'down', key: trippedKey(d.reason, d.hard), vars: { what: reading(d.reason, d.value) }, cancel: false };
  }
  const warnings = d.warnings || [];
  if (warnings.length) {
    return { level: 'warn', key: 'safety.strip.warning', vars: { what: warnings.map((w) => t(REASON[w] || w)).join(', ') }, cancel: false };
  }
  return null;
}

/** A strip in el (hidden until there is something to say). */
export function mount(el) {
  if (!el) return;
  el.className = 'guardian';
  el.hidden = true;
  el.setAttribute('role', 'alert');
  const msg = document.createElement('span');
  msg.className = 'guardian-msg';
  const cancel = document.createElement('button');
  cancel.type = 'button';
  cancel.className = 'sbtn cancel';
  cancel.textContent = t('safety.cancel');
  cancel.addEventListener('click', async () => {
    cancel.disabled = true;
    try {
      const r = await fetch('/api/safety/cancel', { method: 'POST', headers: HEADERS, body: '{}' });
      if (!r.ok) cancel.disabled = false;
    } catch (_) { cancel.disabled = false; }
  });
  el.append(msg, cancel);
  let data = null, timer = null, left = null;

  const paint = () => {
    const s = describe(data, left);
    el.hidden = !s;
    if (!s) return;
    el.dataset.level = s.level;
    msg.textContent = t(s.key, s.vars);
    // Kept in the strip, only not shown: its height never changes when CANCEL comes and goes.
    cancel.classList.toggle('guardian-off', !s.cancel);
    cancel.tabIndex = s.cancel ? 0 : -1;
  };

  subscribe('safety.status', (env) => {
    data = env.data || {};
    clearInterval(timer);
    timer = null;
    left = null;
    cancel.disabled = false;
    if (data.mode === 'armed' && data.seconds_left != null) {
      const end = Date.now() + data.seconds_left * 1000;
      left = data.seconds_left;
      // Only the words change each second: CANCEL is never rebuilt under a finger.
      timer = setInterval(() => {
        left = Math.max(0, Math.round((end - Date.now()) / 1000));
        paint();
        if (!left) { clearInterval(timer); timer = null; }
      }, 1000);
    }
    paint();
  });
}
