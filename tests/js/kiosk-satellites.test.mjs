// The kiosk's SATELLITES view (plugins/kiosk/web/views/satellites/model.js).
import test from 'node:test';
import assert from 'node:assert/strict';

import { bars, focusOf, label, mmss, nextPasses, phaseOf, posAt, skyXY, tapped, until } from '../../src/oasis/plugins/kiosk/web/views/satellites/model.js';

const passes = {
  1: [{ aos: 100, los: 200 }, { aos: 2000, los: 2500 }],            // its first pass is over at 300
  2: [{ aos: 250, los: 900 }],                                       // overhead at 300
  3: [{ aos: 9000, los: 9500 }],
  4: [{ aos: 99000, los: 99500 }],                                   // past the day
};

test('MON: the monitored ones, overhead first, then by rise; ALL: every one with a pass', () => {
  assert.deepEqual(nextPasses(passes, [1, 2], 'mon', 300).map((x) => [x.norad, x.up, x.mins]), [[2, true, 0], [1, false, 29]]);
  assert.deepEqual(nextPasses(passes, [1], 'all', 300).map((x) => [x.norad, x.mon]), [[2, false], [1, true], [3, false]]);
});

test('a tap in ALL turns monitoring on or off', () => {
  assert.deepEqual(tapped([1], 3), [1, 3]);
  assert.deepEqual(tapped([1, 3], 1), [3]);
});

test('the right column: the chosen pass, else the first; pointing from 10 minutes before AOS', () => {
  const mon = [{ norad: 2 }, { norad: 1 }];
  assert.equal(focusOf(mon, null).norad, 2);
  assert.equal(focusOf(mon, 1).norad, 1);
  assert.equal(focusOf(mon, 9).norad, 2);                              // no longer listed: the first
  assert.equal(focusOf([], null), null);
  assert.equal(phaseOf({ aos: 100, los: 200 }, 150), 'up');
  assert.equal(phaseOf({ aos: 700, los: 900 }, 100), 'soon');
  assert.equal(phaseOf({ aos: 701, los: 900 }, 100), 'later');
});

test('the sky: north up, the zenith the centre; the satellite between two samples, the short way round', () => {
  assert.deepEqual(skyXY(0, 0, 100).map(Math.round), [0, -100]);
  assert.deepEqual(skyXY(90, 0, 100).map((v) => Math.round(v) + 0), [100, 0]);
  assert.deepEqual(skyXY(123, 90, 100).map((v) => Math.round(v) + 0), [0, 0]);
  const path = [[0, 350, 0], [10, 10, 20]];
  assert.deepEqual(posAt(path, 5), [0, 10]);
  assert.equal(posAt(path, 11), null);
});

test('the timeline: each pass inside the window as fractions of it', () => {
  const b = bars({ 1: [{ aos: 50, los: 150, max_el: 40 }, { aos: 900, los: 1100, max_el: 10 }] }, [1, 2], 100, 1000);
  assert.deepEqual(b, [{ norad: 1, items: [{ x0: 0, x1: 0.05, el: 40 }, { x0: 0.8, x1: 1, el: 10 }] }, { norad: 2, items: [] }]);
  assert.equal(mmss(465), '07:45');
  assert.equal(mmss(4065), '1:07:45');
});

test('a countdown and a name as operators say them', () => {
  assert.equal(until(44), '44m');
  assert.equal(until(125), '2h05');
  assert.equal(label({ name: 'ASRTU-1 [LEO]', designator: 'AO-123' }), 'ASRTU-1 [AO-123]');
  assert.equal(label({ norad: 7 }), '#7');
});
