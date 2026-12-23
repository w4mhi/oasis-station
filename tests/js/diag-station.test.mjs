// DIAG's STATION view: the words and lamps for VERIFY and STORAGE.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { diskClass, diskLamps, grantsTally, grantsWord, rowClass, size, treeFound, treeTally, treeWord }
  from '../../src/oasis/web/panels/diag/station-model.js';

const verify = (counts = {}, grants = {}) => ({
  tree: { available: true, files: 798, counts: { missing: 0, altered: 0, extra: 0, ...counts }, missing: [], altered: [], extra: [] },
  grants: { available: true, units: 31, helpers: 9, missing: [], missing_n: 0, older: [], ...grants } });

test('sizes read in the unit that fits', () => {
  assert.deepEqual([0, 512, 1536, 110 * 1024 ** 2, 3.14 * 1024 ** 3, 2 * 1024 ** 3, 250 * 1024 ** 3].map(size),
    ['0 B', '512 B', '1.5 KB', '110 MB', '3.1 GB', '2 GB', '250 GB']);
});

test("the bar's TREE and GRANTS cells say the worst finding", () => {
  assert.deepEqual(treeWord(null), { key: 'diag.never', cls: 'none' });
  assert.equal(treeWord(verify()).key, 'diag.tree.as_released');
  assert.deepEqual(treeWord(verify({ altered: 2, extra: 1 })), { key: 'diag.tree.n_altered', n: 2, cls: 'warn' });
  assert.equal(treeWord(verify({ missing: 1, altered: 2 })).cls, 'down');
  assert.equal(treeWord(verify({ extra: 3 })).key, 'diag.tree.n_extra');
  assert.equal(treeWord({ tree: { available: false } }).key, 'diag.tree.no_manifest');
  assert.equal(grantsWord(verify()).key, 'diag.grants.as_written');
  assert.equal(grantsWord(verify({}, { older: ['/x'] })).key, 'diag.grants.n_older');
  assert.equal(grantsWord(verify({}, { missing_n: 2, older: ['/x'] })).cls, 'down');
  assert.equal(grantsWord(verify({}, { available: false })).key, 'diag.grants.unknown');
});

test('the tallies count, and the findings read worst first', () => {
  const v = verify({ missing: 1, altered: 2, extra: 1 });
  assert.deepEqual(treeTally(v.tree).map((c) => c.n), [795, 1, 2, 1]);
  assert.deepEqual(grantsTally(v.grants).map((c) => c.n), [31, 9, 0, 0]);
  const tree = { missing: [{ path: 'm' }], altered: [{ path: 'a' }], extra: [{ path: 'e' }] };
  assert.deepEqual(treeFound(tree).map((f) => [f.path, f.kind, f.cls]),
    [['m', 'missing', 'down'], ['a', 'altered', 'warn'], ['e', 'extra', 'none']]);
});

test("the disk's lamps are on safety's scale", () => {
  const lamps = diskLamps(71, { warn: 90, stop: 97 });
  assert.equal(lamps.length, 30);
  assert.equal(lamps.filter((l) => l.on).length, 21);
  assert.deepEqual([lamps[26].zone, lamps[27].zone, lamps[29].zone], ['g', 'a', 'r']);
  assert.deepEqual([lamps[27].mark, lamps[29].mark], ['warn', 'stop']);
  assert.equal(diskLamps(0.4, {}).filter((l) => l.on).length, 1);          // anything at all lights one
  assert.equal(diskLamps(null, {}).filter((l) => l.on).length, 0);
  assert.deepEqual([diskClass(71, { warn: 90, stop: 97 }), diskClass(93, { warn: 90, stop: 97 }),
    diskClass(98, { warn: 90, stop: 97 }), diskClass(null)], ['up', 'warn', 'down', 'none']);
});

test('a budgeted row warns near its budget', () => {
  assert.equal(rowClass({ id: 'speech.cache', size: 45, budget: 50 }), 'warn');
  assert.equal(rowClass({ id: 'speech.cache', size: 10, budget: 50 }), 'up');
  assert.equal(rowClass({ id: 'maps', size: 10 }), 'plain');
  assert.equal(rowClass({ id: 'rest', size: 10 }), 'none');
});
