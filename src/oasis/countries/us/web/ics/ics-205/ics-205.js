// ICS-205 Incident Radio Communications Plan (US pack). The plan lives in
// localStorage under 'ics-205-v2' (an older 'ics-205' is still read when there
// is none), is saved to and loaded from the station's forms store, exported and
// imported as CSV, filled into the official FEMA ICS 205 PDF, and can take its
// channels from a CHIRP frequency plan: the station's chirp folder or a file on
// this machine. It is sent over Winlink when the Winlink plugin is installed
// (../common/winlink.js) and a received one is read back from its
// RMS_Express_Form XML attachment or, failing that, its text body.

import * as FB from '/js/form-backup.js';
import { render as renderToolbar } from '/js/form-toolbar.js';
import { dateISO, hhmmL, stamp, stampField } from '/js/form-time.js';
import { ready as textsReady, t } from '/js/texts.js';
import { $, ar, cc, exportCsv, fileStamp, fillField, gv, importCsvPrompt, isoDate, libStatus, pdfParts, printPdf, savePdf, secondPress, sizeAskButtons, store, toast, usDate, wireInstructions, x, xv } from '../common/ics.js';
import * as Chirp from '../common/chirp.js';
import { parseCSV, sectionOf } from '../common/csv.js';
import { importIcs205 } from '../common/rms-form-import.js';
import { ics205Message, winlinkSlot } from '../common/rms-forms.js';
import * as WL from '../common/winlink.js';

// ─── Constants ──────────────────────────────────────────────────────────────
const STORE = 'ics-205-v2';
const KIND = 'ics-205';
const TEMPLATE = new URL('./ics_forms_205.pdf', import.meta.url);
const PDF_ROWS_PER_PAGE = 8;  // FEMA template has 8 channel rows per page
const PDF_MAX_ROWS = PDF_ROWS_PER_PAGE; // alias kept for overflow-note display
let chSeq = 0;
let chirpPlan = null; // null = no plan loaded; array = CHIRP channels

const HF = ['f-inc', 'f-dp', 'f-tp', 'f-df', 'f-dt', 'f-tf', 'f-tt', 'f-special', 'f-pn', 'f-ps', 'f-pg', 'f-pd'];

const fmtDate = usDate;

function formHasData() {
  if (HF.some((id) => { const el = $(id); return el && el.value.trim(); })) return true;
  return getCh().some((c) => c.zone || c.ch || c.func || c.name || c.assignment || c.rxfreq || c.txfreq
    || c.rxtone || c.txtone || c.mode || c.remarks);
}

// Replace the entire form with a plan object {f-*, channels:[…]} — the same shape
// persist() stores and the station's forms store keeps.
function applyPlan(plan) {
  $('ch-body').innerHTML = '';
  chSeq = 0;
  HF.forEach((id) => { const el = $(id); if (el) el.value = plan[id] !== undefined ? plan[id] : ''; });
  const ta = $('f-special');
  if (ta) ar(ta);
  (plan.channels || []).forEach((c) => makeCh(c));
  if (!document.querySelector('#ch-body tr')) { for (let i = 0; i < 8; i++) addCh(); }
  updateOverflowNote();
  persist();
}

// ─── Select cells: a fixed list, or Custom with a box of its own ─────────────
// The option VALUES are the form's own words: they go into the PDF and the CSV.
const FUNC_OPTS = ['Command', 'Tactical', 'Ground-to-Air', 'Air-to-Air', 'Support', 'Dispatch'];
const ASSIGN_OPTS = ['Branch', 'Division', 'Group', 'Section', 'Command', 'Air Ops', 'Logistics', 'Operations', 'Planning'];
const MODE_OPTS = [{ v: 'A', l: 'Analog' }, { v: 'D', l: 'Digital' }, { v: 'M', l: 'Mixed' }];

function selectCell(field, val, opts, blank, placeholder) {
  const values = opts.map((o) => (typeof o === 'string' ? o : o.v));
  const isCustom = val !== '' && !values.includes(val);
  const selVal = isCustom ? 'Custom' : val;
  const options = [{ v: '', l: blank }, ...opts.map((o) => (typeof o === 'string' ? { v: o, l: o } : o))]
    .map((o) => `<option value="${xv(o.v)}"${selVal === o.v ? ' selected' : ''}>${x(o.l)}</option>`).join('')
    + `<option value="Custom"${selVal === 'Custom' ? ' selected' : ''}>Custom…</option>`;
  const customDisplay = isCustom ? '' : 'display:none';
  return `<select data-field="${field}-sel" data-custom="1">${options}</select>`
    + `<input type="text" data-field="${field}-custom" class="fn-custom" placeholder="${xv(placeholder)}" value="${xv(isCustom ? val : '')}" style="${customDisplay}">`;
}

const makeFuncCell = (val) => selectCell('func', val, FUNC_OPTS, '-', 'Enter function…');
const makeAssignCell = (val) => selectCell('assign', val, ASSIGN_OPTS, '—', 'Enter assignment…');
const makeModeCell = (val) => selectCell('mode', val, MODE_OPTS, '—', 'Enter mode…');

// Show the Custom box when Custom is picked.
function customSel(sel) {
  const inp = sel.nextElementSibling;
  if (inp) { inp.style.display = sel.value === 'Custom' ? '' : 'none'; }
}

// ─── CHIRP Frequency Plan ────────────────────────────────────────────────────
// The station's chirp folder (data/user/chirp) first; the footer offers a file
// on the machine this browser runs on. Server-side read; nothing is uploaded.
function loadChirpPrompt() {
  FB.openBrowser(async (path) => {
    try { applyChirpText(await FB.readTree('chirp', path)); } catch (err) {
      toast(`Load failed: ${err.message}`, true);
    }
  }, {
    root: 'chirp',
    title: 'Load a frequency plan (CHIRP)',
    accept: '.csv',
    actions: [{
      label: 'Browse local files…',
      onClick: (close) => { close(); FB.pickLocal((text) => applyChirpText(text), '.csv'); },
    }],
  });
}

function applyChirpText(text) {
  try {
    const plan = parseChirpCSV(text);
    if (!plan) return;
    chirpPlan = plan;
    // Update column header
    const th = document.querySelector('th.c-name');
    if (th) th.classList.add('plan-loaded');
    // Rebuild name cell on every existing row
    document.querySelectorAll('#ch-body tr').forEach((tr) => {
      const nameEl = tr.querySelector('[data-field="name"]');
      const cur = nameEl ? nameEl.value : '';
      const td = tr.querySelector('td.c-name');
      if (td) {
        td.innerHTML = makeNameCell(cur);
        // Auto-apply if name already matches a plan entry
        if (cur) {
          const idx = chirpPlan.findIndex((ch) => ch.name === cur);
          if (idx >= 0) {
            const sel = td.querySelector('[data-field="name-sel"]');
            if (sel) { sel.value = idx; applyChirpChannel(sel); }
          }
        }
      }
    });
    toast(`✓ Frequency plan loaded: ${plan.length} channel${plan.length === 1 ? '' : 's'}`);
  } catch (err) {
    toast(`Failed to load plan: ${err.message}`, true);
  }
}

// The shared parser with this page's convention: an array, or null once the toast is up.
function parseChirpCSV(text) {
  const parsed = Chirp.parse(text);
  if (parsed.error) { toast(parsed.error, true); return null; }
  return parsed.channels;
}

function chirpFmtFreq(mhz, chirpMode) {
  if (mhz === '') return '';
  const bw = chirpMode === 'NFM' ? 'N' : 'W';
  return `${parseFloat(mhz).toFixed(4)} ${bw}`;
}

function makeNameCell(val) {
  if (!chirpPlan) {
    return `<input type="text" data-field="name" value="${xv(val)}">`;
  }
  const matchIdx = chirpPlan.findIndex((ch) => ch.name === val);
  const opts = [
    `<option value="">pick channel</option>`,
    ...chirpPlan.map((ch, i) => `<option value="${i}"${i === matchIdx ? ' selected' : ''}>${x(ch.name)}</option>`),
  ].join('');
  return `<select data-field="name-sel">${opts}</select>`
    + `<input type="hidden" data-field="name" value="${xv(val)}">`;
}

function applyChirpChannel(sel) {
  const idx = parseInt(sel.value, 10);
  if (isNaN(idx) || idx < 0 || idx >= chirpPlan.length) return;
  const ch = chirpPlan[idx];
  const tr = sel.closest('tr');
  const set = (field, val) => { const el = tr.querySelector(`[data-field="${field}"]`); if (el) el.value = val; };

  // Update hidden name input
  set('name', ch.name);

  // CH # = CHIRP location number
  set('ch', ch.location);
  const rxFreq = chirpFmtFreq(ch.frequency, ch.chirpMode);
  const txFreq = chirpFmtFreq(Chirp.transmitMHz(ch), ch.chirpMode);
  const tone = Chirp.tones(ch);

  // Prefilled from the plan, never locked: the operator may type over any of them.
  set('rxfreq', rxFreq);
  set('txfreq', txFreq);
  set('rxtone', tone.rx);
  set('txtone', tone.tx);

  // Mode
  const modeMap = { FM: 'A', NFM: 'A', DV: 'D', 'D-STAR': 'D', DMR: 'D', P25: 'D', DSTAR: 'D' };
  const modeVal = modeMap[ch.chirpMode] || 'A';
  const modeSel = tr.querySelector('[data-field="mode-sel"]');
  if (modeSel) {
    modeSel.value = modeVal;
    const modeCustom = modeSel.nextElementSibling;
    if (modeCustom) modeCustom.style.display = 'none';
  }

  // Remarks (editable)
  set('remarks', ch.comment);
}

// ─── Channel row management ──────────────────────────────────────────────────
function makeCh(d) {
  chSeq++;
  const n = chSeq;
  const tr = document.createElement('tr');
  tr.id = `ch${n}`;
  if (n > PDF_MAX_ROWS) tr.classList.add('row-overflow');
  const freqPh = 'xxx.xxxx N/W';

  tr.innerHTML =
    `<td class="cn">${n}</td>`
    + `<td class="c-zone"><input type="text" data-field="zone" value="${xv(d.zone || '')}"></td>`
    + `<td class="c-ch"><input type="text" data-field="ch" value="${xv(d.ch || '')}"></td>`
    + `<td class="c-func">${makeFuncCell(d.func || '')}</td>`
    + `<td class="c-name">${makeNameCell(d.name || '')}</td>`
    + `<td class="c-assign">${makeAssignCell(d.assignment || '')}</td>`
    + `<td class="c-freq"><input type="text" data-field="rxfreq" placeholder="${freqPh}" value="${xv(d.rxfreq || '')}"></td>`
    + `<td class="c-tone"><input type="text" data-field="rxtone" value="${xv(d.rxtone || '')}"></td>`
    + `<td class="c-freq"><input type="text" data-field="txfreq" placeholder="${freqPh}" value="${xv(d.txfreq || '')}"></td>`
    + `<td class="c-tone"><input type="text" data-field="txtone" value="${xv(d.txtone || '')}"></td>`
    + `<td class="c-mode">${makeModeCell(d.mode || '')}</td>`
    + `<td class="c-rem"><input type="text" data-field="remarks" value="${xv(d.remarks || '')}"></td>`
    + `<td class="cd"><button type="button" class="del-btn" data-del="ch${n}" aria-label="Remove this row">&#10005;</button></td>`;

  $('ch-body').appendChild(tr);
  // If CHIRP plan is loaded and name matches, auto-apply
  if (chirpPlan && d.name) {
    const matchIdx = chirpPlan.findIndex((ch) => ch.name === d.name);
    if (matchIdx >= 0) {
      const sel = tr.querySelector('[data-field="name-sel"]');
      if (sel) { sel.value = matchIdx; applyChirpChannel(sel); }
    }
  }
  updateOverflowNote();
}

function addCh() {
  // Hard cap at one FEMA page (8 channel rows): more would need the PDF paginated,
  // so the operator starts a new plan and numbers it with the IAP Page field.
  if (document.querySelectorAll('#ch-body tr').length >= PDF_ROWS_PER_PAGE) {
    toast('8 channels is the most one ICS-205 page holds: start a new plan for the next set and bump the IAP Page number (page 2).', true);
    return;
  }
  makeCh({}); persist();
}

function delRow(id) {
  const tr = $(id);
  if (tr) tr.remove();
  updateOverflowNote();
  persist();
}

function updateOverflowNote() {
  const count = document.querySelectorAll('#ch-body tr').length;
  $('overflow-note').classList.toggle('visible', count > PDF_MAX_ROWS);
}

function getCh() {
  return [...document.querySelectorAll('#ch-body tr')].map((tr) => {
    const fv = (f) => tr.querySelector(`[data-field="${f}"]`)?.value || '';
    const funcSel = fv('func-sel');
    const assignSel = fv('assign-sel');
    const modeSel = fv('mode-sel');
    return {
      zone: fv('zone'),
      ch: fv('ch'),
      func: funcSel === 'Custom' ? fv('func-custom') : funcSel,
      name: fv('name'),
      assignment: assignSel === 'Custom' ? fv('assign-custom') : assignSel,
      rxfreq: fv('rxfreq'),
      rxtone: fv('rxtone'),
      txfreq: fv('txfreq'),
      txtone: fv('txtone'),
      mode: modeSel === 'Custom' ? fv('mode-custom') : modeSel,
      remarks: fv('remarks'),
    };
  });
}

// ─── Persistence (localStorage) ─────────────────────────────────────────────
function formData() {
  const d = {};
  HF.forEach((id) => { const el = $(id); if (el) d[id] = el.value; });
  d.channels = getCh();
  return d;
}

function persist() { store(STORE, formData()); }

function load() {
  try {
    const raw = localStorage.getItem(STORE);
    // Also try the older key, from the form's first version
    const rawOld = !raw ? localStorage.getItem('ics-205') : null;
    const src = raw || rawOld;
    if (!src) return;
    const d = JSON.parse(src);
    HF.forEach((id) => {
      const el = $(id);
      if (el && d[id] !== undefined) el.value = d[id];
    });
    const ta = $('f-special');
    if (ta) ar(ta);
    if (d.channels && d.channels.length) d.channels.forEach((c) => makeCh(c));
  } catch (e) { /* a corrupt store starts a blank plan */ }
}

// ─── PDF Save ────────────────────────────────────────────────────────────────
// Build the filled FEMA ICS 205 PDF and return { bytes, totalPages }. Shared by
// the Save PDF download and Print.
// Throws on missing pdf-lib / template so callers can surface the message.
// formOnly=true drops the two FEMA instruction pages, keeping just the filled
// landscape form page(s), for printing. The Save-PDF download passes false to
// keep the complete official form. (Never sent over Winlink: too large for 1200 baud.)
async function buildIcs205PdfBytes({ formOnly = false } = {}) {
  await pdfParts(TEMPLATE);
  const { PDFDocument } = window.PDFLib;
  const channels = getCh();
  const totalPages = Math.max(1, Math.ceil(channels.length / PDF_ROWS_PER_PAGE));

  // Helper: load a fresh copy of the template and fill one page's worth of rows.
  // pageIdx is 0-based; rows are channels[pageIdx*8 .. pageIdx*8+7].
  async function buildPage(pageIdx) {
    const pdfBytes = await pdfParts(TEMPLATE);
    const doc = await PDFDocument.load(pdfBytes);
    const form = doc.getForm();
    const font = await doc.embedFont(window.PDFLib.StandardFonts.Helvetica);

    function set(fieldName, value) {
      try {
        fillField(form, font, fieldName, value);
      } catch (e) {
        console.warn('ICS-205 PDF: field not found:', fieldName);
      }
    }

    // Header fields on every page
    set('ICS 205 1. Incident Name', gv('f-inc'));
    set('ICS 205 2. Date Prepared', fmtDate('f-dp'));
    set('ICS 205 2. Time Prepared', gv('f-tp'));
    set('ICS 205 3. Operational Period Date From:', fmtDate('f-df'));
    set('ICS 205 3. Operational Period Date To:', fmtDate('f-dt'));
    set('ICS 205 3. Operational Period Time From:', gv('f-tf'));
    set('ICS 205 3. Operational Period Time To:', gv('f-tt'));

    // Channel rows for this page (template slots 1–8)
    const base = pageIdx * PDF_ROWS_PER_PAGE;
    for (let slot = 0; slot < PDF_ROWS_PER_PAGE; slot++) {
      const ch = channels[base + slot];
      const n = slot + 1; // template field index (1-based)
      if (ch) {
        set(`ICS 205 4. Zone Grp. ${n}`, ch.zone);
        set(`ICS 205 4. Ch # ${n}`, ch.ch);
        set(`ICS 205 4. Function ${n}`, ch.func);
        set(`ICS 205 4. Channel Name/Trunked Radio System Talkgroup ${n}`, ch.name);
        set(`ICS 205 4. Assignment ${n}`, ch.assignment);
        set(`ICS 205 4. RX Freq N or W ${n}`, ch.rxfreq);
        set(`ICS 205 4. RX Tone/NAC ${n}`, ch.rxtone);
        set(`ICS 205 4. TX Freq N or W ${n}`, ch.txfreq);
        set(`ICS 205 4. TX N or W ${n}`, ch.txtone);
        set(`ICS 205 4. Mode (A, D, or M) ${n}`, ch.mode);
        set(`ICS 205 4. Remarks ${n}`, ch.remarks);
      }
    }

    // Footer fields: page number annotation + prepared-by on every page
    const pageLabel = totalPages > 1 ? `${gv('f-pg')} (p.${pageIdx + 1}/${totalPages})` : gv('f-pg');
    set('ICS 205 5. Special Instructions', gv('f-special'));
    set('ICS 205 6. Prepared by', gv('f-pn'));
    set('ICS 205 6. Signature', gv('f-ps'));
    set('ICS 205 6. Date/Time', gv('f-pd'));
    set('ICS 205 IAP Page', pageLabel);

    // Flatten form fields so pdf-lib can copy the page cleanly
    form.flatten();
    return doc;
  }

  if (formOnly) {
    // Copied into a fresh document: removePage would keep the instruction pages' fonts.
    const out = await PDFDocument.create();
    for (let p = 0; p < totalPages; p++) {
      const pageDoc = await buildPage(p);
      const [formPage] = await out.copyPages(pageDoc, [0]);   // page 0 = the form
      out.addPage(formPage);
    }
    return { bytes: await out.save(), totalPages };
  }

  // Every filled form page, then the FEMA instructions once, so the plan reads straight through.
  const pageDocs = [];
  for (let p = 0; p < totalPages; p++) pageDocs.push(await buildPage(p));

  const out = await PDFDocument.create();
  for (const doc of pageDocs) {
    const [formPage] = await out.copyPages(doc, [0]);   // page 0 = the form
    out.addPage(formPage);
  }
  const first = pageDocs[0];
  if (first.getPageCount() > 1) {
    const tail = [...Array(first.getPageCount() - 1).keys()].map((i) => i + 1);
    (await out.copyPages(first, tail)).forEach((pg) => out.addPage(pg));
  }
  return { bytes: await out.save(), totalPages };
}

function savePDF() {
  savePdf(() => buildIcs205PdfBytes(), `ICS-205-${fileStamp()}.pdf`);
}

// formOnly: the full document appends FEMA's instruction pages, which is right
// for a saved file and wrong for a print.
function printPDF() {
  printPdf(() => buildIcs205PdfBytes({ formOnly: true }), 'ICS 205', TEMPLATE);
}

// ─── CSV Export ──────────────────────────────────────────────────────────────
function buildCSV() {
  const hdr = ['Zone/Grp', 'Ch #', 'Function', 'Channel Name/Talkgroup', 'Assignment',
    'RX Freq (N/W)', 'RX Tone/NAC', 'TX Freq (N/W)', 'TX Tone/NAC', 'Mode', 'Remarks'];
  const rows = [
    '# ICS 205 — Incident Radio Communications Plan',
    `# Exported: ${new Date().toISOString()}`,
    '',
    '# HEADER',
    ['Incident Name', gv('f-inc')].map(cc).join(','),
    ['Date Prepared', fmtDate('f-dp')].map(cc).join(','),
    ['Time Prepared', gv('f-tp')].map(cc).join(','),
    ['Op Period Date From', fmtDate('f-df')].map(cc).join(','),
    ['Op Period Date To', fmtDate('f-dt')].map(cc).join(','),
    ['Op Period Time From', gv('f-tf')].map(cc).join(','),
    ['Op Period Time To', gv('f-tt')].map(cc).join(','),
    '',
    '# BASIC RADIO CHANNEL USE',
    hdr.map(cc).join(','),
    ...getCh().map((c) => [c.zone, c.ch, c.func, c.name, c.assignment, c.rxfreq, c.rxtone, c.txfreq, c.txtone,
      c.mode, c.remarks].map(cc).join(',')),
    '',
    '# SPECIAL INSTRUCTIONS',
    cc(gv('f-special')),
    '',
    '# PREPARED BY',
    ['Name', gv('f-pn')].map(cc).join(','),
    ['Signature', gv('f-ps')].map(cc).join(','),
    ['IAP Page', gv('f-pg')].map(cc).join(','),
    ['Date/Time', gv('f-pd')].map(cc).join(','),
  ];
  return rows.join('\r\n');
}

// ─── CSV Import ──────────────────────────────────────────────────────────────
function setField(id, val) {
  const el = $(id);
  // A date input takes YYYY-MM-DD; the CSV carries MM/DD/YYYY.
  if (el) el.value = el.type === 'date' ? isoDate(val) : val;
}

function applyImportedCSV(text) {
  try {
    let mode = '';
    const channelRows = [];
    let hdrSkipped = false;

    for (const cols of parseCSV(text)) {
      const line = sectionOf(cols);
      if (line) {
        if (line === '# HEADER') mode = 'header';
        else if (line === '# BASIC RADIO CHANNEL USE') mode = 'channels';
        else if (line === '# SPECIAL INSTRUCTIONS') mode = 'special';
        else if (line === '# PREPARED BY') mode = 'prepby';
        continue;
      }
      if (mode === 'header') {
        const key = cols[0], val = cols[1] || '';
        if (key === 'Incident Name') setField('f-inc', val);
        else if (key === 'Date Prepared') setField('f-dp', val);
        else if (key === 'Time Prepared') setField('f-tp', val);
        else if (key === 'Op Period Date From') setField('f-df', val);
        else if (key === 'Op Period Date To') setField('f-dt', val);
        else if (key === 'Op Period Time From') setField('f-tf', val);
        else if (key === 'Op Period Time To') setField('f-tt', val);
      } else if (mode === 'channels') {
        if (!hdrSkipped) { hdrSkipped = true; continue; } // skip header row
        channelRows.push({
          zone: cols[0] || '', ch: cols[1] || '', func: cols[2] || '',
          name: cols[3] || '', assignment: cols[4] || '',
          rxfreq: cols[5] || '', rxtone: cols[6] || '',
          txfreq: cols[7] || '', txtone: cols[8] || '',
          mode: cols[9] || '', remarks: cols[10] || '',
        });
      } else if (mode === 'special') {
        setField('f-special', cols[0]);
        const ta = $('f-special');
        if (ta) ar(ta);
      } else if (mode === 'prepby') {
        const key = cols[0], val = cols[1] || '';
        if (key === 'Name') setField('f-pn', val);
        else if (key === 'Signature') setField('f-ps', val);
        else if (key === 'IAP Page') setField('f-pg', val);
        else if (key === 'Date/Time') setField('f-pd', val);
      }
    }

    // Rebuild channel table
    $('ch-body').innerHTML = '';
    chSeq = 0;
    channelRows.forEach((r) => makeCh(r));
    if (!channelRows.length) for (let i = 0; i < 8; i++) addCh();

    persist();
    toast('✓ CSV imported');
  } catch (err) {
    toast(`Import failed: ${err.message}`, true);
  }
}

// ─── Utilities ───────────────────────────────────────────────────────────────
function clearAll(ev) {
  if (!secondPress(ev, 'Clear all ICS 205 data?')) return;
  HF.forEach((id) => { const el = $(id); if (el) el.value = ''; });
  $('ch-body').innerHTML = '';
  chSeq = 0;
  chirpPlan = null;
  const nameTh = document.querySelector('th.c-name');
  if (nameTh) nameTh.classList.remove('plan-loaded');
  try { localStorage.removeItem(STORE); } catch (e) { /* storage disabled */ }
  for (let i = 0; i < 8; i++) addCh();
  updateOverflowNote();
}

// ─── Winlink ─────────────────────────────────────────────────────────────────
async function sendWinlink(winlink) {
  WL.send(winlink, ics205Message(formData(), getCh(), await WL.station()),
    'Add an incident name or at least one channel first');
}

function importWinlinkForm(ev) {
  if (formHasData() && !secondPress(ev, 'A Winlink form replaces the current form.')) return;
  WL.importForm(importIcs205, (res) => {
    applyPlan(res.plan);
    const how = res.source === 'body' ? ' (from the message text)' : '';
    toast(`Loaded ICS-205${res.sender ? ` from ${res.sender}` : ''}${how}`);
  });
}

// ─── Action row ──────────────────────────────────────────────────────────────
// Slot order, grouping, separators and the shared labels live in
// /js/form-toolbar.js — this page only declares what it has and what the
// buttons do. ICS-205 is the canonical row plus the frequency-plan slot.
function wireToolbar(winlink) {
  renderToolbar({
    mount: '.actions',
    t,
    noun: 'Form',
    slots: {
      savePdf: { onClick: savePDF, title: 'Fill the official FEMA ICS 205 PDF and download a timestamped copy' },
      ...winlinkSlot(winlink, sendWinlink, 'Queue this plan in the Winlink outbox as a message (text body + RMS form XML)'),
      saveStore: { title: 'Save this plan as JSON into station storage so it survives on the station' },
      loadStore: { title: 'Load a previously saved ICS-205 plan from station storage' },
      print: { onClick: printPDF, title: 'Print the official FEMA ICS 205 PDF, filled from this form. Falls back to printing the page if pdf-lib or the template is missing' },
      exportCsv: {
        onClick: () => exportCsv(KIND, gv('f-inc') || 'plan', buildCSV()),
        title: 'Export all form data as CSV into station storage',
      },
      importCsv: {
        onClick: () => importCsvPrompt(KIND, (text) => applyImportedCSV(text)),
        title: 'Import a previously exported ICS 205 CSV from station storage',
      },
      importForm: {
        onClick: importWinlinkForm,
        title: "Load an ICS-205 received over Winlink: save the message's RMS_Express_Form XML attachment, then pick it here",
      },
      extra: { label: 'Load Frequency Plan', onClick: loadChirpPrompt, title: 'Load a CHIRP radio programming CSV: channel names become a dropdown, and frequencies and tones are prefilled and stay editable' },
      clear: { onClick: clearAll, title: 'Clear all form data, unload any frequency plan, and reset to a blank form' },
    },
  });
  // Saved as JSON into the station's ICS-205 folder, the same shape persist()
  // stores, so a load is applyPlan() of what comes back.
  sizeAskButtons();
  FB.attach({
    kind: KIND,
    saveButton: $('fb-save'),
    restoreButton: $('fb-restore'),
    label: () => gv('f-inc') || 'plan',
    hasData: formHasData,
    getData: () => (formHasData() ? { ...formData(), _saved: new Date().toISOString() } : null),
    applyData: (plan) => applyPlan(plan),
  });
}

// The rows are built as markup, so their events are taken at the table.
function wireTable() {
  const body = $('ch-body');
  body.addEventListener('input', (e) => {
    if (e.target.dataset.custom) customSel(e.target);
    persist();
  });
  body.addEventListener('change', (e) => {
    if (e.target.dataset.field === 'name-sel') { applyChirpChannel(e.target); persist(); }
  });
  body.addEventListener('click', (e) => {
    const del = e.target.closest('[data-del]');
    if (del) delRow(del.dataset.del);
  });
  $('add-ch').addEventListener('click', addCh);
}

// ─── Init ────────────────────────────────────────────────────────────────────
async function init() {
  const [winlink] = await Promise.all([WL.sender(), textsReady()]);
  wireToolbar(winlink);
  wireInstructions();
  wireTable();
  HF.forEach((id) => {
    const el = $(id);
    if (el) el.addEventListener('input', persist);
  });
  $('f-special').addEventListener('input', (e) => ar(e.target));
  // Time To re-stamps on purpose: see stampField() in /js/form-time.js.
  $('f-tt').addEventListener('mousedown', (e) => { stampField(e.currentTarget); persist(); });
  load();
  // Pre-fill date fields with today and time with now if not restored from
  // storage. The LOCAL date: toISOString() is UTC, and in the evening (US time)
  // that is already tomorrow.
  const now = new Date();
  ['f-dp', 'f-df', 'f-dt'].forEach((id) => {
    const el = $(id);
    if (el && !el.value) el.value = dateISO(now);
  });
  // Canonical ICS stamps (/js/form-time.js), only into an empty field: a typed one is kept.
  const tpEl = $('f-tp');
  if (tpEl && !tpEl.value) tpEl.value = hhmmL(now);
  const pdEl = $('f-pd');
  if (pdEl && !pdEl.value) pdEl.value = stamp(now);
  if (!document.querySelector('#ch-body tr')) {
    for (let i = 0; i < 8; i++) addCh();
  }
  libStatus($('lib-status'), TEMPLATE);
}

init();
