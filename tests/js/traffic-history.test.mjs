import test from 'node:test';
import assert from 'node:assert/strict';
import { histories } from '../../src/oasis/plugins/traffic/web/map/history.js';

const tick = () => new Promise(resolve => setImmediate(resolve));
const row = (key, lat = 2) => ({ key, lat, lon: 3, heard_at: 10000 + lat });
test('overlapping trail reads cannot resurrect removed stations or an old window', async () => {
  const requests = new Map();
  let lines;
  const update = histories(data => { lines = data.features.filter(f => f.geometry.type === 'LineString'); },
    key => new Promise(resolve => requests.set(key, resolve)));
  update([row('a'), row('b'), row('c')], 4320, 10002);
  update([row('a'), row('c')], 15, 10002);
  for (const resolve of requests.values()) resolve([{ t: 1, lat: 1, lon: 2 }, { t: 9999, lat: 1, lon: 3 }]);
  await tick();
  assert.equal(lines.length, 2);
  assert.deepEqual(lines[0].geometry.coordinates, [[3, 1], [3, 2]]);
  update([row('a', 3)], 4320, 10003);
  assert.equal(lines.length, 1);
  assert.deepEqual(lines[0].geometry.coordinates, [[2, 1], [3, 1], [3, 2], [3, 3]]);
  update([], 4320, 10003);
  assert.deepEqual(lines, []);
});

test('wildcard trail requests are bounded and queued work is dropped when trails turn off', async () => {
  const reads = [];
  const update = histories(() => {}, () => new Promise(resolve => reads.push(resolve)));
  update(Array.from({ length: 30 }, (_, i) => row(i)), 60, 10002);
  assert.equal(reads.length, 4);
  update([], 60, 10003);
  reads.forEach(resolve => resolve([]));
  await tick();
  assert.equal(reads.length, 4);
});
