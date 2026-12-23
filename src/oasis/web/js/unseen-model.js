// The warnings and errors in SYSLOG nobody has seen on this screen, pure.
// A warning is often followed at once by an info about what came of it (a
// device unplugged, then its service stopped), so the latest event's level
// would hide it: what counts is the worst unseen since SYSLOG was last looked at.

const RANK = { warning: 1, error: 2 };
export const MARK = { warning: 'warn', error: 'down' };

/** {n, level}: how many warnings and errors came after seenMs, and the worst ('down', 'warn' or null). */
export function unseen(events, seenMs) {
  let n = 0, worst = 0;
  events.forEach((e) => {
    const r = RANK[e.level] || 0;
    if (!r || !(Date.parse(e.at) > seenMs)) return;
    n += 1;
    worst = Math.max(worst, r);
  });
  return { n, level: worst === 2 ? 'down' : worst === 1 ? 'warn' : null };
}

/** The mark to keep when SYSLOG is looked at: the newest event's time (the station's clock, not this browser's). */
export function seenMark(events, nowMs) {
  return events.reduce((m, e) => Math.max(m, Date.parse(e.at) || 0), 0) || nowMs;
}
