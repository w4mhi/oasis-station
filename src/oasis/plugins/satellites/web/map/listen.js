// Listening to a pass, the page's side: the daemon's state (oasis-satellites
// :8092, read from the browser like RADIO's :8090: every second while it
// listens, every ten otherwise), its audio through the radio plugin's shared
// player (owner "satellites", one source at a time), and the commands, which
// go through oasis-web. Listening may have started in another browser: the
// audio is this browser's own choice, the daemon's state everyone's.

import * as D from './data.js';

const OWNER = 'satellites';
const VOL_KEY = 'oasis.satellites.volume';
const BUSY_MS = 1000;
const IDLE_MS = 10000;
const GAIN_DB = 6;

async function player() {
  if (!window.OasisStationAudio) {
    await new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = '/plugins/radio/station-audio.js';
      s.onload = resolve;
      s.onerror = () => reject(new Error('station-audio.js'));
      document.head.append(s);
    });
  }
  return window.OasisStationAudio;
}

export function createListen({ onChange }) {
  const st = { available: false, status: null, hearing: false, error: null, lrpt: false,
    volume: (() => { try { const v = Number(window.localStorage.getItem(VOL_KEY)); return Number.isFinite(v) && v > 0 ? v : 70; } catch (_) { return 70; } })() };
  let timer = null;

  function hear(on) {
    if (on === st.hearing) return;
    st.hearing = on;
    player().then((p) => {
      if (!on) { if (p.owner() === OWNER) p.stop(); return; }
      p.setVolume(st.volume);
      p.play(D.listenerAudio(), OWNER, { gainDb: GAIN_DB,
        // The stream ends on a mode change: dial again while still listening.
        onEnd: () => { const was = st.hearing; st.hearing = false; if (was && st.status && st.status.listening) hear(true); else onChange(); } })
        .catch(() => { st.hearing = false; onChange(); });
    }).catch(() => { st.hearing = false; onChange(); });
  }

  async function poll() {
    clearTimeout(timer);
    try {
      st.status = await D.listenerStatus();
      st.available = true;
    } catch (_) {
      st.status = null;
      st.available = false;
    }
    if (!(st.status && st.status.listening) && st.hearing) hear(false);       // it stopped by itself (LOS)
    onChange();
    timer = setTimeout(poll, st.status && st.status.listening ? BUSY_MS : IDLE_MS);
  }

  async function act(fn) {
    st.error = null;
    try { await fn(); } catch (err) { st.error = err.text || err.code || err.message; }
    await poll();
  }

  // The speaker taken by another source (WEATHER, RADIO in this tab): no longer ours.
  document.addEventListener('oasis:audio-owner', () => {
    const p = window.OasisStationAudio;
    if (st.hearing && p && p.owner() !== OWNER) { st.hearing = false; onChange(); }
  });

  poll();
  return {
    state: st,
    /** LISTEN: the daemon follows the downlink; this browser hears it. A click: the player may start. */
    listen: (norad, downlink) => act(async () => { await D.listen(norad, downlink); hear(true); }),
    stop: () => act(async () => { hear(false); await D.stopListening(); }),
    /** Hear (or not) what the daemon is already following. */
    hear: (on) => { hear(on); onChange(); },
    trim: (hz) => act(() => D.trim(hz)),
    record: (on) => act(() => D.record(on)),
    live: (kind, on) => act(() => D.live(kind, on)),
    setVolume: (v) => {
      st.volume = v;
      try { window.localStorage.setItem(VOL_KEY, String(v)); } catch (_) { /* this page only */ }
      if (st.hearing && window.OasisStationAudio) window.OasisStationAudio.setVolume(v);
    },
    refresh: poll,
  };
}
