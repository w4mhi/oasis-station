import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const source = readFileSync(new URL('../../src/oasis/plugins/eoc/web/watch.js', import.meta.url), 'utf8')
  .replace(/^import .*;$/gm, '').replace('export function', 'function');
const tick = () => new Promise(resolve => setImmediate(resolve));

function element() {
  const nodes = new Map();
  return {
    children: [],
    setAttribute(k, v) { this[k] = v; },
    classList: { toggle(k, value) { this[k] = value; } },
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    querySelector(key) {
      if (!nodes.has(key)) nodes.set(key, element());
      return nodes.get(key);
    },
  };
}

test('Wall watches stay read-only, update while folded and recover from missed changes', async () => {
  const side = element(), requests = [];
  let changed, status;
  const env = {
    apply() {}, t: key => key, document: { createElement: element },
    subscribe(topic, fn) { assert.equal(topic, 'eoc.changed'); changed = seq => fn({ data: { seq } }); },
    onStatus(fn) { status = fn; fn('live'); },
    fetch(url, options) {
      assert.equal(url, '/api/eoc/watch');
      assert.equal(options.method, undefined);
      return new Promise(resolve => requests.push(resolve));
    },
  };
  const respond = async (seq, watches) => {
    requests.shift()({ ok: true, json: async () => ({ ok: true, start: 1, seq, watches }) });
    await tick();
  };
  runInNewContext(source + '\nmount', env)(side);
  const toggle = side.querySelector('.tr-side-h button'), body = side.querySelector('#tr-watch-body');
  const count = side.querySelector('.tr-watch-count'), items = side.querySelector('.tr-watch-items');
  const first = { at: 1000, author: 'Operator', text: '<Check in>' };
  assert.equal(toggle['aria-expanded'], 'true');
  await respond(2, [first]);
  assert.equal(items.children[0].children[1].textContent, first.text);
  assert.match(items.children[0].children[0].textContent, /UTC · Operator/);
  toggle.onclick();
  assert.equal(body.hidden, true);
  changed(3);
  changed(4);
  assert.equal(requests.length, 1);
  await respond(3, [first, { ...first, text: 'Second' }]);
  assert.equal(count.textContent, '2');
  await respond(4, [{ ...first, text: 'Second' }]);
  assert.equal(count.textContent, '1');
  assert.equal(body.hidden, true);
  toggle.onclick();
  assert.equal(body.hidden, false);
  assert.equal(items.children[0].children[1].textContent, 'Second');
  status('offline');
  assert.equal(side.classList.stale, true);
  status('live');
  requests.shift()({ ok: false, json: async () => ({}) });
  await tick();
  assert.equal(side.classList.stale, true);
  assert.equal(count.textContent, '1');
  side.querySelector('#tr-watch-body button').onclick();
  await respond(5, []);
  assert.equal(count.textContent, '0');
  assert.equal(side.classList.stale, false);
  assert.equal(items.textContent, 'eoc.watch.empty');
});
