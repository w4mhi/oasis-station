// Who a callsign is, in the records window's second line: asked of whatever
// provides callsign_lookup on this station (a country pack's /api/lookup: the
// US pack's FCC database). No pack, no database, no such licence or no answer
// all read the same: the information cannot be retrieved. Never an error.

/** The licence's callsign in what was heard: no SSID, upper case; '' when it cannot be one. Pure. */
export function baseCall(call) {
  const c = String(call || '').toUpperCase().split('-')[0];
  return /^[A-Z0-9]{3,7}$/.test(c) && /\d/.test(c) && /[A-Z]/.test(c) ? c : '';
}

/** The line's parts from a lookup's answer ({found, result, source}), or null. Pure. */
export function parts(answer) {
  const r = answer && answer.found && answer.result;
  if (!r || !r.name) return null;
  const place = [r.city, [r.state, r.zip].filter(Boolean).join(' ')].filter(Boolean).join(', ');
  return { name: r.name, rest: [place, r.grid, answer.source].filter(Boolean) };
}

/** Ask for call; null for anything but a licence found. */
export async function who(call, fetchImpl = (...a) => fetch(...a)) {
  const c = baseCall(call);
  if (!c) return null;
  try {
    const r = await fetchImpl(`/api/lookup?callsign=${encodeURIComponent(c)}`, { cache: 'no-store' });
    return r.ok ? parts(await r.json()) : null;
  } catch (_) { return null; }
}
