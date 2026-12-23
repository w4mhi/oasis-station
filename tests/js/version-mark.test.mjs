// The "new version, reload" mark's decision (js/version-mark.js): the first
// version a page sees is its own; another is news, once.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createWatch } from '../../src/oasis/web/js/version-mark.js';

function watch() {
  const said = [];
  return { said, w: createWatch((version, mine) => said.push([version, mine])) };
}

test('the first version is the page\'s own and says nothing', () => {
  const { said, w } = watch();
  w.see('2.180.1');
  w.see('2.180.1');
  assert.deepEqual(said, []);
});

test('another version is said once, whoever repeats it', () => {
  const { said, w } = watch();
  ['2.180.1', '2.181.0', '2.181.0', '2.181.0'].forEach((v) => w.see(v));
  assert.deepEqual(said, [['2.181.0', '2.180.1']]);
});

test('a later deploy is said again, and one back to the page\'s own clears the mark', () => {
  const { said, w } = watch();
  ['2.180.1', '2.181.0', '2.182.0', '2.180.1'].forEach((v) => w.see(v));
  assert.deepEqual(said, [['2.181.0', '2.180.1'], ['2.182.0', '2.180.1'], [null, '2.180.1']]);
});

test('no answer is never a version', () => {
  const { said, w } = watch();
  [null, undefined, '', '2.180.1', null, 7].forEach((v) => w.see(v));
  assert.deepEqual(said, []);
});
