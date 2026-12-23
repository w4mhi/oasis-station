// SYSLOG's warnings and errors not seen on this screen (STATION's mark, the kiosk's SYSLOG).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { seenMark, unseen } from '../../src/oasis/web/js/unseen-model.js';

const at = (s) => `2026-10-13T14:02:${s}+00:00`;
const ms = (s) => Date.parse(at(s));

test('a warning followed by an info still counts: the worst unseen, not the latest', () => {
  const evs = [{ at: at('11'), level: 'warning' }, { at: at('12'), level: 'info' }];
  assert.deepEqual(unseen(evs, ms('00')), { n: 1, level: 'warn' });
});

test('an error wins over warnings; what came before the mark is seen', () => {
  const evs = [{ at: at('05'), level: 'error' }, { at: at('11'), level: 'warning' }, { at: at('20'), level: 'error' }];
  assert.deepEqual(unseen(evs, ms('10')), { n: 2, level: 'down' });
  assert.deepEqual(unseen(evs, ms('20')), { n: 0, level: null });
  assert.deepEqual(unseen([{ at: at('30'), level: 'info' }, { at: at('31') }], 0), { n: 0, level: null });
});

test('looking marks the newest event by the station\'s clock, else now', () => {
  assert.equal(seenMark([{ at: at('11') }, { at: at('40') }], 5), ms('40'));
  assert.equal(seenMark([], 5), 5);
});
