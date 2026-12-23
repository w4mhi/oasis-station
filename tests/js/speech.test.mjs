// The speech plugin's browser side: the player's queue and the click Chrome
// waits for, the quiet hours, the clock in words, this browser's choices and
// the hour bell.
import test from 'node:test';
import assert from 'node:assert/strict';

import { createPlayer, MISSED_MAX_MS, sayUrl } from '../../src/oasis/plugins/speech/web/player.js';
import { quietAt, quietEnds, silenced } from '../../src/oasis/plugins/speech/web/quiet.js';
import { clock, number } from '../../src/oasis/plugins/speech/web/words-en.js';
import * as prefs from '../../src/oasis/plugins/speech/web/prefs.js';
import * as bell from '../../src/oasis/plugins/speech/web/bell.js';
import { placement } from '../../src/oasis/plugins/speech/web/place.js';

// A fake AudioContext: suspended until resume(); every buffer "plays" at once.
function fakeCtx(state = 'suspended') {
  const listeners = [];
  const played = [];
  const ctx = {
    state, currentTime: 0, destination: {}, played,
    addEventListener: (type, fn) => listeners.push(fn),
    resume: async () => { ctx.state = 'running'; listeners.forEach((fn) => fn()); },
    decodeAudioData: (body, ok) => ok({ body }),
    createBufferSource: () => {
      const src = { connect: () => {}, stop: () => { ctx.cut = src.buffer.body; },
        start: () => { played.push(src.buffer.body); if (!ctx.hold) queueMicrotask(() => src.onended()); } };
      return src;
    },
  };
  return ctx;
}

const fetchOk = (log = []) => async (url, opts = {}) => {
  log.push([url, opts.method || 'GET']);
  return { ok: true, status: 200, arrayBuffer: async () => decodeURIComponent(url.split('text=')[1].split('&')[0]) };
};

function player(ctx, extra = {}) {
  const tones = { chime: () => { ctx.played.push('<chime>'); return 0; } };
  return createPlayer({ ctx, tones, fetchImpl: fetchOk(extra.log), wait: async () => {}, ...extra });
}

test('the speech URL carries the text and its cache tag, encoded', () => {
  assert.equal(sayUrl({ text: 'A & B?', tag: 'INTRO' }), '/api/speech/say?text=A%20%26%20B%3F&kind=INTRO');
  assert.equal(sayUrl({ text: 'hi' }), '/api/speech/say?text=hi');
});

test('an unlocked player plays the parts in order, tones and speech', async () => {
  const ctx = fakeCtx('running');
  const p = player(ctx);
  await p.announce([{ tone: 'chime' }, { text: 'one' }, { pause: 10 }, { text: 'two' }]);
  await p.announce([{ text: 'three' }]);
  assert.deepEqual(ctx.played, ['<chime>', 'one', 'two', 'three']);
});

test('held by the browser: only the latest is kept, and played on the click', async () => {
  const ctx = fakeCtx('suspended');
  const p = player(ctx);
  assert.equal(p.unlocked(), false);
  assert.equal(p.announce([{ text: 'old' }]), null);
  p.announce([{ text: 'latest' }]);
  p.unlock();
  await new Promise((r) => setTimeout(r, 10));
  assert.deepEqual(ctx.played, ['latest']);
});

test('what waited more than two minutes is dropped, not played late', async () => {
  const ctx = fakeCtx('suspended');
  let now = 0;
  const p = player(ctx, { now: () => now });
  p.announce([{ text: 'stale' }]);
  now = MISSED_MAX_MS + 1;
  p.unlock();
  await new Promise((r) => setTimeout(r, 10));
  assert.deepEqual(ctx.played, []);
});

test('stop drops what is queued', async () => {
  const ctx = fakeCtx('running');
  let release;
  const gate = new Promise((r) => { release = r; });
  const tones = { chime: () => 0 };
  const p = createPlayer({ ctx, tones, fetchImpl: fetchOk(), wait: () => gate });
  const done = p.announce([{ pause: 5 }, { text: 'never' }]);
  p.stop();
  release();
  await done;
  assert.deepEqual(ctx.played, []);
});

test('stop cuts the sentence sounding now, not only what is queued', async () => {
  const ctx = fakeCtx('running');
  ctx.hold = true;                                 // the sentence plays until it is stopped
  const p = player(ctx);
  p.announce([{ text: 'long sentence' }, { text: 'next' }]);
  await new Promise((r) => setTimeout(r, 10));
  assert.deepEqual(ctx.played, ['long sentence']);
  p.stop();
  assert.equal(ctx.cut, 'long sentence');
});

test('another tab changing the choices is seen; other keys are not', () => {
  assert.equal(prefs.changedElsewhere({ key: prefs.KEY }), true);
  assert.equal(prefs.changedElsewhere({ key: null }), true);
  assert.equal(prefs.changedElsewhere({ key: 'oasis.satellites.zoom' }), false);
});

test('an error body is still read, and that part is skipped', async () => {
  const ctx = fakeCtx('running');
  let read = 0;
  const fetchImpl = async (url) => (url.includes('bad')
    ? { ok: false, status: 503, arrayBuffer: async () => { read += 1; return ''; } }
    : { ok: true, status: 200, arrayBuffer: async () => 'good' });
  const p = createPlayer({ ctx, tones: {}, fetchImpl, wait: async () => {} });
  await p.announce([{ text: 'bad' }, { text: 'good' }]);
  assert.equal(read, 1);
  assert.deepEqual(ctx.played, ['good']);
});

test('warm asks with HEAD only', async () => {
  const log = [];
  const p = player(fakeCtx('running'), { log });
  await p.warm({ text: 'soon' });
  assert.deepEqual(log, [['/api/speech/say?text=soon', 'HEAD']]);
});

test('quiet hours across midnight and within a day; from == to is never quiet', () => {
  assert.equal(quietAt(23, 22, 7), true);
  assert.equal(quietAt(3, 22, 7), true);
  assert.equal(quietAt(7, 22, 7), false);
  assert.equal(quietAt(13, 12, 14), true);
  assert.equal(quietAt(14, 12, 14), false);
  assert.equal(quietAt(5, 6, 6), false);
});

test('the override lasts until the quiet hours end', () => {
  const night = new Date(2026, 9, 8, 23, 15);
  const end = quietEnds(night, 7);
  assert.deepEqual(new Date(end), new Date(2026, 9, 9, 7, 0));
  const q = { quiet_from: 22, quiet_to: 7 };
  assert.equal(silenced(night, q, 0), true);
  assert.equal(silenced(night, q, end), false);
  assert.equal(silenced(new Date(2026, 9, 9, 7, 1), q, 0), false);
});

test('clock times are words the voice reads well', () => {
  assert.equal(clock(18, 0), 'eighteen hundred');
  assert.equal(clock(1, 0), 'oh one hundred');
  assert.equal(clock(0, 0), 'midnight');
  assert.equal(clock(0, 30), 'zero zero thirty');
  assert.equal(clock(5, 45), 'oh five forty-five');
  assert.equal(clock(23, 5), 'twenty-three oh five');
  assert.equal(number(40), 'forty');
});

test('this browser starts silent, keeps its choices, survives no storage', () => {
  const store = new Map();
  const storage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
  const p = prefs.load(storage);
  assert.deepEqual([p.on, p.bell, p.muted], [false, 'off', []]);
  prefs.save({ ...p, on: true, muted: ['nwr'] }, storage);
  const q = prefs.load(storage);
  assert.equal(q.on, true);
  assert.equal(prefs.speaks(q, 'nwr'), false);
  assert.equal(prefs.speaks(q, 'passes'), true);
  assert.equal(prefs.speaks(q, 'bell'), false);                 // the bell by its mode
  const broken = { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('blocked'); } };
  assert.equal(prefs.load(broken).on, false);
  prefs.save(q, broken);                                         // no throw
});

function bellVoice(mode = 'voice') {
  const said = [];
  return { said, mode: () => mode, words: { clock }, say: (id, vars) => said.push([id, vars]) };
}

test('the speaker in the clock shows what the clock does, and is crossed only when the screen is silent', () => {
  assert.equal(prefs.face('off', 'voice'), 'mute');
  assert.equal(prefs.face('none', 'chime'), 'mute');
  assert.equal(prefs.face('on', 'off'), 'quiet');           // sound on, the bell off: no waves, alerts still speak
  assert.equal(prefs.face('on', 'chime'), 'chime');
  assert.equal(prefs.face('on', 'voice'), 'voice');
  assert.equal(prefs.face('wait', 'voice'), 'voice');       // held by the browser: the same face, in amber
});

test('the bell: a reload never rings, the next hour does', () => {
  const v = bellVoice('voice');
  let at = new Date(Date.UTC(2026, 9, 8, 17, 59, 59));
  const tick = bell.start(v, { now: () => at, every: () => {} });
  assert.equal(v.said.length, 0);
  at = new Date(Date.UTC(2026, 9, 8, 18, 0, 0));
  tick();
  tick();
  assert.equal(v.said.length, 1);
  assert.equal(v.said[0][0], 'bell.voice');
  assert.equal(v.said[0][1].utc, 'eighteen hundred');
  assert.ok(v.said[0][1].local);
});

test('the bell in chime mode only chimes; off says nothing', () => {
  assert.deepEqual(bell.ring(bellVoice(), new Date(), 'chime'), ['bell.chime', {}]);
  const v = bellVoice('off');
  let at = new Date(Date.UTC(2026, 9, 8, 17, 59));
  const tick = bell.start(v, { now: () => at, every: () => {} });
  at = new Date(Date.UTC(2026, 9, 8, 18, 0));
  tick();
  assert.equal(v.said.length, 0);
});

test('the SOUND drawer stays on the screen', () => {
  // The kiosk (1024 x 600): the speaker 230 px from the left, the drawer 320 px wide.
  const kiosk = placement({ left: 223, right: 243, top: 165, bottom: 185 }, 320, 300, 1024, 600);
  assert.equal(kiosk.left, 8);
  assert.equal(kiosk.top, 189);
  // The dashboard: room on the left, so its right edge is the speaker's, as before.
  assert.equal(placement({ left: 380, right: 400, top: 160, bottom: 180 }, 256, 300, 1920, 1080).left, 144);
  // Near the right edge: pulled in.
  assert.equal(placement({ left: 1010, right: 1030, top: 10, bottom: 30 }, 320, 200, 1024, 600).left, 1024 - 320 - 8);
  // No room below: above the speaker.
  const low = placement({ left: 223, right: 243, top: 500, bottom: 520 }, 320, 300, 1024, 600);
  assert.equal(low.top, 500 - 4 - 300);
  assert.equal(low.maxHeight, 600 - low.top - 8);
});
