// The DATA card's rules (web/layout/data-model.js).
import test from 'node:test';
import assert from 'node:assert';

const M = await import('../../src/oasis/web/layout/data-model.js');

const fresh = { kind: 'auto', state: 'fresh' };
const old = { kind: 'auto', state: 'stale' };
const failing = { kind: 'auto', state: 'fresh', error: '503' };
const held = { kind: 'auto', state: 'deferred' };
const user = { kind: 'user', age_days: 400 };
const shipped = { kind: 'shipped', as_of: '2026-09-15' };

test('a dataset the station refreshes is ok only when fresh and not failing', () => {
  assert.equal(M.grade(fresh), 'ok');
  for (const r of [old, failing, held, { kind: 'auto', state: 'missing' }]) assert.equal(M.grade(r), 'warn');
});

test('only the station\'s own datasets colour the card', () => {
  assert.equal(M.cardState([]), 'absent');
  assert.equal(M.cardState([fresh, user, shipped]), 'up');
  assert.equal(M.cardState([fresh, held]), 'warn');
  assert.equal(M.cardState([user, shipped]), 'up');          // a year-old upload is the operator's to renew
});

test('the station\'s first, then the rest, each in order', () => {
  const g = M.groups([user, fresh, shipped, old]);
  assert.deepEqual(g.auto, [fresh, old]);
  assert.deepEqual(g.rest, [user, shipped]);
});

test('the DATA tile names the first dataset that is not ok, else how many are kept up to date', () => {
  const fresh = { kind: 'auto', state: 'fresh', name: 'Satellites' };
  const old = { kind: 'auto', state: 'stale', name: 'FCC' };
  assert.deepEqual(M.face([fresh, old, { kind: 'user', name: 'RB' }]), { name: 'FCC', n: null });
  assert.deepEqual(M.face([fresh, { kind: 'shipped', name: 'Plan' }]), { name: null, n: 1 });
});
