// The kiosk's board (plugins/kiosk/web/core/layout.js; specs/2026-10-28-kiosk-layout-spec.md).
import test from 'node:test';
import assert from 'node:assert/strict';

import { FLAGS, auto, code, parse, place } from '../../src/oasis/plugins/kiosk/web/core/layout.js';

// Every board: column 2 in three states (APRS over ADS-B, APRS tall, none) x WEATHER x SATELLITES x DATA.
const BOARDS = [];
for (const c2 of ['11', '10', '00']) for (const wx of '10') for (const sat of '10') for (const data of '10') BOARDS.push(c2 + wx + sat + data);

test('24 boards, each its own code', () => {
  assert.equal(BOARDS.length, 24);
  assert.equal(new Set(BOARDS.map((b) => code(parse(b)))).size, 24);
});

test('flags read and written in the order APRS ADS-B WEATHER SAT DATA', () => {
  assert.deepEqual(FLAGS, ['aprs', 'adsb', 'wx', 'sat', 'data']);
  assert.deepEqual(parse('10110'), { aprs: true, adsb: false, wx: true, sat: true, data: false });
  assert.equal(code(parse('10110')), '10110');
  assert.equal(parse('1011'), null);
  assert.equal(parse('10112'), null);
  assert.equal(parse(null), null);
});

test('ADS-B counts only with APRS', () => {
  assert.equal(parse('01111').adsb, false);
  assert.equal(auto(['adsb', 'traffic']).adsb, false);
});

test('AUTO: a window shows when its feature is installed; DATA always', () => {
  assert.equal(code(auto(['aprs', 'adsb', 'nwr', 'satellites', 'winlink', 'receiver'])), '11111');
  assert.equal(code(auto(['aprs', 'nwr', 'winlink'])), '10101');
  assert.equal(code(auto([])), '00001');
  assert.equal(code(auto(null)), '00001');
});

test('every board fills its grid exactly once: no hole, no overlap', () => {
  for (const b of BOARDS) {
    const { cols, slots } = place(parse(b));
    const grid = Array.from({ length: 6 }, () => Array(cols).fill(0));
    for (const { col, w, row, h } of Object.values(slots)) {
      for (let r = row; r < row + h; r += 1) for (let c = col; c < col + w; c += 1) grid[r - 1][c - 1] += 1;
    }
    assert.ok(grid.flat().every((n) => n === 1), `${b}: ${JSON.stringify(grid)}`);
  }
});

test('TIME, NETWORK, MONITOR and the stack are on every board; WINLINK keeps at least a third', () => {
  for (const b of BOARDS) {
    const { slots, stack } = place(parse(b));
    for (const id of ['time', 'network', 'monitor', 'weather']) assert.ok(slots[id], `${b} ${id}`);
    assert.ok(stack.wl >= 1, b);
    assert.equal(stack.wx + stack.wl + stack.data, 3, b);
  }
});

test('board 1 (11111) is today\'s board', () => {
  const { cols, slots, stack } = place(parse('11111'));
  assert.equal(cols, 4);
  assert.deepEqual(slots, {
    time: { col: 1, w: 1, row: 1, h: 3 }, network: { col: 1, w: 1, row: 4, h: 3 },
    monitor: { col: 3, w: 2, row: 1, h: 3 }, aprs: { col: 2, w: 1, row: 1, h: 3 },
    adsb: { col: 2, w: 1, row: 4, h: 3 }, satellites: { col: 3, w: 1, row: 4, h: 3 },
    weather: { col: 4, w: 1, row: 4, h: 3 },
  });
  assert.deepEqual(stack, { wx: 1, wl: 1, data: 1 });
});

test('R1: no ADS-B, APRS takes column 2 full height', () => {
  const { slots } = place(parse('10111'));
  assert.deepEqual(slots.aprs, { col: 2, w: 1, row: 1, h: 6 });
  assert.equal(slots.adsb, undefined);
});

test('R2: WEATHER and DATA a third each, WINLINK the rest', () => {
  assert.deepEqual(place(parse('11110')).stack, { wx: 1, wl: 2, data: 0 });
  assert.deepEqual(place(parse('11011')).stack, { wx: 0, wl: 2, data: 1 });
  assert.deepEqual(place(parse('11010')).stack, { wx: 0, wl: 3, data: 0 });
});

test('R3: no SATELLITES, the stack is two wide', () => {
  const { slots } = place(parse('11101'));
  assert.equal(slots.satellites, undefined);
  assert.deepEqual(slots.weather, { col: 3, w: 2, row: 4, h: 3 });
});

test('R4: no APRS, three columns, no ADS-B, the rest one column left', () => {
  const { cols, slots } = place(parse('00111'));
  assert.equal(cols, 3);
  assert.equal(slots.aprs, undefined);
  assert.equal(slots.adsb, undefined);
  assert.deepEqual(slots.monitor, { col: 2, w: 2, row: 1, h: 3 });
  assert.deepEqual(slots.satellites, { col: 2, w: 1, row: 4, h: 3 });
  assert.deepEqual(slots.weather, { col: 3, w: 1, row: 4, h: 3 });
  assert.deepEqual(place(parse('00100')).slots.weather, { col: 2, w: 2, row: 4, h: 3 });
});
