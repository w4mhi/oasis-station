// HEARD's pure parts (receiver/web/panel/heard-model.js).
import test from 'node:test';
import assert from 'node:assert';

const H = await import('../../src/oasis/plugins/receiver/web/panel/heard-model.js');

test('lines on air first then the latest; the ignored, faint and steady set aside; a kept one stays a line', () => {
  const r = (hz, on_air, ago_s, x = {}) => ({ hz, on_air, ago_s, ...x });
  const { lines, aside } = H.order([r(1, false, 40), r(2, true, 0), r(3, false, 5), r(4, true, 0, { steady: true }),
    r(5, false, 1, { faint: true }), r(6, false, 2, { ignored: true, kept: false }), r(7, false, null, { kept: true, faint: true }),
    null, { hz: 'x' }]);
  assert.deepStrictEqual(lines.map((x) => x.hz), [2, 3, 1, 7]);          // never heard: last
  assert.deepStrictEqual(aside.map((x) => x.hz), [4, 5, 6]);
  assert.deepStrictEqual(H.order(undefined), { lines: [], aside: [] });
});

test('the ring keeps at most 15, × remembers it, ▲ brings it back ringed when there is room', () => {
  const none = { kept: [], ignored: [] };
  const one = H.choose(none, 5, 'keep');
  assert.deepStrictEqual(one, { kept: [5], ignored: [] });
  const ign = H.choose(one, 5, 'ignore');
  assert.deepStrictEqual(ign, { kept: [], ignored: [{ hz: 5, ringed: true }] });
  assert.deepStrictEqual(H.choose(ign, 5, 'back'), { kept: [5], ignored: [] });
  assert.deepStrictEqual(H.choose(H.choose(none, 6, 'ignore'), 6, 'back'), none);       // never ringed: back plain
  const full = { kept: Array.from({ length: 15 }, (_, i) => i + 100), ignored: [{ hz: 5, ringed: true }] };
  assert.strictEqual(H.choose(full, 7, 'keep'), null);
  assert.deepStrictEqual(H.choose(full, 5, 'back').kept.includes(5), false);                // MONITOR full: back without it
  assert.deepStrictEqual(H.choose(one, 5, 'drop'), none);
});

test('last heard in words', () => {
  assert.deepStrictEqual(H.ago(1), ['receiver.heard.now', 0]);
  assert.deepStrictEqual(H.ago(20), ['receiver.heard.ago_s', 20]);
  assert.deepStrictEqual(H.ago(150), ['receiver.heard.ago_min', 3]);
  assert.deepStrictEqual(H.ago(7200), ['receiver.heard.ago_h', 2]);
  assert.deepStrictEqual(H.ago(null), ['receiver.heard.unheard', 0]);              // kept, not heard since the start
});

test('a row shows its level now while on air, else its peak', () => {
  assert.strictEqual(H.level({ on_air: true, last_db: 40, peak_db: 42 }), 40);
  assert.strictEqual(H.level({ on_air: false, last_db: 10, peak_db: 42 }), 42);
});
