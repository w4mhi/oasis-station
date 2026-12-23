// Station access in the browser (web/js/access-model.js): a write refused for the PIN
// asks for it and goes once more; anything else passes untouched.
import test from 'node:test';
import assert from 'node:assert/strict';

const A = await import('../../src/oasis/web/js/access-model.js');
const L = A;

const reply = (status, body) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const PIN = { ok: false, code: 'access.needs_pin', error: 'This needs the station PIN.' };

function station(answers) {
  const calls = [];
  const win = { fetch: async (url, init) => { calls.push(url); return answers.shift(); } };
  return { win, calls };
}

test('a refusal for the PIN asks, then the same request goes again', async () => {
  const { win, calls } = station([reply(401, PIN), reply(200, { ok: true })]);
  let asked = 0;
  A.wrapFetch(win, async () => { asked += 1; return true; });
  const r = await win.fetch('/api/wifi/forget', { method: 'POST' });
  assert.equal(r.status, 200);
  assert.deepEqual(calls, ['/api/wifi/forget', '/api/wifi/forget']);
  assert.equal(asked, 1);
});

test('cancelled: the refusal comes back as it was, sent once', async () => {
  const { win, calls } = station([reply(401, PIN)]);
  A.wrapFetch(win, async () => false);
  assert.equal((await win.fetch('/api/station', {})).status, 401);
  assert.equal(calls.length, 1);
});

test('a refusal for an approved device asks for one, by its code', async () => {
  const { win, calls } = station([reply(403, { ok: false, code: 'access.needs_device' }), reply(200, { ok: true })]);
  const asked = [];
  A.wrapFetch(win, async (code) => { asked.push(code); return true; });
  assert.equal((await win.fetch('/api/winlink/call', {})).status, 200);
  assert.deepEqual(asked, ['access.needs_device']);
  assert.equal(calls.length, 2);
});

test('other refusals and the access routes themselves are never retried', async () => {
  const { win, calls } = station([reply(401, { code: 'other' }), reply(403, { code: 'access.needs_pin' }), reply(401, PIN)]);
  A.wrapFetch(win, async () => { throw new Error('never asked'); });
  assert.equal((await win.fetch('/api/x')).status, 401);
  assert.equal((await win.fetch('/api/y')).status, 403);                  // a code at the wrong status
  assert.equal((await win.fetch('/api/access/unlock')).status, 401);
  assert.equal(calls.length, 3);
});

test('installed once', async () => {
  const { win } = station([]);
  A.wrapFetch(win, async () => true);
  const first = win.fetch;
  A.wrapFetch(win, async () => true);
  assert.equal(win.fetch, first);
});

test("Setup is closed without the PIN's session, or with no PIN away from the station", () => {
  assert.equal(L.closed({ pin_set: true, master: false, here: true }), true);    // the kiosk asks too
  assert.equal(L.closed({ pin_set: true, master: true, here: false }), false);
  assert.equal(L.closed({ pin_set: false, master: false, here: true }), false);
  assert.equal(L.closed({ pin_set: false, master: false, here: false }), true);
  assert.equal(L.closed(null), false);                                          // no answer: the server still refuses
});

// THIS DEVICE (js/access-cell.js, 2026-10-24): one cell on every page with protected actions.
test('the cell asks for the device first, then offers the PIN, then nothing', () => {
  const guest = { pin_set: true, master: false, here: false, device: null, request: null };
  assert.equal(A.offer(guest, ['approved', 'master']), 'ask');
  assert.equal(A.offer({ ...guest, request: { state: 'pending', code: '1234' } }, ['approved']), 'waiting');
  assert.equal(A.offer({ ...guest, request: { state: 'refused' } }, ['approved']), 'ask');
  const approved = { ...guest, device: { name: 'Tablet 2' } };
  assert.equal(A.offer(approved, ['approved']), null);
  assert.equal(A.offer(approved, ['approved', 'master']), 'unlock');
  assert.equal(A.offer({ ...approved, master: true }, ['approved', 'master']), 'lock');
  assert.equal(A.offer({ ...guest, here: true }, ['approved', 'master']), 'unlock');   // the station's own screen
  assert.equal(A.offer({ ...approved, pin_set: false }, ['approved', 'master']), null); // no PIN: nothing to type
  assert.equal(A.offer(null, ['approved']), null);
});
