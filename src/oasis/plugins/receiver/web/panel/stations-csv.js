'use strict';
// The Memory card's file: name, frequency (MHz), mode, one station a row, in
// the station's radio-memory folder. SAVE writes it; LOAD reads it back, and a
// CHIRP export too (through chirp.js). Columns are found by name; a mode column
// with another header (a file saved as "name,frequency,WFM") is found by its
// values, every one a mode this receiver builds.
(function (root) {
  var MODES = ['WFM', 'NFM', 'DMR', 'AM', 'USB', 'LSB', 'CW'];
  var MODE_ALIAS = { FM: 'NFM' };

  function T(key, vars) {
    var tx = root.OasisTexts;
    return tx ? tx.t(key, vars || {}) : key;
  }

  function modeOf(v) {
    var m = String(v || '').trim().toUpperCase();
    m = MODE_ALIAS[m] || m;
    return MODES.indexOf(m) >= 0 ? m : null;
  }

  function isChirp(header) {
    return ['Location', 'Frequency', 'Mode', 'Duplex'].every(function (h) { return header.indexOf(h) >= 0; });
  }

  // { memories, skipped } or { error }. lo/hi: the connected radio's range, in Hz.
  function importCsv(text, lo, hi) {
    var C = root.OasisChirp;
    if (!C) return { error: T('receiver.chirp.missing') };
    if (typeof text !== 'string' || !text.trim()) return { error: T('receiver.chirp.empty') };
    if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);
    var lines = text.split(/\r?\n/).filter(function (l) { return l.trim(); });
    var header = C.parseCSVLine(lines[0]).map(function (h) { return h.trim(); });
    if (isChirp(header)) return C.importCsv(text, lo, hi);
    var find = function (rx) {
      for (var i = 0; i < header.length; i++) { if (rx.test(header[i])) return i; }
      return -1;
    };
    var name = find(/^(name|label|station)$/i);
    // A name with commas and no quotes splits into more cells than the header has: they are the name's.
    var rows = lines.slice(1).map(function (l) {
      var r = C.parseCSVLine(l).map(function (c) { return c.trim(); });
      var extra = r.length - header.length;
      if (extra > 0 && name >= 0) r.splice(name, extra + 1, r.slice(name, name + extra + 1).join(', '));
      return r;
    });
    var freq = find(/^(freq|frequency|mhz)$/i);
    var mode = find(/^mode$/i);
    if (mode < 0) {
      for (var c = 0; c < header.length && mode < 0; c++) {
        if (c !== name && c !== freq && rows.length && rows.every(function (r) { return modeOf(r[c]); })) mode = c;
      }
    }
    if (name < 0 || freq < 0) return { error: T('receiver.stations.columns') };
    var out = [];
    rows.forEach(function (r) {
      var hz = Math.round(parseFloat(r[freq]) * 1e6);
      if (!r[name] || !isFinite(hz) || hz < lo || hz > hi) return;
      out.push({ label: r[name], f: hz, mode: (mode >= 0 && modeOf(r[mode])) || 'NFM' });
    });
    if (!out.length) return { error: T('receiver.chirp.out_of_range') };
    return { memories: out, skipped: rows.length - out.length };
  }

  function cell(v) {
    var s = String(v);
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }

  // The file SAVE writes: what LOAD reads back, row for row.
  function exportCsv(memories) {
    return ['name,frequency,mode'].concat((memories || []).map(function (m) {
      return [cell(m.label), String(+(m.f / 1e6).toFixed(6)), m.mode].join(',');
    })).join('\n') + '\n';
  }

  root.OasisStationsCsv = { importCsv: importCsv, exportCsv: exportCsv, modeOf: modeOf };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.OasisStationsCsv;
})(typeof globalThis !== 'undefined' ? globalThis : this);
