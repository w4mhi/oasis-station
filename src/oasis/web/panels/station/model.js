// STATION's model, apart from the drawing: which lines to draw, in which lane,
// what a port can feed, and what a connection would displace. Pure, so a test
// can hold it to the catalogue's rules (tests/js/station-model.test.mjs).
//
// Inputs: the catalogue (GET /api/hardware), the devices (hardware.devices)
// and the services (hardware.services), as oasis-state publishes them.

// Lanes by family, in the order of the services they mostly feed. A board goes
// in the lane of its first part (the DRAWS HAT is a radio interface).
export const LANES = [
  { id: 'sdr', families: ['sdr'] },
  { id: 'tnc', families: ['tnc', 'radio', 'board'] },
  { id: 'gps', families: ['gps'] },
];

function laneOf(cat, kind) {
  const spec = cat.kinds[kind];
  const family = spec.family === 'board' ? cat.kinds[spec.parts[0]].family : spec.family;
  return LANES.find((l) => l.families.includes(family)).id;
}

// The ports a device line opens into: its own, or, for a board, every part's.
// [{device, port, kind, single}] where single means the part has one port.
function portsOf(cat, row, rows) {
  const spec = cat.kinds[row.kind];
  if (spec.family !== 'board') return (spec.ports || []).map((p) => ({ device: row.id, port: p.id, kind: row.kind }));
  return spec.parts.flatMap((part) => {
    const partRow = rows.find((r) => r.parent === row.id && r.kind === part);
    const ports = cat.kinds[part].ports || [];
    return partRow ? ports.map((p) => ({ device: partRow.id, port: p.id, kind: part, single: ports.length === 1 })) : [];
  });
}

// [{lane, lines: [{kind, row|null (not detected), ports}]}]: every kind the
// catalogue supports, real devices first, one dim line for a kind not detected.
export function lanes(cat, rows, hideGhosts) {
  const out = LANES.map((l) => ({ lane: l.id, lines: [] }));
  Object.entries(cat.kinds).forEach(([kind, spec]) => {
    if (spec.part_of) return;                               // drawn under its board
    const lane = out.find((l) => l.lane === laneOf(cat, kind));
    // DETECTED (the default, 2026-10-23) leaves out the absent too: only what is plugged in.
    const mine = rows.filter((r) => r.kind === kind && !r.parent && !(hideGhosts && r.present === false));
    if (mine.length) mine.forEach((row) => lane.lines.push({ kind, row, ports: portsOf(cat, row, rows) }));
    else if (!hideGhosts) lane.lines.push({ kind, row: null, ports: [] });
  });
  return out.filter((l) => l.lines.length);
}

// The routes a port offers: [[service, ...]], from the catalogue.
export function routesOf(cat, kind, port) {
  const p = (cat.kinds[kind].ports || []).find((x) => x.id === port);
  return p ? p.routes.map((r) => (Array.isArray(r.service) ? r.service : [r.service])) : [];
}

// The panel a port waits on: its required setting is still at its default and is
// edited elsewhere (a DigiRig's CAT: RADIO's SETUP sets the radio and connects it). Else null.
export function waitsOn(cat, kind, port, params) {
  const spec = cat.kinds[kind] || {}, p = (spec.ports || []).find((x) => x.id === port);
  const req = p && p.requires, def = req && (spec.params || {})[req];
  if (!def || !def.editor) return null;
  return ((params || {})[req] ?? def.default) === def.default ? def.editor : null;
}

// A port whose every route is an automatic service (a GPS into gpsd): drawn
// with no connect. A port with no routes yet is not one.
export function automaticOnly(routes, isAuto) {
  return routes.length > 0 && routes.every(isAuto);
}

// The route connecting a service to a port means, given what the port holds:
// joined with it when the two make a shared route the port offers (the RMS
// gateway joining Pat on one radio), else the service on its own. The same
// rule as the server's (common/hardware.py route_for).
export function routeFor(cat, kind, port, held, service) {
  const offered = routesOf(cat, kind, port);
  if (held && !held.includes(service)) {
    const joined = new Set([...held, service]);
    const both = offered.find((r) => r.length === joined.size && r.every((s) => joined.has(s)));
    if (both) return both;
  }
  return offered.find((r) => r.length === 1 && r[0] === service) || offered.find((r) => r.includes(service)) || null;
}

// The service a route is drawn to: its first (Winlink, with the gateway beside it).
export const targetOf = (route) => route[0];

// The wires a route is drawn with: co-tenants (Winlink and its gateway) share one, meeting between
// their boxes; a service that only runs with a link of the chain (APRS on an RT-950) has its own.
export function wires(cat, kind, route) {
  const own = Object.keys(((cat.kinds[kind] || {}).chain || {}).links || {});
  const together = route.filter((s) => !own.includes(s));
  return [...(together.length ? [together] : []), ...route.filter((s) => own.includes(s)).map((s) => [s])];
}

export function feeders(services) {
  const out = {};
  services.forEach((s) => { if (s.feeder && !s.via) out[s.id] = s.feeder; });
  return out;
}

// The other ports on the same wire (a serial cable's CAT and KISS), as common/hardware.py shared_ports.
export function sharedPorts(cat, kind, port) {
  const ports = (cat && cat.kinds[kind] && cat.kinds[kind].ports) || [];
  const me = ports.find((p) => p.id === port);
  return ports.filter((p) => p.id !== port && (p.shares === port || (me && me.shares === p.id))).map((p) => p.id);
}

// What connecting device:port to route would undo, so the operator reads it
// before saying yes: [{what: 'loses'|'moves'|'excluded', service, from}].
export function displaced(rows, services, device, port, route, cat = null) {
  const out = [];
  const row = rows.find((r) => r.id === device);
  const held = row && row.assignments ? row.assignments[port] : null;
  const lost = held ? held.filter((svc) => !route.includes(svc)) : [];
  if (lost.length) out.push({ what: 'loses', service: lost[0] });
  sharedPorts(cat, row && row.kind, port).forEach((other) => {       // the same wire: one or the other
    const there = row.assignments ? row.assignments[other] : null;
    if (there) out.push({ what: 'loses', service: there[0] });
  });
  const fed = feeders(services);
  route.forEach((svc) => {
    const f = fed[svc];
    if (f && !(f.device === device && f.port === port)) out.push({ what: 'moves', service: svc, from: f });
    const spec = services.find((s) => s.id === svc);
    (spec ? spec.excludes : []).forEach((x) => { if (fed[x]) out.push({ what: 'excluded', service: x, from: fed[x] }); });
  });
  return out;
}

// The colour of a path: green running, or blue when the operator finishes the
// connection inside the service (GrayWolf's own radio settings); red stopped
// against the operator's wish (on its own, retrying); off, dim, when the
// operator stopped it: a choice, not an error (2026-10-07).
export function pathClass(svc) {
  if (!svc) return 'idle';
  if (svc.state === 'active') return svc.connect_inside && svc.feeder && !svc.via ? 'inside' : 'active';
  if (svc.state === 'stopped' && svc.running === false) return 'off';
  return { stopped: 'stopped', no_device: 'gone', not_installed: 'idle', unknown: 'idle', starting: 'idle',
    retrying: 'stopped', paused: 'paused', waiting: 'paused', renaming: 'paused', updating: 'paused', silent: 'paused' }[svc.state] || 'idle';
}

// An RTL-SDR's settings are set in BENCH only: STATION reads them in one line.
export const BENCH_SET = ['rtl-sdr'];

export function settingsLine(params, t) {
  const p = params || {};
  const gain = String(p.gain ?? 'auto').toLowerCase() === 'auto' ? t('station.view.param.auto')
    : t('station.view.sdr.db', { v: Number(p.gain).toFixed(1) });
  const fir = p.fir == null || p.fir === 'off' ? t('station.view.param.off') : String(p.fir);
  const vol = Number.isFinite(Number(p.vol)) && p.vol !== null ? Number(p.vol).toFixed(2) : '1.00';
  return t('station.view.sdr.line', { gain, ppm: Number(p.ppm) || 0, fir, vol });
}

// RENAME (rename.js): a kind whose plugin rewrites its serial, and the dongles by USB socket.
export const SERIAL = /^[A-Za-z0-9]{1,16}$/;

/** The kind's plugin when it can rename and is installed, else null. */
export function renamer(cat, kind, installed) {
  const spec = cat && cat.kinds && cat.kinds[kind];
  return spec && spec.rename && spec.plugin && installed.has(spec.plugin) ? spec.plugin : null;
}

/** The socket a serial is in, when exactly one dongle answers with it. */
export function portOf(ports, serial) {
  const found = (ports || []).filter((p) => p.serial === serial);
  return found.length === 1 ? found[0].port : null;
}

/** The sockets whose dongles share a serial, grouped: [{serial, ports}]. */
export function twins(ports) {
  const by = new Map();
  for (const p of ports || []) if (p.twins) by.set(p.serial, [...(by.get(p.serial) || []), p.port]);
  return [...by].map(([serial, list]) => ({ serial, ports: list }));
}
