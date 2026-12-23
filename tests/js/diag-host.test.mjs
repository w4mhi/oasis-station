// DIAG's HOST view: the words, colours and lamps for the machine.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { bootChips, budgetClass, flagWord, ghz, lit, oasisUse, partName, powerWord, shortBoard, tunerText, upWords, usbCount }
  from '../../src/oasis/web/panels/diag/host-model.js';

test('a Pi is named short, another machine by its own name', () => {
  assert.equal(shortBoard('Raspberry Pi 5 Model B Rev 1.1'), 'Pi 5 B 1.1');
  assert.equal(shortBoard('Intel Corporation NUC8i5BEH'), 'Intel Corporation NUC8i5BEH');
  assert.equal(shortBoard(null), null);
  assert.equal(ghz(2400), '2.4');
});

test('lamps: at least one for anything, never past the row', () => {
  assert.deepEqual([lit(0, 1600, 20), lit(10, 1600, 20), lit(1564, 1600, 20), lit(3000, 1600, 20), lit(5, 0, 20)], [0, 1, 20, 20, 0]);
});

test('what the USB devices declare against what the ports give', () => {
  assert.deepEqual([budgetClass(1000, 1200), budgetClass(1564, 1600), budgetClass(1700, 1600), budgetClass(500, null)],
    ['up', 'warn', 'down', 'plain']);
  assert.equal(usbCount({ buses: [{ devices: [{ hub: true }, { hub: false }] }, { devices: [{ hub: false }] }] }), 2);
  assert.equal(usbCount(null), 0);
});

test('the firmware flags: NOW red, SINCE BOOT amber, NO green', () => {
  const flags = { now: { under_voltage: true, throttled: false }, ever: { under_voltage: true, throttled: true },
    now_any: true, ever_any: true };
  assert.deepEqual(flagWord(flags, 'under_voltage'), { cls: 'down', key: 'diag.host.flag.now' });
  assert.deepEqual(flagWord(flags, 'throttled'), { cls: 'warn', key: 'diag.host.flag.boot' });
  assert.equal(flagWord({ now: {}, ever: {} }, 'soft_temp').cls, 'up');
  assert.equal(flagWord(null, 'soft_temp').cls, 'none');
  assert.equal(powerWord({ flags }).cls, 'down');
  assert.equal(powerWord({ flags: { ...flags, now_any: false } }).key, 'diag.host.flag.boot');
  assert.deepEqual(powerWord(null), { cls: 'none', key: null });
});

test("a device is OASIS's by its kind and identity, and says what it feeds", () => {
  const devices = [{ id: 'rtl-sdr-42', kind: 'rtl-sdr', identity: '00000042' }, { id: 'draws', kind: 'draws', identity: null }];
  const services = [{ id: 'aprs', feeder: { device: 'rtl-sdr-42' } }, { id: 'feed', feeder: { device: 'rtl-sdr-42' } }, { id: 'nwr', feeder: null }];
  assert.deepEqual(oasisUse({ kind: 'rtl-sdr', identity: '00000042' }, devices, services), { kind: 'rtl-sdr', services: ['aprs', 'feed'], cls: 'up' });
  assert.deepEqual(oasisUse({ kind: 'rtl-sdr', identity: '00000099' }, devices, services), { kind: 'rtl-sdr', services: [], cls: 'none' });
  assert.equal(oasisUse({ kind: 'draws' }, devices, services).kind, 'draws');
  assert.equal(oasisUse({ kind: null }, devices, services), null);
});

test("config.txt's lines as chips, the fan curve as one", () => {
  const boot = { overlays: ['draws'], params: ['spi=on', 'fan_temp0=35000', 'fan_temp0_hyst=5000'] };
  assert.deepEqual(bootChips(boot), [{ text: 'draws' }, { text: 'spi=on' }, { key: 'diag.host.fan_curve', n: 2 }]);
  assert.deepEqual(bootChips(null), []);
});

test('uptime and partition names', () => {
  assert.deepEqual(upWords(73380), { key: 'diag.host.up.hours', vars: { h: 20, m: 23 } });
  assert.deepEqual(upWords(491412), { key: 'diag.host.up.days', vars: { d: 5, h: 16 } });
  assert.equal(upWords(null), null);
  assert.equal(partName('nvme0n1', 'nvme0n1p2'), 'p2');
  assert.equal(partName('sda', 'sdb1'), 'sdb1');
});

test("an RTL-SDR's tuner chip as BENCH read it, and nothing when it was never read", () => {
  const tk = (key, vars = {}) => `${key}${Object.keys(vars).length ? JSON.stringify(vars) : ''}`;
  const devices = [{ kind: 'rtl-sdr', identity: 'V40002', tuner: 'Rafael Micro R820T' }, { kind: 'rtl-sdr', identity: 'V30001', tuner: null }];
  assert.equal(tunerText({ kind: 'rtl-sdr', identity: 'V40002' }, devices, tk), 'diag.host.tuner{"tuner":"Rafael Micro R820T"}');
  assert.equal(tunerText({ kind: 'rtl-sdr', identity: 'V30001' }, devices, tk), '');
  assert.equal(tunerText({ kind: 'rtl-sdr', identity: 'X' }, devices, tk), '');
  assert.equal(tunerText({ kind: 'draws' }, devices, tk), '');
});
