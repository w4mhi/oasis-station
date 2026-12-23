// SHOW ON THE KIOSK's model (plugins/kiosk/web/layout-model.js).
import test from 'node:test';
import assert from 'node:assert/strict';

import { ROWS, tick, view } from '../../src/oasis/plugins/kiosk/web/layout-model.js';

const ALL = ['aprs', 'adsb', 'nwr', 'satellites', 'winlink'];

test('the rows in the flags\' order', () => {
  assert.deepEqual(ROWS, ['aprs', 'adsb', 'wx', 'sat', 'data']);
});

test('AUTO: the boxes are what is installed, DATA ticked', () => {
  const v = view({ auto: true, flags: null }, ['aprs', 'nwr']);
  assert.equal(v.auto, true);
  assert.deepEqual(v.rows.map((r) => [r.key, r.on, r.installed]),
    [['aprs', true, true], ['adsb', false, false], ['wx', true, true], ['sat', false, false], ['data', true, true]]);
});

test('a choice: the boxes are the flags, whatever is installed', () => {
  const v = view({ auto: false, flags: '10010' }, ALL);
  assert.equal(v.auto, false);
  assert.deepEqual(v.rows.map((r) => r.on), [true, false, false, true, false]);
});

test('ADS-B is greyed while APRS is not ticked', () => {
  assert.equal(view({ auto: false, flags: '00111' }, ALL).rows[1].disabled, true);
  assert.equal(view({ auto: false, flags: '10111' }, ALL).rows[1].disabled, false);
});

test('a tick leaves AUTO with the board as shown, one box changed', () => {
  const v = view({ auto: true, flags: null }, ALL);           // 11111
  assert.deepEqual(tick(v, 'sat', false), { auto: false, flags: '11101' });
  assert.deepEqual(tick(view({ auto: false, flags: '10101' }, ALL), 'adsb', true), { auto: false, flags: '11101' });
});

test('APRS unticked takes ADS-B with it', () => {
  assert.deepEqual(tick(view({ auto: false, flags: '11111' }, ALL), 'aprs', false), { auto: false, flags: '00111' });
});
