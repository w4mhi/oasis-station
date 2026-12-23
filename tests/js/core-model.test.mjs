// CORE's rows (layout/core-model.js): what each state draws, and the card's colour.
import test from 'node:test';
import assert from 'node:assert/strict';
import { coreCard, coreHint, coreRow, serviceWarning } from '../../src/oasis/web/layout/core-model.js';

test('a row says its state, its version only while active', () => {
  assert.deepEqual(coreRow({ state: 'ACTIVE', version: '0.14.14' }), { dim: false, cls: 'up', version: 'v0.14.14', title: null });
  assert.equal(coreRow({ state: 'STOPPED', version: '3.25' }).version, null);
  assert.deepEqual(coreRow({ state: 'NO DATABASE' }), { dim: false, cls: 'warn', version: null, title: 'state.no_database.title' });
  assert.deepEqual(coreRow({ state: 'NOT INSTALLED' }), { dim: true, cls: '', version: null, title: 'state.not_installed.title' });
});

test('stopped by the operator: dimmed, no colour', () => {
  assert.deepEqual(coreRow({ state: 'OFF' }), { dim: true, cls: '', version: null, title: null });
});

test('the card is its worst live row; not installed and stopped by the operator do not count', () => {
  assert.equal(coreCard({ a: { state: 'ACTIVE' }, b: { state: 'OFF' }, c: { state: 'NOT INSTALLED' } }), 'up');
  assert.equal(coreCard({ a: { state: 'ACTIVE' }, b: { state: 'NO DATABASE' } }), 'warn');
  assert.equal(coreCard({ a: { state: 'NO DATABASE' }, b: { state: 'STOPPED' } }), 'down');
  assert.equal(coreCard({ a: { state: 'OFF' } }), null);
});

test('GrayWolf with its position log off: an amber row, its line under the rows, and its card', () => {
  const core = { flask: { state: 'ACTIVE' }, aprs: { state: 'POS DB OFF', service: 'aprs' } };
  assert.equal(coreRow(core.aprs).cls, 'warn');
  assert.equal(coreCard(core), 'warn');
  assert.equal(coreHint(core), 'state.pos_db_off.title');
  assert.equal(coreHint({ flask: { state: 'ACTIVE' } }), null);
  assert.equal(serviceWarning(core, 'aprs'), 'POS DB OFF');
  assert.equal(serviceWarning({ aprs: { state: 'ACTIVE', service: 'aprs' } }, 'aprs'), null);
  assert.equal(serviceWarning(core, 'adsb'), null);
  assert.equal(serviceWarning(undefined, 'aprs'), null);
});
