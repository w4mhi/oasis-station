// INFO BY MAIL's pure half: a request row's lamp (where it is, else its age)
// and its button (what a press does), the size and time on the air, the bar's counts.

const BPS = 90;                        // about, at 1200 bd with B2F's compression: to measure

// [text key, vars, class]: QUEUED, SENT, REPLY IN, FAILED (Winlink refused it), else how old what OASIS holds is.
export function lamp(row, now = Date.now()) {
  if (row.state === 'queued') return ['winlink.req.lamp.queued', {}, 'warn'];
  if (row.state === 'sent') return ['winlink.req.lamp.sent', {}, ''];
  if (row.state === 'reply') return ['winlink.req.lamp.reply', {}, 'up'];
  if (row.state === 'failed') return ['winlink.req.lamp.failed', {}, 'down'];
  if (!row.at) return ['winlink.req.age.never', {}, ''];
  const s = Math.max(0, (now - Date.parse(row.at)) / 1000);
  const cls = row.fresh ? 'up' : 'warn';
  if (s < 60) return ['winlink.req.age.now', {}, cls];
  if (s < 3600) return ['winlink.req.age.min', { n: Math.floor(s / 60) }, cls];
  if (s < 48 * 3600) return ['winlink.req.age.h', { n: Math.floor(s / 3600) }, cls];
  return ['winlink.req.age.d', { n: Math.floor(s / 86400) }, cls];
}

const APPLY_TIP = { catalog: 'winlink.req.tip.apply_catalog', keps: 'winlink.req.tip.apply_keps', solar: 'winlink.req.tip.apply_solar',
  nearby: 'winlink.req.tip.apply_nearby' };

// {key, role, disabled, tip}: GET (again, after FAILED), CANCEL, WAITING, APPLY.
export function button(row) {
  if (row.state === 'queued') return { key: 'winlink.req.btn.cancel', role: 'cancel', disabled: false, tip: 'winlink.req.tip.cancel' };
  if (row.state === 'sent') return { key: 'winlink.req.btn.waiting', role: 'ok', disabled: true, tip: 'winlink.req.tip.waiting' };
  if (row.state === 'reply') return { key: 'winlink.req.btn.apply', role: 'ok', disabled: false, tip: APPLY_TIP[row.apply] || 'winlink.req.tip.read' };
  if (row.next_at && row.state !== 'reply') return { key: 'winlink.req.btn.get', role: 'ok', disabled: true, tip: 'winlink.req.tip.too_soon' };
  return { key: 'winlink.req.btn.get', role: 'ok', disabled: false, tip: row.apply ? 'winlink.req.tip.get' : 'winlink.req.tip.read' };
}

// [text key, vars] of the time left before another GET, or null.
export function nextIn(row, now = Date.now()) {
  if (!row.next_at) return null;
  const s = Math.max(0, (Date.parse(row.next_at) - now) / 1000);
  if (s < 3600) return ['winlink.req.next.min', { n: Math.max(1, Math.ceil(s / 60)) }];
  if (s < 48 * 3600) return ['winlink.req.next.h', { n: Math.ceil(s / 3600) }];
  return ['winlink.req.next.d', { n: Math.ceil(s / 86400) }];
}

export const kb = (bytes) => (bytes / 1024 < 10 ? (bytes / 1024).toFixed(1) : String(Math.round(bytes / 1024)));
export const minutesOnAir = (bytes) => Math.max(1, Math.round(bytes / BPS / 60));

// The bar's counts: sent and replies waiting (queued is the OUTBOX cell's).
export function counts(rows) {
  return { sent: rows.filter((r) => r.state === 'sent').length, reply: rows.filter((r) => r.state === 'reply').length };
}

// A catalog date "2026/09/28" in the station's language ("28 Sep", "28 sept."), or a dash.
export function catalogDate(d, lang) {
  const m = /^(\d{4})\/(\d\d)\/(\d\d)$/.exec(String(d || ''));
  if (!m) return '—';
  return new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])).toLocaleDateString(lang || 'en', { day: 'numeric', month: 'short', timeZone: 'UTC' });
}

// The catalog items CHOOSE shows: a search over ID and subject, else one category.
export function shown(items, cat, find) {
  const q = String(find || '').trim().toUpperCase();
  return q ? items.filter((i) => `${i.id} ${i.subject}`.toUpperCase().includes(q)) : items.filter((i) => i.cat === cat);
}

// [category, count], in the catalog's order of names.
export function categories(items) {
  const n = new Map();
  items.forEach((i) => n.set(i.cat, (n.get(i.cat) || 0) + 1));
  return [...n.entries()].sort((a, b) => a[0].localeCompare(b[0]));
}
