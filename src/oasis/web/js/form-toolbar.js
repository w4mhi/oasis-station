/*
 * form-toolbar.js — the one action row for every OASIS form page (the four ICS
 * forms and the net log). A page declares WHICH slots it has and WHAT they do;
 * this file owns the order, grouping, separators, classes and shared labels.
 *
 * Shared labels are text keys (forms.toolbar.*) put through the page's t(), so
 * this module stays importable under node --test. A label a page gives is used
 * as it is.
 *
 *   render({
 *     mount: document.querySelector('.actions'),
 *     t:     t,                                      // from /js/texts.js
 *     noun:  'Form',                                  // or 'Log'
 *     slots: {
 *       savePdf:   { onClick: savePDF,   title: '…' },
 *       handoff:   { label: 'Send to ICS-309', onClick: sendToICS309, title: '…' },
 *       winlink:   { onClick: sendWinlink, title: '…' },   // label is this file's
 *       importForm: { onClick: importWinlinkForm, title: '…' },
 *       saveStore: { title: '…' },                    // wired later by form-backup.js's attach()
 *       loadStore: { title: '…' },
 *       print:     { onClick: doPrint,   title: '…' },
 *       exportCsv:  { onClick: exportCSV,  title: '…' },
 *       importCsv:  { onClick: importCSVPrompt, title: '…' },
 *       exportAdif: { onClick: exportADIF, title: '…' },   // net log only
 *       extra:     { label: 'Load Frequency Plan', onClick: loadChirpPrompt, title: '…' },
 *       clear:     { onClick: clearAll,  title: '…' },
 *     },
 *   });
 *
 * An omitted slot is not rendered and its group collapses (no stray separator).
 *
 * MUST be called before form-backup.js's attach(), which looks up #fb-save and
 * #fb-restore by id.
 *
 * An ES module. plan() is pure and testable under node --test.
 */
// Canonical order, grouped by what the buttons do. Groups are separated by a
// thin rule; `clear` is deliberately its own trailing group and gets no
// separator, because CSS pushes it to the far end of the row anyway.
var GROUPS = [
  ['savePdf', 'handoff', 'winlink'],   // produce / hand off
  ['saveStore', 'loadStore'],   // server storage
  ['exportCsv', 'importCsv', 'importForm'],   // interchange — the round trip
  ['exportAdif'],               // one-way handoff to a logbook
  ['print'],                    // output
  ['extra'],                    // page-specific (Load Frequency Plan, …)
  ['clear'],                    // destructive
];

// Per-slot defaults. `label` is a text key, or one per noun ('Form' or 'Log')
// so the ICS pages read "Save Form" and the net log reads "Save Log": a whole
// key per noun, because other languages do not build those phrases by
// swapping one word.
var SPEC = {
  savePdf:   { cls: 'sbtn ok', label: 'forms.toolbar.save_pdf' },
  handoff:   { cls: 'sbtn ok' },
  // The Winlink send of all five pages, with its one label. Not `handoff`: the
  // net log has both (to ICS-309 and to Winlink).
  winlink:   { cls: 'sbtn ok', label: 'forms.toolbar.winlink' },
  saveStore: { cls: 'sbtn ok', id: 'fb-save', label: { Form: 'forms.toolbar.save_form', Log: 'forms.toolbar.save_log' } },
  loadStore: { cls: 'sbtn nav', id: 'fb-restore', label: { Form: 'forms.toolbar.load_form', Log: 'forms.toolbar.load_log' } },
  print:     { cls: 'sbtn nav', label: 'forms.toolbar.print' },
  exportCsv:  { cls: 'sbtn ok', label: 'forms.toolbar.export_csv' },
  importCsv:  { cls: 'sbtn nav', label: 'forms.toolbar.import_csv' },
  // Read a received RMS_Express_Form attachment back into the form that emits
  // it: interchange, so beside Import CSV.
  importForm: { cls: 'sbtn nav', label: 'forms.toolbar.import_form' },
  // Net-log only so far: an ICS form has no QSOs to write. Its own group,
  // after the CSV pair: Export/Import CSV are the log's round trip with
  // itself, while ADIF is a one-way handoff to a different program that
  // nothing here reads back. The rule between them says so.
  exportAdif: { cls: 'sbtn ok', label: 'forms.toolbar.export_adif' },
  extra:     { cls: 'sbtn nav' },
  clear:     { cls: 'sbtn cancel', label: 'forms.toolbar.clear' },
};

/**
 * Pure: descriptor -> ordered render plan. No DOM, so node --test can assert
 * the slot order and separator placement of every page without a browser.
 * Returns [{kind:'button'|'sep', slot, cls, label, id, title}]. Labels go
 * through opts.t; without one they stay keys.
 */
function plan(opts) {
  opts = opts || {};
  var slots = opts.slots || {};
  var noun = opts.noun || 'Form';
  var t = opts.t || function (key) { return key; };
  var out = [];
  var rendered = 0;   // groups emitted so far, so separators land between them

  GROUPS.forEach(function (group, gi) {
    var items = group.filter(function (name) {
      return Object.prototype.hasOwnProperty.call(slots, name) && slots[name];
    });
    if (!items.length) return;

    // A separator precedes every non-empty group except the first, and never
    // precedes `clear` — that one is pushed away by layout, not by a rule.
    var isClear = GROUPS[gi][0] === 'clear';
    if (rendered && !isClear) out.push({ kind: 'sep' });

    items.forEach(function (name) {
      var spec = SPEC[name];
      var given = slots[name] === true ? {} : slots[name];
      var key = spec.label && typeof spec.label === 'object' ? spec.label[noun] : spec.label;
      var label = given.label || (key ? t(key) : '');
      out.push({
        kind: 'button',
        slot: name,
        cls: given.cls || spec.cls,
        label: label,
        id: given.id || spec.id || null,
        title: given.title || '',
      });
    });
    rendered++;
  });
  return out;
}

/** Build the plan into `mount`, replacing whatever was there. */
function render(opts) {
  var mount = opts && opts.mount;
  if (typeof mount === 'string') mount = document.querySelector(mount);
  if (!mount) throw new Error('OasisFormToolbar.render: mount not found');
  var slots = (opts && opts.slots) || {};

  mount.innerHTML = '';
  plan(opts).forEach(function (item) {
    if (item.kind === 'sep') {
      var sep = document.createElement('span');
      sep.className = 'sep';
      sep.setAttribute('aria-hidden', 'true');
      sep.textContent = '|';
      mount.appendChild(sep);
      return;
    }
    var b = document.createElement('button');
    b.type = 'button';
    b.className = item.cls;
    b.textContent = item.label;
    if (item.id) b.id = item.id;
    if (item.title) b.title = item.title;
    // saveStore/loadStore carry no handler here — form-backup.js's attach()
    // binds them by id once the page has declared its get/apply callbacks.
    var given = slots[item.slot];
    if (given && typeof given.onClick === 'function') {
      b.addEventListener('click', given.onClick);
    }
    mount.appendChild(b);
  });
  return mount;
}

export { GROUPS, SPEC, plan, render };
