// What a SYSLOG event is about, read against DIAG's rows (/api/diag), pure:
// a service (its row), a device (the rows it feeds), the disk, or the station.

import { OWNERS } from '../diag/model.js';

const DEVICE_TOPICS = new Set(['hardware.present', 'hardware.absent', 'hardware.links', 'hardware.params', 'hardware.duplicate']);

// The row a service event names: a plugin's own units are kept running ("keep:<id>").
function rowOf(d, rows) {
  if (!d || !d.service) return null;
  const keys = d.base ? [`keep:${d.service}`, d.service] : [d.service, `keep:${d.service}`];
  return keys.map((k) => rows.find((r) => r.key === k)).find(Boolean) || null;
}

/** {kind: 'service', keys, device} | {kind: 'disk'} | {kind: 'station'}. keys: the rows, first shown first. */
export function about(env, rows) {
  const d = env.data || {};
  const own = rowOf(d, rows);
  if (own) return { kind: 'service', keys: [own.key], device: d.device || (own.feeder && own.feeder.device) || null };
  if (DEVICE_TOPICS.has(env.topic) && d.device) {
    const fed = new Set(d.feeds || []);
    const keys = rows.filter((r) => (r.feeder && r.feeder.device === d.device) || (fed.has(r.id) && !r.base)).map((r) => r.key);
    return keys.length ? { kind: 'service', keys, device: d.device } : { kind: 'station' };
  }
  if (env.topic.startsWith('safety.') && d.reason === 'disk_pct') return { kind: 'disk' };
  return { kind: 'station' };
}

/** The ONLY filter for a row: its own events and its device's. */
export function only(row) {
  return { key: row.key, id: row.id, device: (row.feeder && row.feeder.device) || null };
}

/** Whether an event is about what the ONLY filter holds. */
export function concerns(env, f) {
  const d = env.data || {};
  if (d.service === f.id) return true;
  if (f.device && d.device === f.device) return true;
  return Array.isArray(d.feeds) && d.feeds.includes(f.id);
}

/** The device a row waits for: its feeder's; an automatic service has several (feeders), the first one away. */
export function awaited(row) {
  if (row.feeder) return row.feeder.device;
  const all = row.feeders || [];
  const f = all.find((x) => x.present === false) || all[0];
  return f ? f.device : null;
}

/** The services not running, in DIAG's order of who holds them (faults first). */
export function notRunning(rows) {
  return OWNERS.filter((o) => o !== 'running').flatMap((o) => rows.filter((r) => r.owner === o));
}

/** {owner: n} for every owner, as DIAG's bar counts them. */
export function counts(rows) {
  const out = Object.fromEntries(OWNERS.map((o) => [o, 0]));
  rows.forEach((r) => { out[r.owner] = (out[r.owner] || 0) + 1; });
  return out;
}
