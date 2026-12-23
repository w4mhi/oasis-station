// RADIO's link to the radios: each radio's own oasis-cat stream (:8094 + its slot,
// read straight by the browser), its controls and START / STOP through oasis-web
// (oasis-cat takes a change only from this machine). Nothing here keys a radio.

const BASE_PORT = 8094;
const streams = new Map();                      // device -> {source, state}

export const base = (slot) => `${location.protocol}//${location.hostname}:${BASE_PORT + (slot || 0)}`;

/** The radios connected to CAT, each with its model's capabilities (cat.json). */
export async function radios() {
  try {
    const r = await fetch('/api/cat/radios', { cache: 'no-store' });
    const j = await r.json();
    return Array.isArray(j.radios) ? j.radios : [];
  } catch {
    return [];
  }
}

/** Follow every radio in `list` (and only those): onState(device, {answering, error, radio}). */
export function follow(list, onState) {
  const want = new Map(list.filter((r) => r.hamlib != null).map((r) => [r.device, r]));
  for (const [device, s] of streams) {
    if (!want.has(device) || want.get(device).slot !== s.slot) { s.source.close(); streams.delete(device); }
  }
  for (const [device, r] of want) {
    if (streams.has(device)) continue;
    const state = { answering: null, error: null, radio: {} };
    const source = new EventSource(`${base(r.slot)}/events`);
    source.onmessage = (e) => {
      let ev;
      try { ev = JSON.parse(e.data); } catch { return; }
      if (ev.radio) Object.assign(state.radio, ev.radio);
      if ('answering' in ev) state.answering = ev.answering;
      if ('error' in ev) state.error = ev.error;
      onState(device, state);
    };
    source.onerror = () => { state.answering = null; onState(device, state); };     // oasis-cat not running: it redials
    streams.set(device, { source, slot: r.slot, state });
  }
}

export function closeAll() {
  for (const s of streams.values()) s.source.close();
  streams.clear();
}

/** One control on one radio: {op, ...} as radio.py takes it. Never PTT. */
export async function control(device, op, args = {}) {
  try {
    const r = await fetch('/api/cat/control', {
      method: 'POST', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify({ op, ...args, device }),
    });
    const j = await r.json().catch(() => ({}));
    return { ok: r.ok && j.ok !== false, ...j };
  } catch {
    return { ok: false };
  }
}

/** START or STOP of one radio's CAT (its cat@<device> service). */
export async function intent(service, running) {
  try {
    const r = await fetch('/api/hardware/intent', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify({ service, running }),
    });
    return r.ok;
  } catch {
    return false;
  }
}

/** RX GAIN: the radio interface's sound card at once, kept as its RX gain. {ok, error, live}. */
export async function gain(device, value) {
  try {
    const r = await fetch('/api/cat/gain', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify({ device, value }),
    });
    const j = await r.json().catch(() => ({}));
    return { ok: r.ok && j.ok !== false, error: j.error, live: j.live };
  } catch {
    return { ok: false };
  }
}

/** Disconnect a radio's CAT port (STATION's DROP): its settings stay. {ok, error}. */
export async function disconnect(device) {
  try {
    const r = await fetch('/api/hardware/drop', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify({ device, port: 'cat' }),
    });
    const j = await r.json().catch(() => ({}));
    return { ok: r.ok && j.ok !== false, error: j.error };
  } catch {
    return { ok: false };
  }
}

export async function memories() {
  try {
    const r = await fetch('/api/cat/memories', { cache: 'no-store' });
    const j = await r.json();
    return Array.isArray(j.memories) ? j.memories : [];
  } catch {
    return [];
  }
}

export async function saveMemories(list) {
  try {
    const r = await fetch('/api/cat/memories', {
      method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify({ memories: list }),
    });
    const j = await r.json();
    return r.ok && Array.isArray(j.memories) ? j.memories : null;
  } catch {
    return null;
  }
}

/** The stations Winlink called before over AX.25 (Pat's own log): [{call, hz, ok}]. */
export async function recentStations() {
  try {
    const r = await fetch('/api/winlink/recent', { cache: 'no-store' });
    const j = await r.json();
    return Array.isArray(j.stations) ? j.stations : [];
  } catch {
    return [];
  }
}

/** Call one of them now, in the background (the radio transmits): {ok, calling} or {ok: false, error}. */
export async function callStation(station) {
  try {
    const r = await fetch('/api/winlink/call', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify({ call: station.call, hz: station.hz }),
    });
    const j = await r.json().catch(() => ({}));
    return { ok: r.ok && j.ok !== false, ...j };
  } catch {
    return { ok: false };
  }
}

/** STATION's DROP for one port: {ok} or {ok: false, error}. */
export async function drop(feed) {
  try {
    const r = await fetch('/api/hardware/drop', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify(feed),
    });
    const j = await r.json().catch(() => ({}));
    return { ok: r.ok && j.ok !== false, ...j };
  } catch {
    return { ok: false };
  }
}

export async function bandPlan() {
  try {
    const r = await fetch('/api/band-plan', { cache: 'no-store' });
    const j = await r.json();
    return j && j.plan ? j.plan : null;
  } catch {
    return null;
  }
}

/** SAVE: a CHIRP plan into RADIO's own folder (radios); {ok, saved} or {ok: false, error}. */
export async function saveChirp(filename, content) {
  try {
    const r = await fetch('/api/cat/memory-file', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify({ filename, content }),
    });
    const j = await r.json().catch(() => ({}));
    return { ok: r.ok && j.ok !== false, ...j };
  } catch {
    return { ok: false };
  }
}
