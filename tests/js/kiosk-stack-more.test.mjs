// The grown stack's lines (plugins/kiosk/web/core/stack-more.js).
import test from 'node:test';
import assert from 'node:assert/strict';

import { inbox, msgAge, nextOldest, outbox, urgent } from '../../src/oasis/plugins/kiosk/web/core/stack-more.js';

const M = [
  { box: 'in', from: 'N0CALL-5', subject: 'Net check-in', date: '2026-10-28T17:00:00Z', unread: true },
  { box: 'out', to: ['N0CALL-6'], subject: 'Status', date: '2026-10-28T16:00:00Z' },
  { box: 'in', from: 'N0CALL-7', subject: '', date: '2026-10-28T18:00:00Z', unread: false },
  { box: 'sent', from: 'N0CALL', subject: 'Old', date: '2026-10-28T19:00:00Z' }];

test('the inbox, newest first; the outbox', () => {
  assert.deepEqual(inbox(M, 5).map((m) => [m.from, m.unread]), [['N0CALL-7', false], ['N0CALL-5', true]]);
  assert.deepEqual(inbox(M, 1).length, 1);
  assert.deepEqual(outbox(M), [{ to: 'N0CALL-6', subject: 'Status' }]);
  assert.deepEqual(inbox(null, 3), []);
});

test('a message\'s age', () => {
  const now = Date.parse('2026-10-28T18:00:00Z');
  assert.equal(msgAge(Date.parse('2026-10-28T17:48:00Z'), now), '12 min');
  assert.equal(msgAge(Date.parse('2026-10-28T15:00:00Z'), now), '3 h');
  assert.equal(msgAge(Date.parse('2026-10-26T18:00:00Z'), now), '2 d');
});

test('the alert to show: in force first, then the newest', () => {
  const a = { id: 'a', heard_at: 100, expires: 200 };
  const b = { id: 'b', heard_at: 150, expires: 500 };
  assert.equal(urgent([a, b], 300).id, 'b');
  assert.equal(urgent([a], 300).id, 'a');
  assert.equal(urgent([], 300), null);
});

test('the next oldest automatic datasets', () => {
  const rows = [{ name: 'A', kind: 'auto', age_days: 17 }, { name: 'B', kind: 'auto', age_days: 9 },
    { name: 'C', kind: 'user', age_days: 99 }, { name: 'D', kind: 'auto', age_days: 2 }, { name: 'E', kind: 'auto', age_days: null }];
  assert.deepEqual(nextOldest(rows).map((r) => r.name), ['B', 'D']);
});
