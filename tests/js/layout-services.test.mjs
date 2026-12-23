// How a service's state colours its card and the ASSIGN row (web/layout/service-model.js).
import test from 'node:test';
import assert from 'node:assert';

const { levelOf, assignState, assignRow, changedServices } = await import('../../src/oasis/web/layout/service-model.js');

const svc = (state, extra = {}) => ({ id: 'receiver', installed: true, running: true, state, feeder: { device: 'pluto' }, ...extra });

test('stopped by the operator is no colour; stopped against their wish is red', () => {
  assert.equal(levelOf(svc('stopped', { running: false })), null);
  assert.equal(levelOf(svc('stopped')), 'down');
  assert.equal(levelOf(svc('retrying')), 'down');
  assert.equal(levelOf(svc('active')), 'up');
  assert.equal(levelOf(svc('silent')), 'warn');
  assert.equal(levelOf(svc('paused')), 'warn');
  assert.equal(levelOf(svc('active', { installed: false })), null);
});

test('the ASSIGN card is its worst row, and a choice does not count', () => {
  assert.equal(assignState([svc('active'), svc('stopped', { id: 'nwr', running: false })]), 'up');
  assert.equal(assignState([svc('active'), svc('stopped', { id: 'nwr' })]), 'down');
  assert.equal(assignState([svc('stopped', { running: false })]), null);
  assert.equal(assignState([svc('no_device')]), 'warn');
  const pat = { id: 'winlink', installed: true, running: true, state: 'active', feeder: null };
  assert.equal(assignState([pat]), null);                              // nothing connected
  assert.equal(assignState([pat], new Set(['winlink'])), 'up');        // on the internet: it counts
});

test('a device gone: the device amber, the service amber only while wanted', () => {
  // .46, 2026-10-08: the Pluto unpowered overnight, RX stopped: the card amber, no row saying why.
  const rx = svc('no_device', { running: false });
  assert.deepEqual(assignRow(rx, false), { name: null, device: 'warn' });
  assert.deepEqual(assignRow(svc('no_device'), false), { name: 'warn', device: 'warn' });
  assert.deepEqual(assignRow(svc('active'), true), { name: 'up', device: null });
  assert.deepEqual(assignRow(svc('stopped', { running: false }), true), { name: null, device: null });
  assert.deepEqual(assignRow(svc('active'), null), { name: 'up', device: null });        // unknown is never coloured
  assert.equal(assignState([rx]), 'warn');                                               // the card says it too
});

test('only a service whose own row changed blinks', () => {
  const a = svc('active');
  const n = svc('active', { id: 'nwr' });
  assert.deepEqual(changedServices([], [a, n]), ['receiver', 'nwr']);
  assert.deepEqual(changedServices([a, n], [a, n]), []);
  assert.deepEqual(changedServices([a, n], [a, svc('silent', { id: 'nwr' })]), ['nwr']);
  assert.deepEqual(changedServices(undefined, null), []);
});

test('waiting for the service it needs (CAT) is amber, not a fault', () => {
  assert.equal(levelOf(svc('waiting')), 'warn');
});

test('CAT is one row for every radio: the one with the news first, the rest counted', async () => {
  const { onRow, rowPick } = await import('../../src/oasis/web/layout/service-model.js');
  assert.equal(onRow('cat@*', 'cat@IC-705-1'), true);
  assert.equal(onRow('cat@*', 'cat'), true);
  assert.equal(onRow('cat@*', 'catalogue'), false);
  assert.equal(onRow('adsb', 'adsb'), true);
  // .46, 2026-10-19: both radios connected in STATION and off: the tile amber with no row saying why.
  const ic = svc('no_device', { id: 'cat@IC-705', feeder: { device: 'IC-705' } });
  const dr = svc('active', { id: 'cat@digirig', feeder: { device: 'digirig' } });
  const present = (s) => s.feeder.device !== 'IC-705';
  const pick = rowPick([dr, ic, svc('no_device', { id: 'cat', feeder: null })], present);
  assert.equal(pick.svc.id, 'cat@IC-705');
  assert.equal(pick.gone, true);
  assert.equal(pick.more, 1);
  assert.deepEqual(pick.lv, { name: 'warn', device: 'warn' });
  assert.equal(rowPick([svc('no_device', { id: 'satellites', feeder: null })], present), null);   // nothing connected: no row news
});

test('a serial too long to read gives way to the radio and 4 of it', async () => {
  const { shortId } = await import('../../src/oasis/web/layout/service-model.js');
  const dr = { identity: '3e54e82ac39eec119daf9579a29c855c', names: ['Icom IC-7000'], label: null };
  assert.equal(shortId(dr, 'Digirig'), 'IC-7000 · 3e54');
  assert.equal(shortId({ ...dr, names: ['Kenwood TM-V71A'] }, 'Digirig'), 'TM-V71A · 3e54');
  assert.equal(shortId({ ...dr, names: [] }, 'Digirig'), 'Digirig · 3e54');           // no radio chosen
  assert.equal(shortId({ ...dr, label: 'EOC rig' }, 'Digirig'), 'EOC rig · 3e54');
  assert.equal(shortId({ identity: '000000F2' }, 'RTL-SDR'), '000000F2');              // a dongle's serial stays
  assert.equal(shortId({ identity: 'IC-705 12004094' }, 'IC-705'), 'IC-705 12004094');    // readable already
});
