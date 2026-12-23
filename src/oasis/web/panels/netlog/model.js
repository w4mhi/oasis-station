// The NET LOGGER's decisions, with no DOM in them: sorting, CSV in and out, the
// ICS-309 and Winlink shapes, print pagination, and which copy of the log wins
// at load. Everything here is testable under node --test.

// Levenshtein distance, for ranking callsign suggestions against what was
// actually typed. The FCC prefix search returns everything under W4M*; the
// operator meant one of them, and the nearest string is the best guess.
function lev(a, b) {
  var m = a.length, n = b.length, i, j;
  var dp = Array.from({ length: m + 1 }, function (_, k) {
    return [k].concat(Array(n).fill(0));
  });
  for (j = 0; j <= n; j++) { dp[0][j] = j; }
  for (i = 1; i <= m; i++) {
    for (j = 1; j <= n; j++) {
      dp[i][j] = a[i - 1] === b[j - 1]
        ? dp[i - 1][j - 1]
        : 1 + Math.min(dp[i - 1][j], dp[i][j - 1], dp[i - 1][j - 1]);
    }
  }
  return dp[m][n];
}

// The full typed string IS the search prefix, so "N0C" asks for N0C* and gets
// N0CA, N0CALL and the rest. Only a stub of two characters or less falls back
// to the district prefix -- "W4" alone would otherwise ask the FCC index for
// every callsign in the fourth district.
function callPrefix(call) {
  if (call.length > 2) { return call; }
  var m = call.match(/^([A-Z]{1,2}\d)/);
  return m ? m[1] : call;
}

// The FCC's ULS records are not case-normalised: some carry SHOUTED names and
// cities, some properly-cased ones, so one column ends up reading two ways
// within a single net. Uppercase what the lookup writes, so the log is even.
//
// UPPERCASE RATHER THAN TITLE CASE, deliberately. Title-casing a name or a
// place is not cosmetic -- it invents errors that were not in the source:
// MCDONALD -> Mcdonald, O'BRIEN -> O'brien, SMITH III -> Smith Iii, and the
// cities MCALLEN, MCKINNEY, DESOTO and O'FALLON all come out misspelled. It
// would also hit the records that were already RIGHT, flattening a stored
// "McDonald" into "Mcdonald". Uppercase loses information but never asserts
// anything false, which is the correct trade in a log.
//
// Applied ONLY to what the FCC fills in. Anything the operator types is left
// exactly as typed -- software that mangles a carefully entered name is worse
// than software that looks uneven. Grid and state are untouched: state is
// already a two-letter code, and a Maidenhead locator is conventionally
// EM64ab, not EM64AB.
function fccCase(s) { return (s || '').toUpperCase(); }

// Sent and received in ONE column: two more columns on an already wide table
// buys nothing when the values are three characters each. Editing splits them
// back into two inputs, which is the only place the distinction is worked on.
function rstText(e) {
  if (!e.rstS && !e.rstR) { return ''; }
  return (e.rstS || '—') + '/' + (e.rstR || '—');
}

// WAS THIS CALLSIGN IN THE FCC DATABASE? THREE ANSWERS, NOT TWO, and the
// third is what keeps this honest:
//
//     true   asked, and the record came back
//     false  asked, and it is not there        -- the amber one
//     null   NEVER ASKED, or could not ask
//
// null covers a station logged before the lookup landed, a box with the FCC
// feature not installed, and a row read out of a CSV that predates this
// column. Painting those amber would assert "not in the FCC database" on the
// strength of never having looked -- and on a box without the feature it
// would paint EVERY row, turning the mark into decoration.
//
// COLOUR IS NOT THE ONLY ENCODING: a colour-blind or blind operator gets nothing
// from a hue. The row carries a `?` beside the callsign, which is already
// this panel's word for "asked, not found" -- the check-in form's own lookup
// status shows the same character in the same colour, seconds earlier.
function fccMark(found) { return found === false ? '?' : ''; }

// THE TAB TAG. Empty at zero rather than "0", which is the rule the whole panel strip
// already follows: RADIO's tag carries the tuned frequency, WINLINK's the
// unread count, EVENTS' the unacknowledged count, and every one of them goes
// dark when it has nothing to say. A permanently-lit 0 between nets would be
// the only tag on the bar that is never silent.
function tagText(n) { return n ? String(n) : ''; }

// Sort in place, and ALWAYS before rendering, so a check-in logged while the
// table is sorted by callsign lands in its right place instead of at the foot.
// Three kinds of column and they cannot share a comparator: seq is a number
// and would sort 10 before 9 as a string, traffic is a boolean, everything
// else is text an operator typed and must compare case-insensitively.
//
// The traffic branch outlives its column. Nothing sorts by it today -- the
// check box and the column are both gone -- but the FIELD survives in the CSV
// at index 7, where it has to stay for archived logs to parse, so the
// comparator that reads it stays with it rather than being a hole to
// rediscover.
function sortRows(rows, col, dir) {
  return rows.sort(function (a, b) {
    var av = a[col], bv = b[col];
    if (av === undefined || av === null) { av = ''; }
    if (bv === undefined || bv === null) { bv = ''; }
    if (col === 'seq') { av = +av; bv = +bv; }
    else if (col === 'traffic') { av = av ? 1 : 0; bv = bv ? 1 : 0; }
    else { av = String(av).toLowerCase(); bv = String(bv).toLowerCase(); }
    return av < bv ? -dir : av > bv ? dir : 0;
  });
}

// WHERE A START TIME COMES FROM WHEN A LOG ARRIVES with rows already in it --
// imported from CSV, adopted off the station, restored from a backup.
//
// The panel stamps Start when it is first OPENED, which is a guess about a
// net that has not begun yet. That guess is fine for the net you are about to
// run and WRONG about any log that turns up afterwards: it belongs to a
// different net, on a different day, and keeping it put an operational period
// onto the ICS-309 that began after every entry inside it. Caught on a real
// 17 Aug log whose Start read 18:40Z over a first check-in at 18:04Z -- 18:40
// was simply when the panel had been opened.
//
// A log that carries its own start time keeps it; otherwise the earliest
// check-in is the honest answer, and an empty log has none at all. String
// compare is enough -- "18:04Z" is zero-padded, which is the same property
// deleteRow() already renumbers by.
function startTimeFor(header, rows) {
  if (header && header.nt) { return header.nt; }
  var earliest = '';
  (rows || []).forEach(function (r) {
    var u = ((r && r.utc) || '').trim();
    if (u && (!earliest || u < earliest)) { earliest = u; }
  });
  return earliest;
}

function csvField(v) {
  var s = String(v === undefined || v === null ? '' : v);
  return /[,"\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}

// RST Sent/Rcvd are APPENDED, not slotted in beside Grid where they belong
// logically. parseCSV() reads by column INDEX, so inserting them mid-row would
// make every CSV exported before they existed parse Notes as a signal report. Appending
// leaves those files reading exactly as they always did.
// FCC IS APPENDED TOO, at index 11, for exactly the reason RST was: this file
// is read by column INDEX. Y / N / empty, and EMPTY IS NOT N -- a CSV written
// before this column existed carries no answer, and reading its blank as "not
// in the database" would paint a whole archived net amber on the strength of
// a file that never said so.
var CSV_COLUMNS = ['#', 'UTC', 'Callsign', 'Name', 'City', 'State', 'Grid',
                   'Traffic', 'Notes', 'RST Sent', 'RST Rcvd', 'FCC'];

// The header fields, in one place. SIX sites used to spell this list out --
// persist, load, the CSV meta block, the CSV importer and both form-backup
// callbacks -- and adding Mode for the ADIF export meant a field could
// silently miss one and quietly fail to survive a page reload.
//
// `nt` IS THE START TIME, and it is here rather than derived from the first
// check-in because those are two different facts. A net opens when net
// control calls it; the first station answers some seconds or some minutes
// later, and on a quiet night the gap is the interesting part. Date was
// already stamped on first open and the time beside it was not, which left
// the one log the served agency reads saying WHICH DAY the net ran and never
// WHEN -- see start().
var HEADER_IDS = ['nn', 'nf', 'nc', 'nd', 'nt', 'nm'];

// THE HEADER BOXES THAT FORCE UPPERCASE AS THEY ARE TYPED, so the operator is
// not holding caps-lock down through a net. Three of the five, and the two
// left out are left out on purpose: Freq is digits and a unit, and Date is a
// stamped ISO string -- uppercasing either would be theatre.
//
// THE CHECK-IN BOXES ARE NOT IN THIS LIST. Name, City, Grid and Notes are
// still recorded exactly as the operator types them, for the reason fccCase()
// gives at length above: uppercasing a name or a place loses information the
// operator put there deliberately, and Notes is prose that reaches an ICS-309
// as a sentence somebody reads. The callsign box does its own uppercasing and
// always has -- a callsign has no case to lose.
var UPPER_IDS = ['nn', 'nc', 'nm'];

// The meta block's prefixes, so buildCSV and parseCSV cannot disagree about
// them. They were two hand-written lists, and "# NCS: " is seven characters
// while "# Freq: " is eight -- a slice() off by one silently imported the
// leading space into the net control callsign.
//
// A CSV written before Start existed carries no '# Start: ' line at all, and
// parseCSV simply does not set the field -- the same way it handles every
// other meta line it does not find. Nothing has to be migrated.
var CSV_META = [['nn', '# Net: '], ['nf', '# Freq: '], ['nc', '# NCS: '],
                ['nd', '# Date: '], ['nt', '# Start: '], ['nm', '# Mode: ']];

function buildCSV(header, rows, exportedAt) {
  var meta = CSV_META.map(function (p) {
    return p[1] + csvField((header && header[p[0]]) || '');
  });
  meta.push('# Exported: ' + exportedAt);
  var body = rows.map(function (e) {
    return [e.seq, e.utc, e.call, e.name, e.city, e.state, e.grid,
            e.traffic ? 'Y' : '', e.notes, e.rstS, e.rstR,
            e.fcc === true ? 'Y' : e.fcc === false ? 'N' : '']
      .map(csvField).join(',');
  });
  return [].concat(meta, [CSV_COLUMNS.join(',')], body).join('\r\n');
}

function fccFromCSV(v) {
  var t = (v || '').trim().toUpperCase();
  return t === 'Y' ? true : t === 'N' ? false : null;
}

function parseCSVLine(line) {
  var fields = [], cur = '', inQ = false, i, c;
  for (i = 0; i < line.length; i++) {
    c = line[i];
    if (c === '"') {
      if (inQ && line[i + 1] === '"') { cur += '"'; i++; }
      else { inQ = !inQ; }
    } else if (c === ',' && !inQ) { fields.push(cur); cur = ''; }
    else { cur += c; }
  }
  fields.push(cur);
  return fields;
}

function parseCSV(text) {
  var lines = String(text || '').replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n');
  var header = {}, rows = [], pastHeader = false;

  lines.forEach(function (line) {
    var trimmed = line.trim();
    if (!trimmed) { return; }

    if (trimmed.charAt(0) === '#') {
      var hit = null;
      CSV_META.forEach(function (p) {
        // startsWith on the FULL prefix including its trailing space, then
        // slice by that same prefix's length. The column-header row also
        // starts with '#', and falls through to the return below.
        if (trimmed.indexOf(p[1]) === 0) { hit = p; }
      });
      if (hit) { header[hit[0]] = trimmed.slice(hit[1].length).trim(); }
      else if (!pastHeader && parseCSVLine(trimmed)[0].trim() === '#') { pastHeader = true; }
      return;
    }

    if (!pastHeader) { pastHeader = true; }   // no column-header row; proceed

    var f = parseCSVLine(trimmed);
    if (f.length < 3) { return; }
    var seqN = parseInt(f[0], 10);
    if (isNaN(seqN)) { return; }
    rows.push({
      seq:     seqN,
      utc:     (f[1] || '').trim(),
      call:    (f[2] || '').trim().toUpperCase(),
      name:    (f[3] || '').trim(),
      city:    (f[4] || '').trim(),
      state:   (f[5] || '').trim(),
      grid:    (f[6] || '').trim(),
      traffic: (f[7] || '').trim().toUpperCase() === 'Y',
      notes:   (f[8] || '').trim(),
      // Absent in an older CSV, which is why they sit at the end.
      rstS:    (f[9] || '').trim(),
      rstR:    (f[10] || '').trim(),
      // Absent in any CSV written before this column, which is why blank maps
      // to null (never asked) and NOT to false (asked, not there).
      fcc:     fccFromCSV(f[11]),
      // A CSV never carried them. The row keeps the fields so a re-export
      // round-trips to the same shape rather than a shorter one.
      lat: null, lon: null,
    });
  });

  return { header: header, rows: rows };
}

// What a check-in with nothing else to say puts in the Message column. The
// standard spelling on a net's ICS-309, and in one place because it is the
// sort of string that otherwise gets typed twice and drifts.
var CHECKIN_MSG = 'Check-in';

// THE WINLINK MESSAGE BODY.
//
// THE CSV IS THE ATTACHMENT AND THIS IS THE LOG AGAIN, in full, rather than a
// covering note saying "see attached". The receiving end of a Winlink message
// may be a laptop in a shelter with no spreadsheet on it, a printer, or a
// screen someone reads aloud from -- and a log nobody can open is not a log
// that was delivered. The attachment is for the machine that imports it back;
// the body is for the person.
//
// ASCII ONLY, and that is not fussiness. This goes over HF at 1200 baud or
// slower through a gateway chain nobody here controls; the em dashes this
// project uses everywhere on screen are two bytes each and have arrived as
// mojibake often enough in this hobby to be worth avoiding on the one copy
// that leaves the building. Columns are padded rather than tabbed for the
// same reason -- a tab is rendered by whatever opens it.
//
// Pure, so the whole thing is assertable without a browser.
function padTo(text, width) {
  var v = String(text === undefined || text === null ? '' : text);
  return v.length >= width ? v.slice(0, width) : v + new Array(width - v.length + 1).join(' ');
}

var WL_COLS = [['#', 3], ['UTC', 7], ['CALLSIGN', 10], ['NAME', 20],
               ['CITY, ST', 20], ['NOTES', 0]];

function buildWinlinkBody(header, rows, meta) {
  meta = meta || {};
  var h = header || {};
  var out = ['NET LOG - ' + ((h.nn || '').trim() || 'Net'), ''];
  [['Freq ', h.nf], ['NCS  ', h.nc], ['Date ', h.nd], ['Start', h.nt],
   ['Mode ', h.nm]].forEach(function (f) {
    if ((f[1] || '').trim()) { out.push(f[0] + ': ' + String(f[1]).trim()); }
  });
  out.push('');

  out.push(WL_COLS.map(function (c) { return c[1] ? padTo(c[0], c[1]) : c[0]; }).join('').replace(/\s+$/, ''));
  (rows || []).forEach(function (r) {
    var place = [r.city, r.state].filter(Boolean).join(', ');
    out.push((padTo(r.seq, 3) + padTo(r.utc, 7) + padTo(r.call, 10)
              + padTo(r.name, 20) + padTo(place, 20)
              + String(r.notes || '')).replace(/\s+$/, ''));
  });

  var n = (rows || []).length;
  out.push('');
  out.push(n + ' check-in' + (n !== 1 ? 's' : '') + '.');
  if (meta.file) {
    out.push('Attached: ' + meta.file + ' - the same log as CSV, which OASIS'
             + ' and any spreadsheet can read back.');
  }
  if (meta.exportedAt) { out.push('Exported ' + meta.exportedAt + ' by OASIS'
                                  + (meta.version ? ' ' + meta.version : '') + '.'); }
  return out.join('\n');
}

// The subject line. It has to say WHICH net and WHEN without being opened,
// because in a mailbox of thirty messages that is all the recipient sees.
function buildWinlinkSubject(header, count) {
  var h = header || {};
  var bits = ['Net Log'];
  if ((h.nn || '').trim()) { bits.push(String(h.nn).trim()); }
  if ((h.nd || '').trim()) { bits.push(String(h.nd).trim()); }
  bits.push(count + ' check-in' + (count !== 1 ? 's' : ''));
  return bits.join(' - ');
}

// THE ICS-309 HANDOFF. Check-ins are stored UTC and displayed as HHmmZ, which
// is how nets are logged. ICS-309 is a LOCAL-TIME form, so every time crossing
// this boundary is CONVERTED, not relabelled -- otherwise one communications
// log ends up holding 1805Z in a field whose own auto-fill writes 1305L, with
// a single letter distinguishing them.
//
// toLocal is injected so this stays testable without a browser clock.
//
// TWO CONVERTERS ARE INJECTED, NOT ONE. `toLocal` turns a check-in's clock
// reading into an ICS time; `toDate` turns the free-text Date box into what a
// native <input type="date"> will actually accept. Both are injected for the
// same reason: this function stays pure and testable without a browser clock,
// and both conversions need facts -- the net's day, the machine's zone -- that
// do not live in this document.
function toICS309(header, rows, toLocal, toDate) {
  var nn = (header.nn || '').trim(), nc = (header.nc || '').trim();
  var nd = (header.nd || '').trim(), nf = (header.nf || '').trim();
  var nt = (header.nt || '').trim();

  // EACH COLUMN CARRIES WHAT ITS HEADING SAYS, and this used to pour four
  // fields into one. Message held "NAME — CITY, ST — notes", a manufactured
  // sentence nobody wrote, while the column the form calls "Call Sign / ID"
  // held a bare callsign and the name sat three fields away from it.
  //
  //     Message          the operator's OWN words -- Notes, and only Notes.
  //                      An empty Notes falls back to "Check-in", which is
  //                      the standard spelling on a net's ICS-309 and is not
  //                      an invention: a station that called in and said
  //                      nothing else DID check in, and that is the event
  //                      this line records. A blank cell says only that
  //                      somebody left a field empty.
  //     From Call Sign   "Call Sign / ID", so it takes both: N0CALL/JOHN
  //                      DOE. The ID half of that heading is what the
  //                      name was always meant to fill.
  //
  // CITY AND STATE ARE NOT ON THIS FORM AT ALL now, on purpose. They were
  // only ever there because the message line had room, they are not what an
  // ICS-309 records, and nothing is lost -- both still ride out in the CSV
  // and in the ADIF export, which are the files that keep them.
  //
  // (traffic) STAYS APPENDED, the one thing still joined onto the notes. The
  // check box is long gone from this panel but a row imported from an
  // archived CSV can still carry the flag at index 7, and traffic is the one
  // column on an ICS-309 that somebody acts on. Dropping it silently to keep
  // the cell pure would lose a fact the operator recorded.
  var logRows = rows.map(function (r) {
    var msg = (r.notes || '').trim() || CHECKIN_MSG;
    if (r.traffic) { msg += ' — (traffic)'; }
    return {
      time: toLocal(r.utc),
      msg:  msg,
      // filter(Boolean) so a check-in logged without a name is "N0CALL" and
      // never "N0CALL/" -- and a row that somehow has a name and no callsign
      // still says who it was rather than leading with a slash.
      fcs:  [r.call, r.name].filter(Boolean).join('/'),
      fmn:  '',
      tcs:  nc,
      tmn:  '',
    };
  });

  // f-df AND f-dt ARE NATIVE <input type="date">, which silently reject
  // anything that is not "YYYY-MM-DD". The Date box's own "2026-08-17 UTC"
  // was handed straight in, refused without a word, and the ICS-309 page's
  // first-load prefill then wrote TODAY into the gap -- so an archived net
  // exported as an ICS-309 carried the date it was exported on rather than
  // the date it ran. Wrong quietly is worse than blank.
  //
  // No formatter means an older caller or a test that does not exercise the
  // date: the raw box text goes through exactly as it always did.
  var day = toDate ? toDate(nd) : nd;

  return {
    'f-inc':       nn || 'Net Log',
    'f-net':       nn + (nf ? ' (' + nf + ')' : ''),
    'f-df':        day,
    'f-dt':        day,
    // THE NET'S OWN START TIME WINS OVER THE FIRST CHECK-IN, which is the
    // whole reason the box exists: the period this log covers begins when
    // net control opened the net, not when the first station happened to
    // answer. Falls back to the first check-in for a log written before the
    // box existed, or one whose operator cleared it. Converted like every
    // other time crossing this boundary -- ICS-309 is a LOCAL-TIME form.
    'f-tf':        nt ? toLocal(nt) : (rows.length ? toLocal(rows[0].utc) : ''),
    // The closing stamp IS the last row, so this needs no special case: close
    // the net and the to-time becomes the time it closed.
    'f-tt':        rows.length ? toLocal(rows[rows.length - 1].utc) : '',
    'f-op-name':   '',
    'f-op-call':   nc,
    'f-op-sig':    '',
    'f-prep-name': '',
    'f-prep-pos':  '',
    'f-prep-dt':   '',
    rows: logRows,
  };
}

// PRINT PAGINATION. A printed net log used to run its header once and then
// spill unlabelled rows across every following sheet -- page 3 of a long net
// was a table of callsigns with nothing saying which net, or which column was
// which. This returns the row ranges per sheet so the renderer can repeat the
// column header after each break, the same way ICS-309 does.
//
// A log that fits on one sheet returns a single range and gets NO break, which
// is the case that matters: most nets are short and must not grow a spurious
// second page.
var ROWS_PER_PAGE = 34;   // portrait rows that clear the header block

function paginate(n, perPage) {
  var size = perPage || ROWS_PER_PAGE;
  var pages = [], i;
  if (n <= 0) { return pages; }
  for (i = 0; i < n; i += size) { pages.push([i, Math.min(i + size, n)]); }
  return pages;
}

// THE PRECEDENCE, as a pure decision so it can be tested as data. Answers
// 'adopt' (take the station's), 'push' (this browser holds the only copy) or
// 'none' (nothing anywhere), and whether the local document must be stashed
// first. Counts are enough: the two documents are the same log or they are
// not, and a same-length pair is the ordinary case of a reload mid-net.
function adoptDecision(localCount, stationCount) {
  // Only CHECK-INS make a browser's copy worth keeping. A header with no rows is
  // a leftover (on a fresh station it is the last net the browser saw at this
  // address), so the station's own document wins, even an empty one.
  if (!stationCount && localCount) return { action: 'push', stash: false };
  return { action: 'adopt', stash: !!localCount && localCount !== stationCount };
}

// The net's state for the bar: ready (no check-in yet), open, or closed. A net
// is closed when its last row is net control's closing stamp (closeNet), so
// deleting that row opens it again. closedNote(utc): the stamp's words.
function netState(rows, ncs, closedNote) {
  if (!rows.length) { return 'ready'; }
  var last = rows[rows.length - 1];
  var by = (ncs || '').trim().toUpperCase();
  return by && last.call === by && last.notes === closedNote(last.utc) ? 'closed' : 'open';
}

export {
  netState, lev, callPrefix, fccCase, rstText, fccMark, fccFromCSV, tagText, sortRows,
  startTimeFor, buildCSV, parseCSV, toICS309, paginate, adoptDecision,
  buildWinlinkBody, buildWinlinkSubject,
  CHECKIN_MSG, HEADER_IDS, UPPER_IDS, CSV_COLUMNS, ROWS_PER_PAGE,
};
