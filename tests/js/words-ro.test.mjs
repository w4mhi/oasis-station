// Romanian words for a Romanian voice (plugins/speech/web/words-ro.js).
import test from 'node:test';
import assert from 'node:assert/strict';

const ro = await import('../../src/oasis/plugins/speech/web/words-ro.js');
const en = await import('../../src/oasis/plugins/speech/web/words-en.js');

test('a number agrees with what it counts', () => {
  assert.equal(ro.number(1, 'km'), 'un');                       // un kilometru
  assert.equal(ro.number(1, 'mi'), 'o');                        // o milă
  assert.equal(ro.number(2, 'km'), 'doi');
  assert.equal(ro.number(2, 'mi'), 'două');
  assert.equal(ro.number(2, 'degrees'), 'două');                // neuter: două grade
  assert.equal(ro.number(12, 'minutes'), 'douăsprezece');
  assert.equal(ro.number(12, 'km'), 'doisprezece');
  assert.equal(ro.number(21, 'mi'), 'douăzeci și una');
  assert.equal(ro.number(21, 'km'), 'douăzeci și unu');
  assert.equal(ro.number(35), 'treizeci și cinci');
  assert.equal(ro.number(0), 'zero');
});

test('hundreds and thousands', () => {
  assert.equal(ro.number(100), 'o sută');
  assert.equal(ro.number(202, 'mi'), 'două sute două');
  assert.equal(ro.number(1000), 'o mie');
  assert.equal(ro.number(2500, 'km'), 'două mii cinci sute');
  assert.equal(ro.number(21000), 'douăzeci și una de mii');
});

test('from twenty a counted noun takes "de", by the last two digits', () => {
  assert.equal(ro.counted(10, 'minutes'), 'zece');
  assert.equal(ro.counted(19, 'minutes'), 'nouăsprezece');
  assert.equal(ro.counted(20, 'minutes'), 'douăzeci de');
  assert.equal(ro.counted(42, 'degrees'), 'patruzeci și două de');
  assert.equal(ro.counted(100, 'km'), 'o sută de');
  assert.equal(ro.counted(105, 'km'), 'o sută cinci');
  assert.equal(en.counted(42, 'degrees'), 'forty-two');          // English adds nothing
});

test('a callsign is spelled with Romanian digits', () => {
  assert.equal(ro.spell('yo3abc-9'), 'Y O trei A B C liniuță nouă');
  assert.equal(ro.spell('KN34bj'), 'K N trei patru B J');
});

test('the clock is said as after "ora"', () => {
  assert.equal(ro.clock(18, 0), 'optsprezece');
  assert.equal(ro.clock(18, 30), 'optsprezece și treizeci');
  assert.equal(ro.clock(1, 0), 'unu');
  assert.equal(ro.clock(2, 2), 'două și două');
  assert.equal(ro.clock(21, 21), 'douăzeci și unu și douăzeci și unu');
  assert.equal(ro.clock(0, 5), 'zero și cinci');
  assert.equal(ro.clock(0, 0), 'zero');
});

test('both word files offer the same functions', () => {
  const fns = (m) => Object.keys(m).filter((k) => typeof m[k] === 'function').sort();
  assert.deepEqual(fns(en).filter((k) => k !== 'needsDe'), fns(ro).filter((k) => k !== 'needsDe'));
});
