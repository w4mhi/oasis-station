// same.matches(), for the browser: an alert is the station's when one of its
// areas is watched. An empty watch list watches everything; a whole-state code
// reaches every county in it.

export function watched(alert, watch) {
  if (!watch.length) return true;
  const codes = new Set(watch.map((w) => w.code));
  const states = new Set([...codes].map((c) => c.slice(0, 2)));
  return (alert.areas || []).some((x) => codes.has(x.code) || (x.code.endsWith('000') && states.has(x.code.slice(0, 2))));
}
