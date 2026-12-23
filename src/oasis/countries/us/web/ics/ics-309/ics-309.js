// ICS-309 Communications Log (US pack): kept in localStorage 'ics-309', saved to the station's
// forms store, merged from CSV, filled into the FEMA PDF, sent over Winlink as Form 309.
// The net log hands its log over through that same key and shape (netlog/model.js toICS309(),
// js/ics309-log.js handOff()): the key, the f-* ids and the row fields change in both places.

import * as FB from '/js/form-backup.js';
import { render as renderToolbar } from '/js/form-toolbar.js';
import { dateISO, hhmmL, stamp, stampField } from '/js/form-time.js';
import { ready as textsReady, t } from '/js/texts.js';
import { $, cc, exportCsv, fileStamp, fillField, gv, importCsvPrompt, libStatus, meaningful, pdfParts, printPdf, savePdf, secondPress, sizeAskButtons, store, toast, wireInstructions, xv } from '../common/ics.js';
import { mergeLogRows } from '/js/ics309-log.js';
import { parseCSV, sectionOf } from '../common/csv.js';
import { importIcs309 } from '../common/rms-form-import.js';
import { ics309Message, winlinkSlot } from '../common/rms-forms.js';
import * as WL from '../common/winlink.js';

const STORE = 'ics-309';
const KIND = 'ics-309';
const TEMPLATE = new URL('./ics_forms_309.pdf', import.meta.url);
const PDF_MAX_ROWS = 29;
let rSeq = 0;
const HF = ['f-inc', 'f-df', 'f-dt', 'f-tf', 'f-tt', 'f-net',
  'f-op-name', 'f-op-call', 'f-op-sig',
  'f-prep-name', 'f-prep-pos', 'f-prep-dt'];

function fmtDate(id) {
  const v = gv(id);
  if (!v) return '';
  // If value is YYYY-MM-DD (date picker), convert to MM/DD/YYYY
  if (/^\d{4}-\d{2}-\d{2}$/.test(v)) {
    const [yr, mo, dy] = v.split('-');
    return `${mo}/${dy}/${yr}`;
  }
  return v;
}

// Fill-if-empty, never re-stamp: an entry's time is the record. Time To (f-tt) does re-stamp.
function autoDate(el, type) {
  if (el.value) return;
  const now = new Date();
  // Canonical formats, from /js/form-time.js (fmtDate takes an element id, not a Date).
  if (type === 'date') el.value = dateISO(now);
  else if (type === 'time') el.value = hhmmL(now);
  else el.value = stamp(now);
  persist();
}

function autoTimeForRow(msgEl) {
  const tr = msgEl.closest('tr');
  if (!tr) return;
  const timeEl = tr.querySelector('td.c-time input');
  if (timeEl && !timeEl.value) {
    timeEl.value = hhmmL(new Date());
    persist();
  }
}

function makeRow(d) {
  rSeq++;
  const n = rSeq;
  const tr = document.createElement('tr');
  tr.id = `r${n}`;
  const cs = 'Call sign / ID';
  const mn = 'Msg #';
  tr.innerHTML =
    `<td class="c-time"><input type="text" data-stamp="time" placeholder="HHmmL" value="${xv(d.time || '')}" title="Click an empty cell to stamp the current local time; type to change it"></td>`
    + `<td class="c-msg"><input type="text" data-msg="1" placeholder="Message content" value="${xv(d.msg || '')}"></td>`
    + `<td class="c-cs"><input type="text" placeholder="${cs}" autocorrect="off" autocapitalize="characters" value="${xv(d.fcs || '')}"></td>`
    + `<td class="c-mn"><input type="text" placeholder="${mn}" value="${xv(d.fmn || '')}"></td>`
    + `<td class="c-cs"><input type="text" placeholder="${cs}" autocorrect="off" autocapitalize="characters" value="${xv(d.tcs || '')}"></td>`
    + `<td class="c-mn"><input type="text" placeholder="${mn}" value="${xv(d.tmn || '')}"></td>`
    + `<td class="cd"><button type="button" class="del-btn" data-del="r${n}" aria-label="Remove this row">&#10005;</button></td>`;
  $('log-body').appendChild(tr);
}

function addRow() { makeRow({}); persist(); }
function delRow(id) { const tr = $(id); if (tr) tr.remove(); persist(); }

function getRows() {
  return [...document.querySelectorAll('#log-body tr')].map((tr) => {
    const i = tr.querySelectorAll('input');
    return {
      time: i[0]?.value || '', msg: i[1]?.value || '',
      fcs: i[2]?.value || '', fmn: i[3]?.value || '',
      tcs: i[4]?.value || '', tmn: i[5]?.value || '',
    };
  });
}

function persist() {
  const d = {};
  HF.forEach((id) => { const el = $(id); if (el) d[id] = el.value; });
  d.rows = getRows();
  store(STORE, d);
}

function load() {
  try {
    const raw = localStorage.getItem(STORE);
    if (!raw) return;
    const d = JSON.parse(raw);
    HF.forEach((id) => { const el = $(id); if (el && d[id] !== undefined) el.value = d[id]; });
    if (d.rows && d.rows.length) d.rows.forEach((r) => makeRow(r));
  } catch (e) { /* a corrupt store starts a blank log */ }
}

function clearAll(ev) {
  if (!secondPress(ev, 'Clear all ICS 309 data?')) return;
  HF.forEach((id) => { const el = $(id); if (el) el.value = ''; });
  $('log-body').innerHTML = '';
  rSeq = 0;
  try { localStorage.removeItem(STORE); } catch (e) { /* storage disabled */ }
  for (let i = 0; i < 10; i++) addRow();
}

// ─── CSV Import ───
// On merge the operator's own header wins: the file carries its exporter's.
function setFieldIfEmpty(id, val) {
  const el = $(id);
  if (el && !el.value.trim()) el.value = val;
}

function importCSV(text) {
  try {
    let mode = '';
    const logRows = [];
    let hdrSkipped = false;
    for (const cols of parseCSV(text)) {
      const line = sectionOf(cols);
      if (line) {
        if (line === '# HEADER') mode = 'header';
        else if (line === '# COMMUNICATIONS LOG') mode = 'log';
        else if (line === '# PREPARED BY') mode = 'prepby';
        continue;
      }
      if (mode === 'header') {
        const key = cols[0], val = cols[1] || '';
        if (key === 'Incident Name') setFieldIfEmpty('f-inc', val);
        else if (key === 'Op Period Date From') setFieldIfEmpty('f-df', val);
        else if (key === 'Op Period Date To') setFieldIfEmpty('f-dt', val);
        else if (key === 'Op Period Time From') setFieldIfEmpty('f-tf', val);
        else if (key === 'Op Period Time To') setFieldIfEmpty('f-tt', val);
        else if (key === 'Radio Net') setFieldIfEmpty('f-net', val);
        else if (key === 'Operator Name') setFieldIfEmpty('f-op-name', val);
        else if (key === 'Operator Call Sign') setFieldIfEmpty('f-op-call', val);
      } else if (mode === 'log') {
        if (!hdrSkipped) { hdrSkipped = true; continue; }
        logRows.push({ time: cols[0] || '', msg: cols[1] || '', fcs: cols[2] || '', fmn: cols[3] || '', tcs: cols[4] || '', tmn: cols[5] || '' });
      } else if (mode === 'prepby') {
        const key = cols[0], val = cols[1] || '';
        if (key === 'Name') setFieldIfEmpty('f-prep-name', val);
        else if (key === 'Position') setFieldIfEmpty('f-prep-pos', val);
        else if (key === 'Date/Time') setFieldIfEmpty('f-prep-dt', val);
      }
    }
    // Merged, never replaced: hand-entered traffic survives an import. To start over, Clear first.
    const merged = mergeLogRows(getRows(), logRows);
    const kept = merged.rows, added = merged.added, dupes = merged.dupes;
    $('log-body').innerHTML = '';
    rSeq = 0;
    kept.forEach((r) => makeRow(r));
    // Imported rows are APPENDED, not sorted into place. Re-ordering an
    // operator's own entries on their behalf is a bigger liberty than it
    // looks when times are blank or inconsistently formatted.
    if (kept.length < 10) for (let i = kept.length; i < 10; i++) addRow();
    persist();
    if (added) {
      toast(`✓ Merged ${added} entr${added === 1 ? 'y' : 'ies'}${dupes ? ` (${dupes} already present)` : ''}`);
    } else {
      toast(dupes ? `✓ Nothing new: all ${dupes} entries were already in the log` : '✓ CSV imported: no log entries in it');
    }
  } catch (err) {
    toast(`Import failed: ${err.message}`, true);
  }
}

function buildCSV() {
  const rows = [
    '# ICS 309 — Communications Log',
    `# Exported: ${new Date().toISOString()}`,
    '',
    '# HEADER',
    ['Incident Name', gv('f-inc')].map(cc).join(','),
    ['Op Period Date From', gv('f-df')].map(cc).join(','),
    ['Op Period Date To', gv('f-dt')].map(cc).join(','),
    ['Op Period Time From', gv('f-tf')].map(cc).join(','),
    ['Op Period Time To', gv('f-tt')].map(cc).join(','),
    ['Radio Net', gv('f-net')].map(cc).join(','),
    ['Operator Name', gv('f-op-name')].map(cc).join(','),
    ['Operator Call Sign', gv('f-op-call')].map(cc).join(','),
    '',
    '# COMMUNICATIONS LOG',
    ['Time', 'Message', 'From Call Sign/ID', 'From Msg #', 'To Call Sign/ID', 'To Msg #'].map(cc).join(','),
    ...getRows().map((r) => [r.time, r.msg, r.fcs, r.fmn, r.tcs, r.tmn].map(cc).join(',')),
    '',
    '# PREPARED BY',
    ['Name', gv('f-prep-name')].map(cc).join(','),
    ['Position', gv('f-prep-pos')].map(cc).join(','),
    ['Date/Time', gv('f-prep-dt')].map(cc).join(','),
  ];
  return rows.join('\r\n');
}

// ─── PDF Save ───
// The filled FEMA PDF: { bytes, totalPages }, one copy of the 29-row template per 29 rows. No
// formOnly: this template has no instruction sheet.
async function buildIcs309PdfBytes() {
  await pdfParts(TEMPLATE);
  const rows = getRows();
  const totalPages = Math.max(1, Math.ceil(rows.length / PDF_MAX_ROWS));

  async function buildPage(pageIdx) {
    const pdfBytes = await pdfParts(TEMPLATE);
    const doc = await window.PDFLib.PDFDocument.load(pdfBytes);
    const form = doc.getForm();
    const font = await doc.embedFont(window.PDFLib.StandardFonts.Helvetica);
    function set(name, val) {
      try { fillField(form, font, name, val); } catch (e) { console.warn('ICS-309 PDF: field not found:', name); }
    }
    // The template has no page number field: the marker rides on the incident name.
    const incident = totalPages > 1
      ? `${gv('f-inc')} (p.${pageIdx + 1}/${totalPages})`
      : gv('f-inc');
    set('1 INCIDENT NAME AND ACTIVATION NUMBER', incident);
    // Op Period — Text107-110 are the 4 header date/time fields
    set('Text107', fmtDate('f-df'));
    set('Text108', gv('f-tf'));
    set('Text109', fmtDate('f-dt'));
    set('Text110', gv('f-tt'));
    set('3 RADIO NET NAME for NCOs OR POSITION TACTICAL CALL', gv('f-net'));
    set('4 RADIO OPERATOR Name Call Sign',
      [gv('f-op-name'), gv('f-op-call')].filter(Boolean).join(' / '));
    set('6 PREPARED BY Name Call Sign',
      [gv('f-prep-name'), gv('f-prep-pos')].filter(Boolean).join(' / '));
    set('Text7', gv('f-prep-dt'));

    // This page's slice of the log.
    rows.slice(pageIdx * PDF_MAX_ROWS, (pageIdx + 1) * PDF_MAX_ROWS).forEach((r, i) => {
      const n = i + 1;
      set(`Time 2400Row${n}`, r.time);
      set(`MessageRow${n}`, r.msg);
      set(`Call SignIDRow${n}`, r.fcs);
      set(`Msg Row${n}`, r.fmn);
      set(`Call SignIDRow${n}_2`, r.tcs);
      set(`Msg Row${n}_2`, r.tmn);
    });

    // Flatten before copying. An AcroField holds ONE value per field NAME, so
    // unflattened copies would every one of them show page 1's rows. This also
    // brings ICS-309 in line with 205/213/214, which already flatten.
    form.flatten();
    return doc;
  }

  const pdfDoc = await buildPage(0);
  for (let p = 1; p < totalPages; p++) {
    const pageDoc = await buildPage(p);
    const [copied] = await pdfDoc.copyPages(pageDoc, [0]);
    pdfDoc.addPage(copied);
  }
  return { bytes: await pdfDoc.save(), totalPages };
}

function savePDF() {
  savePdf(() => buildIcs309PdfBytes(), `ICS-309-${fileStamp()}.pdf`);
}

// No formOnly: the 309 template is a single page with no instruction sheet
// behind it, so the saved bytes and the printed ones are already the same.
function printPDF() {
  printPdf(() => buildIcs309PdfBytes(), 'ICS 309', TEMPLATE);
}

// The fallback print of the page itself (no pdf-lib or no template): a long
// log repeats its column header after each page break, and afterprint puts the
// table back, because the paginated body is a print artefact.
const ROWS_PER_PAGE = 29;
let printNodes = null;

window.addEventListener('beforeprint', () => {
  const tbody = $('log-body');
  const allRows = [...tbody.querySelectorAll('tr')];
  if (allRows.length <= ROWS_PER_PAGE) return; // fits on one page, nothing to do

  // Save original tbody HTML to restore after print
  printNodes = tbody.innerHTML;

  // Build the thead HTML to repeat on each page
  const theadRow = tbody.closest('table').querySelector('thead tr');
  const thHTML = [...theadRow.querySelectorAll('th')]
    .map((th) => `<th class="${th.className}">${th.innerHTML}</th>`).join('');

  // Split rows into chunks and rebuild tbody with page breaks + repeated headers
  let html = '';
  for (let i = 0; i < allRows.length; i += ROWS_PER_PAGE) {
    if (i > 0) {
      // page break row + repeated header row
      html += '<tr class="print-page-break"><td colspan="7"></td></tr>';
      html += `<tr class="print-repeat-hdr">${thHTML}</tr>`;
    }
    allRows.slice(i, i + ROWS_PER_PAGE).forEach((tr) => { html += tr.outerHTML; });
  }
  tbody.innerHTML = html;
});

window.addEventListener('afterprint', () => {
  if (printNodes === null) return;
  $('log-body').innerHTML = printNodes;
  printNodes = null;
});

// Server backup of this log. Restore writes the snapshot into STORE and reloads the page.
function currentData() {
  persist();
  let d;
  try { d = JSON.parse(localStorage.getItem(STORE)); } catch (e) { return null; }
  return d && meaningful(d) ? d : null;
}

async function sendWinlink(winlink) {
  const d = {};
  HF.forEach((id) => { d[id] = gv(id); });
  WL.send(winlink, ics309Message(d, getRows(), await WL.station()), 'Add at least one log entry first');
}

// REPLACES the log (unlike the CSV import, which merges), so it asks first.
function importWinlinkForm(ev) {
  const has = HF.some((id) => gv(id).trim()) || getRows().some((r) => r.time || r.msg || r.fcs || r.tcs);
  if (has && !secondPress(ev, 'A Winlink form replaces the current log, rows you typed included.')) return;
  WL.importForm(importIcs309, (res) => {
    HF.forEach((id) => { const el = $(id); if (el) el.value = res.plan[id] !== undefined ? res.plan[id] : ''; });
    $('log-body').innerHTML = '';
    rSeq = 0;
    (res.plan.rows.length ? res.plan.rows : [{}]).forEach(makeRow);
    persist();
    toast(`Loaded Form-309${res.sender ? ` from ${res.sender}` : ''}`);
  });
}

function wireToolbar(winlink) {
  // Order, grouping, separators and shared labels live in /js/form-toolbar.js.
  // Must run before attach(), which binds #fb-save / #fb-restore by id.
  renderToolbar({
    mount: '.actions',
    t,
    noun: 'Form',
    slots: {
      savePdf: { onClick: savePDF, title: 'Fill the official FEMA ICS 309 PDF and download a timestamped copy' },
      ...winlinkSlot(winlink, sendWinlink, 'Queue this log in the Winlink outbox as a message (text + RMS form attachment)'),
      saveStore: { title: 'Save this log into station storage so it survives a cleared browser cache or a swapped tablet' },
      loadStore: { title: 'Load a log previously saved into station storage' },
      print: { onClick: printPDF, title: 'Print the official FEMA ICS 309 PDF, filled from this form. Falls back to printing the page if pdf-lib or the template is missing' },
      exportCsv: {
        onClick: () => exportCsv(KIND, gv('f-inc') || 'log', buildCSV()),
        title: 'Export all form data as CSV into station storage',
      },
      importCsv: { onClick: () => importCsvPrompt(KIND, importCSV), title: 'Merge a previously exported ICS 309 CSV into this log (duplicates are skipped and nothing is overwritten; Clear first to start over)' },
      importForm: {
        onClick: importWinlinkForm,
        title: "Load a Form-309 received over Winlink: save the message's RMS_Express_Form XML attachment, then pick it here",
      },
      clear: { onClick: clearAll, title: 'Clear all form data and reset to a blank form' },
    },
  });
  sizeAskButtons();
  FB.attach({
    kind: KIND,
    saveButton: $('fb-save'),
    restoreButton: $('fb-restore'),
    hasData: () => currentData() != null,
    getData: currentData,
    applyData: (obj) => {
      try { localStorage.setItem(STORE, JSON.stringify(obj)); } catch (e) { /* storage full */ }
      location.reload();
    },
  });
}

// The rows are built as markup, so their events are taken at the table.
function wireTable() {
  const body = $('log-body');
  body.addEventListener('input', persist);
  body.addEventListener('click', (e) => {
    const del = e.target.closest('[data-del]');
    if (del) { delRow(del.dataset.del); return; }
    if (e.target.dataset.stamp) autoDate(e.target, e.target.dataset.stamp);
    else if (e.target.dataset.msg) autoTimeForRow(e.target);
  });
  $('add-row').addEventListener('click', addRow);
}

async function init() {
  const [winlink] = await Promise.all([WL.sender(), textsReady()]);
  wireToolbar(winlink);
  wireInstructions();
  wireTable();
  HF.forEach((id) => { const el = $(id); if (el) el.addEventListener('input', persist); });
  // Time To re-stamps on purpose: see stampField() in /js/form-time.js.
  $('f-tt').addEventListener('mousedown', (e) => { stampField(e.currentTarget); persist(); });
  $('f-prep-dt').addEventListener('click', (e) => autoDate(e.currentTarget, 'datetime'));
  load();
  // The net log merged its log into the store: a form already open takes it, or its next
  // keystroke would write the old copy over it.
  window.addEventListener('storage', (e) => {
    if (e.key !== STORE || !e.newValue) return;
    $('log-body').innerHTML = '';
    rSeq = 0;
    load();
  });
  // Pre-fill dates and time on first load. The LOCAL date: toISOString() is
  // UTC, and in the evening (US time) that is already tomorrow.
  const now = new Date();
  ['f-df', 'f-dt'].forEach((id) => {
    const el = $(id);
    if (el && !el.value) el.value = dateISO(now);
  });
  const tfEl = $('f-tf');
  if (tfEl && !tfEl.value) tfEl.value = hhmmL(now);
  if (!document.querySelector('#log-body tr')) { for (let i = 0; i < 10; i++) addRow(); }
  libStatus($('lib-status'), TEMPLATE);
}

init();
