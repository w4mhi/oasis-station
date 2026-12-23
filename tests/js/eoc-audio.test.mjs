import test from 'node:test';
import assert from 'node:assert/strict';
import { setImmediate as tick } from 'node:timers/promises';
import { channelPanel } from '../../src/oasis/plugins/eoc/web/channels.js';

function node(tag, css, text) {
  return {
    tag, children: [], textContent: text,
    append(...children) {
      this.children.push(...children);
      for (const child of children) child.parent = this;
    },
    remove() { this.parent.children.splice(this.parent.children.indexOf(this), 1); },
    setAttribute(key, value) { this[key] = value; },
  };
}

test('one monitor, independent playback, partial PCM, removal, visibility and fresh LISTEN', async () => {
  const monitors = [], contexts = [], streams = [];
  globalThis.window = new EventTarget();
  globalThis.document = new EventTarget();
  globalThis.location = { protocol: 'http:', hostname: 'localhost' };
  globalThis.AudioContext = class {
    constructor() { contexts.push(this); this.currentTime = 0; }
    resume() {}
    close() { this.closed = true; }
    createGain() { return { gain: this.gain = {}, connect() {} }; }
    createBuffer(_, size, rate) {
      const data = this.samples = new Float32Array(size);
      return { duration: size / rate, getChannelData: () => data };
    }
    createBufferSource() { return { start() {}, connect() {} }; }
  };
  globalThis.fetch = async (url, { signal }) => {
    if (url === '/api/receiver/status') return Response.json({ running: true, stream_port: 8090 });
    const entries = url.includes('/monitor?') ? monitors : streams;
    return new Response(new ReadableStream({ start(controller) {
      entries.push({ controller, signal, url });
      signal.addEventListener('abort', () => controller.error(new Error()));
    } }), { headers: { 'X-Audio-Rate': '48000' } });
  };
  const root = node('div');
  const panel = channelPanel(root, node, key => key, () => {});
  const a = { hz: 100000000, label: 'A', mode: 'NFM' };
  const b = { hz: 100250000, label: 'B', mode: 'WFM' };
  async function frame(channels) {
    const key = a.hz + a.mode;
    const data = { channels, time: 3601, sql_db: 4, seconds: [[3600, { [key]: 10 }]], levels: { [key]: 6 } };
    monitors.at(-1).controller.enqueue(new TextEncoder().encode(JSON.stringify(data) + '\n'));
    await tick();
  }
  try {
    panel.position('net');
    panel.receiver(false);
    await tick();
    assert.equal(monitors.length, 0);
    panel.receiver(true);
    panel.receiver(true);
    await tick();
    assert.equal(monitors.length, 1);
    await frame([a, b]);
    assert.equal(contexts.length, 0);
    const [first, second] = root.children;
    assert.match(first.children[3].textContent, /01:00:00/);
    first.children[1].onclick();
    second.children[1].onclick();
    await tick();
    await frame([a, b, { ...a, mode: 'WFM' }]);
    const third = root.children[2];
    assert.match(third.children[3].textContent, /—/);
    third.children[1].onclick();
    assert.equal(third.children[4].textContent, 'eoc.audio.limit');
    assert.equal(streams.length, 2);
    assert.match(streams[1].url, /hz=100250000&mode=WFM/);
    streams[0].controller.enqueue(Uint8Array.of(0));
    streams[0].controller.enqueue(Uint8Array.of(128, 0, 64));
    await tick();
    assert.deepEqual([...contexts[0].samples], [-1, 0.5]);
    const [, mute, slider] = first.children[2].children;
    panel.position('msg');
    panel.position('net');
    assert.equal(monitors.length, 1);
    assert.ok(!contexts[0].closed && !contexts[1].closed);
    slider.value = '35';
    slider.oninput();
    assert.equal(contexts[0].gain.value, 0.35);
    mute.onclick();
    assert.equal(contexts[0].gain.value, 0);
    assert.equal(contexts[1].gain.value, 0.5);
    await frame([a, b]);
    assert.equal(root.children[0], first);
    second.children[1].onclick();
    assert.ok(streams[1].signal.aborted && contexts[1].closed);
    assert.ok(!contexts[0].closed);
    second.children[1].onclick();
    await frame([b]);
    assert.ok(contexts[0].closed && !contexts[2].closed);
    streams[2].controller.close();
    await tick();
    await frame([b]);
    assert.ok(contexts[2].closed);
    assert.equal(streams.length, 3);
    second.children[1].onclick();
    await tick();
    panel.position('wall');
    assert.ok(monitors[0].signal.aborted && contexts[3].closed);
    assert.equal(monitors.length, 1);
    panel.position('mon');
    await tick();
    assert.equal(monitors.length, 2);
    assert.equal(streams.length, 4);
    await frame([a]);
    let resume;
    AudioContext.prototype.resume = () => new Promise(resolve => { resume = resolve; });
    root.children[0].children[1].onclick();
    document.hidden = true;
    document.dispatchEvent(new Event('visibilitychange'));
    assert.ok(monitors[1].signal.aborted);
    resume();
    await tick();
    assert.ok(contexts[4].closed);
    assert.equal(streams.length, 4);
  } finally {
    window.dispatchEvent(new Event('pagehide'));
  }
});
