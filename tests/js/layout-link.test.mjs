// A card on a link (Winlink over telnet): ACTIVE on INTERNET, or NO DEVICE without it.
import test from 'node:test';
import assert from 'node:assert';

const { linkView, followLinks } = await import('../../src/oasis/web/layout/link.js');
const card = { id: 'wlrf', service: 'winlink', link: 'winlink.link' };
const pat = { installed: true, state: 'active', feeder: null };

test('no radio: INTERNET when the internet is up or not known, NO DEVICE when it is down', () => {
  assert.deepEqual(linkView(card, pat, { internet: true }), { sub: 'layout.service.internet' });
  assert.deepEqual(linkView(card, pat, { internet: null }), { sub: 'layout.service.internet' });   // unknown is never "none"
  assert.deepEqual(linkView(card, pat, { internet: false }), { state: 'absent', word: 'state.no_device', sub: '—' });
  assert.equal(linkView(card, { ...pat, state: 'stopped' }, { internet: true }), null);           // its own state
});

test('a radio connected, a card with no link, or nothing installed: the service as it is', () => {
  assert.equal(linkView(card, { ...pat, feeder: { device: 'x' } }, { internet: false }), null);
  assert.equal(linkView({ id: 'nwr', service: 'nwr' }, pat, { internet: false }), null);
  assert.equal(linkView(card, { ...pat, installed: false }, { internet: false }), null);
});

test('each link topic is followed once, and a message repaints', () => {
  const subs = {};
  let painted = 0;
  followLinks([card, { id: 'nwr' }], () => { painted += 1; }, (topic, fn) => { subs[topic] = fn; });
  assert.deepEqual(Object.keys(subs), ['winlink.link']);
  subs['winlink.link']({ data: { internet: false } });
  assert.equal(painted, 1);
  assert.equal(linkView(card, pat).state, 'absent');
});
