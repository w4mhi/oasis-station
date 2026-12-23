// Tracking a callsign or a pattern: asked of oasis-web, which writes it for the
// whole station; every screen then hears the new list on the traffic bus.

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const ask = (method, pattern) => fetch('/api/traffic/tracked', { method, headers: HEADERS, body: JSON.stringify({ pattern }) })
  .then((r) => r.json()).catch(() => ({ ok: false }));

// Each resolves to the server's answer: {ok, tracked} or {ok: false, error}.
export const track = (pattern) => ask('POST', pattern);
export const untrack = (pattern) => ask('DELETE', pattern);
// Whether the voice announces the tracked stations, for the whole station: {ok, announce}.
export const announce = (on) => fetch('/api/traffic/tracked/announce', { method: 'PUT', headers: HEADERS, body: JSON.stringify({ on }) })
  .then((r) => r.json()).catch(() => ({ ok: false }));
