// The console's SDR: the receiver daemon, through the same calls RADIO makes.
// Control goes through oasis-web (the daemon takes no POST with an Origin);
// the spectrum and the audio come straight from the daemon's port.

let streamPort = 8090;

export const streamBase = () => `${location.protocol}//${location.hostname}:${streamPort}`;

export async function status() {
  try {
    const r = await fetch('/api/receiver/status', { cache: 'no-store' });
    const j = await r.json();
    if (j && j.stream_port) streamPort = j.stream_port;
    return j;
  } catch {
    return null;
  }
}

// POST /api/receiver/<path>: {ok, status...} or {ok: false, error}.
export async function post(path, body) {
  try {
    const r = await fetch(`/api/receiver/${path}`, {
      method: 'POST', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify(body),
    });
    const j = await r.json().catch(() => ({}));
    return { ok: r.ok && j.ok !== false, ...j };
  } catch {
    return { ok: false };
  }
}

export const tune = (hz) => post('tune', { hz: Math.round(hz) });
export const mode = (m) => post('mode', { mode: m });
export const gain = (g) => post('gain', { gain: String(g) });
export const span = (hz) => post('span', { hz });
export const windowLo = (hz) => post('window', { lo_hz: Math.round(hz) });    // the scope's lower edge
export const squelch = (db) => post('squelch', { db });                    // dB over the noise
export const marks = (list) => post('marks', { marks: list });            // MONITOR's MON, station-wide
export const deemphasis = (on) => post('deemphasis', { on });

// START / STOP: the operator's intent for the receiver service.
export async function intent(running) {
  try {
    const r = await fetch('/api/hardware/intent', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify({ service: 'receiver', running }),
    });
    return r.ok;
  } catch {
    return false;
  }
}

// The spectrum: NDJSON frames {center_hz, tuned_hz, span_hz, mode, channel_dbfs,
// squelch_dbfs, squelch_open, over_db, input_dbfs, input_clip_pct, gain_db, stalled, bins}. Returns a stop function.
export function spectrum(onFrame, onEnd) {
  const abort = new AbortController();
  fetch(`${streamBase()}/spectrum`, { signal: abort.signal, cache: 'no-store' }).then(async (res) => {
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split('\n');
      buf = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        try { onFrame(JSON.parse(line)); } catch { /* one bad line: the next frame is whole */ }
      }
    }
    onEnd();
  }).catch(() => { if (!abort.signal.aborted) onEnd(); });
  return () => abort.abort();
}

// The memories: {stored, presets}; a bank written whole, the reply's list the truth.
export async function memories() {
  try {
    const r = await fetch('/api/receiver/memories', { cache: 'no-store' });
    return await r.json();
  } catch {
    return null;
  }
}
export const saveBank = (bank, list) => post('memories', { bank, memories: list });
export const saveFile = (filename, content) => post('memory-file', { filename, content });

export async function bandPlan() {
  try {
    const r = await fetch('/api/band-plan', { cache: 'no-store' });
    const j = await r.json();
    return j && j.plan ? j.plan : null;
  } catch {
    return null;
  }
}
