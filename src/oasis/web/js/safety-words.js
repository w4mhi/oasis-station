// Which words oasis-safety's reasons and modes are said with: pure, shared by
// the guardian strip (guardian.js) and the System Health tile's face
// (layout/health-model.js), on the dashboard and the kiosk alike.

export const REASON = { temp_c: 'safety.reason.temp_c', cpu_pct: 'safety.reason.cpu_pct', mem_pct: 'safety.reason.mem_pct',
  disk_pct: 'safety.reason.disk_pct', under_voltage: 'safety.reason.under_voltage', battery: 'safety.reason.battery',
  battery_floor: 'safety.reason.battery_floor' };
// The battery's countdown ends in a poweroff, not a stop (decided 2026-10-19).
export const POWEROFF = new Set(['battery', 'battery_floor']);
export const armedKey = (reason) => (POWEROFF.has(reason) ? 'safety.armed_poweroff' : 'safety.armed');
export const trippedKey = (reason, hard) => (POWEROFF.has(reason) ? 'safety.tripped_poweroff'
  : hard ? 'safety.tripped_hard' : 'safety.tripped');
