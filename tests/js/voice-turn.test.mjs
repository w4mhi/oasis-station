// One voice per browser (plugins/speech/web/turn.js): which page holds the turn,
// when another takes it, and what the others are told.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createTurn, KEY, STALE_MS } from '../../src/oasis/plugins/speech/web/turn.js';

function browser() {
  const data = new Map();
  const storage = { getItem: (k) => (data.has(k) ? data.get(k) : null), setItem: (k, v) => data.set(k, v), removeItem: (k) => data.delete(k) };
  const clock = { t: 100000 };
  const pages = [];
  // A channel as the browser's: what one page posts reaches every other.
  const channel = () => { const c = { onmessage: null, postMessage: (m) => pages.filter((p) => p !== c).forEach((p) => p.onmessage && p.onmessage({ data: m })) }; pages.push(c); return c; };
  const page = (id, extra = {}) => createTurn({ id, storage, now: () => clock.t, channel: channel(), ...extra });
  return { storage, clock, page };
}

test('the first page able to speak holds the turn, and a second does not take it', () => {
  const b = browser();
  const a = b.page('a'), c = b.page('c');
  a.beat(); c.beat();
  assert.equal(a.mine(), true);
  assert.equal(c.mine(), false);
  b.clock.t += 2000; a.beat(); c.beat();              // both keep beating: nothing changes
  assert.equal(a.mine(), true);
  assert.equal(c.free(), false);                      // somebody else speaks: c keeps nothing for later
  assert.equal(a.free(), true);
});

test('the turn passes when its holder leaves, or goes quiet', () => {
  const b = browser();
  const a = b.page('a'), c = b.page('c');
  a.beat(); c.beat();
  a.leave(); c.beat();                                // closed: the name is given back, the next beat takes it
  assert.equal(c.mine(), true);
  const d = b.page('d');
  d.beat();
  assert.equal(d.mine(), false);
  b.clock.t += STALE_MS + 1; d.beat();                // c stopped beating (crashed, or a slowed background tab)
  assert.equal(d.mine(), true);
  assert.equal(c.mine(), false);                      // and c, coming back, finds it taken and stays silent
  c.beat();
  assert.equal(c.mine(), false);
});

test('a lone page slowed by the browser still holds its turn', () => {
  const b = browser();
  const a = b.page('a');
  a.beat();
  b.clock.t += 10 * STALE_MS;                         // no beat for a minute, nobody else there
  assert.equal(a.mine(), true);
});

test('a page that cannot speak never holds it, and gives it back when it no longer can', () => {
  const b = browser();
  let able = false;
  const a = b.page('a', { able: () => able }), c = b.page('c');
  a.beat();
  assert.equal(b.storage.getItem(KEY), null);         // SOUND off, or held by the browser: not a speaker
  assert.equal(a.free(), true);                       // nobody speaks: it may keep what it missed for its click
  able = true; a.beat();
  assert.equal(a.mine(), true);
  able = false; a.beat(); c.beat();
  assert.equal(c.mine(), true);
});

test('what the holder says is shown on the other pages, not on its own', () => {
  const b = browser();
  const seen = [];
  const a = b.page('a', { onSpeak: (t, s) => seen.push(['a', t, s]), onRest: () => seen.push(['a', 'rest']) });
  b.page('c', { onSpeak: (t, s) => seen.push(['c', t, s]), onRest: () => seen.push(['c', 'rest']) });
  a.say('ISS, in ten minutes.', 4.2);
  a.rest();
  assert.deepEqual(seen, [['c', 'ISS, in ten minutes.', 4.2], ['c', 'rest']]);
});

test('what it is about goes with the words, so the other pages mark it too', () => {
  const b = browser();
  const seen = [];
  const a = b.page('a', {});
  b.page('c', { onSpeak: (t, s, subject) => seen.push(subject) });
  a.say('N zero C A L L, moving.', 5, 'traffic.aprs.N0CALL-9');
  a.say('It is five.', 2);
  assert.deepEqual(seen, ['traffic.aprs.N0CALL-9', null]);
});

test('a broken store never throws: the page just speaks for itself', () => {
  const storage = { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('blocked'); }, removeItem: () => {} };
  const a = createTurn({ id: 'a', storage });
  a.beat();
  assert.equal(a.mine(), true);                       // nothing to share a turn through: it speaks, as before turns
  assert.equal(a.free(), true);
});
