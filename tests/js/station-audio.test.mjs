// The station's one audio player (plugins/radio/web/station-audio.js): what needs no AudioContext.
import test from 'node:test';
import assert from 'node:assert/strict';
import '../../src/oasis/plugins/radio/web/station-audio.js';

const A = globalThis.OasisStationAudio;

test('the jitter buffer follows where the stream comes from: little on the station itself, more over the LAN', () => {
  const page = 'http://localhost:8083/';
  assert.equal(A.leadFor('http://localhost:8090/audio', page), 0.15);
  assert.equal(A.leadFor('http://127.0.0.1:8094/audio', page), 0.15);
  assert.equal(A.leadFor('http://[::1]:8090/audio', page), 0.15);
  assert.equal(A.leadFor('/api/x/audio', page), 0.15);                       // relative: the page's own host
  assert.equal(A.leadFor('http://192.0.2.46:8090/audio', 'http://192.0.2.46:8083/'), 0.4);
  assert.equal(A.leadFor('http://station.local:8090/audio', 'http://station.local:8083/'), 0.4);
  assert.equal(A.leadFor('/audio', undefined), 0.4);                          // unknown: the LAN's
});

test('a chunk is cut on a sample boundary', () => {
  assert.equal(A.usableBytes(2622), 2622);
  assert.equal(A.usableBytes(15), 14);
});
