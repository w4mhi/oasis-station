// The name a SAVE writes under: the file it loaded (or its own name), stamped to the
// second, so a save never overwrites what was loaded (the maintainer, 2026-10-18).
// No colon in it (FAT, exFAT); an earlier stamp is replaced, never stacked.
const STAMP = /-\d{8}-\d{6}$/;

export function stamp(d = new Date()) {
  const z = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}${z(d.getMonth() + 1)}${z(d.getDate())}-${z(d.getHours())}${z(d.getMinutes())}${z(d.getSeconds())}`;
}

/** "plan.csv" -> "plan-20261018-153012.csv"; none loaded -> fallback's. */
export function stampedName(loaded, fallback, ext = 'csv', d = new Date()) {
  const base = String(loaded || '').replace(/\.[^.]*$/, '').replace(STAMP, '') || fallback;
  return `${base}-${stamp(d)}.${ext}`;
}
