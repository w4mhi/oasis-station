// INFO BY MAIL's pure half: a row's lamp says where the request is (else its
// age), its button what a press does; CHOOSE's search and categories.
import test from 'node:test';
import assert from 'node:assert';

const M = await import('../../src/oasis/plugins/winlink/web/panel/requests-model.js');
const S = await import('../../src/oasis/web/js/solar-data.js');

const NOW = Date.parse('2026-10-21T01:00:00Z');

test('the lamp is the state while there is one, else the age', () => {
  assert.deepStrictEqual(M.lamp({ state: 'queued' }, NOW), ['winlink.req.lamp.queued', {}, 'warn']);
  assert.deepStrictEqual(M.lamp({ state: 'sent' }, NOW)[0], 'winlink.req.lamp.sent');
  assert.deepStrictEqual(M.lamp({ state: 'reply' }, NOW)[2], 'up');
  assert.deepStrictEqual(M.lamp({ state: 'idle', at: null }, NOW)[0], 'winlink.req.age.never');
  assert.deepStrictEqual(M.lamp({ state: 'idle', at: '2026-10-21T00:15:00Z', fresh: true }, NOW),
    ['winlink.req.age.min', { n: 45 }, 'up']);
  assert.deepStrictEqual(M.lamp({ state: 'idle', at: '2026-10-16T01:00:00Z', fresh: false }, NOW),
    ['winlink.req.age.d', { n: 5 }, 'warn']);
});

test('the button says what a press does', () => {
  assert.strictEqual(M.button({ state: 'idle', apply: 'catalog' }).key, 'winlink.req.btn.get');
  assert.deepStrictEqual(M.button({ state: 'queued' }), { key: 'winlink.req.btn.cancel', role: 'cancel', disabled: false,
    tip: 'winlink.req.tip.cancel' });
  assert.strictEqual(M.button({ state: 'sent' }).disabled, true);
  assert.strictEqual(M.button({ state: 'reply', apply: 'solar' }).tip, 'winlink.req.tip.apply_solar');
  assert.strictEqual(M.button({ state: 'reply', apply: 'nearby' }).tip, 'winlink.req.tip.apply_nearby');
  assert.strictEqual(M.button({ state: 'idle', apply: null }).tip, 'winlink.req.tip.read');
});

test('GET waits for its source, and says how long', () => {
  const row = { state: 'idle', apply: 'solar', next_at: '2026-10-21T03:00:00Z' };
  assert.deepStrictEqual(M.button(row, NOW), { key: 'winlink.req.btn.get', role: 'ok', disabled: true, tip: 'winlink.req.tip.too_soon' });
  assert.deepStrictEqual(M.nextIn(row, NOW), ['winlink.req.next.h', { n: 2 }]);
  assert.deepStrictEqual(M.nextIn({ next_at: '2026-10-21T01:20:00Z' }, NOW), ['winlink.req.next.min', { n: 20 }]);
  assert.strictEqual(M.nextIn({ next_at: null }, NOW), null);
  assert.strictEqual(M.button({ ...row, state: 'reply' }).key, 'winlink.req.btn.apply');
});

test('sizes and the time on the air', () => {
  assert.strictEqual(M.kb(15960), '16');
  assert.strictEqual(M.kb(2856), '2.8');
  assert.strictEqual(M.kb(180703), '176');
  assert.strictEqual(M.minutesOnAir(100), 1);
  assert.strictEqual(M.minutesOnAir(180703), 33);
});

test('CHOOSE searches ID and subject, else shows one category', () => {
  const items = [{ cat: 'SAT_KEPS', id: 'HAM.2KEPS', subject: 'Amateur' }, { cat: 'PROPAGATION', id: 'PROP_WWV', subject: 'WWV flux' }];
  assert.deepStrictEqual(M.shown(items, 'SAT_KEPS', '').map((i) => i.id), ['HAM.2KEPS']);
  assert.deepStrictEqual(M.shown(items, 'SAT_KEPS', 'flux').map((i) => i.id), ['PROP_WWV']);
  assert.deepStrictEqual(M.categories(items), [['PROPAGATION', 1], ['SAT_KEPS', 1]]);
  assert.strictEqual(M.catalogDate('2026/09/28', 'en'), 'Sep 28');
  assert.strictEqual(M.catalogDate('', 'en'), '—');
});

test('a HAMQSL report is kept first, the same bulletin only refreshed', () => {
  const store = { v: {}, getItem(k) { return this.v[k] ?? null; }, setItem(k, x) { this.v[k] = x; } };
  S.saveReport({ updated: 'A' }, store);
  S.saveReport({ updated: 'B' }, store);
  assert.deepStrictEqual(S.saveReport({ updated: 'B', x: 1 }, store).map((r) => r.updated), ['B', 'A']);
});
