// An ICS-309's log rows, merged: the form's IMPORT CSV and the net log's hand-off share this.
// Pure: imports under node --test.
const CELLS = ['time', 'msg', 'fcs', 'fmn', 'tcs', 'tmn'];
// What the form fills in by itself on a first load (today's dates, the time) says nothing.
const PREFILLED = ['f-df', 'f-dt', 'f-tf'];

// A blank row is a placeholder (the form seeds ten), not an entry.
export const rowHasContent = (r) => CELLS.some((k) => String(r[k] || '').trim() !== '');
const rowKey = (r) => CELLS.map((k) => String(r[k] || '').trim().toLowerCase()).join('\u0001');

/** Existing entries always survive; incoming ones are appended in order, minus blanks and
 *  minus anything already there: { rows, added, dupes }. */
export function mergeLogRows(existing, incoming) {
  const rows = (existing || []).filter(rowHasContent);
  const seen = new Set(rows.map(rowKey));
  let added = 0, dupes = 0;
  for (const r of (incoming || [])) {
    if (!rowHasContent(r)) continue;
    const k = rowKey(r);
    if (seen.has(k)) { dupes++; continue; }
    seen.add(k); rows.push(r); added++;
  }
  return { rows, added, dupes };
}

/** The form's stored copy with a net's log handed to it: merged into one being filled (its
 *  own header wins), as it came into one nobody has typed in. */
export function handOff(held, sent) {
  const typed = held && typeof held === 'object' && ((held.rows || []).some(rowHasContent)
    || Object.keys(held).some((k) => k !== 'rows' && !PREFILLED.includes(k) && String(held[k] || '').trim()));
  if (!typed) return sent;
  const out = { ...sent, rows: mergeLogRows(held.rows, sent.rows).rows };
  for (const k of Object.keys(held)) if (k !== 'rows' && String(held[k] || '').trim()) out[k] = held[k];
  return out;
}
