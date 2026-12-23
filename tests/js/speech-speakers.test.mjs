// What the plugins say through the speech plugin's player: NWR's alerts and
// the satellites' passes.
import test from 'node:test';
import assert from 'node:assert/strict';

// Their modules import the traffic bus and the predictor's client by site path
// ('/plugins/...'): resolved here to the source tree, as layout-panels.test does.
import { register } from 'node:module';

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

const nwr = await import('../../src/oasis/plugins/nwr/web/speak.js');
const sats = await import('../../src/oasis/plugins/satellites/web/speak.js');
const { clock, number } = await import('../../src/oasis/plugins/speech/web/words-en.js');

// The shipped announcements, as the layout hands them to the voice; on: false is silent.
const { readFileSync } = await import('node:fs');
const shipped = (owner) => JSON.parse(readFileSync(new URL(`configuration/${owner}/announcements.json`, SRC))).announcements;

function sayVoice(owner, change = {}) {
  const said = [];
  const warmed = [];
  const rules = new Map(shipped(owner).map((r) => [r.id, { ...r, ...(change[r.id] || {}) }]));
  const rule = (id) => rules.get(id) || null;
  return {
    said, warmed, words: { clock, number, counted: number }, rule,
    t: (key, v) => `${key}|${JSON.stringify(v)}`,
    say: (id, vars) => { if (rule(id) && rule(id).on) said.push([id, vars]); },
    warm: (id, vars) => { if (rule(id) && rule(id).on) warmed.push([id, vars]); },
  };
}

const AREA = (n, code = '047037') => ({ code, name: `${n} County`, state: 'TN' });

test('NWR: the message names the event, four areas and the rest, the end time in words', () => {
  const v = sayVoice('nwr');
  const a = { event_name: 'Tornado Warning', areas: ['A', 'B', 'C', 'D', 'E', 'F'].map((n) => AREA(n)),
    expires: Date.UTC(2026, 9, 8, 18, 45) / 1000 };
  const [id, vars] = nwr.message(v, a);
  assert.equal(id, 'alert');
  assert.equal(vars.time, 'eighteen forty-five');
  assert.match(vars.areas, /nwr\.say\.more/);
  assert.match(vars.areas, /A County, B County, C County, D County/);
  assert.equal(nwr.message(v, { ...a, clock_suspect: true })[0], 'alert.open');   // no end time it cannot trust
});

test('NWR: only a new alert, heard while the page listens, for a watched area', async () => {
  const v = sayVoice('nwr');
  let handler;
  const bus = { subscribe: (_, fn) => { handler = fn; } };
  let now = 1_000_000_000;
  nwr.start(v, { bus, now: () => now, watch: async () => [{ code: '047037' }] });
  await handler({ data: { id: 'old', heard_at: now / 1000 - 30, areas: [AREA('A')] } });      // the replay
  now += 5000;
  const fresh = { id: 'new', heard_at: now / 1000, event_name: 'Required Weekly Test', areas: [AREA('A')] };
  await handler({ data: fresh });
  await handler({ data: { ...fresh, acked_at: now / 1000 } });                             // published again: an ACK
  await handler({ data: { id: 'away', heard_at: now / 1000, areas: [AREA('Z', '047999')] } });
  await handler({ data: { id: 'new', gone: true } });
  assert.equal(v.said.length, 1);
  assert.equal(v.said[0][0], 'alert.open');
  assert.equal(v.said[0][1].event, 'Required Weekly Test');
});

test('NWR: an alert older than its announcement allows is not said', async () => {
  const v = sayVoice('nwr', { 'alert.open': { fresh_s: 10 } });
  let handler;
  let now = 1_000_000_000;
  nwr.start(v, { bus: { subscribe: (_, fn) => { handler = fn; } }, now: () => now, watch: async () => [{ code: '047037' }] });
  now += 60_000;
  await handler({ data: { id: 'slow', heard_at: now / 1000 - 20, event_name: 'Test', areas: [AREA('A')] } });
  assert.equal(v.said.length, 0);
});

test('passes: the moment it is time for, and nothing once it has risen', () => {
  const v = sayVoice('satellites');
  const list = sats.moments({ aos: 10_000, los: 10_600 }, v.rule);
  assert.deepEqual(list.map((m) => [m.id, m.t]), [['pass.ten', 9400], ['pass.five', 9700], ['pass.aos', 10_000], ['pass.los', 10_600]]);
  const at = (t) => { const i = sats.current(list, t); return i < 0 ? null : list[i].id; };
  assert.equal(at(9399), null);
  assert.equal(at(9400), 'pass.ten');
  assert.equal(at(9699), 'pass.ten');
  assert.equal(at(9700), 'pass.five');
  assert.equal(at(10_000), 'pass.aos');
  assert.equal(at(10_000 + sats.LATE_S), null);                 // a pass already up says nothing
  assert.equal(at(10_300), null);
  assert.equal(at(10_600), 'pass.los');
  assert.equal(at(10_700), null);
  assert.equal(sats.spoken('ISS (ZARYA) [LEO]'), 'ISS (ZARYA)');
});

test('passes: warmed, then ten and five once each, AOS and LOS shipped silent; opened late, only five', async () => {
  const v = sayVoice('satellites');
  const pass = { aos: 100_000, los: 100_600, max_el: 42.4 };
  let t = 100_000 - 650;
  const run = sats.start(v, { now: () => t, every: () => {}, chosen: () => [25544],
    load: async () => ({ passes: { 25544: [pass] }, roster: [{ norad: 25544, name: 'ISS [LEO]' }] }) });
  await run.ready;
  run.tick();
  assert.deepEqual(v.warmed.map((w) => w[0]), ['pass.ten']);
  t = 100_000 - 590; run.tick(); run.tick();
  assert.deepEqual(v.said, [['pass.ten', { name: 'ISS', el: 'forty-two', minutes: 'ten' }]]);
  t = 100_000 - 200; run.tick(); run.tick();
  assert.deepEqual(v.said.map((x) => x[0]), ['pass.ten', 'pass.five']);
  t = 100_000 + 10; run.tick();
  t = 100_600 + 2; run.tick();
  assert.equal(v.said.length, 2);

  const late = sayVoice('satellites');
  const r2 = sats.start(late, { now: () => 100_000 - 120, every: () => {}, chosen: () => [25544],
    load: async () => ({ passes: { 25544: [pass] }, roster: [] }) });
  await r2.ready;
  r2.tick();
  assert.deepEqual(late.said.map((x) => x[0]), ['pass.five']);
});

test('passes: AOS and LOS speak when the station switches them on, and the lead is the file\'s', async () => {
  const v = sayVoice('satellites', { 'pass.aos': { on: true }, 'pass.los': { on: true }, 'pass.ten': { lead_s: 900 } });
  const pass = { aos: 100_000, los: 100_600, max_el: 12 };
  let t = 100_000 - 890;
  const run = sats.start(v, { now: () => t, every: () => {}, chosen: () => [7],
    load: async () => ({ passes: { 7: [pass] }, roster: [] }) });
  await run.ready;
  assert.deepEqual(v.said[0], ['pass.ten', { name: '7', el: 'twelve', minutes: 'fifteen' }]);
  t = 100_000 + 4; run.tick(); run.tick();
  t = 100_600 + 4; run.tick(); run.tick();
  assert.deepEqual(v.said.map((x) => x[0]), ['pass.ten', 'pass.aos', 'pass.los']);
});

test('passes: only the satellites this browser chose', async () => {
  const v = sayVoice('satellites');
  const run = sats.start(v, { now: () => 100_000 - 590, every: () => {}, chosen: () => [],
    load: async () => ({ passes: { 25544: [{ aos: 100_000, max_el: 50 }] }, roster: [] }) });
  await run.ready;
  assert.equal(v.said.length, 0);
});

test('passes: on the kiosk, the station\'s monitored satellites, followed when MON changes', async () => {
  const v = { ...sayVoice('satellites'), kiosk: true };
  let t = 100_000 - 590;
  let changed = null;
  const run = sats.start(v, { now: () => t, every: () => {}, follow: (fn) => { changed = fn; },
    load: async () => ({ passes: { 25544: [{ aos: 100_000, max_el: 50 }], 7: [{ aos: 100_400, max_el: 20 }] }, roster: [], monitored: ['25544'] }) });
  await run.ready;
  assert.deepEqual(v.said.map((x) => x[0]), ['pass.ten']);
  changed([7]);
  t = 100_400 - 590; run.tick();
  assert.equal(v.said.length, 2);
  t = 100_000 - 200; run.tick();
  assert.equal(v.said.length, 2);                               // 25544 no longer monitored
});
