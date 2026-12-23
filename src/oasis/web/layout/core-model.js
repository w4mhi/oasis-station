// CORE's rows, pure: what a row's state code draws (status.js paints it).
// OFF is a service the operator stopped: dimmed, no colour, never the card's.

export const STATE_CLASS = { ACTIVE: 'up', STOPPED: 'down', SILENT: 'warn', 'NO DATABASE': 'warn', 'POS DB OFF': 'warn' };
export const STATE_TEXT = {
  ACTIVE: 'state.active', STOPPED: 'state.stopped', SILENT: 'state.silent', OFF: 'state.stopped',
  'NOT INSTALLED': 'state.not_installed', 'NO DEVICE': 'state.no_device', 'NO DATABASE': 'state.no_database',
  'POS DB OFF': 'state.pos_db_off',
};
const TITLE = { 'NOT INSTALLED': 'state.not_installed.title', 'NO DATABASE': 'state.no_database.title',
                'POS DB OFF': 'state.pos_db_off.title' };
const QUIET = new Set(['NOT INSTALLED', 'OFF']);

/** {dim, cls, version, title}: the version only while active (else the value says the state);
 *  title a key or null. */
export function coreRow(c) {
  return {
    dim: QUIET.has(c.state),
    cls: STATE_CLASS[c.state] || '',
    version: c.version && c.state === 'ACTIVE' ? `v${c.version}` : null,
    title: TITLE[c.state] || null,
  };
}

/** The first warning of the live rows, as a key, for the line under them; or null. */
export function coreHint(core) {
  const c = Object.values(core).find((r) => STATE_CLASS[r.state] === 'warn' && TITLE[r.state]);
  return c ? TITLE[c.state] : null;
}

/** A service's warning from its CORE row (the row names it): the state code, or null. */
export function serviceWarning(core, service) {
  const c = Object.values(core || {}).find((r) => r.service === service && STATE_CLASS[r.state] === 'warn');
  return c ? c.state : null;
}

/** The face: how many of the live rows (installed, not stopped by the operator) are active. */
export function coreCount(core) {
  const live = Object.values(core).map((c) => c.state).filter((s) => !QUIET.has(s));
  return { n: live.filter((s) => s === 'ACTIVE').length, of: live.length };
}

/** The card: its worst live row; rows not installed or stopped by the operator do not count. */
export function coreCard(core) {
  const live = Object.values(core).map((c) => c.state).filter((s) => !QUIET.has(s));
  if (!live.length) return null;
  if (live.includes('STOPPED')) return 'down';
  return live.every((s) => s === 'ACTIVE') ? 'up' : 'warn';
}
