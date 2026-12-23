// Jenny in the masthead's corner (plugins/speech/web/jenny.js, layout/corner.js),
// and the player's word on when a sentence starts and the announcement ends.
import test from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

const WEB = new URL('../../src/oasis/web/', import.meta.url).href;
register(`data:text/javascript,${encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  if (spec.startsWith('/')) return { url: new URL('.' + spec, ${JSON.stringify(WEB)}).href, shortCircuit: true };
  return next(spec, ctx);
}`)}`);

const { lastColumn, mayTake } = await import('../../src/oasis/web/layout/corner.js');
const { CLIPS, clipFor, createJenny } = await import('../../src/oasis/plugins/speech/web/jenny.js');
const { createPlayer } = await import('../../src/oasis/plugins/speech/web/player.js');

const tile = (...states) => ({ classList: { contains: (c) => states.includes(c) } });

test('the corner is never given over a fault, and an amber DATA is not one', () => {
  assert.equal(mayTake([tile('up'), tile('absent')], tile()), true);
  assert.equal(mayTake([tile('warn'), tile('up')], tile()), true);          // a dataset grown old: a standing fact
  assert.equal(mayTake([tile('up'), tile('down')], tile()), false);         // Web SSH wanted and not running
  assert.equal(mayTake([tile('up'), tile('up')], tile('warn')), false);     // System Health warns: nothing covers the masthead
  assert.equal(mayTake([tile('up'), tile('up')], tile('down')), false);
  assert.equal(mayTake([], tile()), false);                                 // no last column found: leave it
  assert.equal(mayTake([tile('up'), tile('up')], null), true);
  const health = tile('up');
  assert.equal(mayTake([health, tile('up')], health), false);               // System Health is in that column: never over it
});

test('the corner is the last column as drawn, whatever the grid', () => {
  const box = (col, row) => ({ left: col * 100, right: col * 100 + 90, top: row * 50, bottom: row * 50 + 40 });
  // The dashboard: seven columns, two rows: the seventh of each.
  const dash = Array.from({ length: 14 }, (_, i) => box(i % 7, Math.floor(i / 7)));
  assert.deepEqual(lastColumn(dash), [6, 13]);
  // The kiosk: the same fourteen tiles, six not drawn, the rest in four columns and its own order.
  const kiosk = dash.map(() => null);
  [[0, 0, 0], [1, 1, 0], [5, 2, 0], [4, 3, 0], [9, 0, 1], [11, 1, 1], [12, 2, 1], [7, 3, 1]].forEach(([i, c, r]) => { kiosk[i] = box(c, r); });
  assert.deepEqual(lastColumn(kiosk), [4, 7]);
  assert.deepEqual(lastColumn([]), []);
  assert.deepEqual(lastColumn([null, { left: 0, right: 0, top: 0, bottom: 0 }]), []);   // nothing drawn
});

test('a short sentence takes the short clip', () => {
  assert.equal(clipFor(3).src, CLIPS[0].src);
  assert.equal(clipFor(9.4).src, CLIPS[0].src);
  assert.equal(clipFor(11).src, CLIPS[1].src);
  assert.equal(clipFor(40).src, CLIPS[1].src);                               // longer than both: the long one, looping
});

function setup({ shown = true, free = true } = {}) {
  const made = [];
  globalThis.document = { createElement: () => { const v = { setAttribute() {}, played: 0, paused: 0, play() { v.played += 1; }, pause() { v.paused += 1; } }; made.push(v); return v; } };
  const log = [];
  const place = { take: (node, text) => { log.push(['take', node.src, text]); return free; }, say: (text) => log.push(['say', text]),
    release: () => log.push(['release']) };
  return { jenny: createJenny(() => shown, place), log, made };
}

test('she comes with the first sentence, changes only her words after, and goes when it ends', () => {
  const { jenny, log, made } = setup();
  jenny.speak('It is five.', 2);
  jenny.speak('A pass in ten minutes.', 12);            // the same announcement goes on: no second clip
  assert.deepEqual(log, [['take', CLIPS[0].src, 'It is five.'], ['say', 'A pass in ten minutes.']]);
  assert.equal(made.length, 1);
  assert.equal(made[0].played, 1);
  assert.equal(made[0].muted, true);                    // muted video needs no click
  jenny.rest();
  jenny.rest();                                         // already gone: nothing more
  assert.deepEqual(log.slice(2), [['release']]);
  assert.equal(made[0].paused, 1);
});

test('she stays away when this browser said so, or when the corner is not to be had', () => {
  const off = setup({ shown: false });
  off.jenny.speak('It is five.', 2);
  assert.deepEqual(off.log, []);
  const busy = setup({ free: false });
  busy.jenny.speak('It is five.', 2);
  busy.jenny.rest();
  assert.deepEqual(busy.log, [['take', CLIPS[0].src, 'It is five.']]);      // asked, refused: no clip played, nothing to give back
  assert.equal(busy.made[0].played, 0);
});

test('the player says when each sentence starts and when the announcement is over', async () => {
  const log = [];
  const ctx = { state: 'running', destination: {}, addEventListener() {}, decodeAudioData: (body, ok) => ok({ body, duration: 4.5 }),
    createBufferSource: () => { const s = { connect() {}, start() { log.push('sound'); queueMicrotask(() => s.onended()); } }; return s; } };
  const fetchImpl = async () => ({ ok: true, arrayBuffer: async () => 'x' });
  const p = createPlayer({ ctx, tones: { chime: () => 0 }, fetchImpl, wait: async () => {},
    onSpeak: (part, s) => log.push(['speak', part.text, s]), onRest: () => log.push('rest') });
  await p.announce([{ tone: 'chime' }, { text: 'one' }, { pause: 10 }, { text: 'two' }]);
  assert.deepEqual(log, [['speak', 'one', 4.5], 'sound', ['speak', 'two', 4.5], 'sound', 'rest']);
  log.length = 0;
  await p.announce([{ tone: 'chime' }]);                // a chime alone: nobody speaks, the end is still said
  assert.deepEqual(log, ['rest']);
});
