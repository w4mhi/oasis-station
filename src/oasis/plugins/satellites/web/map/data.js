// What the satellites page reads, and when. Orbits are computed by the
// station's predictor (oasis-satpredict, :8091, this host), not heard, so
// nothing comes on a bus: passes and the roster every 10 minutes, positions
// for the next 3 minutes and again before they run out, a satellite's track
// and its pass on the sky when it is chosen. Settings and the horizon mask
// through oasis-web.

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
export const PASSES_EVERY_MS = 10 * 60 * 1000;
export const POSITION_SECONDS = 180;
export const POSITION_STEP = 10;
export const POSITIONS_EVERY_MS = 150 * 1000;     // before the 3 minutes run out

export const base = () => `${location.protocol}//${location.hostname}:8091`;
const listener = () => `${location.protocol}//${location.hostname}:8092`;

async function json(url, init) {
  const r = await fetch(url, { cache: 'no-store', ...init });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.ok === false) {
    const err = new Error(d.code || `HTTP ${r.status}`);
    err.code = d.code || null;
    err.text = d.error || null;          // the station's words for it
    throw err;
  }
  return d;
}

export const status = () => json(`${base()}/status`);
export const roster = () => json(`${base()}/roster`).then((d) => d.satellites);
export const passes = (hours = 24) => json(`${base()}/passes?hours=${hours}`);
export const track = (norad) => json(`${base()}/track/${norad}`);
export const sky = (norad, aos, los) => json(`${base()}/sky/${norad}?aos=${aos}&los=${los}`).then((d) => d.path);

/** {norad: {t0, step, points}} for the next POSITION_SECONDS. */
export async function positions() {
  const d = await json(`${base()}/positions?seconds=${POSITION_SECONDS}&step=${POSITION_STEP}`);
  const out = {};
  for (const [norad, points] of Object.entries(d.sats)) out[norad] = { t0: d.t0, step: d.step, points };
  return out;
}

export const settings = () => json('/api/satellites/settings');
export const horizon = () => json('/api/satellites/horizon');
export const saveSettings = (changes) => json('/api/satellites/settings', { method: 'PUT', headers: HEADERS, body: JSON.stringify(changes) });

// Listening (the listen option's daemon, :8092): its state and audio read
// directly, its commands through oasis-web.
export const listenerStatus = () => json(`${listener()}/status`);
export const listenerAudio = () => `${listener()}/audio`;
const post = (path, body = {}) => json(path, { method: 'POST', headers: HEADERS, body: JSON.stringify(body) });
export const listen = (norad, downlink) => post('/api/satellites/listen', { norad, downlink });
export const stopListening = () => post('/api/satellites/listen/stop');
export const trim = (hz) => post('/api/satellites/listen/trim', { hz });
export const record = (on) => post('/api/satellites/listen/record', { on });
export const recordings = () => json('/api/satellites/recordings');
export const deleteRecording = (file) => json(`/api/satellites/recordings/${encodeURIComponent(file)}`, { method: 'DELETE', headers: HEADERS });
export const recordingUrl = (file, download = false) => `/api/satellites/recordings/${encodeURIComponent(file)}${download ? '?download=1' : ''}`;
export const live = (kind, on) => post('/api/satellites/listen/live', { kind, on });
export const decode = (file) => post(`/api/satellites/recordings/${encodeURIComponent(file)}/decode`);
export const pictureUrl = (file, download = false) => `/api/satellites/pictures/${encodeURIComponent(file)}${download ? '?download=1' : ''}`;
// The bench's streams, straight from the daemon: the audio's spectrum, the SSTV picture under way.
export const audioSpecUrl = () => `${listener()}/audiospec`;
export const sstvUrl = (seq) => `${listener()}/sstv.png?seq=${seq}`;
