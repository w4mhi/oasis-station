// The CPU tile's fan glyph (layout/fan.js): spinning only on evidence.
import test from 'node:test';
import assert from 'node:assert/strict';
import { fanClass } from '../../src/oasis/web/layout/fan.js';

test('no fan: hidden', () => {
  assert.equal(fanClass(null, 50), 'cpu-fan');
});

test('the tachometer decides when there is one', () => {
  assert.equal(fanClass({ state: 1, max: 4, rpm: 1988 }, 54.5), 'cpu-fan show ok spin');     // .46, 2026-10-08
  assert.equal(fanClass({ state: 1, max: 4, rpm: 0 }, 54.5), 'cpu-fan show ok static');      // commanded, not turning
});

test('without one, the kernel\'s command', () => {
  assert.equal(fanClass({ state: 2, max: 4, rpm: null }, 70), 'cpu-fan show warn spin');
  assert.equal(fanClass({ state: 0, max: 4, rpm: null }, 85), 'cpu-fan show hot static');
  assert.equal(fanClass({ state: 0, max: 4, rpm: null }, null), 'cpu-fan show static');
});
