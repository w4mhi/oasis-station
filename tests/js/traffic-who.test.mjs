// Who a callsign is, in TRAFFIC's records window (plugins/traffic/web/panel/who.js).
import test from 'node:test';
import assert from 'node:assert/strict';

const { baseCall, parts, who } = await import('../../src/oasis/plugins/traffic/web/panel/who.js');

test('the licence is the callsign without its SSID; an object or a hex is not one', () => {
  assert.equal(baseCall('n0call-9'), 'N0CALL');
  assert.equal(baseCall('N0CALL'), 'N0CALL');
  assert.equal(baseCall('SHELTER'), '');            // an APRS object: no digit
  assert.equal(baseCall('WX STN 1'), '');
  assert.equal(baseCall(''), '');
});

test('the line is the name, then the place, the grid and who said so', () => {
  const found = { found: true, source: 'FCC', result: { callsign: 'N0CALL', name: 'A Operator', city: 'Anytown', state: 'TN', zip: '37000', grid: 'EM66pe' } };
  assert.deepEqual(parts(found), { name: 'A Operator', rest: ['Anytown, TN 37000', 'EM66pe', 'FCC'] });
  assert.deepEqual(parts({ found: true, result: { name: 'A Operator' } }), { name: 'A Operator', rest: [] });
  assert.equal(parts({ found: false, callsign: 'N0CALL' }), null);
  assert.equal(parts(null), null);
});

test('no pack, no database, no answer: nothing, never an error', async () => {
  const asked = [];
  const ok = async (url) => { asked.push(url); return { ok: true, json: async () => ({ found: true, result: { name: 'A Operator' } }) }; };
  assert.deepEqual(await who('N0CALL-7', ok), { name: 'A Operator', rest: [] });
  assert.deepEqual(asked, ['/api/lookup?callsign=N0CALL']);
  assert.equal(await who('N0CALL', async () => ({ ok: false, status: 404, json: async () => ({}) })), null);   // no country pack
  assert.equal(await who('N0CALL', async () => ({ ok: false, status: 503, json: async () => ({}) })), null);   // no database yet
  assert.equal(await who('N0CALL', async () => { throw new Error('offline'); }), null);
  assert.equal(await who('SHELTER', async () => { throw new Error('never asked'); }), null);
});
