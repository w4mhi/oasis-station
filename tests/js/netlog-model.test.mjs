/*
 * The NET LOGGER's pure decisions (panels/netlog/model.js), tested as data.
 * The panel's structural facts are asserted in tests/test_netlog_panel.py.
 *
 * Several of these tests are the only record of a bug the old page had already
 * been fixed for. The CSV column order is the sharpest: RST Sent and RST
 * Rcvd are APPENDED rather than sitting beside Grid where they belong logically,
 * because the importer reads by column INDEX — moving them would make every CSV
 * exported before they existed parse its Notes as a signal report.
 */
import test from 'node:test';
import assert from 'node:assert';

import * as NL from '../../src/oasis/web/panels/netlog/model.js';
import * as FT from '../../src/oasis/web/js/form-time.js';

function row(o) {
  return Object.assign({
    seq: 1, utc: '18:05Z', call: 'N0CALL', name: '', city: '', state: '',
    grid: '', rstS: '', rstR: '', traffic: false, notes: '', lat: null, lon: null,
  }, o);
}

// ── the tab tag ─────────────────────────────────────────────────────────────

test('the tab tag is empty at zero, not "0"', function () {
  /* Every other tag on this band goes dark when it has nothing to say: RADIO's
     frequency, WINLINK's unread count, EVENTS' unacknowledged count. A
     permanently-lit 0 between nets would be the only one that never does. */
  assert.strictEqual(NL.tagText(0), '');
  assert.strictEqual(NL.tagText(1), '1');
  assert.strictEqual(NL.tagText(24), '24');
});

// ── the station copy ────────────────────────────────────────────────────────
//
// Salvaged with common/net_log.py from the decommissioned cockpit branch on
// 2026-09-10. Before it the whole log lived in one browser's localStorage, so
// clearing site data destroyed the one artifact that outlives the event.

test('a station log with rows wins over this browser', function () {
  /* The station is the shared truth: it is what the kiosk reads and what
     survives a cleared profile. A reload mid-net is the ordinary case and both
     copies agree, so nothing is stashed. */
  assert.deepStrictEqual(NL.adoptDecision(6, 6), { action: 'adopt', stash: false });
  assert.deepStrictEqual(NL.adoptDecision(0, 6), { action: 'adopt', stash: false });
});

test('a station that has never run a net does not erase this browser', function () {
  /* The migration path. Every log written before the store existed is here, and
     an empty station document adopted over it would be silent data loss on the
     one file the served agency actually receives. */
  assert.deepStrictEqual(NL.adoptDecision(6, 0), { action: 'push', stash: false });
});

test('a browser holding only a header does not reach the station', function () {
  /* A fresh station and a browser that once ran a net at this address: the
     header alone is a leftover, so the station's own (empty) document wins. */
  assert.deepStrictEqual(NL.adoptDecision(0, 0), { action: 'adopt', stash: false });
});

test('a divergent local log is stashed before it is replaced', function () {
  /* Two browsers logging the same net is the known limit of a whole-document
     write -- see common/net_log.py's write(). It cannot be merged here, so the
     losing copy is kept rather than dropped: one localStorage key against the
     only artifact in this project that cannot be regenerated. */
  assert.deepStrictEqual(NL.adoptDecision(9, 6), { action: 'adopt', stash: true });
  assert.deepStrictEqual(NL.adoptDecision(2, 20), { action: 'adopt', stash: true });
});

// ── sorting ─────────────────────────────────────────────────────────────────

test('seq sorts numerically, not as text', function () {
  /* The bug: as strings, 10 sorts before 9, so the tenth check-in of a net
     landed between the first and the second. */
  const rows = [row({ seq: 10 }), row({ seq: 9 }), row({ seq: 2 })];
  assert.deepStrictEqual(NL.sortRows(rows, 'seq', 1).map(r => r.seq), [2, 9, 10]);
  assert.deepStrictEqual(NL.sortRows(rows, 'seq', -1).map(r => r.seq), [10, 9, 2]);
});

test('traffic sorts as a boolean', function () {
  const rows = [row({ seq: 1, traffic: false }), row({ seq: 2, traffic: true })];
  assert.deepStrictEqual(NL.sortRows(rows, 'traffic', -1).map(r => r.seq), [2, 1]);
});

test('text columns sort case-insensitively', function () {
  /* An operator types some rows and the FCC lookup uppercases others, so one
     column holds both cases. A case-sensitive sort files every uppercase name
     ahead of every lowercase one. */
  const rows = [row({ seq: 1, name: 'bravo' }), row({ seq: 2, name: 'Alpha' })];
  assert.deepStrictEqual(NL.sortRows(rows, 'name', 1).map(r => r.seq), [2, 1]);
});

test('a missing value sorts as empty rather than throwing', function () {
  const rows = [row({ seq: 1, name: 'Alpha' }), { seq: 2, utc: '18:00Z', call: 'K4ABC' }];
  assert.doesNotThrow(function () { NL.sortRows(rows, 'name', 1); });
});

// ── RST ─────────────────────────────────────────────────────────────────────

test('RST reads as one column and is blank when neither half was taken', function () {
  assert.strictEqual(NL.rstText(row({ rstS: '59', rstR: '59' })), '59/59');
  assert.strictEqual(NL.rstText(row({ rstS: '33', rstR: '' })), '33/—');
  assert.strictEqual(NL.rstText(row({ rstS: '', rstR: '57' })), '—/57');
  assert.strictEqual(NL.rstText(row({ rstS: '', rstR: '' })), '',
    'a net where nobody took reports must not print a column of dashes');
});

// ── FCC casing ──────────────────────────────────────────────────────────────

test('the lookup is uppercased, never title-cased', function () {
  /* Title-casing invents errors that were not in the source. These four are the
     cases that made the decision: MCDONALD -> Mcdonald, O'BRIEN -> O'brien,
     SMITH III -> Smith Iii, and a stored "McDonald" flattened to "Mcdonald".
     Uppercase loses information but never asserts anything false. */
  assert.strictEqual(NL.fccCase('mcdonald'), 'MCDONALD');
  assert.strictEqual(NL.fccCase("O'Brien"), "O'BRIEN");
  assert.strictEqual(NL.fccCase('McDonald'), 'MCDONALD');
  assert.strictEqual(NL.fccCase(''), '');
  assert.strictEqual(NL.fccCase(null), '');
});

// ── callsign suggestions ────────────────────────────────────────────────────

test('the whole typed string is the search prefix past two characters', function () {
  /* "W4" alone would ask the FCC index for every callsign in the fourth
     district; "W4M" means the operator has narrowed it and the search should
     narrow with them. */
  assert.strictEqual(NL.callPrefix('W4M'), 'W4M');
  assert.strictEqual(NL.callPrefix('N0CALL'), 'N0CALL');
  assert.strictEqual(NL.callPrefix('W4'), 'W4');
  assert.strictEqual(NL.callPrefix('K'), 'K');
});

test('suggestions rank by distance to what was actually typed', function () {
  assert.strictEqual(NL.lev('N0CALL', 'N0CALL'), 0);
  assert.ok(NL.lev('N0CALL', 'N0CALM') < NL.lev('N0CALL', 'W4ABC'));
});

// ── CSV ─────────────────────────────────────────────────────────────────────

test('RST stays APPENDED so pre-3.65 exports still parse', function () {
  /* THE test in this file. parseCSV reads by column index: field 8 is Notes in
     every CSV this project has ever written. Slotting RST in beside Grid where
     it belongs logically would silently reinterpret every archived net log. */
  assert.deepStrictEqual(NL.CSV_COLUMNS,
    ['#', 'UTC', 'Callsign', 'Name', 'City', 'State', 'Grid',
     'Traffic', 'Notes', 'RST Sent', 'RST Rcvd', 'FCC']);

  const legacy = [
    '# Net: Tuesday Net',
    '#,UTC,Callsign,Name,City,State,Grid,Traffic,Notes,',
    '1,18:05Z,N0CALL,JOHN,ANYTOWN,NC,EM95,Y,check the antenna',
  ].join('\r\n');
  const out = NL.parseCSV(legacy);
  assert.strictEqual(out.rows[0].notes, 'check the antenna',
    'a pre-3.65 CSV must not read its Notes as a signal report');
  assert.strictEqual(out.rows[0].rstS, '');
  assert.strictEqual(out.rows[0].rstR, '');
});

test('CSV round-trips a log through export and import', function () {
  const header = { nn: 'ARES/RACES Net', nf: '146.520 MHz', nc: 'N0CALL',
                   nd: '2026-09-10 UTC', nt: '18:00Z', nm: 'FM' };
  const rows = [
    row({ seq: 1, utc: '18:05Z', call: 'N0CALL', name: 'JOHN', city: 'ANYTOWN',
          state: 'NC', grid: 'EM95', rstS: '59', rstR: '59', traffic: true,
          notes: 'net control' }),
    row({ seq: 2, utc: '18:07Z', call: 'K4ABC', name: 'DANA', city: 'BOONE',
          state: 'NC', grid: 'EM96', rstS: '33', rstR: '', traffic: false,
          notes: '' }),
  ];
  const back = NL.parseCSV(NL.buildCSV(header, rows, '2026-09-10T18:30:00Z'));

  NL.HEADER_IDS.forEach(function (id) {
    assert.strictEqual(back.header[id], header[id], id + ' did not survive the round trip');
  });
  assert.strictEqual(back.rows.length, 2);
  ['seq', 'utc', 'call', 'name', 'city', 'state', 'grid', 'rstS', 'rstR',
   'traffic', 'notes'].forEach(function (f) {
    assert.deepStrictEqual(back.rows[0][f], rows[0][f], f + ' changed');
    assert.deepStrictEqual(back.rows[1][f], rows[1][f], f + ' changed');
  });
});

test('a comma, a quote or a newline in Notes cannot break the row', function () {
  const rows = [row({ notes: 'call, then "wait" for NCS' })];
  const back = NL.parseCSV(NL.buildCSV({}, rows, 'x'));
  assert.strictEqual(back.rows.length, 1);
  assert.strictEqual(back.rows[0].notes, 'call, then "wait" for NCS');
});

test('the meta prefixes are read by their own length', function () {
  /* "# NCS: " is seven characters and "# Freq: " is eight. Two hand-written
     lists slicing by a hard-coded number imported the leading space into the
     net control callsign. */
  const back = NL.parseCSV(['# Net: Tuesday', '# Freq: 146.520', '# NCS: N0CALL',
                            '# Date: 2026-09-10', '# Start: 18:00Z',
                            '# Mode: FM'].join('\n'));
  assert.strictEqual(back.header.nn, 'Tuesday');
  assert.strictEqual(back.header.nf, '146.520');
  assert.strictEqual(back.header.nc, 'N0CALL');
  assert.strictEqual(back.header.nd, '2026-09-10');
  assert.strictEqual(back.header.nt, '18:00Z');
  assert.strictEqual(back.header.nm, 'FM');
});

test('a CSV written before Start existed simply has no start time', function () {
  /* The meta block is read by prefix, so an absent line sets nothing. Nothing
     to migrate, and an archived net must not acquire a start time it never
     recorded -- toICS309 falls back to the first check-in for exactly this. */
  const back = NL.parseCSV(['# Net: Tuesday', '# Date: 2026-09-10',
                            '#,UTC,Callsign', '1,18:05Z,N0CALL'].join('\r\n'));
  assert.strictEqual(back.header.nt, undefined);
  assert.strictEqual(back.rows.length, 1);
});

test('a row with no callsign column count is skipped, not half-imported', function () {
  const back = NL.parseCSV('#,UTC,Callsign\r\nnot-a-number,x,y\r\n1,18:00Z,N0CALL');
  assert.strictEqual(back.rows.length, 1);
  assert.strictEqual(back.rows[0].call, 'N0CALL');
});

// ── the ICS-309 handoff ─────────────────────────────────────────────────────

test('times are CONVERTED into the ICS-309, not relabelled', function () {
  /* A communications log holding 1805Z in a field whose own auto-fill writes
     1305L, with a single letter distinguishing them, is the failure this
     conversion exists to prevent. The converter is injected so the assertion
     does not depend on where the test machine is. */
  const called = [];
  const fake = function (utc) { called.push(utc); return 'LOCAL(' + utc + ')'; };
  const out = NL.toICS309({ nn: 'Tuesday Net', nc: 'N0CALL', nd: '2026-09-10',
                            nf: '146.520 MHz' },
                          [row({ seq: 1, utc: '18:05Z' }), row({ seq: 2, utc: '18:40Z' })],
                          fake);
  assert.strictEqual(out.rows[0].time, 'LOCAL(18:05Z)');
  assert.strictEqual(out['f-tf'], 'LOCAL(18:05Z)', 'the from-time must be converted too');
  assert.strictEqual(out['f-tt'], 'LOCAL(18:40Z)', 'the to-time must be converted too');
  assert.ok(called.length >= 4, 'every time crossing the boundary must be converted');
});

test("the net's own start time is the ICS-309 from-time, not the first check-in", function () {
  /* A net opens when net control calls it; the first station answers later, and
     the log covers the period from the former. Converted like every other time
     crossing the boundary -- ICS-309 is a local-time form. */
  const fake = function (utc) { return 'LOCAL(' + utc + ')'; };
  const out = NL.toICS309({ nt: '18:00Z' },
                          [row({ seq: 1, utc: '18:05Z' }), row({ seq: 2, utc: '18:40Z' })],
                          fake);
  assert.strictEqual(out['f-tf'], 'LOCAL(18:00Z)');
  assert.strictEqual(out['f-tt'], 'LOCAL(18:40Z)', 'the to-time is still the last row');
});

test('a log with no start time still opens at its first check-in', function () {
  /* Every net logged before the box existed, and any net whose operator cleared
     it. Falling back is what keeps an archived CSV exporting the same ICS-309
     it always did. */
  const fake = function (utc) { return 'LOCAL(' + utc + ')'; };
  const out = NL.toICS309({}, [row({ seq: 1, utc: '18:05Z' })], fake);
  assert.strictEqual(out['f-tf'], 'LOCAL(18:05Z)');
});

test('a check-in clock reading is not a timestamp, and the ICS-309 says so', function () {
  /* THE BUG THIS PINS. Check-ins are stored "18:04Z" -- an hour and a minute
     with no day -- and new Date("18:04Z") is an Invalid Date, so toLocalHHMM()
     returned '' for every one of them. The Time column, the operational-period
     From and the To all arrived blank on a real form and nothing said why. */
  assert.strictEqual(FT.toLocalHHMM('18:04Z'), '',
    'the old converter cannot parse a bare clock reading -- this is the defect');
  /* Asserted against the same instant rather than a literal, so this passes in
     CI's UTC and on a bench in Pacific alike -- the claim is that the day is
     applied, not which zone the test machine sits in. */
  const expected = FT.hhmmL(new Date('2026-08-17T18:04:00Z'));
  assert.strictEqual(FT.utcClockToLocalHHMM('2026-08-17', '18:04Z'), expected,
    "given the net's day it converts");
  assert.strictEqual(FT.utcClockToLocalHHMM('2026-08-17', '1804'), expected,
    'a time retyped in the inline editor converts too');
  assert.strictEqual(FT.utcClockToLocalHHMM('', '18:04Z'), '', 'no day, no answer');
  assert.strictEqual(FT.utcClockToLocalHHMM('2026-08-17', 'junk'), '',
    'junk must not write NaNL into a form');
});

test('the operational-period date is what a date input will accept', function () {
  /* f-df and f-dt are native <input type="date">, which silently reject
     anything but YYYY-MM-DD. The Date box's own "2026-08-17 UTC" went straight
     in, was refused without a word, and the page's first-load prefill then
     wrote TODAY over the gap -- so an archived net carried its export date. */
  const id = function (s) { return s; };
  const out = NL.toICS309({ nd: '2026-08-17 UTC' }, [], id,
                          function () { return '2026-08-17'; });
  assert.strictEqual(out['f-df'], '2026-08-17');
  assert.strictEqual(out['f-dt'], '2026-08-17');
});

test('a log that arrives takes its start from its own earliest check-in', function () {
  /* The panel stamps Start when it is OPENED. That guess belongs to the net you
     are about to run, never to a log imported or adopted afterwards -- a real
     17 Aug log came back reading 18:40Z (when the panel was opened) over a first
     check-in at 18:04Z, putting an operational period on the ICS-309 that began
     after every entry inside it. */
  const rows = [row({ seq: 1, utc: '18:05Z' }), row({ seq: 2, utc: '18:04Z' }),
                row({ seq: 3, utc: '18:40Z' })];
  assert.strictEqual(NL.startTimeFor({}, rows), '18:04Z',
    'earliest, not first in the array -- the table can be sorted any way');
  assert.strictEqual(NL.startTimeFor({ nt: '17:55Z' }, rows), '17:55Z',
    'a log carrying its own start time keeps it');
  assert.strictEqual(NL.startTimeFor({}, []), '', 'an empty log has no start');
  assert.strictEqual(NL.startTimeFor({}, [row({ utc: '' })]), '',
    'a row with no time cannot supply one');
});

test('each ICS-309 column carries what its heading says', function () {
  /* Message used to hold "NAME — CITY, ST — notes", a sentence nobody wrote,
     while the column the form calls "Call Sign / ID" held a bare callsign and
     the name sat three fields away from it. Message is the operator's own
     words; the ID half of the From heading is what the name fills. */
  const id = function (s) { return s; };
  const out = NL.toICS309({ nc: 'N0CALL' }, [row({
    name: 'DANA', city: 'BOONE', state: 'NC', notes: 'has traffic for Raleigh',
    call: 'K4ABC',
  })], id);
  assert.strictEqual(out.rows[0].msg, 'has traffic for Raleigh', 'notes, and only notes');
  assert.strictEqual(out.rows[0].fcs, 'K4ABC/DANA', 'call sign / ID, both halves');
  assert.strictEqual(out.rows[0].tcs, 'N0CALL', 'net control is the TO station');
});

test('city and state do not reach the ICS-309 at all', function () {
  /* They are not what this form records, and nothing is lost -- both still ride
     out in the CSV and in the ADIF export, which are the files that keep them. */
  const id = function (s) { return s; };
  const out = NL.toICS309({}, [row({ city: 'BOONE', state: 'NC', notes: '' })], id);
  assert.ok(out.rows[0].msg.indexOf('BOONE') === -1);
  assert.ok(out.rows[0].fcs.indexOf('BOONE') === -1);
});

test('a check-in with no notes still says it checked in', function () {
  /* The standard spelling on a net's ICS-309, and not an invention: a station
     that called in and said nothing else DID check in, and that is the event
     the line records. A blank cell says only that somebody left a field empty. */
  const id = function (s) { return s; };
  const out = NL.toICS309({}, [row({ name: 'DANA', call: 'K4ABC', notes: '' }),
                               row({ call: 'N0CALL', notes: '   ' })], id);
  assert.strictEqual(out.rows[0].msg, NL.CHECKIN_MSG);
  assert.strictEqual(out.rows[0].fcs, 'K4ABC/DANA');
  assert.strictEqual(out.rows[1].msg, NL.CHECKIN_MSG, 'whitespace is not a message');
});

test('a real message is never replaced by the fallback', function () {
  const id = function (s) { return s; };
  const out = NL.toICS309({}, [row({ notes: 'has traffic for Raleigh' })], id);
  assert.strictEqual(out.rows[0].msg, 'has traffic for Raleigh');
});

test('a name or a callsign missing never leaves a bare slash', function () {
  const id = function (s) { return s; };
  const out = NL.toICS309({}, [row({ call: 'K4ABC', name: '' }),
                               row({ call: '', name: 'DANA' })], id);
  assert.strictEqual(out.rows[0].fcs, 'K4ABC');
  assert.strictEqual(out.rows[1].fcs, 'DANA');
});

test('the traffic flag still reaches the form from an archived CSV', function () {
  /* The check box is long gone from the panel, but a row imported from an
     archived CSV carries the flag at index 7, and traffic is the one column on
     an ICS-309 somebody acts on. */
  const id = function (s) { return s; };
  const out = NL.toICS309({}, [row({ notes: 'for Raleigh', traffic: true }),
                               row({ notes: '', traffic: true })], id);
  assert.strictEqual(out.rows[0].msg, 'for Raleigh — (traffic)');
  assert.strictEqual(out.rows[1].msg, NL.CHECKIN_MSG + ' — (traffic)',
    'it rides on the fallback too, rather than standing alone');
});

test('a net with no name still names the incident', function () {
  const out = NL.toICS309({}, [], function (s) { return s; });
  assert.strictEqual(out['f-inc'], 'Net Log');
  assert.strictEqual(out['f-tf'], '', 'an empty log has no first check-in to convert');
});

// ── print pagination ────────────────────────────────────────────────────────

test('a log that fits one sheet gets no page break', function () {
  /* Most nets are short and must not grow a spurious second page. The renderer
     keys off pages.length <= 1, so this is the assertion that keeps it. */
  assert.strictEqual(NL.paginate(1).length, 1);
  assert.strictEqual(NL.paginate(NL.ROWS_PER_PAGE).length, 1);
  assert.deepStrictEqual(NL.paginate(0), []);
});

test('a long log breaks into whole pages that cover every row exactly once', function () {
  const pages = NL.paginate(80, 34);
  assert.deepStrictEqual(pages, [[0, 34], [34, 68], [68, 80]]);
  const covered = pages.reduce(function (n, p) { return n + (p[1] - p[0]); }, 0);
  assert.strictEqual(covered, 80, 'pagination dropped or duplicated rows');
});

// ── the page's structural facts ─────────────────────────────────────────────

test('the FCC answer has three states, and "never asked" is not "not there"', function () {
  /* THE DISTINCTION THIS WHOLE FEATURE RESTS ON. Amber asserts "we asked the
     FCC database and this callsign is not in it". On a box where the FCC
     feature is not installed the lookup cannot run at all — reading that as
     "not in the database" would paint EVERY row amber and turn the mark into
     decoration. Same for a row logged before the lookup answered, and for a row
     read out of a CSV written before the column existed. */
  assert.strictEqual(NL.fccMark(false), '?', 'a station that is not there is unmarked');
  assert.strictEqual(NL.fccMark(true), '');
  assert.strictEqual(NL.fccMark(null), '',
    'never asked must not be marked — that is an assertion we cannot make');
  assert.strictEqual(NL.fccMark(undefined), '');
});

test('the FCC column is APPENDED, and blank is not N', function () {
  /* Same rule that governs RST: this file is read by column INDEX, so the new
     column goes at the end and an older file simply has nothing there. */
  assert.strictEqual(NL.CSV_COLUMNS[11], 'FCC');
  assert.strictEqual(NL.CSV_COLUMNS.length, 12);

  assert.strictEqual(NL.fccFromCSV('Y'), true);
  assert.strictEqual(NL.fccFromCSV('N'), false);
  assert.strictEqual(NL.fccFromCSV(''), null, 'a blank must not read as "not there"');
  assert.strictEqual(NL.fccFromCSV(undefined), null);

  // A CSV from before the column exists: every row comes back unknown, and NOT
  // amber. This is the archived-net-turns-amber regression.
  const legacy = ['#,UTC,Callsign,Name,City,State,Grid,Traffic,Notes,RST Sent,RST Rcvd',
                  '1,18:05Z,N0CALL,JOHN,ANYTOWN,NC,EM95,,,59,59'].join('\r\n');
  const old = NL.parseCSV(legacy);
  assert.strictEqual(old.rows[0].fcc, null);
  assert.strictEqual(NL.fccMark(old.rows[0].fcc), '');
});

test('the FCC state round-trips through the CSV', function () {
  const rows = [
    row({ seq: 1, call: 'N0CALL', fcc: true }),
    row({ seq: 2, call: 'VE3ABC', fcc: false }),
    row({ seq: 3, call: 'TACTICAL1', fcc: null }),
  ];
  const back = NL.parseCSV(NL.buildCSV({}, rows, 'x'));
  assert.deepStrictEqual(back.rows.map(r => r.fcc), [true, false, null]);
  assert.deepStrictEqual(back.rows.map(r => r.call), ['N0CALL', 'VE3ABC', 'TACTICAL1']);
});

test('the Winlink body is the log again, not a covering note', function () {
  /* The receiving end may be a laptop with no spreadsheet, a printer, or a
     screen somebody reads aloud from. A log nobody can open is not a log that
     was delivered -- the attachment is for the machine, the body for a person. */
  const body = NL.buildWinlinkBody(
    { nn: 'ARES/RACES Net', nf: '147.080', nc: 'N0CALX', nd: '2026-08-17 UTC',
      nt: '18:04Z', nm: 'FM' },
    [row({ seq: 1, utc: '18:04Z', call: 'N0CALL', name: 'JOHN DOE',
           city: 'SPRINGFIELD', state: 'WA', notes: '' }),
     row({ seq: 2, utc: '18:05Z', call: 'N0CALM', name: 'JANE ROE',
           city: 'SPRINGFIELD', state: 'WA', notes: '3/0/0/1' })],
    { file: 'net-log.csv' });
  assert.ok(body.indexOf('N0CALL') !== -1, 'every station is named');
  assert.ok(body.indexOf('N0CALM') !== -1);
  assert.ok(body.indexOf('3/0/0/1') !== -1, 'notes travel with the row');
  assert.ok(body.indexOf('147.080') !== -1, 'the header travels too');
  assert.ok(body.indexOf('18:04Z') !== -1, 'the start time is stated');
  assert.ok(body.indexOf('2 check-ins') !== -1);
  assert.ok(body.indexOf('net-log.csv') !== -1, 'the body names its attachment');
});

test('nothing in a Winlink body is outside ASCII', function () {
  /* It goes over HF through a gateway chain nobody here controls. The em dashes
     this project uses everywhere on screen are two bytes each; the one copy
     that leaves the building must not depend on them surviving. */
  const body = NL.buildWinlinkBody(
    { nn: 'Tuesday Net', nd: '2026-08-17 UTC' },
    [row({ seq: 1, utc: '18:04Z', call: 'N0CALL', name: 'DANA',
           city: 'BOONE', state: 'NC', notes: 'has traffic' })],
    { file: 'x.csv', exportedAt: '2026-09-21T18:50:00Z', version: '3.384.3' });
  assert.ok(!/[^\x00-\x7F]/.test(body), 'found a non-ASCII byte in the body');
});

test('a Winlink body survives an empty log and missing header fields', function () {
  /* The send button refuses an empty log, but the builder is pure and must not
     throw on one -- nor print "undefined" for a header field never typed. */
  const body = NL.buildWinlinkBody({}, [], {});
  assert.ok(body.indexOf('undefined') === -1, 'no undefined leaked into the text');
  assert.ok(body.indexOf('null') === -1);
  assert.ok(body.indexOf('0 check-ins') !== -1);
});

test('a row with no name or place still lines up in the body', function () {
  const body = NL.buildWinlinkBody({}, [row({
    seq: 1, utc: '18:04Z', call: 'N0CALL', name: '', city: '', state: '',
    notes: 'mobile',
  })], {});
  const line = body.split('\n').filter(l => l.indexOf('N0CALL') === 0 || l.indexOf('1  ') === 0)[0];
  assert.ok(line.indexOf('undefined') === -1);
  assert.ok(line.indexOf('mobile') !== -1, 'the notes are still reachable');
});

test('the Winlink subject says which net and when without being opened', function () {
  /* In a mailbox of thirty messages the subject is all the recipient sees. */
  assert.strictEqual(
    NL.buildWinlinkSubject({ nn: 'ARES/RACES Net', nd: '2026-08-17 UTC' }, 7),
    'Net Log - ARES/RACES Net - 2026-08-17 UTC - 7 check-ins');
  assert.strictEqual(NL.buildWinlinkSubject({}, 1), 'Net Log - 1 check-in',
    'a nameless net still gets a usable subject, and one check-in is singular');
});

test('the net\'s state: ready with no check-in, open, closed by net control\'s stamp', async () => {
  const { netState } = await import('../../src/oasis/web/panels/netlog/model.js');
  const note = (utc) => `Net closed at ${utc}`;
  assert.equal(netState([], 'N0CALL', note), 'ready');
  const rows = [{ call: 'N0CALL', utc: '1800', notes: '' }, { call: 'N0CALM', utc: '1801', notes: '' }];
  assert.equal(netState(rows, 'n0call', note), 'open');
  assert.equal(netState([...rows, { call: 'N0CALL', utc: '1830', notes: 'Net closed at 1830' }], 'n0call ', note), 'closed');
  assert.equal(netState([...rows, { call: 'N0CALM', utc: '1830', notes: 'Net closed at 1830' }], 'N0CALL', note), 'open');
});
