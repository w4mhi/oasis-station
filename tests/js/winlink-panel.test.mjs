// WINLINK takes only Pat's own messages, as text, and shows the log's lines.
import test from 'node:test';
import assert from 'node:assert';

const { accepts, logLines, MAX_LINES, pathKey, radioOf } = await import('../../src/oasis/plugins/winlink/web/panel/model.js');
const PAT = 'http://192.0.2.46:8082';

test('only Pat\'s origin, and only the two shapes, are taken', () => {
  const log = { type: 'oasis-winlink-console', text: '*** Connecting' };
  assert.deepEqual(accepts({ origin: PAT, data: log }, PAT), log);
  assert.equal(accepts({ origin: 'http://192.0.2.46:8083', data: log }, PAT), null);
  assert.equal(accepts({ origin: 'http://evil:8082', data: log }, PAT), null);
  assert.equal(accepts({ origin: PAT, data: { type: 'oasis-winlink-console', text: 5 } }, PAT), null);
  assert.equal(accepts({ origin: PAT, data: { type: 'other', text: 'x' } }, PAT), null);
  assert.equal(accepts({ origin: PAT, data: '<b>x</b>' }, PAT), null);
  const mail = { type: 'oasis-winlink-mailbox', total: 3, unread: 1 };
  assert.deepEqual(accepts({ origin: PAT, data: mail }, PAT), mail);
  assert.equal(accepts({ origin: PAT, data: { ...mail, unread: -1 } }, PAT), null);
  assert.equal(accepts({ origin: PAT, data: { ...mail, total: '3' } }, PAT), null);
});

test('the log drops blank lead and tail and keeps the last lines', () => {
  assert.deepEqual(logLines('\n\n a\nb\n\n'), [' a', 'b']);
  assert.deepEqual(logLines(''), []);
  const many = Array.from({ length: MAX_LINES + 5 }, (_, i) => `l${i}`).join('\n');
  const got = logLines(many);
  assert.equal(got.length, MAX_LINES);
  assert.equal(got[0], 'l5');
});

test("Pat's flashes and status: text only, from Pat's origin, the last five newest first", async () => {
  const { accepts: ok, flashes } = await import('../../src/oasis/plugins/winlink/web/panel/model.js');
  const PAT = 'http://pi:8082';
  assert.deepEqual(ok({ origin: PAT, data: { type: 'oasis-winlink-flash', text: 'No new messages.' } }, PAT),
    { type: 'oasis-winlink-flash', text: 'No new messages.' });
  assert.equal(ok({ origin: PAT, data: { type: 'oasis-winlink-flash', text: 5 } }, PAT), null);
  assert.equal(ok({ origin: PAT, data: { type: 'oasis-winlink-flash', text: 'x'.repeat(501) } }, PAT), null);
  assert.equal(ok({ origin: 'http://elsewhere', data: { type: 'oasis-winlink-state', text: 'Ready' } }, PAT), null);
  let list = [];
  for (let i = 1; i <= 7; i += 1) list = flashes(list, `m${i}`, i);
  assert.deepEqual(list.map((f) => f.text), ['m7', 'm6', 'm5', 'm4', 'm3']);
});

test('the path names the radio port Winlink is on, telnet beside it while there is internet', () => {
  const radio = { id: 'winlink', chain: { ax25_port: 'cat0' } };
  assert.deepEqual(pathKey(radio, true), ['winlink.path.radio', 'cat0']);           // the mode is the radio's, internet or not
  assert.deepEqual(pathKey(radio, false), ['winlink.path.radio', 'cat0']);
  assert.deepEqual(pathKey({ id: 'winlink', chain: null }, null), ['winlink.path.telnet', null]);   // unknown is never "no internet"
  assert.deepEqual(pathKey({ id: 'winlink', chain: null }, true), ['winlink.path.telnet', null]);
  assert.deepEqual(pathKey(null, false), ['winlink.path.none', null]);
});

test('the GATEWAY cell: hidden unless the gateway listens on the radio, amber in a session', async () => {
  const { gatewayView } = await import('../../src/oasis/plugins/winlink/web/panel/gateway.js');
  assert.equal(gatewayView(null), null);
  assert.equal(gatewayView({ listening: false, busy: false, rest_hz: 1 }), null);
  assert.deepEqual(gatewayView({ listening: true, busy: false, rest_hz: 1 })[2], 'up');
  assert.deepEqual(gatewayView({ listening: true, busy: true, rest_hz: 1 })[2], 'warn');
});

test('the path names the radio Winlink is on, as STATION does', () => {
  const service = { chain: { ax25_port: 'cat1' }, feeder: { device: 'digirig-1', port: 'audio' } };
  const name = (rows, f) => `${rows.find((r) => r.id === f.device).name} ${f.port}`;
  assert.equal(radioOf(service, [{ id: 'digirig-1', name: 'Icom IC-7000 · Digirig' }], name), 'Icom IC-7000 · Digirig audio');
  assert.equal(radioOf({ chain: null }, [], name), null);                 // telnet only: no radio
});

test('a new session is a message the panel takes, from the Pat page only', () => {
  const o = 'http://station:8083';
  assert.deepEqual(accepts({ origin: o, data: { type: 'oasis-winlink-session' } }, o), { type: 'oasis-winlink-session' });
  assert.equal(accepts({ origin: 'http://elsewhere', data: { type: 'oasis-winlink-session' } }, o), null);
});
