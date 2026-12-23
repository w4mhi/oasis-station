// The GPS card's RTC line: the clock the kernel set the time from at boot,
// read by core (/api/status, common/sysinfo.rtc). Core, not the gps plugin:
// the line shows whether or not a GPS is installed. Amber for every fault:
// the station keeps time while it runs; an RTC fault bites at the next cold
// boot with no network and no GPS.

import { t } from '/js/texts.js';

const LOW_CELL_V = 2.5;
const IN_STEP_S = 2;
const $ = (id) => document.getElementById(id);

function line(r) {
  if (!r) return ['', t('layout.gps.rtc.none')];
  if (r.battery_v === 0) return ['warn', t('layout.gps.rtc.no_cell')];
  if (r.battery_v != null && r.battery_v < LOW_CELL_V) return ['warn', t('layout.gps.rtc.low_cell', { volts: r.battery_v.toFixed(2) })];
  const parts = r.battery_v != null ? [t('layout.gps.rtc.volts', { volts: r.battery_v.toFixed(2) })] : [];
  let level = 'ok';
  if (r.offset_s == null) { level = ''; } else if (Math.abs(r.offset_s) > IN_STEP_S) {
    level = 'warn';
    parts.push(t('layout.gps.rtc.off_by', { s: r.offset_s }));
  } else { parts.push(t('layout.gps.rtc.in_step')); }
  if (r.charging) parts.push(t('layout.gps.rtc.charging'));
  return [level, parts.join(' \u00b7 ')];
}

export function start() {
  document.addEventListener('oasis:status', (e) => {
    const [level, words] = line((e.detail.system || {}).rtc);
    ['ok', 'warn', 'crit'].forEach((c) => $('gps-rtc').classList.toggle(c, c === level));
    $('gps-rtc-val').textContent = words;
  });
}
