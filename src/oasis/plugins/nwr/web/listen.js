// Listening to a weather channel (WEATHER's bars, the kiosk): oasis-nwr's audio on
// :8089, through the station's one player (the radio plugin's station-audio.js),
// with old oasis's +8 dB for NWR. One source at a time: starting this stops RADIO,
// and RADIO starting stops this (listening() then answers null).

export const PORT = 8089;
export const GAIN_DB = 8;
const OWNER = 'nwr';
const VOL_KEY = 'oasis.nwr.volume';  // this browser's, as RADIO keeps its own
let heard = null;                    // the channel this page asked for
let audible = false;                 // the squelch open (the player says when it changes)
const watchers = new Set();
const onChange = () => watchers.forEach((fn) => fn());

/** fn() when what is heard or its squelch changes (the panel, the kiosk's button). */
export function watch(fn) { watchers.add(fn); }

// Another source took the speaker (RADIO): this channel is no longer heard.
if (typeof window !== 'undefined') {
  window.addEventListener('oasis:audio-owner', (ev) => {
    if (heard != null && (ev.detail || {}).owner !== OWNER) {
      heard = null;
      audible = false;
      onChange();
    }
  });
}

/** Whether the heard channel comes through (false: its squelch is shut, silence). */
export const open = () => listening() != null && audible;

/** The listening volume, 0-100 (70 the first time). */
export function volume() {
  try {
    const v = parseInt(window.localStorage.getItem(VOL_KEY), 10);
    return Number.isFinite(v) && v >= 0 && v <= 100 ? v : 70;
  } catch (_) {
    return 70;
  }
}

/** A new volume: kept, and heard at once while this plays. */
export function setVolume(v) {
  try { window.localStorage.setItem(VOL_KEY, String(v)); } catch (_) { /* this page only */ }
  if (listening() != null) window.OasisStationAudio.setVolume(v);
}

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

export const url = (hz) => `${location.protocol}//${location.hostname}:${PORT}/audio?hz=${hz}`;

/** The channel being heard now, or null (stopped, or the speaker went to another source). */
export function listening() {
  const p = window.OasisStationAudio;
  return p && heard != null && p.owner() === OWNER ? heard : null;
}

/** A tap on a channel: hear it, or stop if it is the one heard. Resolves to what is heard. */
export async function toggle(hz) {
  const p = await player();
  if (listening() === hz) {
    heard = null;
    p.stop();
    onChange();
    return null;
  }
  heard = hz;
  p.setVolume(volume());               // the speaker's volume is the last source's: this one's own
  audible = false;
  p.play(url(hz), OWNER, { gainDb: GAIN_DB, onAudible: (a) => { audible = a; onChange(); } })
    .catch(() => { if (heard === hz) heard = null; onChange(); });
  onChange();
  return hz;
}
