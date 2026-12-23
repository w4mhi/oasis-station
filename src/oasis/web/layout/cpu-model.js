// The CPU tile's last line, pure: the first reading out of its normal range, in
// the maintainer's order (2026-10-08): CPU, then TEMP, RAM, POWER; an earlier
// one hides the later. OK when none is; null before any reading.

const LIMITS = [
  ['cpu', (s) => s.cpu_pct, 70, 90],
  ['temp', (s) => s.cpu_temp_c, 65, 80],
  ['ram', (s) => s.ram && s.ram.pct, 70, 90],
];

/** {what: 'cpu'|'temp'|'ram'|'power'|null, level: 'ok'|'warn'|'crit'} or null.
 *  power: the power line's level ('ok', 'warn', 'crit' or '' unknown). */
export function cpuFlag(s, power) {
  for (const [what, read, warn, hot] of LIMITS) {
    const v = read(s || {});
    if (v != null && v >= hot) return { what, level: 'crit' };
    if (v != null && v >= warn) return { what, level: 'warn' };
  }
  if (power === 'warn' || power === 'crit') return { what: 'power', level: power };
  return power === 'ok' ? { what: null, level: 'ok' } : null;
}

// The tile's face, for every screen that shows it (the dashboard's CPU tile,
// layout/status.js; the kiosk's card 2): each value's level, the tile's state
// (its worst value), the load per core for the LEDs, the last line's flag.
export const level = (v, warn, hot) => (v == null ? '' : v >= hot ? 'hot' : v >= warn ? 'warn' : 'ok');

/** The power line's level from system.throttle: 'ok', 'warn', 'crit' or '' unknown. */
export function powerLevel(th) {
  if (!th) return '';
  if (th.now_any) return th.now.under_voltage ? 'crit' : 'warn';
  return th.ever_any ? 'warn' : 'ok';
}

const WHAT = { cpu: 'layout.cpu.what.cpu', temp: 'layout.cpu.what.temp', ram: 'layout.cpu.what.ram', power: 'layout.cpu.what.power' };

/** {state, cpu, temp, ram: {v, level}, load: avg1 per core | null, loadavg, flag: {key, what} | null}. */
export function cpuFace(s) {
  s = s || {};
  const cpu = { v: s.cpu_pct ?? null, level: level(s.cpu_pct, 70, 90) };
  const temp = { v: s.cpu_temp_c ?? null, level: level(s.cpu_temp_c, 65, 80) };
  const ram = { v: s.ram?.pct ?? null, level: level(s.ram?.pct, 70, 90) };
  const worst = Math.max(...[cpu, temp, ram].map((x) => ({ hot: 2, warn: 1 }[x.level] || 0)));
  const cores = (s.cpu_cores || []).length || 1;
  const f = cpuFlag(s, powerLevel(s.throttle));
  const flag = !f ? null : !f.what ? { key: 'layout.cpu.power.ok_short', what: null, level: 'ok' }
    : { key: f.level === 'crit' ? 'layout.cpu.flag.hot' : 'layout.cpu.flag.warn', what: WHAT[f.what], level: f.level };
  return { state: ['up', 'warn', 'down'][worst], cpu, temp, ram,
    load: s.load ? s.load.avg1 / cores : null, loadavg: s.load ? s.load.avg1.toFixed(2) : '', flag };
}
