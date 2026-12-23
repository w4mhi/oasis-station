// texts.js against the real Romanian file: Intl picks the plural form, a
// *_text placeholder is another key's text, and a missing key shows the key.
import test from 'node:test';
import assert from 'node:assert';
import { readFileSync } from 'node:fs';

const read = (p) => JSON.parse(readFileSync(new URL(`../../src/oasis/configuration/core/languages/${p}`, import.meta.url)));
const strip = (d) => Object.fromEntries(Object.entries(d).filter(([k]) => !k.startsWith('_')));
const table = { ...strip(read('en.json')), ...strip(read('ro.json')) };

globalThis.document = { documentElement: {} };
globalThis.fetch = async () => ({ json: async () => ({ lang: 'ro', texts: table }) });
const T = await import('../../src/oasis/web/js/texts.js');
await T.load();

test('the page is marked with the station language', () => {
  assert.strictEqual(T.language(), 'ro');
  assert.strictEqual(document.documentElement.lang, 'ro');
});

test('Romanian plurals take one, few and other', () => {
  assert.strictEqual(T.t('syslog.dx.units', { n: 1 }), '1 unitate');
  assert.strictEqual(T.t('syslog.dx.units', { n: 2 }), '2 unități');
  assert.strictEqual(T.t('syslog.dx.units', { n: 19 }), '19 unități');
  assert.strictEqual(T.t('syslog.dx.units', { n: 20 }), '20 de unități');
  assert.strictEqual(T.t('syslog.dx.units', { n: 101 }), '101 unități');
});

test('a _text placeholder is filled with that key\'s text', () => {
  assert.strictEqual(T.t('error.station.empty', { field_text: 'station.field.grid' }), 'Locator: nu poate fi gol.');
});

test('a missing key shows itself, so the gap is visible', () => {
  assert.strictEqual(T.t('no.such.key'), 'no.such.key');
});
