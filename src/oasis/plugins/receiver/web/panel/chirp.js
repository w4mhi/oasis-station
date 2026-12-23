'use strict';
// chirp.js — reading a CHIRP frequency plan. One parser for the station:
// parse() returns full channels, importCsv() the receiver's memories.
// `Frequency` is the RX frequency; TX derives from Duplex + Offset ("split"
// means Offset is the literal TX frequency), and importCsv() drops the TX side.
// The channel NUMBER and TONE are carried for the operator's transmitting
// radio, programmed from the same plan; this receiver cannot act on them.
(function (root) {
  // 2.x: the operator's words from the language files (root.OasisTexts, set
  // by the RADIO panel); the key itself shows if they never arrived.
  function T(key, vars) {
    var tx = root.OasisTexts;
    return tx ? tx.t(key, vars || {}) : key;
  }

  // Quoted fields with embedded commas and "" escapes: CHIRP writes them for
  // any Name or Comment containing a comma.
  function parseCSVLine(line) {
    var cols = [], cur = '', inQ = false;
    for (var i = 0; i < line.length; i++) {
      var c = line[i];
      if (c === '"') {
        if (inQ && line[i + 1] === '"') { cur += '"'; i++; }
        else inQ = !inQ;
      } else if (c === ',' && !inQ) { cols.push(cur); cur = ''; }
      else cur += c;
    }
    cols.push(cur);
    return cols;
  }

  var REQUIRED = ['Location', 'Name', 'Frequency', 'Duplex', 'Offset',
                  'Tone', 'rToneFreq', 'cToneFreq', 'Mode'];

  // { channels: [...] } or { error: 'why' }. Never a throw and never a silent
  // empty list: "nothing imported" and "not a CHIRP file" must look different.
  function parse(text) {
    if (typeof text !== 'string' || !text.length) return { error: T('receiver.chirp.empty') };
    // Some CHIRP builds emit a UTF-8 BOM; it would poison the first header name.
    if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);
    var lines = text.split(/\r?\n/).filter(function (l) { return l.trim(); });
    if (!lines.length) return { error: T('receiver.chirp.empty') };
    var hdr = parseCSVLine(lines[0]).map(function (h) { return h.trim(); });
    var missing = REQUIRED.filter(function (r) { return hdr.indexOf(r) < 0; });
    if (missing.length) {
      return { error: T('receiver.chirp.missing_columns', { columns: missing.join(', ') }) };
    }
    var idx = {};
    hdr.forEach(function (h, i) { idx[h] = i; });
    var at = function (cols, name, dflt) {
      return (cols[idx[name]] === undefined ? (dflt || '') : cols[idx[name]]).trim();
    };
    var channels = [];
    for (var i = 1; i < lines.length; i++) {
      var cols = parseCSVLine(lines[i]);
      var name = at(cols, 'Name');
      if (!name) continue;                 // CHIRP pads plans with blank rows
      channels.push({
        location: at(cols, 'Location'), name: name,
        frequency: at(cols, 'Frequency'), duplex: at(cols, 'Duplex'),
        offset: at(cols, 'Offset', '0'), tone: at(cols, 'Tone'),
        rToneFreq: at(cols, 'rToneFreq'), cToneFreq: at(cols, 'cToneFreq'),
        // Both spellings are real ("DtcsCode" / "DTCS Code", by CHIRP version).
        // Neither is required: a plan without one has no DTCS channels.
        dtcsCode: at(cols, 'DtcsCode') || at(cols, 'DTCS Code'),
        chirpMode: at(cols, 'Mode'), comment: at(cols, 'Comment')
      });
    }
    if (!channels.length) return { error: T('receiver.chirp.no_channels') };
    return { channels: channels };
  }

  // Longest description kept: room for real repeater comments, short enough
  // not to bloat the memories file or push the RADIO header off its line.
  var COMMENT_MAX = 80;

  // CHIRP's Mode -> a demodulator here. DMR is DMR (the receiver.dmr option); other
  // digital modes (DV, DN, ...) become NFM rather than being dropped: the frequency is still worth having.
  var MODE = { FM: 'NFM', NFM: 'NFM', WFM: 'WFM', AM: 'AM',
               USB: 'USB', LSB: 'LSB', CW: 'CW', DMR: 'DMR' };

  // Only the `Tone` column says a tone is used: rToneFreq/cToneFreq hold
  // CHIRP's default 88.5 on EVERY row, tone or not.
  //   "" -> none; Tone -> rToneFreq; TSQL -> cToneFreq; DTCS -> a code.
  // Any other kind passes through under its own name, never as "no tone".
  function toneOf(ch) {
    var kind = (ch.tone || '').trim().toUpperCase();
    var num = function (v) { var n = parseFloat(v); return isFinite(n) ? n : null; };
    if (!kind) return null;
    if (kind === 'TONE') {
      var t = num(ch.rToneFreq);
      return t === null ? null : { kind: 'TONE', hz: t };
    }
    if (kind === 'TSQL') {
      var q = num(ch.cToneFreq);
      return q === null ? null : { kind: 'TSQL', hz: q };
    }
    if (kind === 'DTCS') {
      var c = (ch.dtcsCode || '').trim();
      // Zero-padded to three, as radios display it (CHIRP 65 -> 065).
      if (!c) return null;
      return { kind: 'DTCS', code: ('00' + c).slice(-3) };
    }
    var other = num(ch.cToneFreq);
    return other === null ? { kind: kind } : { kind: kind, hz: other };
  }

  // For a RECEIVER: RX frequency, name, channel number, tone and the SHIFT
  // DIRECTION (needed to read the repeater aloud: "147.080, plus, tone 103.5").
  // Offset is dropped: its magnitude is known from the band.
  // lo/hi: the connected radio's range in Hz (the RTL's 24-1766 MHz unless told).
  function importCsv(text, lo, hi) {
    lo = lo || 24e6; hi = hi || 1766e6;
    var parsed = parse(text);
    if (parsed.error) return parsed;
    var out = [];
    parsed.channels.forEach(function (ch) {
      var mhz = parseFloat(ch.frequency);
      // Rows outside the radio's range would not tune.
      if (!isFinite(mhz) || mhz * 1e6 < lo || mhz * 1e6 > hi) return;
      // The channel number is CHIRP's Location, so it matches the operator's
      // radio programmed from the same plan.
      var loc = parseInt(ch.location, 10);
      var m = { label: ch.name, f: Math.round(mhz * 1e6),
                mode: MODE[(ch.chirpMode || '').toUpperCase()] || 'NFM' };
      if (isFinite(loc) && loc >= 0) m.ch = loc;
      // The tone is reference, not a setting: there is no CTCSS decoder here.
      var tone = toneOf(ch);
      if (tone) m.tone = tone;
      // Duplex may be "+", "-", "", "split" or "off"; only +/- is a shift.
      var dup = String(ch.duplex || '').trim();
      if (dup === '+' || dup === '-') m.shift = dup;
      // The Comment names the repeater in words (Name is a short label like
      // "EFRR2"). Bounded on the way in: a CSV cell has no length limit.
      var comment = String(ch.comment || '').trim();
      if (comment) m.comment = comment.slice(0, COMMENT_MAX);
      out.push(m);
    });
    if (!out.length) return { error: T('receiver.chirp.out_of_range') };
    return { memories: out, skipped: parsed.channels.length - out.length };
  }

  root.OasisChirp = { parse: parse, importCsv: importCsv, parseCSVLine: parseCSVLine };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.OasisChirp;

})(typeof globalThis !== 'undefined' ? globalThis : this);
