// The kiosk's WINLINK view (plugins/kiosk/web/views/winlink/model.js).
import test from 'node:test';
import assert from 'node:assert/strict';

import { dayOf, listed, shownOf, whoOf } from '../../src/oasis/plugins/kiosk/web/views/winlink/model.js';

test('the list\'s day headings: today, yesterday, else the date', () => {
  const now = new Date(2026, 9, 25, 14, 0);
  assert.equal(dayOf(new Date(2026, 9, 25, 8, 0).toISOString(), now), 'today');
  assert.equal(dayOf(new Date(2026, 9, 24, 23, 0).toISOString(), now), 'yesterday');
  assert.equal(dayOf(new Date(2026, 9, 20, 12, 0).toISOString(), now), '2026-10-20');
  assert.equal(dayOf('nonsense', now), '');
});

test('a row names the sender of what came in, else who it went to', () => {
  assert.equal(whoOf({ box: 'in', from: 'N0CALL', to: ['N1CALL'] }), 'N0CALL');
  assert.equal(whoOf({ box: 'sent', from: 'N1CALL', to: ['N0CALL', 'N2CALL'] }), 'N0CALL, N2CALL');
});

test('the message shown: the chosen one while listed, else the newest', () => {
  const list = [{ mid: 'B' }, { mid: 'A' }];
  assert.equal(shownOf(list, 'A').mid, 'A');
  assert.equal(shownOf(list, 'Z').mid, 'B');
  assert.equal(shownOf([], 'A'), null);
});

test('the unread first, then the rest, each in the order they came', () => {
  const ms = [{ mid: 'A' }, { mid: 'B', unread: true }, { mid: 'C' }, { mid: 'D', unread: true }];
  assert.deepEqual(listed(ms).map((m) => m.mid), ['B', 'D', 'A', 'C']);
});
