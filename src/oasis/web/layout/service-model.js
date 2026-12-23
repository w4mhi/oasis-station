// How a service's state colours its card and its ASSIGN row, pure.
// Red is an error: a service the station wants running that is not (stopped
// on its own, or retrying). Stopped by the operator is a choice, not an
// error: no colour (decided with the maintainer 2026-10-07, refining the card
// rule "STOPPED red"). SILENT, PAUSED and WAITING (for CAT) amber; running green.

const LEVEL = { active: 'up', silent: 'warn', paused: 'warn', waiting: 'warn', renaming: 'warn', updating: 'warn', stopped: 'down', retrying: 'down' };

/** 'up' | 'warn' | 'down' | null for a service (null: no colour). */
export function levelOf(svc) {
  if (!svc || !svc.installed) return null;
  if (svc.state === 'stopped' && svc.running === false) return null;
  return LEVEL[svc.state] || null;
}

/** One ASSIGN row: {name, device} levels. The device gone (present false):
 *  the device amber, the assignment kept (STATION's dotted amber), and the
 *  service amber too while it is wanted running; one the operator stopped
 *  stays uncoloured (the Pluto unpowered overnight, RX stopped, .46,
 *  2026-10-08: the card was amber and no row said why). */
export function assignRow(svc, present) {
  if (present === false) return { name: svc && svc.running !== false ? 'warn' : null, device: 'warn' };
  return { name: levelOf(svc), device: null };
}

/** Whether a service belongs to a tile row's id: "cat@*" is every radio's CAT
 *  (one service per radio, cat@<device>, and its placeholder "cat"). */
export function onRow(pattern, id) {
  if (!pattern.endsWith('@*')) return pattern === id;
  const base = pattern.slice(0, -2);
  return id === base || String(id).startsWith(`${base}@`);
}

const RANK = { down: 3, warn: 2, up: 1 };

/** The masthead's name for a device: its serial, or one too long to read (a
 *  DigiRig's 32 characters) as what it drives and the serial's first 4, "IC-7000 ·
 *  3e54" (the maintainer, 2026-10-19). The radio without its brand; the operator's
 *  label first; none chosen, the kind's name. */
export function shortId(row, kindName) {
  const id = row && row.identity;
  if (!id || id.length <= 16) return id || null;            // the IC-705's "IC-705 12004094" reads as it is
  const radio = row.names && row.names[0] ? row.names[0].replace(/^\S+\s+(?=\S*\d)/, '') : null;
  return `${row.label || radio || kindName} · ${id.slice(0, 4)}`;
}

/** A tile row from its connected services: the one with the news first (its
 *  device gone, then the worst state), and how many more stand behind it
 *  ("IC-705 +1"). null when none is connected. presentOf(svc): true | false | null. */
export function rowPick(svcs, presentOf) {
  const rows = svcs.filter((s) => s && s.feeder).map((s) => ({ svc: s, gone: presentOf(s) === false, lv: assignRow(s, presentOf(s)) }));
  if (!rows.length) return null;
  const worst = (r) => Math.max(RANK[r.lv.device] || 0, RANK[r.lv.name] || 0);
  rows.sort((a, b) => (b.gone - a.gone) || (worst(b) - worst(a)));
  return { ...rows[0], more: rows.length - 1 };
}

/** The ASSIGN card: its worst row, as the CORE card's rule; a device gone
 *  amber; nothing that counts, no state. Services: those connected (feeder)
 *  or reaching out alone (Winlink on the internet: `alone`). */
export function assignState(services, alone = new Set()) {
  const levels = services.filter((s) => (s.feeder || alone.has(s.id)) && s.installed && !s.automatic)
    .map((s) => (s.state === 'no_device' ? 'warn' : levelOf(s))).filter(Boolean);
  if (!levels.length) return null;
  return levels.includes('down') ? 'down' : levels.includes('warn') ? 'warn' : 'up';
}

/** The ids of the services whose row in hardware.services changed since the last
 *  picture (new ones included): only their cards blink, so a blink is a card's own
 *  news, never "the station sent its list". */
export function changedServices(before, after) {
  const was = new Map((before || []).map((s) => [s.id, JSON.stringify(s)]));
  return (after || []).filter((s) => was.get(s.id) !== JSON.stringify(s)).map((s) => s.id);
}
