// What MONITOR's DMR card says (decided 2026-10-22, the mock-up in D's spot): pure, for a test.
// Talkgroups by number; a name only from the operator's own file. Who: the callsign from
// the ID file, else the radio ID alone (no file, no names, no cost).

export const HEAR = ['1', '2', 'both'];

/** The card's state word: no decoder, a call (encrypted or an emergency first), or listening. */
export function state(decoding, slots) {
  if (!decoding) return 'off';
  const on = Object.values(slots || {}).filter(Boolean);
  if (on.some((c) => c.emergency)) return 'emergency';
  if (on.some((c) => c.encrypted)) return 'encrypted';
  return on.length ? 'voice' : 'listening';
}

/** {call, src, name, country}: call is null when the ID file does not know the source. */
export const who = (c) => ({ call: c.call || null, src: c.src, name: c.name || '', country: c.country || '' });

/** 12.4 -> '0:12', 75 -> '1:15'. */
export function dur(s) {
  const n = Math.max(0, Math.floor(Number(s) || 0));
  return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`;
}

/** An epoch in seconds -> 'HH:MM:SS', the station's screen's local time. */
export function clock(epoch) {
  const d = new Date(epoch * 1000);
  return [d.getHours(), d.getMinutes(), d.getSeconds()].map((v) => String(v).padStart(2, '0')).join(':');
}

/** The slot a listener hears dimmed or not. */
export const muted = (hear, slot) => hear !== 'both' && hear !== String(slot);

/** The dial's line: [{slot, tg, call, src}] for each slot carrying a call, slot 1 first. */
export function dial(slots) {
  return ['1', '2'].map((k) => slots && slots[k] && { slot: Number(k), tg: slots[k].tg, call: slots[k].call || null, src: slots[k].src })
    .filter(Boolean);
}

/** The last call on a slot, for an idle row: the newest in calls (newest first), or null. */
export const lastOn = (calls, slot) => (calls || []).find((c) => c.slot === slot) || null;
