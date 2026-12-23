import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { confirmPress } from '../../src/oasis/web/js/two-press.js';

const source = readFileSync(new URL('../../src/oasis/plugins/eoc/web/journal.js', import.meta.url), 'utf8')
  .replace(/^import .*;$/gm, '').replace('export function', 'function');

function element() {
  const children = new Map();
  return {
    dataset: {}, elements: [], rows: [], value: '',
    setAttribute(k, v) { this[k] = v; },
    querySelector(key) {
      if (!children.has(key)) children.set(key, element());
      return children.get(key);
    },
    reset() { this.querySelector('input').value = ''; },
    append(row) { this.rows.push(row); }, replaceChildren() { this.rows = []; }, focus() {},
  };
}

test('Traffic journal starts folded, saves without opening, exports and confirms replacement', async () => {
  const slot = element(), at = id => slot.querySelector('#ij-' + id);
  const writes = [], events = [];
  let exported, download;
  const env = {
    document: { createElement: element }, keepWidest() {}, setFold(b, open) { b.setAttribute('aria-expanded', String(open)); }, setInterval() {}, subscribe() {}, onStatus() {},
    apply(root) {
      assert.match(root.innerHTML, /id="ij-rows" hidden/);
      assert.match(root.innerHTML, /id="ij-start" hidden/);
      at('rows').hidden = at('start').hidden = true;
    },
    t: k => k, elapsed: String, utc: String, describe: e => e.text, labels: {}, crypto,
    confirmPress: (btn, ask, restore) => confirmPress(btn, ask, restore, { later() {} }),
    saveLocal(name, data, mime) {
      download = { name, data, mime };
      if (mime === 'application/json') exported = JSON.parse(data);
    },
    async fetch(url, options) {
      if (options.method === 'POST') {
        assert.equal(url, '/api/eoc/event');
        const event = JSON.parse(options.body);
        assert.equal(event.seq, writes.length);
        writes.push(event);
        if (event.kind === 'start') events.length = 0;
        events.push({ ...event, seq: writes.length, at: 50 });
        return { ok: true, json: async () => ({ ok: true }) };
      }
      const since = Number(url.split('=')[1]);
      return { ok: true, json: async () => ({ ok: true, start: events[0]?.seq || 0,
        now: 60, seq: writes.length, events: events.filter(e => e.seq > since) }) };
    },
  };
  await runInNewContext(source + '\nmount', env)(slot);
  const submit = (id, text) => {
    at(id).querySelector('input').value = text;
    return at(id).onsubmit({ preventDefault() {} });
  };
  assert.equal(at('start').hidden, true);
  at('new').onclick();
  assert.equal(at('start').hidden, false);
  await submit('start', 'Exercise');
  assert.equal(at('start').hidden, true);
  at('note').querySelector('select').value = 'watch';
  await submit('note', 'Check in');
  assert.equal(at('rows').hidden, true);
  at('export').onclick();
  assert.deepEqual(exported.map(e => e.text), ['Exercise', 'Check in']);
  assert.equal(download.name, 'eoc-1.json');
  at('format').value = 'txt';
  at('export').onclick();
  assert.equal(download.name, 'eoc-1.txt');
  assert.match(download.data, /1970-01-01T00:00:50.000Z.*Exercise\n.*Check in/);
  assert.equal(at('rows').hidden, true);
  assert.equal(at('toggle')['aria-expanded'], 'false');
  at('toggle').onclick();
  assert.equal(at('toggle')['aria-expanded'], 'true');
  assert.equal(at('rows').rows.length, 2);
  await at('rows').rows[0].rows.at(-1).onclick();
  assert.equal(writes[2].ref, 2);
  at('toggle').onclick();
  at('new').onclick();
  await submit('start', 'Next');
  assert.equal(writes.length, 3);
  await submit('start', 'Next');
  assert.deepEqual(writes.map(e => e.kind), ['start', 'watch', 'ack', 'start']);
  assert.equal(at('rows').hidden, true);
  assert.equal(at('name').textContent, 'Next');
});
