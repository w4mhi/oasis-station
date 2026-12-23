// station-audio.js — the station's ONE audio player: mono s16le PCM streamed
// from an SDR daemon into Web Audio (the radio plugin's: RADIO and WEATHER's
// listening both play through it; load it once, window.OasisStationAudio).
// The rate comes from the stream's X-Audio-Rate header, never a constant.
// One owner at a time: play() stops whatever was playing first.
// Sound needs a gesture: resume() on an unclicked page pends forever, silently,
// so every caller must invoke play() from a click.
(function (root) {
  'use strict';

  var cur = { owner: null, abort: null, ctx: null, gain: null, analyser: null,
              rate: 48000, playAt: 0, vol: 100, gainMul: 1,
              audible: false, onAudible: null, band: null, filters: [] };

  // ── THE AUDIO BAND ─────────────────────────────────────────────────────────
  // Low cut = high-pass (hum, rumble, CTCSS tones up to 254.1 Hz); high cut =
  // low-pass (FM hiss above ~3 kHz). Rolloffs, not shelves: they remove.
  // Q 0.707 (Butterworth): flat passband, no resonant hump at the corner.
  var BAND_Q = 0.707;

  // Monitor only (this page's graph, not the recording or transcript) and
  // scoped to one owner: play() clears it on every handover.
  function rewire() {
    if (!cur.ctx || !cur.gain) return;
    try { cur.gain.disconnect(); } catch (e) { /* nothing attached yet */ }
    cur.filters.forEach(function (f) {
      try { f.disconnect(); } catch (e) { /* already loose */ }
    });
    cur.filters = [];
    var tail = cur.gain;
    var b = cur.band;
    if (b && typeof cur.ctx.createBiquadFilter === 'function') {
      [['highpass', b.lo], ['lowpass', b.hi]].forEach(function (pair) {
        if (!(pair[1] > 0)) return;
        try {
          var f = cur.ctx.createBiquadFilter();
          f.type = pair[0];
          f.frequency.value = pair[1];
          f.Q.value = BAND_Q;
          tail.connect(f);
          tail = f;
          cur.filters.push(f);
        } catch (e) { /* one bad filter must not break the chain */ }
      });
    }
    // The sound wins: whatever the chain is, its last node reaches the speaker.
    tail.connect(cur.analyser || cur.ctx.destination);
  }

  /** Set the monitor band. lo/hi in Hz; 0 or null disables that end.
   *  Returns false if `who` does not own the speaker. */
  function setBand(lo, hi, who) {
    if (!cur.ctx || (who && cur.owner !== who)) { return false; }
    var ny = cur.ctx.sampleRate / 2;
    var l = (isFinite(lo) && lo > 0 && lo < ny) ? lo : 0;
    var h = (isFinite(hi) && hi > 0 && hi < ny) ? hi : 0;
    cur.band = (l || h) ? { lo: l, hi: h } : null;
    rewire();
    return true;
  }

  function band() { return cur.band ? { lo: cur.band.lo, hi: cur.band.hi } : null; }

  // The jitter buffer, by where the stream comes from: the station's own
  // screen (loopback) needs little; a healthy Wi-Fi link still stalls for a
  // third of a second. A longer stall is heard once; its backlog then leads.
  var LEAD_LOCAL = 0.15, LEAD_LAN = 0.4;
  function leadFor(url, base) {
    var host = '';
    try { host = new URL(url, base).hostname; } catch (e) { /* unknown: the LAN's */ }
    return /^(localhost|127(\.\d+){3}|\[::1\])$/.test(host) ? LEAD_LOCAL : LEAD_LAN;
  }

  // fftSize fixes resolution AND latency. 2048 at 48 kHz = 43 ms of sound, so
  // a syllable shows at its height; the price is 23 Hz bins: the bands under
  // about 100 Hz share one. CTCSS detection would want its own analyser.
  var ANALYSER_FFT = 2048;

  // A chunk is not a sample boundary: s16 is two bytes, so carry the odd byte.
  function usableBytes(len) { return len - (len % 2); }

  // dB to a linear gain multiplier (NWR asks for 8 dB, STREAM_GAIN_DB).
  function gainFromDb(db) { return Math.pow(10, (db || 0) / 20); }

  // Squelch state for free: a closed squelch arrives as zeros (muted, not
  // dropped), so "audible" = any sample non-zero. Works with the panel hidden;
  // callers get it through opts.onAudible, on CHANGE only.
  function anyNonZero(i16) {
    for (var i = 0; i < i16.length; i++) { if (i16[i]) { return true; } }
    return false;
  }

  function owner() { return cur.owner; }

  // Who has the speaker, told to the page whenever it changes ("oasis:audio-owner",
  // {owner}): a source the speaker was taken from is not called back, so this is
  // how it learns (RADIO kept saying it listened after WEATHER took over).
  function announce() {
    try { root.dispatchEvent(new CustomEvent('oasis:audio-owner', { detail: { owner: cur.owner } })); } catch (e) { /* no DOM */ }
  }

  function setVolume(pct) {
    cur.vol = pct;
    if (cur.gain) { cur.gain.gain.value = (pct / 100) * cur.gainMul; }
  }

  function stop() {
    var had = cur.owner;
    release();
    if (had) { announce(); }
  }

  function release() {
    if (cur.abort) { cur.abort.abort(); cur.abort = null; }
    if (cur.ctx) { cur.ctx.suspend(); }
    cur.owner = null;
    // Report "not audible" BEFORE dropping the handle, so no control is left
    // claiming a live signal.
    if (cur.audible && cur.onAudible) { cur.onAudible(false); }
    cur.audible = false;
    cur.onAudible = null;
  }

  function play(url, who, opts) {
    opts = opts || {};
    release();                                // one owner at a time (told once, below)
    var Ctx = root.AudioContext || root.webkitAudioContext;
    if (!Ctx) { return Promise.reject(new Error('no AudioContext')); }
    if (!cur.ctx) {
      cur.ctx = new Ctx();
      cur.gain = cur.ctx.createGain();
      // The analyser sits IN the path, after the gain (gain -> analyser ->
      // destination), so the display matches the speaker, volume included.
      // The FFT runs only when read. Optional: if it cannot be made, gain goes
      // straight to the destination and levels() answers null.
      cur.analyser = null;
      try {
        if (typeof cur.ctx.createAnalyser === 'function') {
          var an = cur.ctx.createAnalyser();
          an.fftSize = ANALYSER_FFT;
          // No smoothing here: the meter that draws it has its own attack and release.
          an.smoothingTimeConstant = 0;
          an.connect(cur.ctx.destination);
          cur.analyser = an;
        }
      } catch (e) { cur.analyser = null; }
      rewire();
    }
    // A new owner starts unfiltered: the band belongs to the source.
    cur.band = null;
    rewire();
    cur.gainMul = gainFromDb(opts.gainDb);
    cur.onAudible = (typeof opts.onAudible === 'function') ? opts.onAudible : null;
    cur.audible = false;
    cur.gain.gain.value = (cur.vol / 100) * cur.gainMul;
    cur.owner = who;
    announce();
    cur.abort = new AbortController();
    cur.ctx.resume();
    return fetch(url, { signal: cur.abort.signal, cache: 'no-store' })
      .then(function (res) {
        if (!res.ok || !res.body) { throw new Error('no audio'); }
        cur.rate = parseInt(res.headers.get('X-Audio-Rate'), 10) || 48000;
        cur.playAt = cur.ctx.currentTime + leadFor(url, root.location && root.location.href);
        var reader = res.body.getReader(), carry = new Uint8Array(0);
        function pump() {
          return reader.read().then(function (r) {
            if (r.done || cur.owner !== who) { return; }
            var all = new Uint8Array(carry.length + r.value.length);
            all.set(carry, 0); all.set(r.value, carry.length);
            var usable = usableBytes(all.length);
            carry = all.slice(usable);
            if (usable) {
              _play(new Int16Array(all.buffer, all.byteOffset, usable / 2));
            }
            return pump();
          });
        }
        return pump();
      })
      .catch(function () { /* stopped, or the stream ended */ })
      .finally(function () {
        // Only the CURRENT owner may report the end; a displaced stream
        // already handed the speaker over.
        if (cur.owner === who) {
          cur.owner = null;
          if (typeof opts.onEnd === 'function') { opts.onEnd(); }
          announce();
        }
      });
  }

  function _play(i16) {
    var ctx = cur.ctx, n = i16.length;
    if (!ctx || !n) { return; }
    var buf = ctx.createBuffer(1, n, cur.rate), f = buf.getChannelData(0), i;
    // One loop: the squelch check rides on the conversion pass.
    var live = false;
    for (i = 0; i < n; i++) { f[i] = i16[i] / 32768; if (i16[i]) { live = true; } }
    if (live !== cur.audible) {
      cur.audible = live;
      if (cur.onAudible) { cur.onAudible(live); }
    }
    var src = ctx.createBufferSource();
    src.buffer = buf;
    src.connect(cur.gain);
    if (cur.playAt < ctx.currentTime) { cur.playAt = ctx.currentTime + 0.05; }
    src.start(cur.playAt);
    cur.playAt += buf.duration;
  }

  // ── The audio spectrum ─────────────────────────────────────────────────────
  // A level display of the DEMODULATED audio (after de-emphasis and volume),
  // not signal strength: #rx-meter's dBFS answers that.

  /** Band EDGES, log-spaced (as hearing is), 20 Hz to 0.92 x Nyquist: the
   *  top bins measure the anti-alias filter's rolloff, not the programme. */
  function bandEdges(n, rate, lowHz, highHz) {
    var top = (rate / 2) * 0.92, lo = lowHz || 20;
    var hi = highHz ? Math.min(highHz, top) : top;      // the band heard, never past what the stream holds
    if (!(hi > lo) || !(n > 0)) { return []; }
    var edges = [], i, k = Math.log(hi / lo) / n;
    for (i = 0; i <= n; i++) { edges.push(lo * Math.exp(k * i)); }
    return edges;
  }

  /** The FFT's bins summed into those bands, as power (a hi-fi analyser's band
   *  reads the energy in it: 2026-10-14, the maintainer found the dB mean dull).
   *  Pure, so a test needs no AudioContext. A band with no bins is null, never a
   *  floor: out of range != silence. */
  function bandLevels(binsDb, rate, fftSize, n, lowHz, highHz) {
    var edges = bandEdges(n, rate, lowHz, highHz), out = [], b;
    if (!edges.length || !binsDb || !binsDb.length) { return out; }
    var hzPerBin = rate / fftSize;
    for (b = 0; b < n; b++) {
      var i0 = Math.ceil(edges[b] / hzPerBin);
      var i1 = Math.floor(edges[b + 1] / hzPerBin);
      if (i1 >= binsDb.length) { i1 = binsDb.length - 1; }
      // A band narrower than a bin reads the bin it falls in, not null.
      if (i1 < i0) {
        var one = Math.round(((edges[b] + edges[b + 1]) / 2) / hzPerBin);
        out.push(one >= 0 && one < binsDb.length ? binsDb[one] : null);
        continue;
      }
      var sum = 0, cnt = 0, i;
      for (i = i0; i <= i1; i++) {
        if (isFinite(binsDb[i])) { sum += Math.pow(10, binsDb[i] / 10); cnt++; }
      }
      out.push(cnt ? 10 * Math.log(sum / cnt) / Math.LN10 : null);
    }
    return out;
  }

  /** The live bands, or null (not zeros) when nothing is playing. */
  function levels(n, lowHz, highHz) {
    if (!cur.analyser || !cur.owner) { return null; }
    var a = cur.analyser;
    var buf = new Float32Array(a.frequencyBinCount);
    a.getFloatFrequencyData(buf);
    return bandLevels(buf, (cur.ctx && cur.ctx.sampleRate) || cur.rate,
                      a.fftSize, n, lowHz, highHz);
  }

  var api = { play: play, stop: stop, owner: owner, setVolume: setVolume,
              usableBytes: usableBytes, gainFromDb: gainFromDb,
              anyNonZero: anyNonZero, leadFor: leadFor,
              levels: levels, bandLevels: bandLevels, bandEdges: bandEdges,
              setBand: setBand, band: band, BAND_Q: BAND_Q,
              // Two rates: the analyser runs at the CONTEXT's rate (~48 kHz),
              // the stream at its mode's (12 kHz on SSB/CW), so above the
              // stream's Nyquist the display is empty by construction.
              analyserRate: function () {
                return (cur.ctx && cur.ctx.sampleRate) || cur.rate;
              },
              streamRate: function () { return cur.rate; },
              ANALYSER_FFT: ANALYSER_FFT };
  root.OasisStationAudio = api;
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; }
})(typeof globalThis !== 'undefined' ? globalThis : this);
