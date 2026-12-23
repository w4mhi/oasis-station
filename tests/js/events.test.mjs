// The page's event stream: a subscriber that arrives after the retained values
// went by still gets them (the GPS card read NO DEVICE beside a plugged-in
// receiver on .46 because it subscribed after an await).

import test from 'node:test';
import assert from 'node:assert';

class FakeSource {
  static last = null;
  constructor() { this.listeners = {}; FakeSource.last = this; }
  addEventListener(kind, fn) { (this.listeners[kind] ||= []).push(fn); }
  emit(env) { (this.listeners.message || []).forEach((fn) => fn({ data: JSON.stringify(env) })); }
}
globalThis.EventSource = FakeSource;
globalThis.location = { protocol: 'http:', hostname: 'station' };
const events = await import('../../src/oasis/web/js/events.js');
const tick = () => new Promise((r) => setTimeout(r, 0));

test('a late subscriber gets the latest retained value, and only retained ones', async () => {
  events.subscribe('state', () => {});                         // the stream opens
  const src = FakeSource.last;
  src.emit({ topic: 'hardware.devices', retained: true, data: [{ kind: 'gps-usb', present: false }] });
  src.emit({ topic: 'hardware.devices', retained: true, data: [{ kind: 'gps-usb', present: true }] });
  src.emit({ topic: 'hardware.present', retained: false, data: { device: 'x' } });
  const got = [];
  events.subscribe('hardware', (env) => got.push(env));
  await tick();
  assert.deepStrictEqual(got.map((e) => [e.topic, e.data[0] && e.data[0].present]),
    [['hardware.devices', true]]);
  src.emit({ topic: 'hardware.present', retained: false, data: {} });
  assert.strictEqual(got.length, 2, 'live events still arrive after the replay');
});
