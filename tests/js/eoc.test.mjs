import test from 'node:test';
import assert from 'node:assert/strict';
import { board, coordinates, elapsed } from '../../src/oasis/plugins/eoc/web/model.js';
import { gridToLatLon } from '../../src/oasis/web/js/maidenhead.js';

test('preserve team location and voice contact across state changes', () => {
  const view = board([{ kind: 'team', text: 'A', lat: 0, lon: 0 },
    { kind: 'voice', text: 'a', at: 44 }, { kind: 'site', text: 'A' },
    { kind: 'watch', seq: 4, text: 'Check' }, { kind: 'ack', ref: 4, text: 'Check' }]);
  assert.deepEqual(view.teams.get('A'), { text: 'A', lat: 0, lon: 0, heard: 44, state: 'site' });
  assert.equal(view.watch.size, 0);
});

test('manual locations and multi-day clock', () => {
  assert.deepEqual(coordinates('0, -5', gridToLatLon), { lat: 0, lon: -5 });
  assert.equal(coordinates('JJ00', gridToLatLon).lat, 0.5);
  for (const text of ['91 0', '1,', '00a', '1, 190']) assert.equal(coordinates(text, gridToLatLon), null);
  assert.equal(elapsed(90001), '25:00:01');
});

import { compose, remember } from '../../src/oasis/plugins/eoc/web/model.js';

test('exact APRS station, late track, independent voice clock and unlink', () => {
  const events = [{ kind: 'team', text: 'A', at: 5, lat: 1, lon: 2 },
    { kind: 'link', text: 'A', call: 'N0CALL-7', seq: 2 }];
  const reports = new Map([['N0CALL-7', new Map()]]);
  const fix = { call: 'N0CALL-7', type: 'station', source: 'aprs', heard_at: 10, lat: 0, lon: 3, via: 'rf' };
  for (const extra of [{ type: 'object' }, { call: 'N0CALL-8' }, { lat: 91 }, { source: 'adsb' }]) {
    assert.equal(remember(reports, { ...fix, ...extra }), false);
  }
  remember(reports, fix);
  remember(reports, { ...fix, heard_at: 3, lat: 5 });
  const team = () => board(events, reports).teams.get('A');
  assert.equal(team().lat, 0);
  assert.deepEqual(team().track.map(p => p.heard_at), [3, 10]);
  events.push({ kind: 'team', text: 'A', at: 11, lat: 2, lon: 4 }, { kind: 'voice', text: 'A', at: 13 });
  assert.equal(team().source, 'voice');
  remember(reports, { ...fix, heard_at: 12 });
  assert.equal(team().source, 'rf');
  assert.equal(team().heard, 13);
  assert.equal(compose(team(), 'Check', true), null);
  assert.equal(compose(team(), 'Check', false).call, fix.call);
  events.push({ kind: 'unlink', text: 'A' });
  assert.equal(team().lat, 2);
  assert.equal(compose(team(), 'Check', false), null);
});

test('only reported delivery state changes the matching intent', () => {
  const events = [{ kind: 'direct', seq: 1, text: 'Report' }, { kind: 'direct', seq: 2, text: 'Report' }];
  for (const status of ['queued', 'tx_submitted', 'sent_rf', 'sent_is', 'rejected', 'timeout', 'failed', 'acked']) {
    events.push({ kind: 'delivery', text: 'N0CALL-7', ref: 2, status });
    assert.deepEqual(board(events).messages.map(m => m.status), ['unknown', status]);
  }
});

test('reconnected and live screens converge on the same fix and conversation', () => {
  const call = 'N0CALL-7';
  const events = [{ kind: 'team', text: 'Bravo' }, { kind: 'link', text: 'Bravo', call, seq: 2 }];
  const live = new Map([[call, new Map()]]), recovered = new Map([[call, new Map()]]);
  const first = { source: 'aprs', type: 'station', call, heard_at: 10, lat: 45, lon: 26 };
  const latest = { ...first, heard_at: 30, lat: 45.0001 };
  remember(live, first);
  remember(recovered, first);
  events.push({ kind: 'team', text: 'Bravo', at: 20, lat: 46, lon: 27 },
    { kind: 'direct', seq: 4, text: 'Status?', call },
    { kind: 'delivery', ref: 4, text: call, status: 'acked' },
    { kind: 'reply', text: 'Ready', call });
  remember(live, latest);
  assert.equal(board(events, recovered).teams.get('BRAVO').source, 'voice');
  remember(recovered, latest);
  remember(recovered, first);
  assert.deepEqual(board(events, recovered), board(events, live));
  assert.equal(board(events, recovered).teams.get('BRAVO').lat, latest.lat);
});

import { coverage, polygons, mapClick } from '../../src/oasis/plugins/eoc/web/model.js';

test('zones carry stable identifiers, team labels and incident state without APRS', () => {
  const coordinates = [[[0, 0], [1, 0], [1, 1], [0, 0]]];
  const first = { type: 'Feature', properties: { zone: 1, name: 'North' }, geometry: { type: 'Polygon', coordinates } };
  const second = { type: 'Feature', id: 'south', geometry: { type: 'MultiPolygon', coordinates: [coordinates] } };
  const read = features => polygons({ type: 'FeatureCollection', features });
  const zones = read([first, second]);
  assert.deepEqual([...zones.keys()], ['1', 'south']);
  assert.equal(read([first, first]).size, 0);
  assert.equal(read([{ ...first, geometry: { type: 'Polygon', coordinates: [[]] } }]).size, 0);
  const events = [{ kind: 'overlay', text: 'areas' }];
  for (const text of ['A', 'B']) events.push({ kind: 'team', text }, { kind: 'assign', text, zone: '1', at: 100 });
  const summary = () => coverage(zones, board(events).teams, 'Open')[0].properties;
  assert.deepEqual(summary(), { zone: '1', state: 'route', label: 'North · A, B' });
  events.push({ kind: 'site', text: 'A' });
  assert.equal(summary().state, 'site');
  events.push({ kind: 'free', text: 'A', at: 200 });
  assert.equal(summary().label, 'North · B');
  events.push({ kind: 'start', text: 'Next' });
  assert.equal(summary().state, 'free');
  assert.equal(board(events).overlay, '');
});

test('assignment and link windows bound trails while the latest fix survives aging', () => {
  const call = 'N0CALL-1';
  const events = [{ kind: 'team', text: 'A' }, { kind: 'link', text: 'A', at: 5, call }];
  const reports = new Map([[call, new Map()]]);
  for (const heard_at of [12, 4, 7, 10]) remember(reports, { heard_at, call, type: 'station', source: 'aprs', lat: 2, lon: 3 });
  const times = now => board(events, reports, now).teams.get('A').track.map(p => p.heard_at);
  assert.deepEqual(times(20), [7, 10, 12]);
  events.push({ kind: 'assign', text: 'A', zone: '1', at: 10 }, { kind: 'site', text: 'A', at: 11 });
  assert.deepEqual(times(20), [10, 12]);
  events.push({ kind: 'unlink', text: 'A' }, { kind: 'link', text: 'A', at: 11, call });
  assert.deepEqual(times(20), [12]);
  const due = board(events, reports, 20).redrawAt;
  assert.equal(due, 12 + 72 * 3600);
  assert.deepEqual(times(due), []);
  assert.equal(board(events, reports, due).teams.get('A').fixed, 12);
});

test('latest place wins, move retains deadline, expiry and removal never reveal an older place', () => {
  const old = { kind: 'place', text: 'Aid', seq: 1, at: 10, lat: 1, lon: 1 };
  for (const fields of [{ duration: 3600 }, { duration: 14400 }, { until: 5000 }]) {
    const events = [old, { ...old, seq: 2, at: 100, ...fields },
      { kind: 'move', text: 'aid', seq: 3, ref: 2, at: 300, lat: 2, lon: 3 }];
    const due = fields.until || 100 + fields.duration;
    const replay = now => board(structuredClone(events), new Map(), now);
    assert.equal(replay(400).places.get('AID').lat, 2);
    assert.equal(replay(400).redrawAt, due);
    assert.equal(replay(due).places.size, 0);
    events.push({ kind: 'remove', text: 'Aid', ref: 3 });
    assert.equal(replay(400).places.size, 0);
  }
  assert.equal(board([old], new Map(), 1e10).places.size, 1);
  assert.equal(board([old, { kind: 'start', text: 'New' }]).places.size, 0);
});

test('WALL and missed zones never initiate map edits', () => {
  const armed = { text: 'A', overlay: 'areas' };
  assert.equal(mapClick(true, armed, '1', {}), null);
  assert.equal(mapClick(true, null, null, {}), null);
  assert.equal(mapClick(false, armed, null, {}), null);
  assert.deepEqual(mapClick(false, armed, '1', {}), { kind: 'assign', ...armed, zone: '1' });
});

import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { confirmPress } from '../../src/oasis/web/js/two-press.js';

// Provide the station page's dependencies without a browser or a live station.
function consoleFixture(extra = {}) {
  const element = () => ({
    dataset: {}, disabled: false, children: [], value: '', classList: { toggle() {} },
    addEventListener(key, fn) { this[key] = fn; },
    replaceChildren(...nodes) { this.children = nodes; },
    append(...nodes) { this.children.push(...nodes); },
    add() {}, setAttribute() {},
  });
  const nodes = new Map();
  const get = id => {
    if (!nodes.has(id)) nodes.set(id, element());
    return nodes.get(id);
  };
  const markers = new Set();
  const env = {
    document: { body: element(), getElementById: get, createElement: element,
      querySelector: get, querySelectorAll: () => [] },
    window: { maplibregl: { Marker: class {
      constructor({ element }) { this.el = element; }
      setLngLat() { return this; }
      addTo() { markers.add(this.el); return this; }
      remove() { markers.delete(this.el); }
    } } },
    keepWidest() {}, setFold(b, open) { b.setAttribute('aria-expanded', String(open)); }, Option: class {}, t: key => key, polygons, coverage, board, elapsed, mapClick, remember,
    confirmPress: (btn, ask, restore) => confirmPress(btn, ask, restore, { later() {} }),
    fetch: url => env.request(url),
    ...extra,
  };
  const source = name => readFileSync(new URL('../../src/oasis/plugins/eoc/web/' + name, import.meta.url), 'utf8')
    .replace(/^import .*;$/gm, '').replace(/^export /gm, '');
  const map = runInNewContext(source('map.js') +
    '\n({loadZones, zoneName, renderMap, attach(h) { handlers = h; map = { getSource() {} }; }})', env);
  const page = runInNewContext(source('entries.js') + source('eoc.js').split('await ready();')[0] +
    '\n({navigation, position, setupCommsToggle, setupLogToggle, showStart, select, click, refresh, draw, clocks, expiry, advance(s) { skew += s; clocks(); }})', { ...env, ...map });
  map.attach(page);
  return { env, get, map, page, markers };
}

test('empty incident stays closed until requested and refresh preserves an open draft', async () => {
  const { env, get, page } = consoleFixture();
  const snapshot = { ok: true, now: 100, start: 0, seq: 0, events: [] };
  env.request = async url => ({ ok: true, json: async () => url.startsWith('/api/eoc') ? snapshot : { overlays: [] } });
  const form = get('start');
  let focuses = 0;
  form.querySelector = () => ({ focus() { focuses++; } });
  await page.refresh();
  assert.equal(get('new').disabled, false);
  assert.equal(form.hidden, true);
  page.showStart(form.hidden);
  assert.equal(form.hidden, false);
  await page.refresh(true);
  assert.equal(form.hidden, false);
  page.showStart(form.hidden);
  assert.equal(form.hidden, true);
  assert.equal(focuses, 1);
  page.showStart(true);
  snapshot.start = snapshot.seq = 1;
  snapshot.events = [{ kind: 'start', text: 'Drill', at: 100 }];
  await page.refresh();
  assert.equal(form.hidden, true);
});

test('marker clicks, confirmation, expiry tick and new incident replay', async () => {
  const { env, get, page, markers } = consoleFixture();
  const place = { kind: 'place', type: 'aid', text: 'Post', seq: 2, at: 100, until: 200, lat: 1, lon: 2 };
  const snapshot = { ok: true, now: 100, start: 1, seq: 2, events: [{ kind: 'start', text: 'Drill', at: 99 }, place] };
  env.request = async url => ({ ok: true, json: async () => url.startsWith('/api/eoc') ? snapshot : { overlays: [] } });
  get('type').value = 'aid';
  await page.refresh();
  const click = () => [...markers][0].click({ stopPropagation() {} });
  env.document.body.dataset.pos = 'wall';
  click();
  assert.equal(get('actions').children.length, 0);
  assert.equal(get('coords').value, '');
  env.document.body.dataset.pos = 'net';
  click();
  const remove = get('actions').children.at(-1);
  remove.onclick();
  page.draw();
  assert.equal(get('actions').children.at(-1), remove);
  assert.equal(remove.textContent, 'eoc.confirm');
  get('expiry').value = 'utc';
  page.expiry();
  assert.equal(get('deadline').disabled, false);
  get('expiry').value = '';
  page.expiry();
  assert.equal(get('deadline').disabled, true);
  page.advance(101);
  assert.equal(markers.size, 0);
  assert.equal(get('actions').children.length, 0);
  snapshot.events = [{ kind: 'team', text: 'Alpha', lat: 1, lon: 2, at: 101 }];
  snapshot.now = 201;
  snapshot.seq = 3;
  await page.refresh(true);
  click();
  assert.match(get('selected').textContent, /Alpha/);
  snapshot.start = 4;
  snapshot.seq = 5;
  snapshot.events = [{ kind: 'start', text: 'Next', at: 102 }, ...snapshot.events];
  await page.refresh(true);
  assert.equal(get('selected').textContent, '');
});

test('a delayed overlay cannot replace the reconnected map', async () => {
  const { env, map } = consoleFixture();
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  const list = { overlays: ['old', 'new'].map(name => ({ name, url: name })) };
  const area = name => ({ type: 'FeatureCollection', features: [{ type: 'Feature', id: 1,
    properties: { name }, geometry: { type: 'Polygon', coordinates: [[[0,0],[1,0],[1,1],[0,0]]] } }] });
  env.request = async url => ({ ok: true, json: () => url === 'old' ? pending : url === 'new' ? area(url) : list });
  let draws = 0;
  const first = map.loadZones('old', () => draws++);
  await new Promise(resolve => setImmediate(resolve));
  await map.loadZones('new', () => draws++);
  release(area('old'));
  await first;
  assert.equal(draws, 1);
  assert.equal(map.zoneName('1'), 'new');
});

test('dashboard restores only a valid position and respects direct links', () => {
  for (const [saved, hash, expected] of [['#wall', '', 'net'], ['#track', '', 'net'], ['', '#track', 'net'], ['#msg', '#wall', 'wall'], ['#bad', '', 'net'], ['#wall', '#mon', 'mon']]) {
    const location = { hash };
    const { env, get, page } = consoleFixture({
      window: { self: {}, top: {} }, location,
      history: { replaceState(_, __, value) { location.hash = value; } },
      sessionStorage: { getItem: () => saved, setItem(_, value) { assert.equal(value, '#' + expected); } },
      channels: { position(value) { assert.equal(value, expected); } },
    });
    const links = ['net', 'msg', 'mon', 'wall'].map(id => ({
      hash: '#' + id, setAttribute() { this.current = true; }, removeAttribute() { this.current = false; },
    }));
    env.document.body.classList.add = name => assert.equal(name, 'in-dashboard');
    env.document.querySelectorAll = selector => selector === '#eoc-positions a' ? links : [];
    page.navigation();
    page.position();
    assert.equal(get('comms').hidden, saved === '#track' || hash === '#track');
    assert.deepEqual(links.filter(a => a.current).map(a => a.hash), ['#' + expected]);
    assert.equal(env.document.body.dataset.pos, expected);
  }
});

test('removing a team keeps messages and a same-name place, then allows a fresh team', () => {
  const events = [{ kind: 'team', text: 'A', lat: 1, lon: 2 }, { kind: 'assign', text: 'A', zone: '1' },
    { kind: 'place', text: 'A' }, { kind: 'reply', team: 'A', text: 'Copy' }, { kind: 'remove_team', text: 'a' }];
  const state = board(events);
  assert.equal(state.teams.size, 0);
  assert.equal(state.messages[0].text, 'Copy');
  assert.equal(state.places.size, 1);
  events.push({ kind: 'team', text: 'A' });
  assert.deepEqual(board(events).teams.get('A'), { text: 'A', state: 'free' });
});

test('team removal requires confirmation, survives redraws and is absent on Wall', async () => {
  const writes = [];
  const snapshot = { ok: true, start: 1, seq: 2, now: 10, events: [
    { kind: 'start', text: 'Exercise', at: 1 }, { kind: 'team', text: 'Alhpa', at: 2 }] };
  const { env, get, page } = consoleFixture({ crypto: globalThis.crypto, fetch: async (url, options) => {
    if (url === '/api/eoc/event') writes.push(JSON.parse(options.body));
    return { ok: true, json: async () => url.startsWith('/api/eoc?') ? snapshot : { ok: true, overlays: [] } };
  } });
  await page.refresh();
  const buttons = () => get('teams').children[0].children.at(-1).children;
  const remove = buttons().at(-1);
  assert.equal(remove.textContent, 'eoc.remove_team');
  remove.onclick();
  page.draw();
  assert.equal(buttons().at(-1).textContent, 'eoc.confirm');
  assert.equal(writes.length, 0);
  buttons().at(-1).onclick();
  assert.equal(writes[0].kind, 'remove_team');
  assert.equal(writes[0].text, 'Alhpa');
  env.document.body.dataset.pos = 'wall';
  page.draw();
  assert.ok(!buttons().some(b => b.textContent === 'eoc.remove_team'));
});

test('individual markers use the exact station and keep the latest fix before the trail starts', () => {
  const call = 'N0CALL-4';
  const reports = new Map([[call, new Map()]]);
  const events = [{ kind: 'follow', text: call, seq: 2, at: 10 }];
  const current = () => board(events, reports, 20).people.get(call);
  const fix = { source: 'aprs', type: 'station', call, heard_at: 9, lat: 1, lon: 2 };
  assert.equal(remember(reports, { ...fix, call: 'N0CALL' }), false);
  assert.equal(current().lat, undefined);
  remember(reports, fix);
  assert.equal(current().lat, 1);
  assert.deepEqual(current().track, []);
  remember(reports, { ...fix, heard_at: 18, lat: 3 });
  remember(reports, { ...fix, heard_at: 12 });
  assert.deepEqual(current().track.map(p => p.heard_at), [12, 18]);
  assert.equal(current().lat, 3);
  assert.equal(compose(current(), 'Check', false), null);
  const { map, markers } = consoleFixture();
  map.renderMap(board(events, reports));
  assert.equal(markers.size, 1);
  assert.equal([...markers][0].dataset.kind, 'person');
  assert.equal([...markers][0].textContent, call);
  events.push({ kind: 'unfollow', text: call });
  map.renderMap(board(events, reports));
  assert.equal(markers.size, 0);
  events.push({ kind: 'follow', text: call, at: 19 });
  assert.deepEqual(current().track, []);
  events.push({ kind: 'start', text: 'Next' });
  assert.equal(board(events).people.size, 0);
});

test('Wall follows an individual from Traffic without exposing team or send controls', async () => {
  const { env, page, get, markers } = consoleFixture();
  env.document.body.dataset.pos = 'wall';
  const call = 'N0CALL-4';
  const snapshot = { ok: true, start: 1, seq: 2, now: 2000, aprs: true, events: [
    { kind: 'start', text: 'Exercise', at: 1 }, { kind: 'follow', text: call, seq: 2, at: 2 }] };
  let release;
  const history = new Promise(resolve => { release = resolve; });
  env.request = async url => ({ ok: true, json: async () => {
    if (url.startsWith('/api/eoc?')) return snapshot;
    if (url.startsWith('/api/traffic/records')) return history;
    return { overlays: [], stations: [] };
  } });
  await page.refresh();
  const row = () => get('people').children[0].children;
  assert.match(row()[1].textContent, /eoc.nofix/);
  assert.equal(markers.size, 0);
  release({ records: [{ source: 'aprs', type: 'station', call, heard_at: 100, lat: 0, lon: 0 }] });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(markers.size, 1);
  assert.match(row()[1].textContent, /eoc.stale/);
  assert.equal(row().length, 2);
  assert.equal(get('total').textContent, 0);
  assert.equal(get('radio').hidden, true);
  assert.equal(get('follow').hidden, true);
});

test('collapsing the incident log leaves the header usable and new entries available', async () => {
  const { env, get, page } = consoleFixture();
  const snapshot = { ok: true, start: 1, seq: 1, now: 100, events: [{ kind: 'start', text: 'Exercise', at: 90 }] };
  env.request = async url => ({ ok: true, json: async () => url.startsWith('/api/eoc') ? snapshot : { overlays: [] } });
  const button = get('log-toggle'), list = get('log');
  button.setAttribute = (key, value) => { button[key] = value; };
  page.setupLogToggle();
  await page.refresh();
  assert.ok(!list.hidden);
  button.onclick();
  assert.equal(button['aria-expanded'], 'false');
  snapshot.seq = 2;
  snapshot.events = [{ kind: 'note', text: 'Update', at: 100 }];
  await page.refresh();
  assert.equal(list.hidden, true);
  assert.equal(get('export').disabled, false);
  button.onclick();
  assert.equal(list.hidden, false);
  assert.equal(button['aria-expanded'], 'true');
  assert.equal(list.children.length, 2);
  assert.equal(list.children[0].children.at(-1).textContent, 'Update');
});

test('Net Control independently folds communications and the log without changing audio position', () => {
  const positions = [];
  const location = { hash: '#net' };
  const { env, get, page } = consoleFixture({ location, channels: { position: pos => positions.push(pos) } });
  const links = ['net', 'msg', 'mon', 'wall'].map(id => ({
    hash: '#' + id, setAttribute() {}, removeAttribute() {},
  }));
  env.document.querySelectorAll = selector => selector === '#eoc-positions a' ? links : [];
  const button = get('comms-toggle');
  button.setAttribute = (key, value) => { button[key] = value; };
  page.setupCommsToggle();
  page.setupLogToggle();
  page.position();
  assert.equal(get('comms').hidden, false);
  get('body').value = 'Draft';
  get('send').dataset.armed = '1';
  button.onclick();
  assert.equal(get('comms').hidden, true);
  assert.equal(button['aria-expanded'], 'false');
  assert.equal(button.textContent, 'eoc.comms.show');
  assert.equal(get('send').dataset.armed, undefined);
  assert.equal(get('body').value, 'Draft');
  assert.ok(!get('log').hidden);
  get('log-toggle').onclick();
  assert.equal(get('comms').hidden, true);
  assert.deepEqual(positions, ['net']);
  for (const hash of ['#msg', '#mon']) {
    location.hash = hash;
    page.position();
    assert.equal(button.hidden, false);
    assert.equal(get('comms').hidden, false);
  }
  location.hash = '#net';
  page.position();
  assert.equal(button.hidden, false);
  assert.equal(get('comms').hidden, false);
  assert.equal(button['aria-expanded'], 'true');
  assert.equal(get('log').hidden, true);
});

test('explicit incident windows include earlier history without changing last fix or assignment', () => {
  const events = [{ kind: 'follow', at: 9990, text: 'N0CALL-4' },
    { kind: 'team', text: 'One' }, { kind: 'link', text: 'One', call: 'N0ABC-9', at: 300 },
    { kind: 'assign', text: 'One', at: 9990 }];
  const points = new Map([100, 9500, 9995].map(heard_at => [heard_at, { heard_at, lat: 1, lon: 2 }]));
  const reports = new Map([['N0CALL-4', points], ['N0ABC-9', points]]);
  for (const [minutes, n] of [[0, 1], [15, 2], [4320, 3], [0, 1]]) {
    const state = board(events, reports, 10000, minutes);
    for (const item of [state.people.get('N0CALL-4'), state.teams.get('ONE')]) {
      assert.equal(item.track.length, n);
      assert.equal(item.lastAprs, 9995);
    }
  }
});
