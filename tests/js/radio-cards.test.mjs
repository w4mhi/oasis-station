// web/static/radio-cards/cards.js: what a card's summary line lists.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isPresent, parseBand, subtitle } from '../../src/oasis/web/static/radio-cards/cards.js';

test('N/A, alone or with why, is not a feature', () => {
  for (const v of ['N/A', 'N/A: no GPS receiver, no TNC, no APRS', 'n/a - none', 'TBD', '—', '', '  ']) assert.equal(isPresent(v), false, v);
  for (const v of ['[MENU] > 33', 'C4FM', 'Built-in GPS', 'NA-1 button']) assert.equal(isPresent(v), true, v);
});

test('the UV-9G summary names no GPS and no digital mode', () => {
  const data = { 'Band Operation': '144-148/420-450 MHz', 'TX Power': '5W', 'Dual Watch': '[MENU] > 7',
                 'GPS/APRS': 'N/A', 'Digital Modes': 'N/A' };
  const line = subtitle({ FormFactor: 'HT' }, data);
  assert.ok(line.includes('Dual Watch') && line.includes('5W'), line);
  assert.ok(!line.includes('GPS') && !line.includes('N/A'), line);
});

test('every shipped cell that says the radio lacks something is N/A alone', async () => {
  const { readFileSync } = await import('node:fs');
  const text = readFileSync(new URL('../../src/oasis/web/static/radio-cards/radio-cards.csv', import.meta.url), 'utf8');
  // the old forms: a leading "- no ...", "(no ...)" or "(none...)"
  assert.ok(!/,"?\s*(?:-\s*no\b|\(no\b|\(none)/i.test(text), 'a negative cell not written as N/A');
  assert.ok(!/N\/A\s*[:\-]/.test(text), 'N/A with an explanation after it');
});

test('every number of a run ending in MHz is read, 4 m included', () => {
  assert.equal(parseBand('HF / 50 / 144 / 430 MHz'), 'HF/6m/2m/70cm');
  assert.equal(parseBand('TX 70-70.5 MHz'), '4m');
});
