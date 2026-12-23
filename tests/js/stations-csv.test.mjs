// The Memory card's file (plugins/receiver/web/panel/stations-csv.js): the
// operator's own format as he wrote it, a CHIRP export, and SAVE's output read back.
import test from 'node:test';
import assert from 'node:assert';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
require('../../src/oasis/plugins/receiver/web/panel/chirp.js');
const S = require('../../src/oasis/plugins/receiver/web/panel/stations-csv.js');
const RTL = [24e6, 1766e6], PLUTO = [46875001, 6e9];

// A city's FM list as saved on .46 (2026-10-02): the mode column's header is "WFM".
const SEATTLE = 'name,frequency,WFM\n"KNKX (Jazz, Blues, NPR News)",88.5,WFM\nKISW (Rock),99.9,WFM\n';

test('the operator\'s file reads as written: names with commas, MHz, the mode found by its values', () => {
  const r = S.importCsv(SEATTLE, ...RTL);
  assert.deepStrictEqual(r.memories, [
    { label: 'KNKX (Jazz, Blues, NPR News)', f: 88500000, mode: 'WFM' },
    { label: 'KISW (Rock)', f: 99900000, mode: 'WFM' }]);
  assert.strictEqual(r.skipped, 0);
});

test('a name with commas but no quotes keeps its row, and the mode column is still found', () => {
  // The stick's copy of that list (.17, 2026-10-19): the first name unquoted.
  const r = S.importCsv('name,frequency,WFM\nKNKX (Jazz, Blues, NPR News),88.5,WFM\nKISW (Rock),99.9,WFM\n', ...RTL);
  assert.deepStrictEqual(r.memories, [
    { label: 'KNKX (Jazz, Blues, NPR News)', f: 88500000, mode: 'WFM' },
    { label: 'KISW (Rock)', f: 99900000, mode: 'WFM' }]);
});

test('what SAVE writes, LOAD reads back the same', () => {
  const mem = S.importCsv(SEATTLE, ...RTL).memories.concat([{ label: 'NOAA "WX1"', f: 162550000, mode: 'NFM' }]);
  const text = S.exportCsv(mem);
  assert.ok(text.startsWith('name,frequency,mode\n"KNKX (Jazz, Blues, NPR News)",88.5,WFM\n'));
  assert.deepStrictEqual(S.importCsv(text, ...RTL).memories, mem);
});

test('a CHIRP export loads too, and each radio keeps its own range', () => {
  const chirp = 'Location,Name,Frequency,Duplex,Offset,Tone,rToneFreq,cToneFreq,Mode\n'
    + '1,K4SWL,147.080,+,0.6,Tone,103.5,88.5,FM\n2,SAT,2400.000,,0,,88.5,88.5,FM\n';
  assert.deepStrictEqual(S.importCsv(chirp, ...RTL).memories.map((m) => m.f), [147080000]);
  assert.deepStrictEqual(S.importCsv(chirp, ...PLUTO).memories.map((m) => m.f), [147080000, 2400000000]);
});

test('a file without a name and a frequency is refused, never half-read', () => {
  assert.ok(S.importCsv('call,where\nN0CALL,FN31\n', ...RTL).error);
  assert.ok(S.importCsv('', ...RTL).error);
});
