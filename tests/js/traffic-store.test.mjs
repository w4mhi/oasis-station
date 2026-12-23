// TRAFFIC's rows: the bus's live picture and the recorder's history, in either order.
import test from 'node:test';
import assert from 'node:assert';

const S = await import('../../src/oasis/plugins/traffic/web/list/store.js');

const env = (key, data) => ({ topic: `traffic.${key}`, data });
const fire = { id: '602278', type: 'object', symbol: '/:', heard_at: 1000 };
const recorded = { key: 'aprs.602278', type: 'object', symbol: '/:', first_heard: 100, last_heard: 1000 };

test('a station the bus replays before the history keeps the recorder\'s first heard', () => {
  const rows = new Map();
  S.heard(rows, env('aprs.602278', fire));             // the replay: first heard reads as its latest beacon
  S.remember(rows, [recorded]);
  assert.equal(rows.get('aprs.602278').first_heard, 100);
  assert.equal(rows.get('aprs.602278').live, true);
});

test('history before the bus: first heard stays the recorder\'s through later beacons', () => {
  const rows = new Map();
  S.remember(rows, [recorded]);
  S.heard(rows, env('aprs.602278', { ...fire, heard_at: 1600 }));
  assert.equal(rows.get('aprs.602278').first_heard, 100);
  assert.equal(rows.get('aprs.602278').heard_at, 1600);
});

test('a history older than what the bus said never takes its fields back', () => {
  const rows = new Map();
  S.heard(rows, env('aprs.602278', { ...fire, heard_at: 2000, comment: 'now' }));
  S.remember(rows, [{ ...recorded, comment: 'then' }]);
  assert.equal(rows.get('aprs.602278').comment, 'now');
  assert.equal(rows.get('aprs.602278').heard_at, 2000);
});
