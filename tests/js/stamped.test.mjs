// A SAVE's name (web/js/stamped.js): the loaded file's, stamped, never the loaded file itself.
import test from 'node:test';
import assert from 'node:assert/strict';
import { stamp, stampedName } from '../../src/oasis/web/js/stamped.js';

const AT = new Date(2026, 9, 18, 15, 30, 12);
test('a save is named after what was loaded, stamped to the second, a stamp never stacked', () => {
  assert.equal(stamp(AT), '20261018-153012');
  assert.equal(stampedName('club-plan.csv', 'radio-memories', 'csv', AT), 'club-plan-20261018-153012.csv');
  assert.equal(stampedName('club-plan-20261017-090000.csv', 'radio-memories', 'csv', AT), 'club-plan-20261018-153012.csv');
  assert.equal(stampedName('', 'radio-memories', 'csv', AT), 'radio-memories-20261018-153012.csv');
  assert.ok(!stampedName('a.csv', 'x', 'csv', AT).includes(':'));
});
