// This browser's choices (localStorage; a private window or blocked storage
// just starts from the defaults): sound on or off, the hour bell, the kinds
// it does not speak, an override of the quiet hours until they end, and
// whether Jenny shows while she speaks.

export const KEY = 'oasis.speech';
const DEFAULTS = { on: false, bell: 'off', muted: [], quiet_until: 0, jenny: true };

export function load(storage = globalThis.localStorage) {
  try {
    return { ...DEFAULTS, ...JSON.parse(storage.getItem(KEY) || '{}') };
  } catch (_) {
    return { ...DEFAULTS };
  }
}

/** A storage event from another tab of this browser that changed these choices. */
export const changedElsewhere = (ev) => ev.key === KEY || ev.key === null;     // null: the storage was cleared

export function save(prefs, storage = globalThis.localStorage) {
  try { storage.setItem(KEY, JSON.stringify(prefs)); } catch (_) { /* not kept */ }
}

// The speaker's face in the clock's corner, which is where the hour bell lives:
// crossed while this screen is silent (or has no voice); else by the bell: a
// plain speaker when the clock says nothing (alerts are still spoken), a bell
// when it chimes, a speaker with its waves when it chimes and says the time.
export function face(state, bell) {
  if (state === 'off' || state === 'none') return 'mute';
  return bell === 'voice' ? 'voice' : bell === 'chime' ? 'chime' : 'quiet';
}

// Whether this browser speaks a kind: the bell by its mode, the rest unless muted.
export const speaks = (prefs, kind) => (kind === 'bell' ? prefs.bell !== 'off' : !prefs.muted.includes(kind));
