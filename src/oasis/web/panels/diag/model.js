// DIAG's reading of the rows /api/diag sends, pure: who holds a service
// (common/diag.py decides; this orders and words it for the panel).

// Sections in the order they are read: faults first, nothing to run last.
export const OWNERS = ['service', 'system', 'operator', 'running', 'nothing'];
const OWNER_CLASS = { service: 'down', system: 'warn', operator: 'plain', running: 'up', nothing: 'none' };
// A verdict as the masthead's state word (a key); silent is running with nothing in its stream.
const STATE_TEXT = { running: 'state.active', down: 'state.stopped', silent: 'state.silent', stopped: 'state.stopped',
  safety: 'state.stopped', paused: 'state.paused', waiting: 'diag.state.waiting', no_device: 'state.no_device', absent: 'state.no_device',
  not_installed: 'state.not_installed', busy: 'diag.state.busy', presence_unknown: 'diag.state.unknown',
  units_unknown: 'diag.state.unknown' };
const UP = new Set(['active', 'activating', 'reloading']);
export const LADDER_MIN = [0, 2, 6, 14, 30];       // common/reconcile.py LADDER_S, then SLOW_RETRY_S

/** The row's colour class: silent is the service's, in amber (it runs). */
export const rowClass = (row) => (row.verdict === 'silent' ? 'warn' : OWNER_CLASS[row.owner] || 'none');
export const stateKey = (row) => STATE_TEXT[row.verdict] || 'diag.state.unknown';
export const unitClass = (u) => (u.active == null ? 'none' : UP.has(u.active) ? 'up' : u.active === 'failed' ? 'down' : 'none');

// Inside a section: the services an operator connects, what plugins keep running, core's own processes.
export const KINDS = ['service', 'base', 'core'];
export const kindOf = (row) => (row.core ? 'core' : row.base ? 'base' : 'service');

/** [{owner, rows, kinds: [{kind, rows}]}] for the owners that hold something, and
 *  {owner: n} for all five. Inside a section the rows go by kind, then by the
 *  name shown (name(row), the panel's: it is in the station's language). */
export function sections(rows, name = (r) => r.key) {
  const counts = Object.fromEntries(OWNERS.map((o) => [o, 0]));
  rows.forEach((r) => { counts[r.owner] = (counts[r.owner] || 0) + 1; });
  const byName = (a, b) => name(a).localeCompare(name(b), undefined, { sensitivity: 'base', numeric: true });
  const groups = OWNERS.map((owner) => {
    const mine = rows.filter((r) => r.owner === owner);
    const kinds = KINDS.map((kind) => ({ kind, rows: mine.filter((r) => kindOf(r) === kind).sort(byName) }))
      .filter((k) => k.rows.length);
    return { owner, kinds, rows: kinds.flatMap((k) => k.rows) };
  }).filter((g) => g.rows.length);
  return { groups, counts };
}

/** The tab's tag: {n, level} of the services at fault (the FAULT section); down is the worse. */
export function faults(rows) {
  const mine = rows.filter((r) => r.owner === 'service');
  return { n: mine.length, level: !mine.length ? null : mine.some((r) => rowClass(r) === 'down') ? 'down' : 'warn' };
}

/** The row to open first: the first of the first section. */
export const firstRow = (rows, name) => { const g = sections(rows, name).groups; return g.length ? g[0].rows[0] : null; };

/** A gate's lamp: yes, no (lit in the row's colour), wait, or off (skipped or not reached).
 *  gone: PRESENT says no, so a device connected to it was here and is not: amber whatever the row. */
export function gateLamps(row) {
  return row.gates.map(([gate, answer]) => ({ gate, answer, lamp: answer === 'skip' ? 'off' : answer, held: row.held === gate,
    gone: gate === 'present' && answer === 'no' }));
}

/** How many units run, of how many. */
export const unitsUp = (row) => ({ n: row.units.filter((u) => UP.has(u.active)).length, of: row.units.length });

/** The first unit that is down, in start order: where to look. */
export const firstDown = (row) => row.units.find((u) => u.active != null && !UP.has(u.active)) || null;

/** Seconds as m:ss (the next retry). */
export function clock(s) {
  if (s == null) return '';
  return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
}

/** The retry ladder's lamps: one per step reached (0, 2, 6, 14 minutes, then every 30). */
export const ladderLamps = (attempts) => LADDER_MIN.map((_, i) => i < Math.min(attempts, LADDER_MIN.length));

/** The journal with OASIS's events between its lines, oldest first; an event
 *  goes before a line of the same second (it is what caused it). level: all or problems. */
export function timeline(lines, events, { unit = null, level = 'all', first = null } = {}) {
  const out = lines.map((l, i) => ({ ...l, kind: 'line', first: i === first }))
    .filter((l) => (!unit || l.unit === unit) && (level === 'all' || l.suspect));
  events.forEach((e) => out.push({ kind: 'event', t: e.t, env: e }));
  return out.sort((a, b) => (Math.floor(a.t) - Math.floor(b.t)) || (a.kind === b.kind ? a.t - b.t : a.kind === 'event' ? -1 : 1));
}

export const JOURNAL_MAX = 1000;        // lines the page keeps while it follows
const NEAR = 200;                       // how far back a followed line may already be

/** A journal with followed lines added, none twice (what was read and what is
 *  followed overlap) and the oldest dropped past max; `first` moves with them. */
export function withLines(journal, more, max = JOURNAL_MAX) {
  const lines = journal.lines.slice();
  more.forEach((l) => {
    if (!lines.slice(-NEAR).some((o) => o.t === l.t && o.unit === l.unit && o.msg === l.msg)) lines.push(l);
  });
  const drop = Math.max(0, lines.length - max);
  const first = journal.first == null || journal.first < drop ? null : journal.first - drop;
  return { ...journal, lines: drop ? lines.slice(drop) : lines, first };
}

/** A host file's one word: what it is not (missing, unreadable) first, then
 *  what the next start would rewrite (differs), then the file's time against
 *  its unit's start; AS GENERATED only when both agree. */
export function fileWord(f) {
  if (f.state === 'missing' || f.state === 'unreadable') return f.state;
  if (f.generated === 'differs') return 'differs';
  if (f.generated === 'same' && f.state !== 'changed') return 'as_generated';
  return f.state;
}
