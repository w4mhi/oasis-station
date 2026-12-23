import test from 'node:test';
import assert from 'node:assert';

import { find, menuHtml, subHtml } from '../../src/oasis/web/js/page-nav.js';

const NAV = [
  { key: 'library', label: 'Library', items: [
    { href: '/static/handbook/index.html', label: 'OASIS Handbook' },
    { href: '/files/?root=manuals', label: 'Radio Manuals' },
  ] },
  { key: 'tools', label: 'Tools', items: [
    { href: '/files/', label: 'File Browser' },
    { href: '/static/tools/grid-calc.html', label: 'Grid / Bearing', meta: 'distance <b>' },
  ] },
];

test('a page finds its own section', () => {
  assert.strictEqual(find(NAV, '/static/tools/grid-calc.html').section.key, 'tools');
});

test('index.html and its folder are the same page', () => {
  assert.strictEqual(find(NAV, '/static/handbook/').item.label, 'OASIS Handbook');
});

test('one page, two entries, told apart by root', () => {
  assert.strictEqual(find(NAV, '/files/').item.label, 'File Browser');
  assert.strictEqual(find(NAV, '/files/?root=manuals').item.label, 'Radio Manuals');
  assert.strictEqual(find(NAV, '/files/?root=manuals&path=Yaesu').item.label, 'Radio Manuals');
});

test('a browsed root is not the bare file browser', () => {
  assert.strictEqual(find(NAV, '/files/?root=chirp'), null);
});

test('the current page is marked exactly once', () => {
  const html = menuHtml(NAV, '/files/?root=manuals&path=x');
  assert.strictEqual((html.match(/aria-current="page"/g) || []).length, 1);
  assert.match(html, /aria-current="page">Radio Manuals/);
});

test('an unknown page gets no menu', () => {
  assert.strictEqual(menuHtml(NAV, '/nowhere.html'), '');
});

test("the subtitle is the page's menu line, escaped; none without one", () => {
  assert.strictEqual(subHtml(NAV, '/static/tools/grid-calc.html'), '<span class="ph-sub">distance &lt;b&gt;</span>');
  assert.strictEqual(subHtml(NAV, '/files/'), '');
  assert.strictEqual(subHtml(NAV, '/nowhere.html'), '');
});
