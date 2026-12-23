// The kiosk's screen rules (spec 4): when a value is old, when a countdown takes the screen.

// Three times the topic's p99 gap on .46, 15 s at least (spec 4.3).
export const OLD_AFTER_S = { 'system.status': 16, 'gps.fix': 31, 'safety.battery': 36, flow: 90 };

// A value saying there is nothing (no battery set up: safety says so once and never again)
// is not expected to repeat: it never makes a card old (.31, .28 2026-10-24: card 2 greyed).
export function quiet(topic, data) {
  return topic === 'safety.battery' && (!data || data.state === 'none' || data.state === 'unset');
}

export function isOld(topic, ageS) {
  const limit = OLD_AFTER_S[topic] ?? (topic.endsWith('.flow') ? OLD_AFTER_S.flow : null);
  return limit != null && ageS > limit;
}

// A countdown on screen (safety.status armed): the cancellable hazards and the battery.
export function takeover(s) {
  if (!s || s.mode !== 'armed') return null;
  return { reason: s.reason, secondsLeft: s.seconds_left, hard: !!s.hard };
}
