// One voice per browser (decided with the maintainer, 2026-10-12): every OASIS
// page open in a browser works out the same announcements, and only one of
// them, the owner, sounds them. The others stay silent and show what the
// owner says (its words and Jenny), told over a BroadcastChannel.
//
// The owner is a name in localStorage with the time of its last beat. A page
// able to speak takes the name when nobody holds it or the holder has gone
// quiet for STALE_MS (closed, crashed, or a background tab the browser has
// slowed), and gives it back when it leaves. The browser's own lock for this
// (Web Locks) needs HTTPS, and the station is plain HTTP on the LAN.
// A holder keeps thinking it holds until another page has written over it:
// a lone background tab must go on speaking.

export const KEY = 'oasis.voice.owner';
export const BEAT_MS = 2000;
export const STALE_MS = 6000;

const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

/** able(): whether this page could sound an announcement now (SOUND on, a voice, the browser's click given).
 *  onSpeak(text, seconds, subject) / onRest(): what another page is saying, for this one to show. */
export function createTurn({ id = newId(), able = () => true, onSpeak = () => {}, onRest = () => {},
  storage = globalThis.localStorage, now = () => Date.now(), channel = null } = {}) {
  const read = () => {
    try { const v = JSON.parse(storage.getItem(KEY) || 'null'); return v && typeof v.id === 'string' ? v : null; } catch (_) { return null; }
  };
  // A store that cannot be written (a private window, blocked storage) cannot be shared
  // either: this page then speaks for itself, as every page did before there were turns.
  let alone = false;
  const write = (v) => { try { if (v) storage.setItem(KEY, JSON.stringify(v)); else storage.removeItem(KEY); } catch (_) { alone = true; } };
  const fresh = (o) => Boolean(o) && now() - o.at <= STALE_MS;
  const mine = () => { if (alone) return true; const o = read(); return Boolean(o) && o.id === id; };

  /** Take the name if it is to be had, keep it warm if held, give it back if this page can no longer speak. */
  function beat() {
    const o = read();
    if (!able()) { if (o && o.id === id) write(null); return; }
    if (!fresh(o) || o.id === id) write({ id, at: now() });
  }
  const leave = () => { if (mine()) write(null); };

  if (channel) {
    channel.onmessage = (ev) => {
      const m = ev.data || {};
      if (m.from === id) return;
      if (m.type === 'speak') onSpeak(m.text, m.seconds, m.subject || null);
      else if (m.type === 'rest') onRest();
    };
  }
  const tell = (m) => { if (channel) { try { channel.postMessage({ ...m, from: id }); } catch (_) { /* nobody hears */ } } };

  return {
    id, beat, leave, mine,
    /** Nobody else holds it: a page not yet able (held by the browser) may keep what it missed for its click. */
    free: () => { const o = read(); return !fresh(o) || o.id === id; },
    say: (text, seconds, subject = null) => tell({ type: 'speak', text, seconds, subject }),
    rest: () => tell({ type: 'rest' }),
  };
}

/** Start a turn on this page: beat now and every BEAT_MS, again when the name is given back, leave on the way out. */
export function startTurn(opts) {
  const channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel('oasis.voice') : null;
  const turn = createTurn({ ...opts, channel });
  turn.beat();
  setInterval(turn.beat, BEAT_MS);
  window.addEventListener('storage', (ev) => { if (ev.key === KEY && !ev.newValue) turn.beat(); });
  window.addEventListener('pagehide', turn.leave);
  return turn;
}
