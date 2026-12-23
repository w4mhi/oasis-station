import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const source = readFileSync(new URL('../../src/oasis/plugins/traffic/web/workspace.js', import.meta.url), 'utf8')
  .replace(/^import .*;$/gm, '').replace('export async', 'async');

async function setup(wall, active) {
  const station = { key: 'aprs.n0call-4', call: 'N0CALL-4' };
  const other = { key: 'aprs.other' };
  const nodes = new Map();
  function node(id) {
    if (!nodes.has(id)) nodes.set(id, { dataset: {}, append() {}, setAttribute() {} });
    return nodes.get(id);
  }
  const log = {};
  const bar = { querySelector: node };
  const body = {}, box = {}, added = [];
  const part = { closest: () => part, insertAdjacentHTML(where, html) { added.push([where, html]); } };
  const head = { classList: { toggle() {} }, querySelectorAll: () => [node('list'), node('map')],
    querySelector: key => (['.tr-win', '.tr-bar'].includes(key) ? part : node(key)) };
  const env = {
    traffic: {}, apply() {}, cell: (label, value) => label + value, loadPlace() {}, document: { createElement: node },
    createStore: () => ({ rows: new Map([[station.key, station]]) }),
    createList(options) {
      log.options = options;
      let view;
      function render() {
        options.onShown(view === 'all' ? [station, other] : [station], 1, 60, null, { rows: [station] });
      }
      return { setView(name) { view = name; options.onView(name); }, setVisible: render, render };
    },
    layers: async () => ({ focus() {}, draw(rows, now, minutes, tracked, mode, key) {
      Object.assign(log, { rows, mode, key, minutes });
    } }),
  };
  const workspace = runInNewContext(source + '\nworkspace', env);
  const view = await workspace({ wall, head, body, box, bar, map: Promise.resolve({}), incident: active === undefined ? null : { active } });
  await new Promise(resolve => setImmediate(resolve));
  return { log, view, node, body, box, station, bar, added };
}

test('Wall stays on its read-only map and drops station layers as an incident starts', async () => {
  const { log, view, node, body, box, station } = await setup(true, false);
  assert.equal(log.options.readOnly, true);
  assert.equal(node('list').onclick, undefined);
  assert.equal(body.hidden, true);
  assert.equal(box.hidden, false);
  assert.equal(log.rows.length, 1);
  assert.equal(log.rows[0], station);
  view.reset(true);
  assert.equal(log.rows.length, 0);
  assert.equal(box.hidden, false);
  assert.equal(body.hidden, true);
  view.side({});
});

test('List, Map and Incident keep one store, window, trail mode and selected station', async () => {
  const { log, view, node, body, box, station } = await setup(false, true);
  assert.equal(log.rows.length, 0);
  view.list.setView('all');
  assert.equal(log.rows.length, 2);
  node('list').onclick();
  assert.equal(body.hidden, false);
  assert.equal(box.hidden, true);
  log.options.onRow(station.key);
  node('map').onclick();
  node('select').value = 'selected';
  node('select').onchange();
  view.participants();
  view.list.setView('tracked');
  assert.equal(log.rows.length, 1);
  assert.equal(log.key, station.key);
  assert.equal(log.mode, 'selected');
  assert.equal(log.minutes, 60);
});

test('native Traffic opens on the list and Wall opens directly on the tracked map', async () => {
  const normal = await setup(false);
  assert.equal(normal.body.hidden, false);
  assert.equal(normal.box.hidden, true);
  assert.deepEqual(normal.added.map(([where]) => where), ['afterend', 'beforeend']);
  assert.match(normal.added[0][1], /traffic.field.list.*traffic.field.map/);
  assert.match(normal.added[1][1], /display=traffic&amp;listen" target="_blank" rel="noopener"/);
  assert.doesNotMatch(normal.bar.innerHTML, /<button|<a /);
  assert.match(normal.bar.innerHTML, /data-aria-label="traffic.field.trails"/);
  assert.doesNotMatch(normal.bar.innerHTML, /data-text="traffic.field.trails"/);
  const wall = await setup(true);
  assert.equal(wall.body.hidden, true);
  assert.equal(wall.box.hidden, false);
  assert.equal(wall.log.options.readOnly, true);
  assert.equal(wall.log.rows.length, 1);
  assert.equal(wall.log.mode, 'all');
  assert.equal(wall.node('list').onclick, undefined);
  assert.equal(wall.added.length, 0);
  const net = await setup(false, true);
  assert.equal(net.added.length, 1);
});
