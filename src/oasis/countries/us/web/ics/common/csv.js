// The forms' CSV, read whole: a quoted cell may hold commas, "" and line breaks (a message, an
// activity). Pure: imports under node --test.

/** Rows of cells; blank lines are dropped. */
export function parseCSV(text) {
  const src = String(text).replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
  const rows = [];
  let row = [], cur = '', quoted = false;
  const endRow = () => {
    row.push(cur);
    if (row.some((c) => c.trim())) rows.push(row);
    row = [];
    cur = '';
  };
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (quoted) {
      if (c !== '"') cur += c;
      else if (src[i + 1] === '"') { cur += '"'; i++; } else quoted = false;
    } else if (c === '"') quoted = true;
    else if (c === ',') { row.push(cur); cur = ''; } else if (c === '\n') endRow();
    else cur += c;
  }
  endRow();
  return rows;
}

/** The section a row opens ("# HEADER"), or null for a row of data. */
export function sectionOf(row) {
  const first = row[0].trim();
  return first.startsWith('#') && row.slice(1).every((c) => !c.trim()) ? first : null;
}
