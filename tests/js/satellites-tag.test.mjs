// SATELLITES' tag: a monitored satellite overhead (green), else one rising within ten minutes (amber).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { SOON_S, nextUp } from '../../src/oasis/plugins/satellites/web/map/tag-model.js';

const now = 1000000;
const passes = {
  25544: [{ aos: now + 300, los: now + 900 }],
  43017: [{ aos: now - 120, los: now + 400 }],
  99999: [{ aos: now - 60, los: now + 600 }],
  40069: [{ aos: now + SOON_S + 1, los: now + SOON_S + 600 }],
};

test('overhead wins over rising; only the monitored count', () => {
  assert.equal(nextUp(passes, [25544, 43017], now).norad, 43017);
  assert.equal(nextUp(passes, [25544, 43017], now).state, 'up');
  assert.equal(nextUp(passes, [43017, 99999], now).norad, 99999);           // the one setting last
});

test('rising within ten minutes is soon; later, or none monitored, is nothing', () => {
  assert.deepEqual(nextUp(passes, [25544], now), { state: 'soon', norad: 25544, aos: now + 300, los: now + 900 });
  assert.equal(nextUp(passes, [40069], now), null);
  assert.equal(nextUp(passes, [], now), null);
  assert.equal(nextUp({}, [25544], now), null);
});
