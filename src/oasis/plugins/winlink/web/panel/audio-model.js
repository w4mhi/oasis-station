// The WINLINK audio card's pure half: Direwolf's level in bands (old oasis's
// winlink-level.js), the meter's fill, a reading made stale by a trim, and the
// test frame's arm-then-confirm.

export const TARGET = 50;               // Direwolf's own aim
export const WARN_FRESH_S = 600;        // a warning counts this long after its reading
export const ARM_DWELL_MS = 500;        // the confirm is a second press, never a double-click
export const ARM_WINDOW_MS = 8000;

/** none | low | good | high | over */
export function band(level, warning) {
  if (level == null) return 'none';
  if (level > 90 || warning) return 'over';
  if (level < 25) return 'low';
  return level <= 60 ? 'good' : 'high';
}

export const fill = (level) => (level == null ? 0 : Math.max(0, Math.min(100, level)));
export const dbfsFill = (dbfs) => (dbfs == null ? 0 : Math.max(0, Math.min(100, ((dbfs + 120) / 120) * 100)));

/** What the card shows of a channel's last reading (rx: winlink.rx's data; times in seconds). */
export function rxView(rx, channel, now, trimmedAt) {
  const r = rx && rx.channels ? rx.channels[String(channel)] : null;
  if (!r) return { level: null, band: 'none', age: null, warning: null, stale: false };
  const warning = r.warning && now - r.at < WARN_FRESH_S ? r.warning : null;
  const trimmed = trimmedAt ? trimmedAt[String(channel)] : null;
  return { level: r.level, mark: r.mark, space: r.space, band: band(r.level, warning), warning,
           age: Math.max(0, Math.round(now - r.at)), stale: trimmed != null && r.at < trimmed };
}

/** The test frame's button: {next: 'arm' | 'send' | 'wait', state}. state is when it was armed, or null. */
export function press(armedAt, now) {
  if (armedAt == null || now - armedAt > ARM_WINDOW_MS) return { next: 'arm', state: now };
  if (now - armedAt < ARM_DWELL_MS) return { next: 'wait', state: armedAt };
  return { next: 'send', state: null };
}

/** none (no radio) | radio (the radio is the modem) | ours */
export function kindOf(target) {
  if (!target) return 'none';
  return target.modem === 'radio' ? 'radio' : 'ours';
}
