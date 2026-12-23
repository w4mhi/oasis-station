/*
 * form-time.js — one time format for every OASIS form.
 *
 * The five form pages each hand-rolled getHours()/getMinutes() and drifted:
 * ICS-205 wrote "1245", ICS-213/214/309 wrote "1245L", and the net log wrote
 * "1805Z" — the same clock, three spellings, and one of them a different
 * timezone. Worse, the net log handed its UTC values straight into ICS-309
 * fields whose own auto-fill was local, so one form could hold both zones with
 * a single letter telling them apart.
 *
 * The canonical format for ICS forms is 24-hour local with an explicit zone
 * marker: HHMM + 'L'. The net log keeps UTC for its own display, because that
 * is how nets are logged — but anything crossing into an ICS form is converted
 * first, by toLocalHHMM() below, so a form is never half in one zone.
 *
 * An ES module. Every FORMATTER here is pure and testable under node --test —
 * pass a Date in, get a string out. The one exception is stampField() at the
 * bottom, which writes into a DOM element; it is marked, and it touches no DOM
 * at load time, so importing this module stays safe.
 */
var ZONE = 'L';           // local; the net log's own display uses 'Z'
function _p(n) { return String(n).padStart(2, '0'); }
function _d(d) { return d instanceof Date ? d : new Date(); }

/** 24-hour local clock, no zone marker: "1245". */
function hhmm(d) {
  d = _d(d);
  return _p(d.getHours()) + _p(d.getMinutes());
}

/** Canonical ICS time: "1245L". */
function hhmmL(d) {
  return hhmm(d) + ZONE;
}

/** UTC clock for the net log's own display: "1805Z". */
function hhmmZ(d) {
  d = _d(d);
  return _p(d.getUTCHours()) + _p(d.getUTCMinutes()) + 'Z';
}

/** Canonical ICS date/time: "20260813 1245L". */
function stamp(d) {
  d = _d(d);
  return '' + d.getFullYear() + _p(d.getMonth() + 1) + _p(d.getDate()) +
    ' ' + hhmmL(d);
}

/** Date for a native <input type="date">: "2026-08-13". */
function dateISO(d) {
  d = _d(d);
  return d.getFullYear() + '-' + _p(d.getMonth() + 1) + '-' + _p(d.getDate());
}

/**
 * An ISO/UTC timestamp -> canonical local ICS time. This is the net log ->
 * ICS-309 boundary: check-ins are stored UTC, but an ICS form is local, so
 * they are converted rather than relabelled. Returns '' for junk input so a
 * bad row can't write "NaNL" into a form.
 */
function toLocalHHMM(iso) {
  // Guard falsy input explicitly: new Date(null) is epoch 0, not an invalid
  // date, so a check-in with no timestamp would otherwise write the local
  // spelling of 1970-01-01T00:00Z into an ICS form.
  if (iso === null || iso === undefined || iso === '') return '';
  var d = new Date(iso);
  return isNaN(d.getTime()) ? '' : hhmmL(d);
}

/**
 * A NET LOG CLOCK READING IS NOT A TIMESTAMP, and that is what broke the
 * whole ICS-309 handoff: check-ins are stored "18:04Z" -- an hour and a
 * minute with no day attached -- and `new Date("18:04Z")` is an Invalid
 * Date. toLocalHHMM() above dutifully returned '' for it, exactly as it
 * promises to for junk, so every Time cell, the operational-period From and
 * the To all arrived blank on the form and nothing anywhere said why.
 *
 * THE DAY HAS TO COME FROM THE NET, not from today's clock. A log exported
 * the same evening converts identically either way, which is precisely why
 * this hid: the failure only shows on an imported or archived net, and then
 * it shows as an hour of drift across a DST boundary rather than as an
 * error. The net's own Date box is the authority on which day those
 * check-ins happened.
 *
 * `dateISO` is "YYYY-MM-DD"; `clock` is anything the net log or its inline
 * editor holds -- "18:04Z", "1804Z", "1804". Junk in either gives '', the
 * same contract toLocalHHMM() keeps, so a bad row still cannot write
 * "NaNL" into a form.
 */
function utcClockToLocalHHMM(dateISO, clock) {
  var day = String(dateISO === null || dateISO === undefined ? '' : dateISO).trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return '';
  var t = String(clock === null || clock === undefined ? '' : clock).replace(/\D/g, '');
  if (t.length !== 4 && t.length !== 6) return '';
  var h = +t.slice(0, 2), mi = +t.slice(2, 4);
  if (h > 23 || mi > 59) return '';
  var d = new Date(day + 'T' + t.slice(0, 2) + ':' + t.slice(2, 4) + ':00Z');
  return isNaN(d.getTime()) ? '' : hhmmL(d);
}

/**
 * Should a pointer landing on this field re-stamp it? Pure, so the rule
 * itself is testable without a browser.
 *
 * The rule is "the pointer came from OUTSIDE the field". Clicking again to
 * move the caret while you are editing must not wipe what you have typed.
 * Callers must bind this on MOUSEDOWN, not click: by the time a click event
 * fires the browser has already moved focus into the field, so a click
 * handler cannot tell a fresh click from a caret reposition.
 */
function shouldStamp(isAlreadyFocused) {
  return !isAlreadyFocused;
}

/**
 * DOM-AWARE (the only function here that is). Write the current local time
 * into `el` when the pointer arrives from outside it.
 *
 * Re-stamps a field that ALREADY HAS A VALUE, deliberately: the gesture
 * means "now". That is what Time To wants — an operational period's end is
 * written at the moment it actually ends, which is why nothing auto-fills it
 * on load.
 *
 * kind: 'time' (HHMML, default) | 'date' (YYYY-MM-DD) | 'stamp' (both).
 * Returns true if it wrote, so a caller can persist only when something
 * changed.
 */
function stampField(el, kind, now) {
  if (!el) return false;
  var focused = typeof document !== 'undefined' && document.activeElement === el;
  if (!shouldStamp(focused)) return false;
  var d = now || new Date();
  el.value = kind === 'date' ? dateISO(d) : (kind === 'stamp' ? stamp(d) : hhmmL(d));
  return true;
}

export { ZONE, hhmm, hhmmL, hhmmZ, stamp, dateISO, toLocalHHMM, utcClockToLocalHHMM, shouldStamp, stampField };
