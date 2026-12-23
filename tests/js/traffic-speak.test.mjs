// What TRAFFIC says of the tracked stations (plugins/traffic/web/speak.js): news, never every beacon.
import test from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { readFileSync } from 'node:fs';

const SRC = new URL('../../src/oasis/', import.meta.url).href;
register(`data:text/javascript,${encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  const m = spec.match(/^\\/plugins\\/([a-z_]+)\\/(.*)$/);
  if (m) return { url: new URL('plugins/' + m[1] + '/web/' + m[2], ${JSON.stringify(SRC)}).href, shortCircuit: true };
  if (spec.startsWith('/js/')) return { url: new URL('web' + spec, ${JSON.stringify(SRC)}).href, shortCircuit: true };
  return next(spec, ctx);
}`)}`);
globalThis.EventSource = class { addEventListener() {} };
globalThis.location = { protocol: 'http:', hostname: 'station' };

const S = await import('../../src/oasis/plugins/traffic/web/speak.js');
const { number, spell } = await import('../../src/oasis/plugins/speech/web/words-en.js');
const shipped = JSON.parse(readFileSync(new URL('configuration/traffic/announcements.json', SRC))).announcements;
const words = JSON.parse(readFileSync(new URL('configuration/traffic/languages/en.json', SRC)));

function voice(change = {}) {
  const said = [];
  const rules = new Map(shipped.map((r) => [r.id, { ...r, ...(change[r.id] || {}) }]));
  const rule = (id) => rules.get(id) || null;
  // The real English texts, plural forms by n as js/texts.js picks them.
  const t = (key, v = {}) => (words[key] ?? words[`${key}.${v.n === 1 ? 'one' : 'other'}`] ?? key)
    .replace(/\{(\w+)\}/g, (m, k) => (k in v ? String(v[k]) : m));
  return { said, rule, t, words: { number, spell }, say: (id, vars, subject) => { if (rule(id) && rule(id).on) said.push([id, vars, subject]); } };
}

const T0 = 1_000_000;              // the page starts listening
const car = (heard_at, more = {}) => ({ call: 'N0CALL-9', type: 'station', heard_at, lat: 36.2, lon: -86.7, speed_kt: 30, course: 180, ...more });
const pick = (mem, r, now, v = voice()) => S.news(mem, r, now, T0, v.rule);

test('a station never heard is said once; the same report again is not', () => {
  assert.equal(pick(undefined, car(T0 + 10), T0 + 11), 'tracked.heard');
  const mem = S.remember(undefined, car(T0 + 10), T0 + 11, T0, 'tracked.heard');
  assert.equal(pick(mem, car(T0 + 10, { via: 'is' }), T0 + 12), null);          // the digipeated or APRS-IS copy
});

test('the replay on connect and a stale report are remembered, never said', () => {
  assert.equal(pick(undefined, car(T0 - 40), T0 + 1), null);
  assert.equal(pick(undefined, car(T0 + 5), T0 + 500), null);
  const mem = S.remember(undefined, car(T0 - 40), T0 + 1, T0, null);
  assert.deepEqual([mem.heard_at, mem.moving, mem.said_at], [T0 - 40, true, T0]);
  assert.equal(pick(mem, car(T0 + 20), T0 + 21), null);                         // it was beaconing all along: not news
});

test('while moving: at most every five minutes', () => {
  let mem = S.remember(undefined, car(T0 + 10), T0 + 10, T0, 'tracked.heard');
  for (let at = T0 + 40; at < T0 + 310; at += 30) {
    assert.equal(pick(mem, car(at), at), null, `beacon at +${at - T0}`);
    mem = S.remember(mem, car(at), at, T0, null);
  }
  assert.equal(pick(mem, car(T0 + 311), T0 + 311), 'tracked.moving');
});

test('standing still says nothing more; stopping and starting are said, not at every traffic light', () => {
  const still = (at) => car(at, { speed_kt: 0, course: null });
  let mem = S.remember(undefined, still(T0 + 10), T0 + 10, T0, 'tracked.heard');
  assert.equal(pick(mem, still(T0 + 700), T0 + 700), null);
  mem = S.remember(mem, still(T0 + 700), T0 + 700, T0, null);
  assert.equal(pick(mem, car(T0 + 800), T0 + 800), 'tracked.started');
  mem = S.remember(mem, car(T0 + 800), T0 + 800, T0, 'tracked.started');
  assert.equal(pick(mem, still(T0 + 830), T0 + 830), null);                     // 30 s later: too soon
  mem = S.remember(mem, still(T0 + 830), T0 + 830, T0, null);
  assert.equal(pick(mem, still(T0 + 1000), T0 + 1000), null);                   // and still stopped is not a change
  assert.equal(pick(S.remember(mem, car(T0 + 1010), T0 + 1010, T0, null), still(T0 + 1040), T0 + 1040), 'tracked.stopped');
});

test('back after thirty minutes of silence is said again', () => {
  const mem = S.remember(undefined, car(T0 + 10, { speed_kt: 0 }), T0 + 10, T0, 'tracked.heard');
  assert.equal(pick(mem, car(T0 + 1700, { speed_kt: 0 }), T0 + 1700), null);
  assert.equal(pick(mem, car(T0 + 1811, { speed_kt: 0 }), T0 + 1811), 'tracked.heard');
});

test('an emergency is said at once, and again only after its own interval', () => {
  const sos = (at) => car(at, { symbol: '\\!' });
  let mem = S.remember(undefined, car(T0 + 10), T0 + 10, T0, 'tracked.heard');
  assert.equal(pick(mem, sos(T0 + 20), T0 + 20), 'tracked.emergency');
  mem = S.remember(mem, sos(T0 + 20), T0 + 20, T0, 'tracked.emergency');
  assert.equal(pick(mem, sos(T0 + 50), T0 + 50), null);
  assert.equal(pick(mem, sos(T0 + 330), T0 + 330), 'tracked.emergency');
  assert.equal(S.emergency({ type: 'aircraft', squawk: '7700' }), true);
});

test('an announcement switched off is not chosen, and a report with no position says nothing', () => {
  const v = voice({ 'tracked.heard': { on: false } });
  assert.equal(pick(undefined, car(T0 + 10), T0 + 11, v), null);
  assert.equal(pick(undefined, car(T0 + 10, { lat: null }), T0 + 11), null);
});

test('the values: where from the station first, then the movement, the grid spelled, in the station\'s units', () => {
  const v = voice();
  const r = { call: 'N0CALL-9', lat: 36.20, lon: -86.70, speed_kt: 30.4, course: 178, heard_at: T0 };
  const here = { units: 'imperial', lat: 36.16, lon: -86.78 };
  const x = S.values(v, r, here);
  assert.equal(x.callsign, 'N zero C A L L dash nine');
  assert.equal(x.where, 'five miles north-east.');
  assert.equal(x.movement, 'Heading south at thirty-five miles per hour.');
  assert.match(x.grid, /^[A-Z] [A-Z] \w+ \w+ [A-Z] [A-Z]$/);
  assert.equal(S.values(v, r, { ...here, units: 'metric' }).where, 'eight kilometres north-east.');
  assert.equal(S.values(v, { ...r, speed_kt: 0 }, here).movement, 'Stopped.');
  assert.equal(S.values(v, r, { units: 'imperial' }).where, '');               // the station has no position: no distance
  assert.equal(S.values(v, { ...r, lat: 36.1601, lon: -86.7801 }, here).where, 'At the station.');
  assert.equal(S.values(v, { ...r, lat: 36.165, lon: -86.78 }, here).distance, 'Less than one mile');
  assert.equal(number(1250), 'one thousand two hundred and fifty');
});

test('only while ANNOUNCE is on, only the tracked, and the alerts on the bus are not stations', async () => {
  const v = voice();
  let handler;
  let now = T0;
  S.start(v, { bus: { subscribe: (_, fn) => { handler = fn; } }, now: () => now, place: async () => ({ units: 'imperial', lat: 36.16, lon: -86.78 }) });
  const hear = (topic, data) => handler({ topic, data });
  now = T0 + 5;
  await hear('traffic.alerts.tracked', { patterns: ['N0CALL-*'], announce: false });
  await hear('traffic.aprs.N0CALL-9', car(now));
  assert.equal(v.said.length, 0);                                              // the switch is off
  await hear('traffic.alerts.tracked', { patterns: ['N0CALL-*'], announce: true });
  now = T0 + 2000;
  await hear('traffic.aprs.N0CALL-9', car(now));                               // back after the silence
  await hear('traffic.aprs.K0OTHER', car(now, { call: 'K0OTHER' }));           // not tracked
  await hear('traffic.alerts.ab12', { type: 'alert_placed', heard_at: now, lat: 1, lon: 1 });
  await hear('traffic.aprs.N0CALL-7', { gone: true });
  assert.deepEqual(v.said.map((x) => x[0]), ['tracked.heard']);
  assert.equal(v.said[0][1].callsign, 'N zero C A L L dash nine');
  assert.equal(v.said[0][2], 'traffic.aprs.N0CALL-9');                          // what it is about: its card is marked meanwhile
  // One of the team is back at the EOC: left out of the pattern, never said again.
  await hear('traffic.alerts.tracked', { patterns: ['N0CALL-*'], excluded: ['N0CALL-9'], announce: true });
  now = T0 + 5000;
  await hear('traffic.aprs.N0CALL-9', car(now));
  await hear('traffic.aprs.N0CALL-5', car(now, { call: 'N0CALL-5' }));
  assert.deepEqual(v.said.map((x) => x[1].callsign), ['N zero C A L L dash nine', 'N zero C A L L dash five']);
});

test('the station being announced is the row its card wears', async () => {
  const { keyOf } = await import('../../src/oasis/plugins/traffic/web/list/spoken.js');
  assert.equal(keyOf({ subject: 'traffic.aprs.N0CALL-9' }), 'aprs.N0CALL-9');
  assert.equal(keyOf({ subject: null }), null);                                // the announcement is over
  assert.equal(keyOf({ subject: 'satellites.25544' }), null);                  // another speaker's
  assert.equal(keyOf(undefined), null);
});
