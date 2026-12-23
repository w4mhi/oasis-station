// Quiet hours (Setup: from, to, local hours): nothing is said inside them
// unless this browser chose to speak until they end. from == to: never quiet.

export function quietAt(hour, from, to) {
  if (from === to) return false;
  return from < to ? hour >= from && hour < to : hour >= from || hour < to;
}

// When the quiet hours that hold at now end (local), in ms.
export function quietEnds(now, to) {
  const end = new Date(now);
  end.setHours(to, 0, 0, 0);
  if (end.getTime() <= now.getTime()) end.setDate(end.getDate() + 1);
  return end.getTime();
}

// Silent now? quiet: {quiet_from, quiet_to}; until: this browser's override (ms).
export function silenced(now, quiet, until) {
  return quietAt(now.getHours(), quiet.quiet_from, quiet.quiet_to) && !(until > now.getTime());
}
