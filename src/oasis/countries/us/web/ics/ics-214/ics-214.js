// ICS-214 Activity Log (US pack). The log lives in localStorage under
// 'ics-214', is saved to and loaded from the station's forms store, exported
// and imported as CSV, and filled into the official FEMA ICS 214 PDF. It is
// sent over Winlink when the Winlink plugin is installed (../common/winlink.js)
// and a received one is read back from its RMS_Express_Form XML attachment.

import * as FB from '/js/form-backup.js';
import { render as renderToolbar } from '/js/form-toolbar.js';
import { dateISO, hhmmL, stamp, stampField } from '/js/form-time.js';
import { ready as textsReady, t } from '/js/texts.js';
import { $, ar, cc, exportCsv, fillField, gv, importCsvPrompt, isoDate, libStatus, meaningful, pdfParts, printPdf, savePdf, secondPress, sizeAskButtons, store, toast, usDate, wireInstructions, x, xv } from '../common/ics.js';
import { parseCSV, sectionOf } from '../common/csv.js';
import { importIcs214 } from '../common/rms-form-import.js';
import { ics214Message, winlinkSlot } from '../common/rms-forms.js';
import * as WL from '../common/winlink.js';

const STORE = 'ics-214';
const KIND = 'ics-214';
const TEMPLATE = new URL('./ics_forms_214.pdf', import.meta.url);
const PDF_MAX_RES = 8;
const PDF_MAX_ACT = 60;
let rSeq = 0, aSeq = 0;
const HF = ['f-inc', 'f-df', 'f-dt', 'f-tf', 'f-tt', 'f-name', 'f-pos', 'f-agency', 'f-pn', 'f-pp', 'f-ps', 'f-pd'];

// Fill-if-empty, never re-stamp: an entry's time is the record. Time To (f-tt) does re-stamp.
function autoDate(el, type) {
  if (el.value) return;
  const now = new Date();
  if (type === 'date') el.value = dateISO(now);
  else if (type === 'time') el.value = hhmmL(now);
  else el.value = stamp(now);
  persist();
}

function delButton(id) {
  return `<button type="button" class="del-btn" data-del="${id}" aria-label="Remove this row">&#10005;</button>`;
}

function makeRes(d) {
  rSeq++;
  const n = rSeq;
  const tr = document.createElement('tr');
  tr.id = `r${n}`;
  tr.innerHTML =
    `<td class="cn">${n}</td>`
    + `<td><input type="text" placeholder="First Last" value="${xv(d.name || '')}"></td>`
    + `<td><input type="text" placeholder="ICS Position" value="${xv(d.pos || '')}"></td>`
    + `<td><input type="text" placeholder="Home Agency (and Unit)" value="${xv(d.agency || '')}"></td>`
    + `<td class="cd">${delButton(`r${n}`)}</td>`;
  $('res-body').appendChild(tr);
}

function makeAct(d) {
  aSeq++;
  const n = aSeq;
  const tr = document.createElement('tr');
  tr.id = `a${n}`;
  tr.innerHTML =
    `<td class="cn">${n}</td>`
    + `<td class="cdt"><input type="text" data-stamp="datetime" placeholder="YYYYMMDD HHmmL" value="${xv(d.dt || '')}" title="Click an empty cell to stamp the current local date and time; type to change it"></td>`
    + `<td><textarea placeholder="Describe notable activity…" rows="2">${x(d.act || '')}</textarea></td>`
    + `<td class="cd">${delButton(`a${n}`)}</td>`;
  $('act-body').appendChild(tr);
  tr.querySelectorAll('textarea').forEach(ar);
}

function addRes() { makeRes({}); persist(); }
function addAct() { makeAct({}); persist(); }
function delRow(id) { const tr = $(id); if (tr) tr.remove(); persist(); }

function getRes() {
  return [...document.querySelectorAll('#res-body tr')].map((tr) => {
    const i = tr.querySelectorAll('input');
    return { name: i[0]?.value || '', pos: i[1]?.value || '', agency: i[2]?.value || '' };
  });
}

function getAct() {
  return [...document.querySelectorAll('#act-body tr')].map((tr) => ({
    dt: tr.querySelector('input')?.value || '',
    act: tr.querySelector('textarea')?.value || '',
  }));
}

function persist() {
  const d = {};
  HF.forEach((id) => { d[id] = $(id).value; });
  d.res = getRes(); d.act = getAct();
  store(STORE, d);
}

function load() {
  try {
    const raw = localStorage.getItem(STORE);
    if (!raw) return false;
    const d = JSON.parse(raw);
    HF.forEach((id) => { if (d[id] !== undefined) $(id).value = d[id]; });
    if (d.res && d.res.length) d.res.forEach((r) => makeRes(r));
    if (d.act && d.act.length) d.act.forEach((a) => makeAct(a));
    return true;
  } catch (e) { return false; }
}

function clearAll(ev) {
  if (!secondPress(ev, 'Clear all ICS 214 data?')) return;
  HF.forEach((id) => { $(id).value = ''; });
  $('res-body').innerHTML = '';
  $('act-body').innerHTML = '';
  rSeq = 0; aSeq = 0;
  try { localStorage.removeItem(STORE); } catch (e) { /* storage disabled */ }
  addRes(); addRes(); addRes();
  addAct(); addAct(); addAct();
}

function buildCSV() {
  const rows = [
    '# ICS 214 — Activity Log',
    `# Exported: ${new Date().toISOString()}`,
    '',
    '# HEADER',
    ['Incident Name', gv('f-inc')].map(cc).join(','),
    ['Op Period Date From', usDate('f-df') || gv('f-df')].map(cc).join(','),
    ['Op Period Date To', usDate('f-dt') || gv('f-dt')].map(cc).join(','),
    ['Op Period Time From', gv('f-tf')].map(cc).join(','),
    ['Op Period Time To', gv('f-tt')].map(cc).join(','),
    ['Name / Unit', gv('f-name')].map(cc).join(','),
    ['ICS Position', gv('f-pos')].map(cc).join(','),
    ['Home Agency', gv('f-agency')].map(cc).join(','),
    '',
    '# RESOURCES ASSIGNED',
    ['Name', 'ICS Position', 'Home Agency (and Unit)'].map(cc).join(','),
    ...getRes().map((r) => [r.name, r.pos, r.agency].map(cc).join(',')),
    '',
    '# ACTIVITY LOG',
    ['Date/Time', 'Notable Activities'].map(cc).join(','),
    ...getAct().map((a) => [a.dt, a.act].map(cc).join(',')),
    '',
    '# PREPARED BY',
    ['Name', gv('f-pn')].map(cc).join(','),
    ['Position/Title', gv('f-pp')].map(cc).join(','),
    ['Signature', gv('f-ps')].map(cc).join(','),
    ['Date/Time', gv('f-pd')].map(cc).join(','),
  ];
  return rows.join('\r\n');
}

function importCSV(text) {
  try {
    let section = '';
    const hdr = {}, res = [], act = [], prep = {};
    const HEADER_MAP = {
      'incident name': 'f-inc',
      'op period date from': 'f-df',
      'op period date to': 'f-dt',
      'op period time from': 'f-tf',
      'op period time to': 'f-tt',
      'name / unit': 'f-name',
      'ics position': 'f-pos',
      'home agency': 'f-agency',
    };
    const PREP_MAP = {
      name: 'f-pn', 'position/title': 'f-pp', signature: 'f-ps', 'date/time': 'f-pd',
    };
    let skipNext = false;
    parseCSV(text).forEach((fields) => {
      const trimmed = sectionOf(fields);
      if (trimmed) {
        if (trimmed === '# HEADER') section = 'header';
        else if (trimmed === '# RESOURCES ASSIGNED') { section = 'res'; skipNext = true; }
        else if (trimmed === '# ACTIVITY LOG') { section = 'act'; skipNext = true; }
        else if (trimmed === '# PREPARED BY') section = 'prep';
        return;
      }
      if (skipNext) { skipNext = false; return; }
      const key = (fields[0] || '').trim().toLowerCase();
      const val = (fields[1] || '').trim();
      if (section === 'header') { const id = HEADER_MAP[key]; if (id) hdr[id] = val; }
      else if (section === 'res') { if (fields.length >= 3) res.push({ name: fields[0].trim(), pos: fields[1].trim(), agency: fields[2].trim() }); }
      else if (section === 'act') { if (fields.length >= 2) act.push({ dt: fields[0].trim(), act: fields[1].trim() }); }
      else if (section === 'prep') { const id = PREP_MAP[key]; if (id) prep[id] = val; }
    });
    HF.forEach((id) => { $(id).value = ''; });
    $('res-body').innerHTML = '';
    $('act-body').innerHTML = '';
    rSeq = 0; aSeq = 0;
    Object.assign(hdr, prep);
    HF.forEach((id) => {
      if (hdr[id] === undefined) return;
      const el = $(id);
      el.value = el.type === 'date' ? isoDate(hdr[id]) : hdr[id];
    });
    res.forEach((r) => makeRes(r));
    act.forEach((a) => makeAct(a));
    if (!document.querySelector('#res-body tr')) { addRes(); addRes(); addRes(); }
    if (!document.querySelector('#act-body tr')) { addAct(); addAct(); addAct(); }
    persist();
    toast(`Imported: ${res.length} resource${res.length !== 1 ? 's' : ''}, `
      + `${act.length} activit${act.length !== 1 ? 'ies' : 'y'}`);
  } catch (err) {
    toast(`Import failed: ${err.message}`, true);
  }
}

// The filled FEMA PDF: { bytes, totalPages }. The template's two form pages hold 8 resources and
// 60 activities; a longer log takes as many such blocks as either table needs.
async function buildIcs214PdfBytes({ formOnly = false } = {}) {
  await pdfParts(TEMPLATE);
  const res = getRes(), act = getAct();
  const totalBlocks = Math.max(1,
    Math.ceil(act.length / PDF_MAX_ACT),
    Math.ceil(res.length / PDF_MAX_RES));

  async function buildBlock(blockIdx) {
    const raw = await pdfParts(TEMPLATE);
    const doc = await window.PDFLib.PDFDocument.load(raw, { ignoreEncryption: true });
    const form = doc.getForm();
    const font = await doc.embedFont(window.PDFLib.StandardFonts.Helvetica);
    function sf(name, val) { try { fillField(form, font, name, val); } catch (e) { /* field absent */ } }

    // The template has no page number field: the marker rides on the incident name.
    sf('ICS 214 1. Incident Name', totalBlocks > 1
      ? `${gv('f-inc')} (p.${blockIdx + 1}/${totalBlocks})` : gv('f-inc'));
    sf('ICS 214 2. Operational Period Date From:', usDate('f-df'));
    sf('ICS 214 2. Operational Period Date To:', usDate('f-dt'));
    sf('ICS 214 2. Operational Period TIme From:', gv('f-tf'));
    sf('ICS 214 2. Operational Period Time To:', gv('f-tt'));
    sf('ICS  214 3. Name', gv('f-name'));
    sf('ICS 214 4. ICS Position', gv('f-pos'));
    sf('ICS 214 5. Home Agency', gv('f-agency'));

    const resSlice = res.slice(blockIdx * PDF_MAX_RES, (blockIdx + 1) * PDF_MAX_RES);
    for (let i = 0; i < PDF_MAX_RES; i++) {
      const r = resSlice[i] || {};
      sf(`ICS 214 6. Resources Assigned - Name ${i + 1}`, r.name || '');
      sf(`ICS 214 6. Resources Assigned - ICS Position ${i + 1}`, r.pos || '');
      sf(`ICS 214 6. Resources Assigned - Home Agency ${i + 1}`, r.agency || '');
    }
    const actSlice = act.slice(blockIdx * PDF_MAX_ACT, (blockIdx + 1) * PDF_MAX_ACT);
    for (let i = 0; i < PDF_MAX_ACT; i++) {
      const a = actSlice[i] || {};
      sf(`ICS 214 7. Activity Log - Date/Time ${i + 1}`, a.dt || '');
      sf(`ICS 214 7. Activity Log - Notable Activities ${i + 1}`, a.act || '');
    }
    sf('ICS 214 8. Prepared by Name', gv('f-pn'));
    sf('ICS 214 8. Position/Title', gv('f-pp'));
    sf('ICS 214 8. Signature', gv('f-ps'));
    sf('ICS 214 8. Date/Time', gv('f-pd'));
    sf('ICS 214 8. Prepary by Name Page 2', gv('f-pn'));
    sf('ICS 214 8. Position/Title Page 2', gv('f-pp'));
    sf('ICS 214 8. Signature Page 2', gv('f-ps'));
    sf('ICS 214 8. Date/Time Page 2', gv('f-pd'));

    // Flatten before copying — an AcroField holds one value per field NAME, so
    // unflattened copies would all show block 1's rows.
    form.flatten();
    return doc;
  }

  // The form pages run together; the FEMA instructions come once, at the end.
  const blocks = [];
  for (let b = 0; b < totalBlocks; b++) blocks.push(await buildBlock(b));

  const out = await window.PDFLib.PDFDocument.create();
  for (const doc of blocks) {
    const pages = await out.copyPages(doc, [0, 1]);
    pages.forEach((pg) => out.addPage(pg));
  }
  // formOnly drops FEMA's instruction sheets - pages 2 and up of the template,
  // three of them here. Right to keep in a saved file, three wasted sheets on
  // every print.
  const first = blocks[0];
  if (!formOnly && first.getPageCount() > 2) {
    const tail = [...Array(first.getPageCount() - 2).keys()].map((i) => i + 2);
    (await out.copyPages(first, tail)).forEach((pg) => out.addPage(pg));
  }
  return { bytes: await out.save(), totalPages: totalBlocks };
}

function savePDF() {
  savePdf(() => buildIcs214PdfBytes(), `ics214-${new Date().toISOString().slice(0, 10)}.pdf`);
}

function printPDF() {
  printPdf(() => buildIcs214PdfBytes({ formOnly: true }), 'ICS 214', TEMPLATE);
}

// Server backup of this log: survives a cleared cache or a swapped device.
// Restore writes the snapshot into STORE and reloads, reusing the page's own
// hydrate path (avoids the append/duplicate quirks in load()).
function currentData() {
  persist();
  let d;
  try { d = JSON.parse(localStorage.getItem(STORE)); } catch (e) { return null; }
  return d && meaningful(d) ? d : null;
}

async function sendWinlink(winlink) {
  const d = {};
  HF.forEach((id) => { d[id] = gv(id); });
  WL.send(winlink, ics214Message(d, getRes(), getAct(), await WL.station()),
    'Add an incident name, resource, or activity first');
}

// Both tables are rebuilt: an activity log without its rows is not the log.
// Something typed on the log: an import replaces it.
function hasLog() {
  return HF.some((id) => gv(id).trim())
    || getRes().some((r) => r.name || r.pos || r.agency)
    || getAct().some((a) => a.dt || a.act);
}

function importWinlinkForm(ev) {
  if (hasLog() && !secondPress(ev, 'A Winlink form replaces the current log.')) return;
  WL.importForm(importIcs214, (res) => {
    HF.forEach((id) => { $(id).value = res.plan[id] !== undefined ? res.plan[id] : ''; });
    $('res-body').innerHTML = '';
    $('act-body').innerHTML = '';
    rSeq = 0; aSeq = 0;
    (res.plan.res.length ? res.plan.res : [{}]).forEach(makeRes);
    (res.plan.act.length ? res.plan.act : [{}]).forEach(makeAct);
    persist();
    toast(`Loaded ICS-214${res.sender ? ` from ${res.sender}` : ''}`);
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
      savePdf: { onClick: savePDF, title: 'Fill the official FEMA ICS 214 PDF and download a timestamped copy' },
      ...winlinkSlot(winlink, sendWinlink, 'Queue this log in the Winlink outbox as a message (text + RMS form attachment)'),
      saveStore: { title: 'Save this log into station storage so it survives a cleared browser cache or a swapped tablet' },
      loadStore: { title: 'Load a log previously saved into station storage' },
      print: { onClick: printPDF, title: 'Print the official FEMA ICS 214 PDF, filled from this form. Falls back to printing the page if pdf-lib or the template is missing' },
      exportCsv: {
        onClick: () => exportCsv(KIND, gv('f-inc') || 'log', buildCSV()),
        title: 'Export all form data as CSV into station storage',
      },
      importCsv: {
        onClick: (ev) => { if (!hasLog() || secondPress(ev, 'Import CSV replaces the current form.')) importCsvPrompt(KIND, importCSV); },
        title: 'Import a previously exported ICS 214 CSV from station storage',
      },
      importForm: {
        onClick: importWinlinkForm,
        title: "Load an ICS-214 received over Winlink: save the message's RMS_Express_Form XML attachment, then pick it here",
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
function wireTables() {
  ['res-body', 'act-body'].forEach((id) => {
    const body = $(id);
    body.addEventListener('input', (e) => {
      if (e.target.tagName === 'TEXTAREA') ar(e.target);
      persist();
    });
    body.addEventListener('click', (e) => {
      const del = e.target.closest('[data-del]');
      if (del) { delRow(del.dataset.del); return; }
      if (e.target.dataset.stamp) autoDate(e.target, e.target.dataset.stamp);
    });
  });
  $('add-res').addEventListener('click', addRes);
  $('add-act').addEventListener('click', addAct);
}

async function init() {
  const [winlink] = await Promise.all([WL.sender(), textsReady()]);
  wireToolbar(winlink);
  wireInstructions();
  wireTables();
  HF.forEach((id) => $(id).addEventListener('input', persist));
  // Time To re-stamps on purpose: see stampField() in /js/form-time.js.
  $('f-tt').addEventListener('mousedown', (e) => { stampField(e.currentTarget); persist(); });
  $('f-pd').addEventListener('click', (e) => autoDate(e.currentTarget, 'datetime'));
  load();
  // Defaults go into empty fields only, one by one, whatever load() restored. Time To stays
  // empty: the period has not ended.
  const now = new Date();
  ['f-df', 'f-dt'].forEach((id) => {
    const el = $(id);
    if (el && !el.value) el.value = dateISO(now);
  });
  const tfEl = $('f-tf');
  if (tfEl && !tfEl.value) tfEl.value = hhmmL(now);
  if (!document.querySelector('#res-body tr')) { addRes(); addRes(); addRes(); }
  if (!document.querySelector('#act-body tr')) { addAct(); addAct(); addAct(); }
  libStatus($('lib-status'), TEMPLATE);
}

init();
