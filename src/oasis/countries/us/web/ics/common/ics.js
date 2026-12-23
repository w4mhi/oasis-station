// What the four ICS form pages (205, 213, 214, 309) share. Each page keeps its own fields,
// CSV layout and PDF fill.

import * as FB from '/js/form-backup.js';
import { t } from '/js/texts.js';
import { confirmPress } from '/js/two-press.js';
import { keepWidest } from '/js/widest.js';
import { printBytes } from './print-pdf.js';

export const $ = (id) => document.getElementById(id);
export const gv = (id) => $(id)?.value || '';

// Escaping for innerHTML: text, and text inside a double-quoted attribute.
export function x(s) { return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
export function xv(s) { return x(s).replace(/"/g, '&quot;'); }
// One CSV cell.
export function cc(v) { const s = String(v ?? ''); return /[,"\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; }
// Grow a textarea to its content.
export function ar(el) { el.style.height = 'auto'; el.style.height = `${el.scrollHeight}px`; }
// A native date input's YYYY-MM-DD as the FEMA forms write it, MM/DD/YYYY.
export function usDate(id) {
  const v = gv(id);
  if (!v) return '';
  const [y, m, d] = v.split('-');
  return (m && d) ? `${m}/${d}/${y}` : v;
}
// The reverse, for a CSV that carries MM/DD/YYYY into a date input.
export function isoDate(val) {
  const m = String(val).match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  return m ? `${m[3]}-${m[1].padStart(2, '0')}-${m[2].padStart(2, '0')}` : val;
}

export const toast = FB.toast;

// Clear and the imports that replace the form ask by a second press within 4 s
// (two-press.js, never a dialog): the button reads CONFIRM, the question is a toast.
export function secondPress(ev, question) {
  const b = ev && ev.currentTarget;
  if (!b) return true;
  const word = b.dataset.word || (b.dataset.word = b.textContent);
  if (confirmPress(b, t('forms.confirm'), () => { b.textContent = word; })) return true;
  toast(question);
  return false;
}

// After the toolbar: the buttons that may ask keep their widest word's width.
export function sizeAskButtons() {
  const keys = ['forms.toolbar.clear', 'forms.toolbar.import_form', 'forms.toolbar.import_csv'];
  document.querySelectorAll('.actions button').forEach((b) => {
    const key = keys.find((k) => t(k) === b.textContent);
    if (key) keepWidest(b, [key, 'forms.confirm']);
  });
}

// localStorage is written on every change; the stamp under the toolbar says it
// happened. A full store is the one failure worth shouting about: the form
// would otherwise stop saving in silence.
export function store(key, data) {
  try {
    localStorage.setItem(key, JSON.stringify(data));
    const ts = $('save-ts');
    if (ts) ts.textContent = `Auto-saved ${new Date().toLocaleTimeString()}`;
  } catch (e) {
    if (e.name === 'QuotaExceededError') toast('⚠ Local storage full: export your data now!', true);
  }
}

// ── The FEMA template ──
// Fetched once per page; each load gets its own copy. The body is read on every path (an unread
// one pins /dev/shm in Chromium); a failed fetch is forgotten, so the next press asks again.
const templates = new Map();

export function template(url) {
  const key = String(url);
  if (!templates.has(key)) {
    const p = fetch(url, { cache: 'no-cache' }).then(async (r) => {
      if (!r.ok) { await r.text().catch(() => {}); throw new Error(`HTTP ${r.status}`); }
      return new Uint8Array(await r.arrayBuffer());
    });
    p.catch(() => templates.delete(key));
    templates.set(key, p);
  }
  return templates.get(key).then((bytes) => bytes.slice());
}

export const hasPdfLib = () => typeof window.PDFLib !== 'undefined';

// The .lib-status line: is pdf-lib here, is the template reachable.
export async function libStatus(el, url) {
  if (!el) return;
  const line = (cls, glyph, text) => {
    const s = document.createElement('span');
    s.className = cls;
    s.textContent = `${glyph} ${text}`;
    return s;
  };
  let tpl = true;
  let why = '';
  try { await template(url); } catch (e) { tpl = false; why = e.message; }
  const lib = hasPdfLib();
  el.replaceChildren(
    tpl ? line('lib-ok', '✓', 'PDF template loaded')
      : line('lib-err', '✗', `PDF template missing (${why})`),
    lib ? line('lib-ok', '✓', 'pdf-lib loaded')
      : line('lib-warn', '⚠', 'pdf-lib not found'),
  );
  if (lib && tpl) el.append(line('lib-ready', '—', 'ready to save PDF'));
}

// The template bytes, or a throw naming the missing piece for the page's toast.
export async function pdfParts(url) {
  if (!hasPdfLib()) throw new Error('pdf-lib is not loaded');
  try { return await template(url); } catch (e) { throw new Error(`PDF template not found (${e.message})`); }
}

// ── Save PDF / Print ────────────────────────────────────────────────────────
// build() -> { bytes, totalPages }.
export async function savePdf(build, filename) {
  try {
    const { bytes, totalPages } = await build();
    FB.saveLocal(filename, bytes, 'application/pdf');
    toast(totalPages > 1 ? `✓ Saved: ${filename} (${totalPages} pages)`
      : `✓ Saved: ${filename}`);
  } catch (err) {
    console.error('savePDF error:', err);
    toast(`PDF save failed: ${err.message}`, true);
  }
}

// Print is the filled FEMA PDF, never the page (print-pdf.js). The fallback is the page's: it
// owns the toast.
export async function printPdf(build, form, url) {
  let ready = hasPdfLib();
  if (ready) { try { await template(url); } catch (_) { ready = false; } }
  if (!ready) {
    toast('PDF not available: printing the page instead', true);
    window.print();
    return;
  }
  try {
    const { bytes, totalPages } = await build();
    printBytes(bytes, {
      onError: (e) => {
        console.error('printPDF:', e);
        toast('Could not print the PDF: printing the page instead', true);
        window.print();
      },
    });
    toast(totalPages > 1 ? `Printing the official ${form} form (${totalPages} pages)`
      : `Printing the official ${form} form`);
  } catch (err) {
    console.error('printPDF error:', err);
    toast('PDF build failed: printing the page instead', true);
    window.print();
  }
}

// Timestamp stem for saved files, e.g. 20260706-1432.
export function fileStamp(now = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  return `${now.getFullYear()}${p(now.getMonth() + 1)}${p(now.getDate())}-${p(now.getHours())}${p(now.getMinutes())}`;
}

// ── CSV ─────────────────────────────────────────────────────────────────────
// Export writes into the station's folder for this form (data/user/forms/<kind>/).
// The local download is still available from the browser, just not the default.
export async function exportCsv(kind, label, text) {
  const name = FB.filenameFor(kind, label).replace(/\.json$/, '.csv');
  try {
    const j = await FB.save(kind, name, text);
    toast(`✓ Exported to ${j.saved || name}`);
  } catch (err) { toast(`Export failed: ${err.message}`, true); }
}

// Default source is the station's folder for this form; the footer widens that
// to every form folder on the station, then to this machine. onText(text, name).
export function importCsvPrompt(kind, onText) {
  const fail = (err) => toast(`Import failed: ${err.message}`, true);
  FB.openPicker(kind, async (name) => {
    try { onText(await FB.loadText(kind, name), name); } catch (err) { fail(err); }
  }, {
    ext: 'csv',
    title: 'Import CSV from the station',
    emptyText: 'No CSV exports on the station yet. Use Export CSV first, or browse for one below.',
    actions: [
      {
        label: 'Browse station files…',
        onClick: (close) => {
          close();
          FB.openBrowser(async (path) => {
            try { onText(await FB.readTree('forms', path), path); } catch (err) { fail(err); }
          }, { root: 'forms', title: 'Import CSV', start: kind, accept: '.csv' });
        },
      },
      {
        label: 'Browse local files…',
        onClick: (close) => { close(); FB.pickLocal(onText, '.csv'); },
      },
    ],
  });
}

// ── Field instructions ──────────────────────────────────────────────────────
export function wireInstructions() {
  const tog = $('i-tog');
  if (!tog) return;
  tog.addEventListener('click', () => {
    const open = $('i-body').classList.toggle('open');
    $('i-arrow').textContent = open ? '▲' : '▼';
    tog.setAttribute('aria-expanded', String(open));
  });
}

// A snapshot worth saving to the station: some field or row holds something.
export function meaningful(d) {
  return Object.keys(d).some((k) => {
    const v = d[k];
    if (Array.isArray(v)) return v.some((r) => r && Object.keys(r).some((rk) => String(r[rk] || '').trim()));
    return String(v || '').trim();
  });
}

export { fillField } from './pdf-field.js';
