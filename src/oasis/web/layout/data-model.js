// The DATA card's rules, pure (layout/data.js draws them).

/** A dataset the station refreshes: ok, or warn (old, held back, missing, failing). */
export function grade(r) {
  return r.state === 'fresh' && !r.error ? 'ok' : 'warn';
}

/** The card's state: absent with no dataset at all; warn when any the station
 *  refreshes is not ok; up otherwise. The operator's and the shipped ones
 *  never colour it. */
export function cardState(rows) {
  if (!rows.length) return 'absent';
  return rows.some((r) => r.kind === 'auto' && grade(r) === 'warn') ? 'warn' : 'up';
}

/** The tile's face: {name} of the first dataset the station refreshes that is
 *  not ok, else {n} of how many it keeps up to date. */
export function face(rows) {
  const bad = rows.find((r) => r.kind === 'auto' && grade(r) === 'warn');
  return bad ? { name: bad.name, n: null } : { name: null, n: rows.filter((r) => r.kind === 'auto').length };
}

/** The ones the station refreshes first, then the rest, each group in the server's order. */
export function groups(rows) {
  return { auto: rows.filter((r) => r.kind === 'auto'), rest: rows.filter((r) => r.kind !== 'auto') };
}
