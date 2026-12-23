// js/adsb.js: old oasis's aircraft colours and airline names, ported as they were.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { altColor, operator } from '../../src/oasis/web/js/adsb.js';

test('altitude bands are old oasis\'s, edges inclusive', () => {
  assert.equal(altColor(0), '#8d24d8');
  assert.equal(altColor(1500), '#8d24d8');
  assert.equal(altColor(1501), '#3939f7');
  assert.equal(altColor(10000), '#00ffff');
  assert.equal(altColor(35000), '#ff8000');
  assert.equal(altColor(43000), '#ff0000');
  assert.equal(altColor(45000), '#ff00ff');
});

test('on the ground and unknown are their own colours, never a band', () => {
  assert.equal(altColor('ground'), '#a0522d');
  assert.equal(altColor(null), '#b8c4d0');
  assert.equal(altColor(undefined), '#b8c4d0');
  assert.equal(altColor(-50), '#b8c4d0');
});

test('an airline flight gets its telephony name; a registration gets none', () => {
  assert.equal(operator('ASA405'), 'ALASKA');
  assert.equal(operator(' dal1234 '), 'DELTA');
  assert.equal(operator('N12345'), '');
  assert.equal(operator('ZZZ12'), '');
  assert.equal(operator(''), '');
});
