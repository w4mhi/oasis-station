// SCAN's pure parts: ACTIVITY's list (receiver/activity.py) as the memories' SCAN tab shows it.

/** SCAN's two parts: the lines, on air first then the latest heard (a kept line never
 *  goes, heard or not); SET ASIDE under them: the ignored, the faint, the steady. */
export function order(list) {
  const rows = (list || []).filter((r) => r && Number.isFinite(r.hz));
  const when = (r) => (Number.isFinite(r.ago_s) ? r.ago_s : Infinity);
  const by = (a, b) => (b.on_air - a.on_air) || (when(a) - when(b));
  const line = (r) => !r.ignored && (r.kept || (!r.steady && !r.faint));
  return { lines: rows.filter(line).sort(by), aside: rows.filter((r) => !line(r)).sort(by) };
}

/** The choices after a press: the ring (kept, at most max), × (ignored, remembering the ring),
 *  ▲ (back, ringed again if it was and there is room). null when the ring is refused. */
export function choose(scan, hz, what, max = 15) {
  const kept = (scan.kept || []).filter((h) => h !== hz), ignored = (scan.ignored || []).filter((i) => i.hz !== hz);
  const wasKept = (scan.kept || []).includes(hz), was = (scan.ignored || []).find((i) => i.hz === hz);
  if (what === 'keep') { if (kept.length >= max) return null; kept.push(hz); }
  if (what === 'ignore') ignored.push({ hz, ringed: wasKept });
  if (what === 'back' && was && was.ringed && kept.length < max) kept.push(hz);
  return { kept: kept.sort((a, b) => a - b), ignored };
}

/** Since it was last heard: [key, n] for the language file (NOW under 3 s; not heard since the start). */
export function ago(s) {
  if (s == null) return ['receiver.heard.unheard', 0];
  if (!Number.isFinite(s) || s < 3) return ['receiver.heard.now', 0];
  if (s < 60) return ['receiver.heard.ago_s', Math.round(s)];
  if (s < 3600) return ['receiver.heard.ago_min', Math.round(s / 60)];
  return ['receiver.heard.ago_h', Math.round(s / 3600)];
}

/** The strength a row shows: now while on air, else its peak. */
export const level = (r) => (r.on_air ? r.last_db : r.peak_db);
