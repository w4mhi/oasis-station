// The kiosk's control mode (plugins/kiosk/web/core/control.js; specs/2026-10-29-kiosk-control-mode-spec.md).
import test from 'node:test';
import assert from 'node:assert/strict';

import { IDLE_MS, createControl } from '../../src/oasis/plugins/kiosk/web/core/control.js';

const make = () => { const seen = []; return { seen, c: createControl((on) => seen.push(on)) }; };

test('the opener opens and a second press closes', () => {
  const { seen, c } = make();
  c.toggle(0);
  assert.equal(c.open, true);
  c.toggle(1000);
  assert.equal(c.open, false);
  assert.deepEqual(seen, [true, false]);
});

test('15 s without a touch closes it; a touch starts the 15 s again', () => {
  const { seen, c } = make();
  assert.equal(IDLE_MS, 15000);
  c.toggle(0);
  c.tick(IDLE_MS - 1);
  assert.equal(c.open, true);
  c.touch(10000);
  c.tick(IDLE_MS + 1);
  assert.equal(c.open, true);
  c.tick(10000 + IDLE_MS);
  assert.equal(c.open, false);
  assert.deepEqual(seen, [true, false]);
});

test('closed, nothing ticks or touches it open; close twice says it once', () => {
  const { seen, c } = make();
  c.touch(0);
  c.tick(99999);
  c.close(1);
  assert.equal(c.open, false);
  c.toggle(2);
  c.close(3);
  c.close(4);
  assert.deepEqual(seen, [true, false]);
});
