// ICS-213 General Message (US pack). The form lives in localStorage under
// 'ics-213', is saved to and loaded from the station's forms store, exported
// and imported as CSV, and filled into the official FEMA ICS 213 PDF. It is
// sent over Winlink when the Winlink plugin is installed (../common/winlink.js)
// and a received one is read back from its RMS_Express_Form XML attachment.

import * as FB from '/js/form-backup.js';
import { render as renderToolbar } from '/js/form-toolbar.js';
import { dateISO, hhmmL } from '/js/form-time.js';
import { ready as textsReady, t } from '/js/texts.js';
import { $, ar, cc, exportCsv, fillField, gv, importCsvPrompt, isoDate, libStatus, meaningful, pdfParts, printPdf, savePdf, secondPress, sizeAskButtons, store, toast, usDate, wireInstructions } from '../common/ics.js';
import { parseCSV, sectionOf } from '../common/csv.js';
import { importIcs213 } from '../common/rms-form-import.js';
import { ics213Message, winlinkSlot } from '../common/rms-forms.js';
import * as WL from '../common/winlink.js';

const STORE = 'ics-213';
const KIND = 'ics-213';
const TEMPLATE = new URL('./ics_forms_213.pdf', import.meta.url);
const HF = ['f-inc', 'f-to', 'f-from', 'f-subj', 'f-date', 'f-time', 'f-msg',
  'f-appr-name', 'f-appr-sig', 'f-appr-pos',
  'f-reply', 'f-rep-name', 'f-rep-pos', 'f-rep-sig', 'f-rep-dt', 'f-form-dt'];

function persist() {
  const d = {};
  HF.forEach((id) => { const el = $(id); if (el) d[id] = el.value; });
  store(STORE, d);
}

function load() {
  try {
    const raw = localStorage.getItem(STORE);
    if (!raw) return false;
    const d = JSON.parse(raw);
    HF.forEach((id) => {
      const el = $(id);
      if (el && d[id] !== undefined) {
        el.value = d[id];
        if (el.tagName === 'TEXTAREA') ar(el);
      }
    });
    return true;
  } catch (e) { return false; }
}

function clearAll(ev) {
  if (!secondPress(ev, 'Clear all ICS 213 data?')) return;
  HF.forEach((id) => { const el = $(id); if (el) el.value = ''; });
  try { localStorage.removeItem(STORE); } catch (e) { /* storage disabled */ }
}

function buildCSV() {
  const rows = [
    '# ICS 213 — General Message',
    `# Exported: ${new Date().toISOString()}`,
    '',
    ['Field', 'Value'].join(','),
    ['Incident Name', gv('f-inc')].map(cc).join(','),
    ['To', gv('f-to')].map(cc).join(','),
    ['From', gv('f-from')].map(cc).join(','),
    ['Subject', gv('f-subj')].map(cc).join(','),
    ['Date', usDate('f-date') || gv('f-date')].map(cc).join(','),
    ['Time', gv('f-time')].map(cc).join(','),
    '',
    ['Message', gv('f-msg')].map(cc).join(','),
    '',
    '# APPROVED BY',
    ['Name', gv('f-appr-name')].map(cc).join(','),
    ['Signature', gv('f-appr-sig')].map(cc).join(','),
    ['Position/Title', gv('f-appr-pos')].map(cc).join(','),
    '',
    ['Reply', gv('f-reply')].map(cc).join(','),
    '',
    '# REPLIED BY',
    ['Name', gv('f-rep-name')].map(cc).join(','),
    ['Position/Title', gv('f-rep-pos')].map(cc).join(','),
    ['Signature', gv('f-rep-sig')].map(cc).join(','),
    ['Date/Time', gv('f-rep-dt')].map(cc).join(','),
    ['Form Date/Time', gv('f-form-dt')].map(cc).join(','),
  ];
  return rows.join('\r\n');
}

function setField(id, val) {
  const el = $(id);
  if (!el) return;
  // A date input takes YYYY-MM-DD; the CSV carries MM/DD/YYYY.
  el.value = el.type === 'date' ? isoDate(val) : val;
  if (el.tagName === 'TEXTAREA') ar(el);
}

function importCSV(text) {
  const map = {
    'Incident Name': 'f-inc', To: 'f-to', From: 'f-from', Subject: 'f-subj',
    Date: 'f-date', Time: 'f-time', Message: 'f-msg',
    Name: 'f-appr-name', Signature: 'f-appr-sig', 'Position/Title': 'f-appr-pos',
    Reply: 'f-reply',
  };
  // Track section for disambiguating repeated keys
  let section = '';
  for (const parts of parseCSV(text)) {
    const line = sectionOf(parts);
    if (line) {
      if (line.includes('APPROVED')) section = 'appr';
      else if (line.includes('REPLIED')) section = 'rep';
      continue;
    }
    if (parts.length < 2) continue;
    const key = parts[0], val = parts.slice(1).join(',');
    if (section === 'rep') {
      if (key === 'Name') setField('f-rep-name', val);
      else if (key === 'Position/Title') setField('f-rep-pos', val);
      else if (key === 'Signature') setField('f-rep-sig', val);
      else if (key === 'Date/Time') setField('f-rep-dt', val);
      else if (key === 'Form Date/Time') setField('f-form-dt', val);
    } else if (section === 'appr') {
      if (key === 'Name') setField('f-appr-name', val);
      else if (key === 'Signature') setField('f-appr-sig', val);
      else if (key === 'Position/Title') setField('f-appr-pos', val);
      else if (key === 'Reply') setField('f-reply', val);       // the export writes it in this section
    } else if (map[key]) setField(map[key], val);
  }
  persist();
  toast('✓ CSV imported');
}

// The official FEMA PDF, filled: for Save PDF and Print. formOnly keeps page 0, without the
// FEMA instruction sheet, copied into a fresh document.
async function buildIcs213PdfBytes({ formOnly = false } = {}) {
  const raw = await pdfParts(TEMPLATE);
  const pdfDoc = await window.PDFLib.PDFDocument.load(raw, { ignoreEncryption: true });
  const form = pdfDoc.getForm();
  const font = await pdfDoc.embedFont(window.PDFLib.StandardFonts.Helvetica);
  function sf(name, val) {
    try { fillField(form, font, name, val); } catch (e) { /* field absent */ }
  }
  sf('ICS 213 1. Incident Name', gv('f-inc'));
  sf('ICS 213 2. To', gv('f-to'));
  sf('ICS 213 3. From', gv('f-from'));
  sf('ICS 213 4. Subject', gv('f-subj'));
  sf('ICS 213 5. Date', usDate('f-date'));
  sf('ICS 213 6. Time', gv('f-time'));
  sf('ICS 213 7. Message', gv('f-msg'));
  sf('ICS 213 8. Approved by Name', gv('f-appr-name'));
  sf('ICS 213 8. Approved by Signature', gv('f-appr-sig'));
  sf('ICS 213 8. Position/Title', gv('f-appr-pos'));
  sf('ICS 213 9. Reply', gv('f-reply'));
  sf('ICS 213 10. Replied by Name', gv('f-rep-name'));
  sf('ICS 213 10. Position/Title', gv('f-rep-pos'));
  sf('ICS 213 10. Replied by Signature', gv('f-rep-sig'));
  sf('ICS 213 10. Date/Time', gv('f-rep-dt'));
  form.flatten();

  if (formOnly && pdfDoc.getPageCount() > 1) {
    const out = await window.PDFLib.PDFDocument.create();
    const [page] = await out.copyPages(pdfDoc, [0]);
    out.addPage(page);
    return { bytes: await out.save(), totalPages: 1 };
  }
  return { bytes: await pdfDoc.save(), totalPages: 1 };
}

function savePDF() {
  savePdf(() => buildIcs213PdfBytes(), `ics213-${new Date().toISOString().slice(0, 10)}.pdf`);
}

function printPDF() {
  printPdf(() => buildIcs213PdfBytes({ formOnly: true }), 'ICS 213', TEMPLATE);
}

// Server backup of this form: survives a cleared cache or a swapped device.
// Restore writes the snapshot into STORE and reloads, reusing the page's own
// hydrate path.
function currentData() {
  persist();
  let d;
  try { d = JSON.parse(localStorage.getItem(STORE)); } catch (e) { return null; }
  return d && meaningful(d) ? d : null;
}

function fields() {
  const d = {};
  HF.forEach((id) => { d[id] = gv(id); });
  return d;
}

async function sendWinlink(winlink) {
  WL.send(winlink, ics213Message(fields(), await WL.station()), 'Add a subject or message first');
}

function importWinlinkForm(ev) {
  if (HF.some((id) => gv(id).trim()) && !secondPress(ev, 'A Winlink form replaces the current form.')) return;
  WL.importForm(importIcs213, (res) => {
    HF.forEach((id) => {
      const el = $(id);
      if (!el) return;
      el.value = res.plan[id] !== undefined ? res.plan[id] : '';
      if (el.tagName === 'TEXTAREA') ar(el);
    });
    persist();
    toast(`Loaded ICS-213${res.sender ? ` from ${res.sender}` : ''}`);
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
      savePdf: { onClick: savePDF, title: 'Fill the official FEMA ICS 213 PDF and download a timestamped copy' },
      ...winlinkSlot(winlink, sendWinlink, 'Queue this form in the Winlink outbox as a message (text + RMS form attachment)'),
      saveStore: { title: 'Save this form into station storage so it survives a cleared browser cache or a swapped tablet' },
      loadStore: { title: 'Load a form previously saved into station storage' },
      print: { onClick: printPDF, title: 'Print the official FEMA ICS 213 PDF, filled from this form. Falls back to printing the page if pdf-lib or the template is missing' },
      exportCsv: {
        onClick: () => exportCsv(KIND, gv('f-inc') || 'message', buildCSV()),
        title: 'Export all form data as CSV into station storage',
      },
      importCsv: {
        onClick: () => importCsvPrompt(KIND, importCSV),
        title: 'Import a previously exported ICS 213 CSV from station storage',
      },
      importForm: {
        onClick: importWinlinkForm,
        title: "Load an ICS-213 received over Winlink: save the message's RMS_Express_Form XML attachment, then pick it here",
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

async function init() {
  const [winlink] = await Promise.all([WL.sender(), textsReady()]);
  wireToolbar(winlink);
  wireInstructions();
  HF.forEach((id) => { const el = $(id); if (el) el.addEventListener('input', persist); });
  ['f-msg', 'f-reply'].forEach((id) => $(id).addEventListener('input', (e) => ar(e.target)));
  load();
  // Defaults go into empty fields only, one by one, whatever load() restored.
  const now = new Date();
  const dateEl = $('f-date');
  if (dateEl && !dateEl.value) dateEl.value = dateISO(now);
  const timeEl = $('f-time');
  if (timeEl && !timeEl.value) timeEl.value = hhmmL(now);
  libStatus($('lib-status'), TEMPLATE);
}

init();
