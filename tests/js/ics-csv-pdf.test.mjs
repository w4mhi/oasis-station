// The ICS forms' CSV, CHIRP columns and PDF fields, and the net log's hand-off to the ICS-309.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { parseCSV, sectionOf } from '../../src/oasis/countries/us/web/ics/common/csv.js';
import { tones, transmitMHz } from '../../src/oasis/countries/us/web/ics/common/chirp.js';
import { fillField } from '../../src/oasis/countries/us/web/ics/common/pdf-field.js';
import { handOff, mergeLogRows } from '../../src/oasis/web/js/ics309-log.js';

const ICS = new URL('../../src/oasis/countries/us/web/ics/', import.meta.url);
globalThis.PDFLib = createRequire(import.meta.url)(new URL('vendor/pdf-lib.min.js', ICS).pathname);

test('a quoted cell keeps its line breaks, commas and quotes', () => {
  const rows = parseCSV('\uFEFF# HEADER\r\nMessage,"one, ""two""\r\n# three"\r\n\r\nTo,EOC\r\n');
  assert.deepEqual(rows, [['# HEADER'], ['Message', 'one, "two"\n# three'], ['To', 'EOC']]);
  assert.equal(sectionOf(rows[0]), '# HEADER');
  assert.equal(sectionOf(rows[1]), null);
  assert.equal(sectionOf(['# HEADER', '', '']), '# HEADER');        // a spreadsheet pads its rows
});

test('CHIRP: the Tone column decides the tones', () => {
  const ch = { rToneFreq: '103.5', cToneFreq: '88.5', dtcsCode: '23', dtcsPolarity: 'NR' };
  assert.deepEqual(tones({ ...ch, tone: '' }), { tx: '', rx: '' });
  assert.deepEqual(tones({ ...ch, tone: 'Tone' }), { tx: '103.5', rx: '' });
  assert.deepEqual(tones({ ...ch, tone: 'TSQL' }), { tx: '88.5', rx: '88.5' });
  assert.deepEqual(tones({ ...ch, tone: 'DTCS' }), { tx: 'D023N', rx: 'D023I' });
});

test('CHIRP: the transmit frequency, a split and a receive-only channel included', () => {
  const tx = (duplex, offset) => transmitMHz({ frequency: '146.52', duplex, offset });
  assert.equal(tx('', '0.6'), '146.5200');
  assert.equal(tx('+', '0.6'), '147.1200');
  assert.equal(tx('-', '0.6'), '145.9200');
  assert.equal(tx('split', '147.10'), '147.1000');
  assert.equal(tx('off', ''), '');
});

test('a typed signature is drawn on each FEMA form, and its page fills it', async () => {
  for (const [n, names] of Object.entries({ 205: ['ICS 205 6. Signature'], 309: [],
    213: ['ICS 213 8. Approved by Signature', 'ICS 213 10. Replied by Signature'], 214: null })) {
    const doc = await PDFLib.PDFDocument.load(readFileSync(new URL(`ics-${n}/ics_forms_${n}.pdf`, ICS)), { ignoreEncryption: true });
    const form = doc.getForm();
    const font = await doc.embedFont(PDFLib.StandardFonts.Helvetica);
    const signs = form.getFields().filter((f) => f instanceof PDFLib.PDFSignature).map((f) => f.getName());
    for (const name of names || signs) assert.ok(signs.includes(name), name);
    if (n !== '309') assert.ok(signs.length, n);
    const drawn = [];
    for (const p of doc.getPages()) { const d = p.drawText.bind(p); p.drawText = (s, o) => { drawn.push(s); d(s, o); }; }
    for (const name of signs) fillField(form, font, name, 'N0CALL');
    assert.equal(drawn.length, signs.length);
    form.flatten();
    assert.ok((await doc.save()).length > 1000);
    assert.throws(() => fillField(form, font, 'no such field', 'x'));
    const page = readFileSync(new URL(`ics-${n}/ics-${n}.js`, ICS), 'utf8');
    for (const s of signs) assert.ok(page.includes(s), `${n} fills ${s}`);
  }
});

test('the net log joins an ICS-309 being filled, and never twice', () => {
  const row = (time, msg) => ({ time, msg, fcs: '', fmn: '', tcs: '', tmn: '' });
  const sent = { 'f-inc': 'Net Log', 'f-df': '2026-12-23', rows: [row('08:00', 'net'), row('', '')] };
  const fresh = { 'f-df': '2026-12-22', 'f-tf': '07:00', 'f-inc': '', rows: [row('', '')] };
  assert.equal(handOff(null, sent), sent);
  assert.equal(handOff(fresh, sent), sent);                          // only what the form fills by itself
  const held = { 'f-inc': 'Flood', 'f-net': '', rows: [row('07:10', 'typed')] };
  const out = handOff(held, sent);
  assert.equal(out['f-inc'], 'Flood');
  assert.equal(out['f-df'], '2026-12-23');
  assert.deepEqual(out.rows.map((r) => r.msg), ['typed', 'net']);
  assert.deepEqual(handOff(out, sent).rows, out.rows);
  assert.equal(mergeLogRows(held.rows, held.rows).dupes, 1);
});
