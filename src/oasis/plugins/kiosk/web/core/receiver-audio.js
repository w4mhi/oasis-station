// The receiver heard on the kiosk (MONITOR's card and its view, one state): its audio through
// the station's one player, as MONITOR's LISTEN (so WEATHER's channel or RADIO stops it and it
// stops them), the audio band by mode, the volume MONITOR keeps in this browser.

const OWNER = 'kiosk-monitor';
const VOL_KEY = 'oasis_console_volume';  // MONITOR's
const band = (mode) => (mode === 'WFM' ? [30, 15000] : mode === 'CW' ? [200, 1500] : [100, 3000]);   // MONITOR's heardBand
const player = () => window.OasisStationAudio;
const watchers = new Set();
let listening = false;
let port = null;

const changed = () => watchers.forEach((fn) => fn());

/** fn() when listening or the volume changes. */
export const watch = (fn) => watchers.add(fn);
export const isListening = () => listening;

// Another source took the speaker: no longer heard here.
window.addEventListener('oasis:audio-owner', (ev) => {
  if (listening && (ev.detail || {}).owner !== OWNER) { listening = false; changed(); }
});

/** The volume, 0-100 (70 the first time). */
export function volume() {
  try {
    const raw = localStorage.getItem(VOL_KEY);
    const v = Number(raw);
    return raw != null && Number.isFinite(v) ? v : 70;
  } catch (_) {
    return 70;
  }
}

/** A new volume: kept, heard at once while this plays. */
export function setVolume(v) {
  try { localStorage.setItem(VOL_KEY, String(v)); } catch (_) { /* this page only */ }
  if (listening && player()?.owner() === OWNER) player().setVolume(v);
  changed();
}

/** The mode changed: its audio band. */
export function setMode(mode) { if (listening && player()) player().setBand(...band(mode), OWNER); }

export function stop() {
  if (player()?.owner() === OWNER) player().stop();
  if (listening) { listening = false; changed(); }
}

/** LISTEN: heard here, or a second tap no longer. */
export async function toggle(mode) {
  if (listening) { stop(); return; }
  try {
    if (!player()) {
      await new Promise((resolve, reject) => {
        document.head.append(Object.assign(document.createElement('script'), { src: '/plugins/radio/station-audio.js', onload: resolve, onerror: reject }));
      });
    }
    if (!port) port = (await (await fetch('/api/receiver/status', { cache: 'no-store' })).json()).stream_port || 8090;
  } catch (_) { return; }                                          // no player, no receiver
  const p = player();
  p.setVolume(volume());
  p.play(`${location.protocol}//${location.hostname}:${port}/audio`, OWNER, { gainDb: 0,
    onEnd: () => { if (listening) { listening = false; changed(); } } });
  p.setBand(...band(mode), OWNER);
  listening = true;
  changed();
}
