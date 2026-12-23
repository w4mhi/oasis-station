import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const read = (name) => readFileSync(new URL(`../../src/oasis/plugins/traffic/web/panel/${name}`, import.meta.url), 'utf8');
const source = read('panel.js').replace(/^import .*;$/gm, '').replace(/^export /gm, '');

test('Heard from here is hidden with the map open and back with the list', async () => {
  let view;
  const node = () => ({ addEventListener() {}, querySelector: node });
  const classes = new Set();
  const side = { classList: { toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)) } };
  const panel = runInNewContext(`${source}\n({ mount, overlay })`, {
    document: node(), Track: class {},
    workspace: async (options) => { view = options.onView; view(false, false, 'selected'); return { side() {} }; },
  });
  await panel.mount(node());
  panel.overlay(side);
  assert.equal(classes.has('tr-mapped'), false);
  view(false, true, 'selected');
  assert.equal(classes.has('tr-mapped'), true);
  view(false, false, 'selected');
  assert.equal(classes.has('tr-mapped'), false);
  assert.match(read('panel.css'), /\.tr-mapped \.tr-around-card \{ display: none; \}/);
  assert.match(read('scope.js'), /class="tr-around-card"/);
});
