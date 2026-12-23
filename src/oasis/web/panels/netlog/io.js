// NET LOGGER: everything that moves the log in or out — the toolbar, CSV and
// ADIF export, CSV import, save/load to station storage, print, and the
// hand-offs that exist only when their feature is installed (ICS-309 from the
// US country pack, Winlink sending from the Winlink plugin).

import * as ADIF from '/js/adif.js';
import * as FB from '/js/form-backup.js';
import { render as renderToolbar } from '/js/form-toolbar.js';
import { t } from '/js/texts.js';
import { confirmPress } from '/js/two-press.js';
import { handOff } from '/js/ics309-log.js';
import { keepWidest } from '/js/widest.js';
import {
  buildCSV, buildWinlinkBody, buildWinlinkSubject, paginate, parseCSV, toICS309,
} from './model.js';
import {
  afterChange, applyHeader, headerValues, netDayISO, newNet, panel, renderIdentity,
} from './panel.js';

const toast = FB.toast;

function fileName(ext) {
  return FB.filenameFor('net-log', panel.val('nn') || 'net').replace(/\.json$/, ext);
}

function exportCSV() {
  const name = fileName('.csv');
  FB.save('net-log', name, buildCSV(headerValues(), panel.rows, new Date().toISOString()))
    .then((j) => toast(t('netlog.toast.exported', { file: j.saved || name })))
    .catch((err) => toast(t('netlog.toast.export_failed', { error: err.message }), true));
}

// ADIF downloads to the operator's own machine: its only destination is the
// logging program there, and nothing on the station reads it back.
function exportADIF() {
  const n = ADIF.countExportable(panel.rows);
  if (!n) { toast(t('netlog.toast.nothing_to_export'), true); return; }
  const name = fileName('.adi');
  FB.saveLocal(name, ADIF.build({
    net: panel.val('nn'), freq: panel.val('nf'), ncs: panel.val('nc'),
    date: panel.val('nd'), mode: panel.val('nm'), version: panel.version, rows: panel.rows,
  }), 'text/plain');
  // Count RECORDS written: a row without a callsign is not a QSO.
  const skipped = panel.rows.length - n;
  toast(t('netlog.toast.adif', { n, file: name })
    + (skipped ? t('netlog.toast.adif_skipped', { n: skipped }) : ''));
}

function applyImport(parsed, label) {
  if (!parsed.rows.length) { toast(t('netlog.toast.no_rows', { file: label }), true); return; }
  panel.rows = parsed.rows;
  panel.seq = parsed.rows.reduce((m, e) => Math.max(m, e.seq), 0);
  applyHeader(parsed.header, false, parsed.rows);
  renderIdentity();
  afterChange();
  toast(t('netlog.toast.imported', { n: parsed.rows.length }));
}

// Clear and Import replace the log: with one in place, a second press within 4 s
// confirms (two-press.js, never a dialog); the first says what it will do.
function confirmed(ev, wordKey, question) {
  const b = ev && ev.currentTarget;
  if (!b || confirmPress(b, t('netlog.confirm'), () => { b.textContent = t(wordKey); })) return true;
  toast(question);
  return false;
}

function importCSVPrompt(ev) {
  if (panel.rows.length && !confirmed(ev, 'forms.toolbar.import_csv', t('netlog.confirm.import'))) return;
  FB.openPicker('net-log', (name) => {
    FB.loadText('net-log', name)
      .then((text) => applyImport(parseCSV(text), name))
      .catch((err) => toast(t('netlog.toast.import_failed', { error: err.message }), true));
  }, {
    ext: 'csv',
    title: t('netlog.import.title'),
    emptyText: t('netlog.import.empty'),
    actions: [{
      label: t('netlog.import.local'),
      onClick: () => FB.pickLocal((text, name) => applyImport(parseCSV(text), name || 'file'), '.csv'),
    }],
  });
}

function clearLog(ev) {
  const n = panel.rows.length;
  const named = ['nn', 'nf', 'nc', 'nm'].some((id) => panel.val(id).trim());
  if ((n || named) && !confirmed(ev, 'forms.toolbar.clear', n ? t('netlog.confirm.clear', { n }) : t('netlog.confirm.clear_net'))) return;
  panel.rows.length = 0;
  panel.seq = 0;
  newNet();
  afterChange();
}

// Queued into Winlink with the same CSV the export writes, byte for byte, so a
// log that arrives by radio and one copied off on a stick are the same file. The
// recipient is left empty: a net log has no one correct destination.
function sendWinlink(sender) {
  if (!panel.rows.length) { toast(t('netlog.toast.nothing_to_send'), true); return; }
  const header = headerValues();
  const name = fileName('.csv');
  const now = new Date().toISOString();
  sender.fromPage({
    to: '',
    subject: buildWinlinkSubject(header, panel.rows.length),
    body: buildWinlinkBody(header, panel.rows, { file: name, exportedAt: now, version: panel.version }),
    note: t('netlog.winlink.note'),
    attachments: [{ name, type: 'text/csv', content: buildCSV(header, panel.rows, now) }],
  }, (msg, kind) => toast(msg, kind === 'err'));
}

// ICS-309 is a local-time form, so every time crossing into it is converted,
// bound to the net's own day.
function sendToICS309(formTime, pageUrl) {
  if (!panel.rows.length) { toast(t('netlog.toast.nothing_to_send'), true); return; }
  const day = netDayISO();
  const payload = toICS309(headerValues(), panel.rows,
    (clock) => formTime.utcClockToLocalHHMM(day, clock), () => day);
  try {
    let held = null;
    try { held = JSON.parse(localStorage.getItem('ics-309')); } catch (_) { /* a corrupt store holds no form */ }
    localStorage.setItem('ics-309', JSON.stringify(handOff(held, payload)));
  } catch (e) {
    toast(t('netlog.toast.storage_failed', { error: e.message }), true);
    return;
  }
  toast(t('netlog.toast.sent_309', { n: panel.rows.length }));
  window.open(pageUrl, '_blank');
}

// ── Print ────────────────────────────────────────────────────────────────────
// body.nl-printing gates the print stylesheet and is set only while this panel
// is visible. A long log repeats its column header after each page break;
// afterprint restores the table, because the paginated body is a print artefact.

let printNodes = null;

function onBeforePrint() {
  if (panel.el.hidden) return;
  document.body.classList.add('nl-printing');
  const tb = panel.el.querySelector('#nl-tbody');
  if (!tb || printNodes !== null) return;
  const trs = Array.from(tb.querySelectorAll('tr'));
  const pages = paginate(trs.length);
  if (pages.length <= 1) return;
  printNodes = tb.innerHTML;
  const ths = Array.from(panel.el.querySelectorAll('#nl-table thead th'));
  const thHTML = ths.map((th) => `<th class="${th.className}">${th.innerHTML}</th>`).join('');
  tb.innerHTML = pages.map((p, i) => {
    const head = i === 0 ? ''
      : `<tr class="nl-pagebreak"><td colspan="${ths.length}"></td></tr><tr class="nl-rehdr">${thHTML}</tr>`;
    return head + trs.slice(p[0], p[1]).map((tr) => tr.outerHTML).join('');
  }).join('');
}

// Unconditional: if the class went on it has to come off, or the dashboard could
// never print anything else.
function onAfterPrint() {
  document.body.classList.remove('nl-printing');
  if (printNodes === null) return;
  const tb = panel.el.querySelector('#nl-tbody');
  if (tb) tb.innerHTML = printNodes;
  printNodes = null;
}

// ── Toolbar ──────────────────────────────────────────────────────────────────

// Hand-offs are offered only when the feature behind them is installed:
// `callsign_lookup` and `ics309` come with the US country pack, `winlink_send`
// with the Winlink plugin. Each such feature provides a module the panel loads.
async function optional(caps, cap, url) {
  if (!caps.has(cap)) return null;
  try { return await import(url); } catch (_) { return null; }
}

export async function wire(caps) {
  const formTime = await optional(caps, 'ics309', '/js/form-time.js');
  const winlink = await optional(caps, 'winlink_send', '/plugins/winlink/send.js');
  const slots = {
    saveStore: { title: t('netlog.tool.save') },
    loadStore: { title: t('netlog.tool.load') },
    print: { onClick: () => window.print(), title: t('netlog.tool.print') },
    exportCsv: { onClick: exportCSV, title: t('netlog.tool.export_csv') },
    importCsv: { onClick: importCSVPrompt, title: t('netlog.tool.import_csv') },
    exportAdif: { onClick: exportADIF, title: t('netlog.tool.export_adif') },
    clear: { onClick: clearLog, title: t('netlog.tool.clear') },
  };
  if (formTime) {
    slots.handoff = { label: t('netlog.tool.send_309'), title: t('netlog.tool.ics309'),
      onClick: () => sendToICS309(formTime, '/countries/us/ics/ics-309/') };
  }
  if (winlink) {
    slots.winlink = { onClick: () => sendWinlink(winlink), title: t('netlog.tool.winlink') };
  }
  renderToolbar({ mount: panel.el.querySelector('#nl-actions'), t, noun: 'Log', slots });

  // The panel's buttons are .ctl-btn, not the form toolbar's .sbtn: the toolbar
  // owns which actions exist, their order and their roles; both classes take
  // the same role names, so only the class changes here.
  panel.el.querySelectorAll('#nl-actions .sbtn').forEach((b) => b.classList.replace('sbtn', 'ctl-btn'));
  // The two that become CONFIRM keep their widest word's width.
  [['forms.toolbar.clear'], ['forms.toolbar.import_csv']].forEach(([key]) => {
    const b = [...panel.el.querySelectorAll('#nl-actions button')].find((x) => x.textContent === t(key));
    keepWidest(b, [key, 'netlog.confirm']);
  });

  // After renderToolbar(), which creates #fb-save and #fb-restore.
  FB.attach({
    kind: 'net-log',
    texts: { notValid: 'netlog.toast.not_valid', confirmReplace: 'netlog.confirm.replace',
      pickerTitle: 'netlog.picker.load_title' },
    saveButton: panel.el.querySelector('#fb-save'),
    restoreButton: panel.el.querySelector('#fb-restore'),
    label: () => panel.val('nn') || 'net',
    hasData: () => panel.rows.length > 0,
    getData: () => (panel.rows.length ? { rows: panel.rows, seq: panel.seq, header: headerValues() } : null),
    applyData: (data) => {
      panel.rows = Array.isArray(data.rows) ? data.rows.slice() : [];
      // REPLACE: a restore is a snapshot asked for by name, blanks included.
      if (data.header) applyHeader(data.header, true, panel.rows);
      panel.seq = data.seq || (panel.rows.length ? Math.max(...panel.rows.map((r) => r.seq)) + 1 : 0);
      renderIdentity();
      afterChange();
    },
  });

  window.addEventListener('beforeprint', onBeforePrint);
  window.addEventListener('afterprint', onAfterPrint);
}
