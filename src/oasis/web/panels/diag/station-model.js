// DIAG's STATION view, pure: the words and lamps for what /api/diag/station
// sends (VERIFY's tree and grants, STORAGE's rows, the disk on safety's scale).

const UNITS = ['B', 'KB', 'MB', 'GB', 'TB'];

/** Bytes as "3.1 GB": one decimal under 100 of a unit (never ".0"), none past it. */
export function size(n) {
  let v = Number(n) || 0;
  let i = 0;
  while (v >= 1024 && i < UNITS.length - 1) { v /= 1024; i += 1; }
  return `${i === 0 || v >= 100 ? Math.round(v) : v.toFixed(1).replace(/\.0$/, '')} ${UNITS[i]}`;
}

/** The bar's TREE cell: {key, n, cls}; the worst finding is the word. */
export function treeWord(verify) {
  if (!verify) return { key: 'diag.never', cls: 'none' };
  const { tree } = verify;
  if (!tree.available) return { key: 'diag.tree.no_manifest', cls: 'none' };
  const c = tree.counts;
  if (c.missing) return { key: 'diag.tree.n_missing', n: c.missing, cls: 'down' };
  if (c.altered) return { key: 'diag.tree.n_altered', n: c.altered, cls: 'warn' };
  if (c.extra) return { key: 'diag.tree.n_extra', n: c.extra, cls: 'none' };
  return { key: 'diag.tree.as_released', cls: 'up' };
}

/** The bar's GRANTS cell. */
export function grantsWord(verify) {
  if (!verify) return { key: 'diag.never', cls: 'none' };
  const g = verify.grants;
  if (!g.available) return { key: 'diag.grants.unknown', cls: 'none' };
  if (g.missing_n) return { key: 'diag.grants.n_missing', n: g.missing_n, cls: 'down' };
  const older = g.older.length + (g.code_n || 0);          // the worker's code copy is a root-owned copy too
  if (older) return { key: 'diag.grants.n_older', n: older, cls: 'warn' };
  return { key: 'diag.grants.as_written', cls: 'up' };
}

/** The tree's four counts: [{key, n, cls}]. */
export function treeTally(tree) {
  const c = tree.counts;
  return [{ key: 'diag.tally.as_released', n: Math.max(0, tree.files - c.missing - c.altered), cls: 'up' },
    { key: 'diag.tally.missing', n: c.missing, cls: 'down' }, { key: 'diag.tally.altered', n: c.altered, cls: 'warn' },
    { key: 'diag.tally.extra', n: c.extra, cls: 'none' }];
}

export function grantsTally(g) {
  return [{ key: 'diag.tally.units', n: g.units, cls: 'up' }, { key: 'diag.tally.helpers', n: g.helpers, cls: 'up' },
    { key: 'diag.tally.not_granted', n: g.missing_n, cls: 'down' },
    { key: 'diag.tally.older', n: g.older.length + (g.code_n || 0), cls: 'warn' }];
}

/** The tree's findings, the worst first: [{path, mtime, kind, cls}]. */
export function treeFound(tree) {
  return [...tree.missing.map((f) => ({ ...f, kind: 'missing', cls: 'down' })),
    ...tree.altered.map((f) => ({ ...f, kind: 'altered', cls: 'warn' })),
    ...tree.extra.map((f) => ({ ...f, kind: 'extra', cls: 'none' }))];
}

export const LAMPS = 30;

/** The disk as lamps on safety's scale: [{on, zone, mark}]; zone g / a / r by
 *  where safety warns and stops, mark the lamp either limit falls in. */
export function diskLamps(pct, limits = {}, n = LAMPS) {
  const at = (p) => (p == null ? -1 : Math.min(n - 1, Math.floor((p / 100) * n)));
  const warn = at(limits.warn);
  const stop = at(limits.stop);
  const lit = pct == null ? 0 : Math.max(pct > 0 ? 1 : 0, Math.round((pct / 100) * n));
  return Array.from({ length: n }, (_, i) => ({
    on: i < lit, zone: stop >= 0 && i >= stop ? 'r' : warn >= 0 && i >= warn ? 'a' : 'g',
    mark: i === stop ? 'stop' : i === warn ? 'warn' : null }));
}

/** The disk's colour class: safety's own limits decide. */
export function diskClass(pct, limits = {}) {
  if (pct == null) return 'none';
  if (limits.stop != null && pct >= limits.stop) return 'down';
  return limits.warn != null && pct >= limits.warn ? 'warn' : 'up';
}

/** A storage row's colour: a budgeted one warns from 80 % of its budget. */
export const rowClass = (r) => (r.id === 'rest' ? 'none' : r.budget ? (r.size >= 0.8 * r.budget ? 'warn' : 'up') : 'plain');
