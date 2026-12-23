// WINLINK in the display area, pure (view.js draws it).

/** The day a message belongs to, for the list's headings: 'today', 'yesterday' or its date (YYYY-MM-DD). */
export function dayOf(iso, now = new Date()) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const key = (x) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`;
  const y = new Date(now);
  y.setDate(y.getDate() - 1);
  return key(d) === key(now) ? 'today' : key(d) === key(y) ? 'yesterday' : key(d);
}

/** Who a row names: the sender of what came in, else who it went to. */
export const whoOf = (m) => (m.box === 'in' || m.box === 'archive' ? m.from : (m.to || []).join(', '));

/** The message shown: the one chosen while it is still listed, else the newest. */
export const shownOf = (messages, mid) => (messages || []).find((m) => m.mid === mid) || (messages || [])[0] || null;

/** The list as the reader shows it: the unread first (Pat dates a message when it was written,
 *  not when it came: new mail can be days old), then the rest, each newest first. */
export const listed = (messages) => [...(messages || []).filter((m) => m.unread), ...(messages || []).filter((m) => !m.unread)];
