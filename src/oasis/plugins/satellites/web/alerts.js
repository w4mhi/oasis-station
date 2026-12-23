// The satellites whose passes this browser announces (the Satellites page's
// "announce" box; SOUND in the dashboard says them). Per browser: localStorage,
// shared by the page and the dashboard (same origin).

const KEY = 'oasis.satellites.alerts';

export function armed(storage = globalThis.localStorage) {
  try {
    const v = JSON.parse(storage.getItem(KEY) || '[]');
    return Array.isArray(v) ? v.filter((n) => Number.isInteger(n)) : [];
  } catch (_) {
    return [];
  }
}

export function arm(norad, on, storage = globalThis.localStorage) {
  const set = new Set(armed(storage));
  if (on) set.add(norad); else set.delete(norad);
  try { storage.setItem(KEY, JSON.stringify([...set])); } catch (_) { /* not kept */ }
  return set.has(norad);
}
