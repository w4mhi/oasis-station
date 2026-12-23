// The RepeaterBook page (US pack): the operator's CHIRP export from
// repeaterbook.com as a filterable, sortable table, and "Export to Frequency
// Plan", which writes the rows on screen as a CHIRP CSV into the station's
// chirp folder, where ICS-205's Load Frequency Plan reads.
//
// The page's words are plain English written here: the US pack's pages are not
// translated (tests/test_texts.py lists this folder with the ICS forms).
//
// parseCSV() and the row helpers are pure and exported, so they import under
// node; the page itself only starts when there is a document.

// The CHIRP layout repeaterbook.com writes, and the one the export writes back.
export const CHIRP_HEADER = ['Location', 'Name', 'Frequency', 'Duplex', 'Offset', 'Tone',
  'rToneFreq', 'cToneFreq', 'DtcsCode', 'DtcsPolarity', 'RxDtcsCode', 'CrossMode', 'Mode',
  'TStep', 'Skip', 'Power', 'Comment', 'URCALL', 'RPT1CALL', 'RPT2CALL', 'DVCODE'];

// RFC 4180: quoted fields, "" inside quotes is one ", commas and line breaks
// inside quotes are data, and a record ends at CRLF, LF or a lone CR. Returns
// every record as an array of raw strings; blank lines are dropped.
export function parseCSV(text) {
  if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);   // a UTF-8 BOM
  const records = [];
  let rec = [], field = '', inQ = false, i = 0;
  const endField = () => { rec.push(field); field = ''; };
  const endRecord = () => {
    endField();
    if (rec.length > 1 || rec[0] !== '') records.push(rec);
    rec = [];
  };
  while (i < text.length) {
    const c = text[i];
    if (inQ) {
      if (c === '"') {
        if (text[i + 1] === '"') { field += '"'; i += 2; continue; }
        inQ = false; i++; continue;
      }
      field += c; i++; continue;
    }
    if (c === '"' && field === '') { inQ = true; i++; continue; }
    if (c === ',') { endField(); i++; continue; }
    if (c === '\r' || c === '\n') {
      endRecord();
      i += (c === '\r' && text[i + 1] === '\n') ? 2 : 1;
      continue;
    }
    field += c; i++;
  }
  if (field !== '' || rec.length) endRecord();
  return records;
}

// A CSV field, quoted when it has to be.
export function csvField(v) {
  const s = String(v ?? '');
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

// The band a receive frequency (MHz) is in, for the band filter.
const BANDS = [['10m', 28, 29.7], ['6m', 50, 54], ['2m', 144, 148], ['1.25m', 219, 225],
  ['70cm', 420, 450], ['33cm', 902, 928], ['23cm', 1240, 1300]];
export function bandOf(mhz) {
  const b = BANDS.find(([, lo, hi]) => mhz >= lo && mhz <= hi);
  return b ? b[0] : 'other';
}
const BAND_ORDER = [...BANDS.map((b) => b[0]), 'other'];

// RepeaterBook writes the Comment as "CALL near Place, County, State STATUS
// notes" (a few have no CALL). The status is the first OPEN / CLOSED / PRIVATE
// after the place.
const COMMENT = /^(?:([A-Z0-9]{1,3}\d[A-Z0-9]{1,4})\s+)?near\s+(.*?)\s+(OPEN|CLOSED|PRIVATE)\b\s*(.*)$/s;
const CALLSIGN = /\b([AKNW][A-Z]?\d[A-Z]{1,3})\b/;
const STATUS = /\b(OPEN|CLOSED|PRIVATE)\b/;
// Word matches only: "Non-Emergency" in an autopatch list is not an EMCOMM
// repeater (the old page matched /emergency/i and flagged it).
const EMCOMM = /\b(ARES|RACES|SKYWARN|CANWARN|EMCOMM?|AUXCOMM)\b/i;

// One table row from one record, read by header name.
export function buildRow(rec, col) {
  const get = (name) => (col[name] === undefined ? '' : (rec[col[name]] ?? '')).trim();
  const comment = get('Comment');
  const m = comment.match(COMMENT);
  const callsign = m ? (m[1] || '') : ((comment.match(CALLSIGN) || [])[1] || '');
  const status = m ? m[3] : ((comment.match(STATUS) || [])[1] || '');
  const freq = parseFloat(get('Frequency')) || 0;
  return {
    rec, freq, freqStr: get('Frequency'),
    name: get('Name'), callsign, status,
    place: m ? m[2] : '', notes: m ? m[4] : comment, comment,
    emcomm: EMCOMM.test(comment),
    band: bandOf(freq),
    mode: get('Mode').toUpperCase(),
    power: get('Power'),
    duplex: duplexLabel(get('Duplex'), get('Offset')),
    tone: toneLabel(get('Tone'), get('rToneFreq'), get('cToneFreq'),
      get('DtcsCode') || get('DTCS Code'), get('DtcsPolarity'), get('CrossMode')),
  };
}

function duplexLabel(duplex, offset) {
  const off = parseFloat(offset);
  if (duplex === '+' || duplex === '-') return off ? `${duplex}${off.toFixed(3)}` : duplex;
  if (duplex === 'split') return off ? `TX ${off.toFixed(4)}` : 'split';
  if (duplex === 'off') return 'TX off';
  return 'simplex';
}

// CHIRP's tone modes: Tone sends rToneFreq; TSQL sends and listens on
// cToneFreq; DTCS uses DtcsCode; Cross names its pair in CrossMode.
function toneLabel(tone, rTone, cTone, dtcs, pol, cross) {
  if (tone === 'Tone') return rTone ? `${rTone} Hz` : 'Tone';
  if (tone === 'TSQL') return cTone ? `${cTone} Hz sql` : 'TSQL';
  if (tone === 'DTCS') return dtcs ? `D${dtcs}${pol && pol !== 'NN' ? ` ${pol}` : ''}` : 'DTCS';
  if (tone === 'Cross') return cross ? `Cross ${cross}` : 'Cross';
  return tone || '';
}

// { rows, header, col } from the file's text, or { error }.
export function readExport(text) {
  const records = parseCSV(text);
  if (!records.length) return { error: 'The RepeaterBook file is empty.' };
  const header = records[0].map((h) => h.trim());
  const col = {};
  header.forEach((h, i) => { if (!(h in col)) col[h] = i; });
  const missing = ['Name', 'Frequency', 'Duplex', 'Offset', 'Tone', 'Mode'].filter((h) => !(h in col));
  if (missing.length) return { error: `The RepeaterBook file is not a CHIRP export: no ${missing.join(', ')} column.` };
  const rows = records.slice(1).map((r) => buildRow(r, col)).filter((r) => r.freq > 0);
  if (!rows.length) return { error: 'The RepeaterBook file has no repeaters in it.' };
  return { rows, header, col };
}

// The rows as a CHIRP CSV in CHIRP_HEADER's layout, Location numbered from 0.
export function toChirp(rows, col) {
  const lines = [CHIRP_HEADER.join(',')];
  rows.forEach((r, i) => {
    lines.push(CHIRP_HEADER.map((h) => {
      if (h === 'Location') return String(i);
      const at = col[h] ?? (h === 'DtcsCode' ? col['DTCS Code'] : undefined);
      return csvField(at === undefined ? '' : (r.rec[at] ?? '').trim());
    }).join(','));
  });
  return `${lines.join('\r\n')}\r\n`;
}

// -- The page ---------------------------------------------------------------------

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
// RepeaterBook comments carry literal <br> tags: shown as a separator, after
// escaping everything else.
const brk = (s) => esc(String(s ?? '').replace(/<br\s*\/?>/gi, ' · ').replace(/\s+/g, ' ').trim());

const FILE_URL = '/api/files/get?root=repeaterbook&path=repeaterbook.csv';
const st = {
  all: [], col: {}, shown: [], sortCol: 'freq', sortAsc: true,
  bands: new Set(), modes: new Set(), status: new Set(), emcomm: false,
};

function $(id) { return document.getElementById(id); }

function say(text, kind = '') {
  $('rb-msg').textContent = text;
  $('rb-msg').className = `rb-msg${kind ? ` ${kind}` : ''}`;
}

function showState(html) {
  $('rb-state').innerHTML = html;
  $('rb-state').hidden = !html;
}

const STATUS_CLASS = { OPEN: 'rb-open', CLOSED: 'rb-closed', PRIVATE: 'rb-private' };

function rowHtml(r) {
  const badge = r.status ? `<span class="rb-badge ${STATUS_CLASS[r.status]}">${esc(r.status)}</span>` : '';
  const em = r.emcomm ? ' <span class="rb-badge rb-emcomm">EMCOMM</span>' : '';
  const where = r.place ? `<span class="rb-place">${esc(r.place)}</span>` : '';
  const notes = r.notes ? `<span class="rb-notes">${brk(r.notes)}</span>` : '';
  return `<tr><td class="rb-name">${esc(r.name)}${em}</td>`
    + `<td class="rb-call">${esc(r.callsign)}</td>`
    + `<td class="rb-freq">${esc(r.freqStr)}</td>`
    + `<td class="rb-dim">${esc(r.duplex)}</td>`
    + `<td class="rb-tone">${esc(r.tone)}</td>`
    + `<td>${esc(r.mode)}</td>`
    + `<td class="rb-dim">${esc(r.power)}</td>`
    + `<td>${badge}</td>`
    + `<td class="rb-comment">${where}${notes}</td></tr>`;
}

function pills(id, values, active, cls) {
  const counts = {};
  st.all.forEach((r) => { const v = values(r); if (v) counts[v] = (counts[v] || 0) + 1; });
  return { id, counts, active, cls };
}

function renderPills() {
  const groups = [
    pills('rb-bands', (r) => r.band, st.bands, () => 'rb-pill'),
    pills('rb-modes', (r) => r.mode, st.modes, () => 'rb-pill'),
    pills('rb-status', (r) => r.status, st.status, (v) => STATUS_CLASS[v]),
  ];
  for (const g of groups) {
    let keys = Object.keys(g.counts);
    keys = g.id === 'rb-bands' ? BAND_ORDER.filter((b) => keys.includes(b)) : keys.sort();
    $(g.id).innerHTML = keys.map((k) => `<button type="button" class="src-pill ${g.cls(k)}${g.active.has(k) ? ' active' : ''}"`
      + ` data-value="${esc(k)}" aria-pressed="${g.active.has(k)}">${esc(k)} ${g.counts[k]}</button>`).join('');
  }
  const em = st.all.filter((r) => r.emcomm).length;
  $('rb-emcomm').innerHTML = em ? `<button type="button" class="src-pill rb-emcomm${st.emcomm ? ' active' : ''}"`
    + ` aria-pressed="${st.emcomm}">EMCOMM ${em}</button>` : '';
}

function compare(a, b) {
  let va = a[st.sortCol], vb = b[st.sortCol];
  if (typeof va === 'string') { va = va.toLowerCase(); vb = vb.toLowerCase(); }
  if (va < vb) return st.sortAsc ? -1 : 1;
  if (va > vb) return st.sortAsc ? 1 : -1;
  return a.freq - b.freq;
}

function apply() {
  const q = $('rb-search').value.trim().toLowerCase();
  const shown = st.all.filter((r) => {
    if (st.bands.size && !st.bands.has(r.band)) return false;
    if (st.modes.size && !st.modes.has(r.mode)) return false;
    if (st.status.size && !st.status.has(r.status)) return false;
    if (st.emcomm && !r.emcomm) return false;
    if (q && !`${r.name} ${r.callsign} ${r.freqStr} ${r.mode} ${r.comment}`.toLowerCase().includes(q)) return false;
    return true;
  }).sort(compare);
  st.shown = shown;
  $('rb-count').textContent = `${shown.length} of ${st.all.length} repeaters`;
  $('rb-rows').innerHTML = shown.length ? shown.map(rowHtml).join('')
    : '<tr><td colspan="9" class="rb-none">No repeaters match the filters.</td></tr>';
  $('rb-export').disabled = !shown.length;
  document.querySelectorAll('#rb-table th[data-col]').forEach((th) => {
    const on = th.dataset.col === st.sortCol;
    th.classList.toggle('rb-sorted', on);
    th.dataset.dir = on ? (st.sortAsc ? '▲' : '▼') : '';
    th.setAttribute('aria-sort', on ? (st.sortAsc ? 'ascending' : 'descending') : 'none');
  });
}

function wirePills(id, set) {
  $(id).addEventListener('click', (ev) => {
    const b = ev.target.closest('.src-pill');
    if (!b) return;
    const v = b.dataset.value;
    if (set.has(v)) set.delete(v); else set.add(v);
    renderPills();
    apply();
  });
}

function planName() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}_repeaters.csv`;
}

function download(name, csv) {
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
  const a = Object.assign(document.createElement('a'), { href: url, download: name });
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

async function exportPlan() {
  if (!st.shown.length) return;
  const name = planName();
  const csv = toChirp(st.shown, st.col);
  const n = st.shown.length;
  say(`Saving ${n} repeaters...`);
  let reason = '';
  try {
    const r = await fetch('/api/us/chirp', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify({ filename: name, content: csv }),
    });
    const d = await r.json().catch(() => ({}));
    if (r.ok && d.ok) {
      say(`Saved ${n} repeaters as ${d.saved} in the station's chirp folder. Open it in ICS-205 with Load Frequency Plan.`, 'ok');
      return;
    }
    reason = d.error || `HTTP ${r.status}`;
  } catch (_) {
    reason = 'the station did not answer';
  }
  download(name, csv);
  say(`Could not save to the station (${reason}), so ${name} was downloaded by the browser instead.`, 'err');
}

async function load() {
  say('');
  showState('<p class="rb-state-msg">Loading the repeater list...</p>');
  $('rb-controls').hidden = true;
  $('rb-table').hidden = true;
  let text;
  try {
    const r = await fetch(FILE_URL, { cache: 'no-store' });
    if (r.status === 404) {
      // Drain: an unread fetch() body pins a 2 MiB /dev/shm pipe on the kiosk.
      await r.text().catch(() => {});
      showState('<p class="rb-state-title">No RepeaterBook list on this station yet.</p>'
        + '<p class="rb-state-msg">On <span class="rb-code">repeaterbook.com</span>, search your area and export'
        + ' the results as a CSV for CHIRP. Then upload that file in'
        + ' <a href="/?panel=setup&amp;open=us">Setup</a>, in the United States pack section.</p>');
      return;
    }
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      throw new Error(d.error || `HTTP ${r.status}`);
    }
    text = await r.text();
  } catch (err) {
    showState(`<p class="rb-state-title rb-err">Could not read the RepeaterBook list.</p><p class="rb-state-msg">${esc(err.message)}</p>`);
    return;
  }
  const got = readExport(text);
  if (got.error) {
    showState(`<p class="rb-state-title rb-err">${esc(got.error)}</p>`
      + '<p class="rb-state-msg">Upload a CSV exported for CHIRP from repeaterbook.com in <a href="/?panel=setup&amp;open=us">Setup</a>, in the United States pack section.</p>');
    return;
  }
  st.all = got.rows;
  st.col = got.col;
  // A reload keeps the picks that still name something in the new file.
  for (const [set, key] of [[st.bands, 'band'], [st.modes, 'mode'], [st.status, 'status']]) {
    for (const v of [...set]) if (!st.all.some((r) => r[key] === v)) set.delete(v);
  }
  showState('');
  $('rb-controls').hidden = false;
  $('rb-table').hidden = false;
  renderPills();
  apply();
}

function start() {
  $('rb-search').addEventListener('input', apply);
  wirePills('rb-bands', st.bands);
  wirePills('rb-modes', st.modes);
  wirePills('rb-status', st.status);
  $('rb-emcomm').addEventListener('click', (ev) => {
    if (!ev.target.closest('.src-pill')) return;
    st.emcomm = !st.emcomm;
    renderPills();
    apply();
  });
  $('rb-clear').addEventListener('click', () => {
    $('rb-search').value = '';
    st.bands.clear(); st.modes.clear(); st.status.clear(); st.emcomm = false;
    renderPills();
    apply();
  });
  $('rb-reload').addEventListener('click', load);
  $('rb-print').addEventListener('click', () => window.print());
  $('rb-export').addEventListener('click', exportPlan);
  document.querySelectorAll('#rb-table th[data-col]').forEach((th) => {
    th.tabIndex = 0;
    const sort = () => {
      if (st.sortCol === th.dataset.col) st.sortAsc = !st.sortAsc;
      else { st.sortCol = th.dataset.col; st.sortAsc = true; }
      apply();
    };
    th.addEventListener('click', sort);
    th.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); sort(); } });
  });
  load();
}

if (typeof document !== 'undefined') start();
