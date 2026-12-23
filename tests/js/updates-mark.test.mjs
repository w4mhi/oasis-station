// The UPDATES mark's decision (js/updates-mark.js): shown only for a count above zero.
import test from 'node:test';
import assert from 'node:assert/strict';
import { words } from '../../src/oasis/web/js/updates-mark.js';

const t = (key, vars = {}) => `${key}${vars.n ? `:${vars.n}` : ''}`;

test('a count above zero is the mark, anything else hides it', () => {
  assert.deepEqual(words(3, t), { text: 'updates.mark:3', title: 'updates.mark.title' });
  [0, null, undefined, -1, 'x', 1.5].forEach((n) => assert.equal(words(n, t), null));
});
