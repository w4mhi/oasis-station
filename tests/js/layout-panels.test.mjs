// The panel tabs (layout/panels.js, layout/full.js) run against a small fake page.
// 2.120.0 shipped a panels.js that threw on load (a `first` read before its
// `const`), and nothing here had ever run it: this does, with its real imports.
import test from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

const WEB = new URL('../../src/oasis/web/', import.meta.url).href;
register(`data:text/javascript,${encodeURIComponent(`
export async function resolve(spec, ctx, next) {
  if (spec.startsWith('/')) return { url: new URL('.' + spec, ${JSON.stringify(WEB)}).href, shortCircuit: true };
  return next(spec, ctx);
}`)}`);

const byId = new Map();
const all = [];
class El {
  constructor(tag) {
    this.tag = tag; this.children = []; this.attrs = {}; this.dataset = {}; this.listeners = {}; this.hidden = false;
    this.textContent = ''; this.title = ''; this.disabled = false; this.className = '';
    const classes = new Set();
    this.classList = { add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c),
      toggle: (c, on = !classes.has(c)) => { if (on) classes.add(c); else classes.delete(c); return on; } };
    all.push(this);
  }
  set id(v) { this._id = v; byId.set(v, this); }
  get id() { return this._id; }
  append(...n) { this.children.push(...n); }
  get firstElementChild() { return this.children[0]; }
  get childElementCount() { return this.children.length; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  set innerHTML(v) { this.children = []; this._html = v; }
  replaceChildren(...n) { this.children = n; }
}
const tabs = () => all.filter((e) => e.attrs.role === 'tab');
const listeners = {};
globalThis.document = {
  head: new El('head'),
  createElement: (tag) => new El(tag),
  getElementById: (id) => byId.get(id) || null,
  querySelector: (sel) => (sel === '.board' ? byId.get('board') : null),
  querySelectorAll: (sel) => (sel.includes('[role="tab"]') ? tabs().filter((b) => !sel.includes(':disabled') || b.disabled) : []),
  addEventListener: (type, fn) => { (listeners[type] ||= []).push(fn); },
};
globalThis.localStorage = { getItem: () => null, setItem: () => {} };
globalThis.location = { search: '', pathname: '/' };
globalThis.history = { replaceState: (_s, _t, url) => { location.search = ''; location.pathname = url; } };
globalThis.fetch = async () => ({ ok: false, status: 404, text: async () => '' });
for (const id of ['panel-tabs', 'panel-wrap', 'board', 'rail-groups', 'rail-pages', 'rail-nav', 'drawer']) new El('div').id = id;

const panels = await import('../../src/oasis/web/layout/panels.js');
const tick = () => new Promise((r) => setTimeout(r, 20));

test('the tabs render, the default is chosen, a full panel takes the board and a run holds it', async () => {
  panels.render([{ id: 'one', title: 'ONE' }, { id: 'bench', title: 'BENCH', full: true }], 'one',
    [{ id: 'g', title: 'G', panels: ['one', 'bench'] }]);
  await tick();
  assert.deepEqual(tabs().map((b) => [b.dataset.panel, b.getAttribute('aria-selected')]), [['one', 'true'], ['bench', 'false']]);
  assert.equal(byId.get('board').classList.contains('board-full'), false);
  await panels.show('bench');
  await tick();
  assert.equal(byId.get('board').classList.contains('board-full'), true);
  listeners['oasis:busy'].forEach((fn) => fn({ detail: { panel: 'bench', busy: true } }));
  assert.equal(tabs().find((b) => b.dataset.panel === 'one').disabled, true);         // no way round CLOSE's lock
  listeners['oasis:busy'].forEach((fn) => fn({ detail: { panel: 'bench', busy: false } }));
  assert.equal(tabs().find((b) => b.dataset.panel === 'one').disabled, false);
});

test('a press on a group shows the panel last used in it and offers the others', async () => {
  const drawer = byId.get('drawer');
  drawer.hidden = true;                                          // as index.html has it
  const rail = (key) => all.find((e) => e.dataset.rail === key);
  const press = (key) => rail(key).listeners.click.forEach((fn) => fn());
  panels.render([{ id: 'a1', title: 'A1' }, { id: 'a2', title: 'A2' }, { id: 's1', title: 'S1' }], 'a1',
    [{ id: 'ga', title: 'GA', panels: ['a1', 'a2'] }, { id: 'gs', title: 'GS', panels: ['s1'] }]);
  await panels.show('a2');
  await tick();
  assert.equal(rail('ga').classList.contains('here'), true);
  press('gs');                                                    // a group of one: straight there, no drawer
  await tick();
  assert.equal(tabs().find((b) => b.dataset.panel === 's1').getAttribute('aria-selected'), 'true');
  assert.equal(drawer.hidden, true);
  assert.equal(rail('gs').classList.contains('here'), true);
  press('ga');                                                    // back: the first of the group here (nothing is stored in this page)
  await tick();
  assert.equal(tabs().find((b) => b.dataset.panel === 'a1').getAttribute('aria-selected'), 'true');
  assert.equal(drawer.hidden, false);                             // and the others on offer
  assert.equal(rail('ga').getAttribute('aria-expanded'), 'true');
  tabs().find((b) => b.dataset.panel === 'a2').listeners.click.forEach((fn) => fn());
  await tick();
  assert.equal(drawer.hidden, true);                              // a pick closes it
  press('ga');                                                    // already in the group: only the drawer
  assert.equal(drawer.hidden, false);
  assert.equal(tabs().find((b) => b.dataset.panel === 'a2').getAttribute('aria-selected'), 'true');
  press('ga');
  assert.equal(drawer.hidden, true);
});

test('a framed page lives only while its tab is shown', async () => {
  panels.render([{ id: 'maps', title: 'MAP', page: '/plugins/traffic/map/' }], 'one', [{ id: 'm', title: 'M', panels: ['maps'] }]);
  await panels.show('maps');
  await tick();
  const box = byId.get('maps-panel');
  assert.equal(box.children.length, 1);
  assert.equal(box.children[0].tag, 'iframe');
  assert.equal(box.children[0].src, '/plugins/traffic/map/');
  await panels.show('one');
  assert.equal(box.children.length, 0);                                   // left: closed, its memory freed
  await panels.show('maps');
  assert.equal(box.children.length, 1);                                   // back: framed afresh
});

test('?panel= opens that panel over the last used, hands it ?open=, and leaves the address clean', async () => {
  const { asked } = await import('/js/panel-ask.js');
  let heard = null;
  asked('setup', (what) => { heard = what; });
  location.search = '?panel=setup&open=satellites';
  panels.render([{ id: 'home', title: 'HOME' }, { id: 'setup', title: 'SETUP' }], 'home',
    [{ id: 'sys', title: 'SYS', panels: ['home', 'setup'] }]);
  await tick();
  assert.equal(byId.get('setup-panel').hidden, false);
  assert.deepEqual(heard, { open: 'satellites' });
  assert.equal(location.search, '');
});

test('a page with views opens a drawer and follows the live frame position', async () => {
  const views = { '#net': 'eoc.net', '#msg': 'eoc.msg', '#mon': 'eoc.mon', '#wall': 'eoc.wall' };
  panels.render([{ id: 'eoc', page: '/plugins/eoc/', detached: '#wall', views }], 'home',
    [{ id: 'eoc', title: 'EOC', panels: ['eoc'] }]);
  const drawer = byId.get('drawer');
  const press = () => all.find(e => e.dataset.rail === 'eoc').listeners.click[0]();
  press();
  assert.equal(drawer.hidden, false);
  const choices = tabs().filter(b => b.dataset.panel === 'eoc');
  assert.deepEqual(choices.map(b => b.children[0].children[0].textContent), Object.values(views).slice(0, 3));
  const box = byId.get('eoc-panel');
  const frame = box.firstElementChild;
  const page = frame.contentWindow = new El('window');
  page.location = { hash: '#mon' };
  frame.listeners.load[0]();
  const selected = () => choices.filter(b => b.attrs['aria-selected'] === 'true');
  const wall = all.find(e => e.tag === 'a' && e.children[0]?.textContent === 'eoc.wall');
  assert.equal(wall.target, '_blank');
  assert.equal(wall.rel, 'noopener');
  assert.equal(wall.href, '/?display=eoc&listen');
  wall.listeners.click[0]();
  assert.equal(drawer.hidden, true);
  assert.equal(page.location.hash, '#mon');
  assert.equal(box.firstElementChild, frame);
  assert.deepEqual(selected(), [choices[2]]);
  press();
  choices[1].listeners.click[0]();
  assert.equal(drawer.hidden, true);
  assert.equal(box.firstElementChild, frame);
  assert.equal(page.location.hash, '#msg');
  page.listeners.hashchange[0]();
  press();
  assert.deepEqual(selected(), [choices[1]]);
  await panels.show('home');
  assert.equal(box.childElementCount, 0);
  assert.deepEqual(selected(), []);
});

test('a detached display starts on the configured fragment and preserves operator preferences', () => {
  const writes = [];
  const panel = { id: 'eoc', page: '/plugins/eoc/', detached: '#wall', views: { '#net': 'eoc.net', '#wall': 'eoc.wall' } };
  const original = localStorage;
  try {
    globalThis.localStorage = { getItem: () => 'home', setItem: key => writes.push(key) };
    location.search = '?display=eoc&listen';
    assert.equal(panels.displayPanel([{ ...panel, detached: '#bad' }]), undefined);
    assert.equal(panels.displayPanel([panel]), panel);
    panels.render([panel], 'home', [{ id: 'eoc', panels: ['eoc'] }]);
    assert.equal(byId.get('eoc-panel').firstElementChild.src, '/plugins/eoc/#wall');
    assert.equal(location.search, '?display=eoc&listen');
    assert.deepEqual(writes, []);
  } finally {
    location.search = '';
    globalThis.localStorage = original;
  }
});

test('Traffic supports a detached Wall without a duplicate drawer link', () => {
  const panel = { id: 'traffic', title: 'Traffic', base: '/plugins/traffic/panel/', detached: true };
  const groups = [{ id: 'air', panels: ['traffic'] }];
  panels.render([panel], 'missing', groups);
  assert.equal(all.some(el => el.tag === 'a' && el.href === '/?display=traffic&listen'), false);
  try {
    location.search = '?display=traffic&listen';
    assert.equal(panels.displayPanel([panel]), panel);
    assert.equal(panels.displayPanel([{ ...panel, detached: null }]), undefined);
  } finally { location.search = ''; }
});
