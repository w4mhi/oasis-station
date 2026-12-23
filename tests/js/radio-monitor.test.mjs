// MONITOR's pure parts (receiver/web/panel/monitor-model.js).
import test from 'node:test';
import assert from 'node:assert';

const MM = await import('../../src/oasis/plugins/receiver/web/panel/monitor-model.js');

test('lamps are fixed slots on the clock, the foot the slot under way', () => {
  const secs = new Map([[1002, 12], [1003, 14], [995, 30]]);
  // now 1004, 3 s slots: foot 1002..1004 (12, 14), lamp 1 999..1001 (none), lamp 2 996..998 (none), lamp 3 993..995 (30)
  const l = MM.lamps(secs, 1004, 3);
  assert.deepStrictEqual(l.slice(0, 4), [14, null, null, 30]);
  assert.strictEqual(l.length, MM.LAMPS);
  assert.strictEqual(MM.lamps(new Map(), 1004, 3, 8, 3)[0], 8);       // on the air now: the foot
  assert.strictEqual(MM.lamps(new Map(), 1004, 3, 2, 3)[0], null);    // under the gate: not
});

test('one colour per transmission, the strongest of the run', () => {
  assert.deepStrictEqual(MM.colours([5, 15, null, 25, 8, null, 4]), ['b', 'g', null, 'a', 'b', null, 'b']);   // each lamp its own
  assert.deepStrictEqual(MM.colours([14, 14, 21, 14]), ['g', 'g', 'a', 'g']);     // one strong slot: that lamp only (HANK FM, .46)
  assert.deepStrictEqual([MM.strength(9), MM.strength(10), MM.strength(20), MM.strength(21)], ['b', 'g', 'g', 'a']);
});

test('MON: the marked memories of the list; ALL: those in the window', () => {
  const list = [{ f: 1, label: 'GMRS 01' }, { f: 2, label: 'GMRS 02' }, { f: 3, label: 'GMRS 08' }, { f: 4, label: '' }];
  const here = (f) => f !== 3;
  assert.deepStrictEqual(MM.columns('mon', list, [3, 1], here).map((c) => [c.f, c.here]), [[1, true], [3, false]]);   // inside first
  assert.deepStrictEqual(MM.columns('all', list, [], here).map((c) => c.f), [1, 2]);
  assert.deepStrictEqual(MM.columns('scan', list, [2], here).map((c) => c.f), [2]);               // SCAN: its own rings
});

test('names shorten when narrow', () => {
  assert.strictEqual(MM.shortName('GMRS 20', 24), '20');
  assert.strictEqual(MM.shortName('KXXX (Classic Rock)', 200), 'KXXX');
  assert.strictEqual(MM.shortName('Hank FM (KPLZ - Classic Country)', 60), 'Hank FM');
  assert.ok(MM.layout(15, 452).cw <= 40);
  const l = MM.layout(4, 448);                     // spread: equal cells after the axis (48 px: its labels and the clock)
  assert.strictEqual(l.x(0), 48 + (100 - 40) / 2);
  assert.strictEqual(l.x(3), 48 + 300 + 30);
});

test('the clock beside the axis steps up a bar a slot, as the lamps step, then from the foot again', () => {
  const at = MM.clock(7500, 3);                    // 7.5 s: the third slot under way, its bar lit whole
  assert.strictEqual(at.length, MM.LAMPS);
  assert.deepStrictEqual(at.slice(0, 4), [1, 1, 1, 0]);
  assert.deepStrictEqual(MM.clock(6000, 3).slice(0, 4), MM.clock(8999, 3).slice(0, 4));   // no change inside a slot
  assert.deepStrictEqual(MM.clock(59999, 3).slice(18), [1, 1]);                          // the top lit
  assert.deepStrictEqual(MM.clock(60000, 3).slice(0, 2), [1, 0]);                        // from the foot again
  assert.deepStrictEqual(MM.clock(13000, 6).slice(0, 4), [1, 1, 1, 0]);                  // 6S
});

test('15 places: those inside the window from the left, a marked one outside after them, never more', () => {
  const list = Array.from({ length: 20 }, (_, i) => ({ f: i + 1, label: `CH ${i + 1}` }));
  const inside = (f) => f % 2 === 0;                          // the even ones are in the window
  const mon = MM.columns('mon', list, [1, 2, 3, 4], inside);
  assert.deepStrictEqual(mon.map((c) => [c.f, c.here]), [[2, true], [4, true], [1, false], [3, false]]);
  assert.strictEqual(MM.columns('all', list, [], () => true).length, MM.COLUMNS);
  assert.strictEqual(MM.COLUMNS, 15);
});

test('LAST: the channel whose transmission ended last, while nobody is on the air', () => {
  const secs = new Map([[1, new Map([[990, 12], [995, 14]])], [2, new Map([[998, 9]])], [3, new Map()]]);
  assert.deepStrictEqual(MM.last(secs, {}, 3, 1000), { f: 2, sec: 998, db: 9 });            // the later end wins
  assert.strictEqual(MM.last(new Map(), {}, 3, 1000), null);                                 // nobody heard
  assert.strictEqual(MM.last(secs, { 1: 8 }, 3, 1000), null);                                // someone on the air now: no LAST
  assert.deepStrictEqual(MM.last(secs, { 1: 2 }, 3, 1000).f, 2);                             // under the gate is not on the air
  const tie = new Map([[1, new Map([[998, 9]])], [2, new Map([[998, 21]])]]);
  assert.strictEqual(MM.last(tie, {}, 3, 1000).f, 2);                                        // a tie: the stronger
  assert.strictEqual(MM.last(secs, {}, 3, 998 + MM.KEEP_S + 1), null);                       // over 3 minutes: gone
});
