// The grown stack's lines (spec §4 G2-G4): WINLINK's inbox and outbox, WEATHER's alert to show,
// DATA's next oldest datasets.
import { ordered } from '../views/weather/model.js';

const when = (m) => Date.parse(m.date || '') || 0;

export function inbox(messages, n) {
  return (messages || []).filter((m) => m.box === 'in').sort((a, b) => when(b) - when(a)).slice(0, n)
    .map((m) => ({ from: m.from, subject: m.subject, at: when(m), unread: Boolean(m.unread) }));
}

export const outbox = (messages) => (messages || []).filter((m) => m.box === 'out')
  .map((m) => ({ to: (m.to || [])[0] || '', subject: m.subject }));

export function msgAge(at, nowMs) {
  const s = Math.max(0, (nowMs - at) / 1000);
  return s < 3600 ? `${Math.max(1, Math.floor(s / 60))} min` : s < 86400 ? `${Math.floor(s / 3600)} h` : `${Math.floor(s / 86400)} d`;
}

export const urgent = (alerts, nowS) => ordered(alerts, nowS)[0] || null;

export const nextOldest = (rows, n = 2) => rows.filter((r) => r.kind === 'auto' && r.age_days != null)
  .sort((a, b) => b.age_days - a.age_days).slice(1, 1 + n);
