// The BENCH, in the centre in place of the map: the radio listening to a
// downlink and what is decoded from it. Its bar (the radio's state over a
// box, the downlink, TUNED, DOPPLER, TRIM, SIGNAL, REC, AUDIO: LISTEN (this
// browser plays it, as RADIO's) and the volume, then START (the selected
// satellite on the downlink selected in the right column) or STOP, as RADIO's
// service; what went wrong starting it before them); AUDIO (waterfall.js); DECODER, a filter of
// PACKETS | SSTV | LRPT (with the satellites.lrpt option) that follows the downlink until another is
// pressed, and the one card shown (bench-cards.js); RECORDINGS (recordings.js).
// update() every second from the daemon's status (listen.js).

import { t } from '/js/texts.js';
import { createLrpt, createPackets, createSstv } from './bench-cards.js';
import { h, hhmm, mmss } from './format.js';
import { createRecordings } from './recordings.js';
import { createWaterfall } from './waterfall.js';

const TRIM_STEP = { NFM: 500, USB: 100, LSB: 100, CW: 50 };
const DBFS_LO = -110;
const DBFS_HI = -20;
const SIGNAL_LAMPS = 15;
const VOLUME_LAMPS = 10;
const TABS = { packets: 'satellites.bench.dec.packets', sstv: 'satellites.bench.dec.sstv', lrpt: 'satellites.bench.dec.lrpt' };
const HINT = { packets: 'satellites.bench.audio_hint.packets', sstv: 'satellites.bench.audio_hint.sstv', lrpt: 'satellites.bench.audio_hint.lrpt' };
const IQ_RATE = 240000;           // listen_api.IQ_RATE: the .cs8's samples a second

const khz = (hz) => `${hz >= 0 ? '+' : ''}${(hz / 1000).toFixed(2)}`;

function cell(bar, key, cls = '') {
  const c = h('div', `con-cell ${cls}`.trim());
  const v = h('div', 'con-cell-v');
  c.append(h('div', 'con-cell-l', key ? t(key) : ''), v);
  bar.appendChild(c);
  return v;
}

function btn(cls, key, onClick, title = null) {
  const b = h('button', `sbtn ${cls}`, t(key));
  b.type = 'button';
  if (title) b.title = title;
  b.addEventListener('click', onClick);
  return b;
}

export function createBench(el, { listen, place, target }) {
  // ── the bar ──
  const bar = h('div', 'con-bar sb-bar');
  const first = h('div', 'con-cell');
  const state = h('span', 'con-badge con-box');
  first.append(h('div', 'con-cell-l', t('satellites.bench.radio')), h('div', 'con-cell-v', null));
  first.lastChild.appendChild(state);
  bar.appendChild(first);
  const downlink = cell(bar, 'satellites.bench.downlink');
  const tuned = cell(bar, 'satellites.map.listen.tuned');
  const doppler = cell(bar, 'satellites.map.listen.doppler');
  const trimV = cell(bar, 'satellites.map.listen.trim', 'sb-trim');
  const trimN = h('b');
  const step = () => TRIM_STEP[(listen.state.status || {}).mode] || 100;
  const nudge = (sign) => { const s = listen.state.status; if (s && s.listening) listen.trim((s.trim_hz || 0) + sign * step()); };
  const less = h('button', 'sb-mini', '−');
  const more = h('button', 'sb-mini', '+');
  for (const [b, sign] of [[less, -1], [more, 1]]) {
    b.type = 'button';
    b.addEventListener('click', () => nudge(sign));
  }
  trimV.append(less, trimN, more);
  const signal = cell(bar, 'satellites.bench.signal');
  signal.title = t('satellites.map.listen.meter_tip');
  const sig = Array.from({ length: SIGNAL_LAMPS }, () => signal.appendChild(h('i')));
  signal.classList.add('sb-lamps');
  const recV = cell(bar, 'satellites.bench.record');
  const rec = btn('ok', 'satellites.map.listen.rec', () => listen.record(!(listen.state.status || {}).recording), t('satellites.map.listen.rec_tip'));
  recV.appendChild(rec);
  const hereV = cell(bar, 'satellites.bench.audio');
  const hear = btn('ok', 'satellites.bench.listen', () => listen.hear(!listen.state.hearing), t('satellites.bench.listen_tip'));
  const vol = h('span', 'sb-lamps sb-vol');
  vol.title = t('satellites.map.listen.volume');
  const volLamps = Array.from({ length: VOLUME_LAMPS }, (_, i) => {
    const l = vol.appendChild(h('i'));
    l.addEventListener('click', () => { listen.setVolume((i + 1) * 10); paintVolume(); });
    return l;
  });
  hereV.append(hear, vol);
  const stopV = cell(bar, null, 'con-grow sb-stop');
  const stop = btn('cancel', 'satellites.map.listen.stop', () => listen.stop());
  const start = btn('ok', 'satellites.bench.start', () => { const g = target(); if (g && !g.why) listen.listen(g.norad, g.downlink); });
  const err = h('span', 'sb-err');
  stopV.append(err, start, stop);
  const paintVolume = () => volLamps.forEach((l, i) => l.classList.toggle('on', listen.state.volume >= (i + 1) * 10));

  // ── AUDIO ──
  const audioCard = h('div', 'con-card sb-card sb-audio');
  const audioHead = h('div', 'con-card-h sb-card-h');
  const hint = h('span');
  const pass = h('span', 'sb-v');
  audioHead.append(h('b', null, t('satellites.bench.audio')), h('span', null, t('satellites.bench.audio_sub')), h('span', 'sm-sp'), hint,
    h('span', 'sm-sp'), h('span', 'sb-k', t('satellites.bench.pass')), pass);
  const wfBox = h('div');
  audioCard.append(audioHead, wfBox);
  const wf = createWaterfall(wfBox);

  // ── DECODER ──
  const tabsRow = h('div', 'sb-tabs');
  const tabs = h('span', 'seg con-seg');
  const tabBtn = {};
  for (const [k, key] of Object.entries(TABS)) {
    const b = h('button', null, t(key));
    b.type = 'button';
    b.addEventListener('click', () => { picked = k; paintTabs(); });
    tabBtn[k] = b;
    tabs.appendChild(b);
  }
  tabsRow.append(h('span', 'sb-k', t('satellites.bench.decoder')), tabs);
  const packetsEl = h('div');
  const sstvEl = h('div');
  const lrptEl = h('div');
  const onLive = (kind, on) => listen.live(kind, on);
  const packets = createPackets(packetsEl, { onLive });
  const sstv = createSstv(sstvEl, { onLive });
  const lrpt = createLrpt(lrptEl);
  const decoders = h('div', 'sb-decoders');
  decoders.append(tabsRow, packetsEl, sstvEl, lrptEl);

  // ── RECORDINGS ──
  const recsEl = h('div');
  el.classList.add('sb-bench');
  el.append(bar, audioCard, decoders, recsEl);
  const recs = createRecordings(recsEl, { viewerHost: el });

  let picked = null, follows = 'packets', lastDecoders = '', shown = false;
  function tab() { return picked || follows; }
  function paintTabs() {
    // LRPT only with the satellites.lrpt option (SatDump); without it, its tip says so.
    tabBtn.lrpt.disabled = !listen.state.lrpt;
    tabBtn.lrpt.title = listen.state.lrpt ? '' : t('satellites.bench.dec.later');
    if (!listen.state.lrpt && tab() === 'lrpt') { picked = null; follows = 'packets'; }
    for (const [k, b] of Object.entries(tabBtn)) b.setAttribute('aria-pressed', String(k === tab()));
    packetsEl.hidden = tab() !== 'packets';
    sstvEl.hidden = tab() !== 'sstv';
    lrptEl.hidden = tab() !== 'lrpt';
    wf.mark(tab());
    hint.textContent = HINT[tab()] ? t(HINT[tab()]) : '';
  }

  /** Every second, and on a change of the daemon's state. */
  function update() {
    const st = listen.state;
    const s = st.status;
    const on = !!(s && s.listening);
    state.className = `con-badge con-box ${!st.available ? 'down' : on ? 'up' : ''}`;
    state.textContent = t(!st.available ? 'satellites.bench.state.offline' : on ? 'satellites.bench.state.listening' : 'satellites.bench.state.idle');
    state.title = (s && s.radio) || '';           // a CAT radio's name (IC-705, the DigiRig's radio)
    const g = on ? null : target();
    downlink.textContent = on ? `${(s.nominal_hz / 1e6).toFixed(3)} ${s.downlink_mode || s.mode}`
      : g && g.d ? `${g.d.freq_mhz.toFixed(3)} ${g.d.mode || ''}` : '—';
    downlink.classList.toggle('sb-dim', !on);
    tuned.textContent = on ? (s.tuned_hz / 1e6).toFixed(5) : '—';
    tuned.classList.toggle('sb-up', on);
    doppler.textContent = on ? t('satellites.map.khz', { n: khz(s.doppler_hz) }) : '—';
    trimN.textContent = s ? khz(s.trim_hz || 0) : '—';
    less.disabled = more.disabled = !on;
    less.title = more.title = t('satellites.map.listen.trim_tip', { hz: step() });
    // A CAT radio's S-meter comes as 0..1 (catradio.py); an SDR's channel in dBFS.
    const f = !on ? 0 : s.signal != null ? s.signal : s.channel_dbfs == null ? 0
      : (Math.min(DBFS_HI, Math.max(DBFS_LO, s.channel_dbfs)) - DBFS_LO) / (DBFS_HI - DBFS_LO);
    sig.forEach((l, i) => l.classList.toggle('on', on && f >= (i + 1) / SIGNAL_LAMPS));
    rec.disabled = !on;
    rec.setAttribute('aria-pressed', String(!!(s && s.recording)));
    rec.textContent = s && s.recording ? t('satellites.map.listen.rec_n', { t: mmss(s.recording.seconds) }) : t('satellites.map.listen.rec');
    hear.disabled = !on;
    hear.setAttribute('aria-pressed', String(st.hearing));
    paintVolume();
    stop.hidden = !on;
    start.hidden = on;
    start.disabled = !g || !!g.why;
    err.textContent = err.title = st.error || '';
    start.title = t(g && g.why ? g.why : g ? 'satellites.map.listen.listen_tip' : 'satellites.bench.pick');
    pass.textContent = on && s.aos ? `${hhmm(s.aos)} → ${hhmm(s.los)}` : '—';
    const decs = (s && s.decoders) || [];
    if (decs.join() !== lastDecoders) {          // a new downlink: the filter follows it again
      lastDecoders = decs.join();
      picked = null;
      if (decs.length) follows = decs[0];
      paintTabs();
    }
    const ctx = { listening: on, decoders: decs, live: (s && s.live) || [], decode: s && s.decode, sstv: s && s.sstv,
      home: place().home, metric: place().metric, recording: s && s.recording, rate: IQ_RATE };
    packets.update(ctx);
    sstv.update(ctx);
    lrpt.update(ctx);
    recs.recordingNow(s && s.recording ? s.recording.file : null);
    wf.run(shown && on);
  }

  /** The bench shown or not: only then are its streams read. */
  function show(on) {
    shown = on;
    paintTabs();                                 // the LRPT tab follows the option
    if (on) recs.load();
    update();
  }

  paintTabs();
  return { update, show };
}
