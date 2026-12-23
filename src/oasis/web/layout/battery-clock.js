// The battery clock in System Health's drawer (specs/2026-10-29-battery-clock-spec.md):
// how long this battery has been on and when it started, read only. It is set in
// Setup, the Victron's section, with the station PIN (the maintainer, 2026-10-29).

import { t } from '/js/texts.js';
import * as bm from './battery-model.js';

const pad = (n) => String(n).padStart(2, '0');

/** "2026-10-28 10:15", the browser's local time. */
export const started = (since) => {
  const d = new Date(since * 1000);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

/** The two rows, or '' before the clock has started. */
export function rows(v, esc) {
  const on = bm.onBattery(v.since);
  if (!on) return '';
  const row = (label, value) => `<div class="card-status"><span class="pwr-lbl">${esc(t(label))}</span>`
    + `<span class="pwr-val">${esc(value)}</span></div>`;
  return row('layout.battery.on_lbl', t(on.key, on.vars)) + row('layout.battery.started_lbl', started(v.since));
}
