// Setup's decisions, kept apart from the panel so they can be tested: what the
// ticks change, the word and colour each feature line shows, the group counts
// and what the station can run.

// Every row the page draws: the features, each followed by its options.
export function flatten(features) {
  return features.flatMap((f) => [f, ...(f.options || []).map((o) => ({ ...o, group: f.group, parent: f.id }))]);
}

// The switches against what is installed: what the operator asks for.
export function changes(rows, want) {
  const install = [];
  const remove = [];
  rows.forEach((r) => {
    if (!want.has(r.id)) return;
    if (want.get(r.id) && !r.installed) install.push(r.id);
    if (!want.get(r.id) && r.installed) remove.push(r.id);
  });
  return { install, remove };
}

// What a feature cannot be installed beside that is here or on its way: the
// titles of its conflicts installed, queued to install, or chosen to install.
export function blockedBy(row, rows, { want = new Map(), plan = null } = {}) {
  if (row.installed) return [];
  const coming = new Set([...(plan ? plan.install.map((i) => i.id) : []), ...[...want].filter(([, on]) => on).map(([id]) => id)]);
  return (row.conflicts || []).map((id) => rows.find((r) => r.id === id))
    .filter((r) => r && (r.installed || coming.has(r.id))).map((r) => r.title);
}

// The row's action button: install, remove, cancel (undo what the operator
// queued), or none: a queue running, a feature this station cannot have, one
// that follows others (installed for them, or pulled into the queue by one).
export function action(row, { want = new Map(), plan = null, running = null } = {}) {
  if (running || row.future || !row.available) return null;
  if (want.has(row.id)) return 'cancel';
  if ((row.blocked || []).length) return null;
  const queued = plan && [...plan.install, ...plan.remove].some((i) => i.id === row.id);
  if (queued || (row.pulled && row.installed)) return null;
  return row.installed ? 'remove' : 'install';
}

// [state, text key]: the state is the row's colour (css data-state), the key its word.
export function rowState(row, { plan = null, now = null, failed = new Set() } = {}) {
  if (now && now.feature === row.id) {
    return ['running', now.action === 'remove' ? 'setup.state.removing' : now.action === 'update' ? 'setup.state.updating' : 'setup.state.installing'];
  }
  if (row.future) return ['future', 'setup.state.future'];
  if (failed.has(row.id)) return ['failed', 'setup.state.failed'];
  if (!row.available) return ['unavailable', 'setup.state.unavailable'];
  if ((row.blocked || []).length && !row.installed) return ['unavailable', 'setup.state.conflict'];
  if (plan && plan.remove.some((i) => i.id === row.id)) return ['drop', 'setup.state.to_remove'];
  if (plan && plan.install.some((i) => i.id === row.id)) return ['add', 'setup.state.to_install'];
  if (row.installed && (row.missing || []).length) return ['attention', 'setup.state.needs_setup'];
  if (row.installed && (row.updates || []).length) return ['update', 'setup.state.update'];
  if (row.installed && row.pulled) return ['pulled', 'setup.state.installed'];
  if (row.installed) return ['installed', 'setup.state.installed'];
  return ['available', 'setup.state.not_installed'];
}

// The installed features (options too) an update waits for.
export const updatable = (rows) => rows.filter((r) => r.installed && (r.updates || []).length);

// A finished job's line: red failed; amber installed but its settings still lack something; else green.
export function outcome(id, st) {
  if (!st.outcome || !st.outcome.has(id)) return null;
  if (!st.outcome.get(id)) return 'failed';
  const row = (st.rows || []).find((r) => r.id === id);
  return row && row.installed && (row.missing || []).length ? 'attention' : 'installed';
}

export function groupCounts(rows, group) {
  const fs = rows.filter((r) => r.group === group && !r.future);      // planned hardware is not counted
  return { on: fs.filter((r) => r.installed).length, total: fs.length,
           attention: fs.some((r) => r.installed && (r.missing || []).length) };
}

// What this station can run (GET /api/setup/hardware) against oasis-state's
// hardware.devices (null: not heard yet). A kind: seen (detected now), offer
// (detected, the feature that brings it not installed) or known (supported,
// none here). A service: locked (none of its hardware here), unlocked (some is,
// its feature not installed) or ready (both).
export function hardwareRows(kinds, devices) {
  return kinds.map((k) => {
    const here = (devices || []).filter((d) => d.kind === k.kind && d.present === true);
    const state = !here.length ? 'known' : k.feature_installed ? 'seen' : 'offer';
    return { ...k, state, count: here.length, labels: here.map((d) => d.label).filter(Boolean) };
  });
}

export function canRun(services, kinds, devices) {
  const byKind = new Map(hardwareRows(kinds, devices).map((k) => [k.kind, k]));
  const rows = services.map((s) => {
    const hw = s.kinds.map((k) => byKind.get(k)).filter(Boolean);
    const here = hw.filter((k) => k.state !== 'known');
    return { ...s, hw, state: !here.length ? 'locked' : s.installed ? 'ready' : 'unlocked' };
  });
  const all = [...byKind.values()];
  return { rows, seen: all.filter((k) => k.state !== 'known').length, kinds: all.length,
           running: rows.filter((r) => r.state !== 'locked').length };
}

// A feature's tick: ticked when it is (or is to be) on the station; locked
// when the operator cannot move it (no action, and nothing of theirs to take back).
export function tick(row, st) {
  const planned = st.plan && st.plan.install.some((i) => i.id === row.id);
  const dropped = st.plan && st.plan.remove.some((i) => i.id === row.id);
  const on = st.want && st.want.has(row.id) ? st.want.get(row.id) : (row.installed && !dropped) || Boolean(planned);
  return { on, locked: !action(row, st) };
}

// A tick pressed: what the operator asked is taken back, or the feature asked for the other way.
export function press(row, want) {
  if (want.has(row.id)) want.delete(row.id);
  else want.set(row.id, !row.installed);
}

// A feature's short name in a tag: no maker in brackets, no trailing HAT ("DRAWS HAT (NW Digital Radio)" -> "DRAWS").
export const shortName = (title) => String(title).replace(/ \(.*\)/, '').replace(/ HAT$/, '');

// What UPDATE ALL stops, by short title: the features it updates, then those they interrupt, each once.
export function updateNames(rows) {
  const up = updatable(rows);
  return [...new Set([...up.map((r) => r.title), ...up.flatMap((r) => r.update_interrupts || [])].map(shortName))];
}

// The feature that raises the station's own hotspot (capability wifi_fallback): Wi-Fi's, never a line in the list.
export const offlineAccess = (rows) => rows.find((r) => (r.capabilities || []).includes('wifi_fallback')) || null;

// Services one route feeds together (co-tenants: Winlink and the RMS gateway) are one row, their hardware joined.
export function joinCotenants(rows) {
  const out = [];
  const taken = new Set();
  rows.forEach((r) => {
    if (taken.has(r.id)) return;
    const mates = rows.filter((o) => o !== r && (r.cotenants || []).includes(o.id));
    mates.forEach((m) => taken.add(m.id));
    if (!mates.length) { out.push(r); return; }
    const all = [r, ...mates];
    const hw = [...new Set(all.flatMap((x) => x.hw))];
    const order = ['ready', 'unlocked', 'locked'];
    const state = order.find((s) => all.some((x) => x.state === s));
    out.push({ ...r, title: all.map((x) => x.title).join(' / '), hw, state });
  });
  return out;
}

// A group's lines in reading order: by name, a name that starts with a model
// number after the named ones (52Pi under RGB), planned hardware last; an option under its feature.
export function ordered(rows) {
  const key = (r) => [r.future ? 1 : 0, /^\d/.test(r.title) ? 1 : 0, r.title.toLowerCase()];
  const cmp = (a, b) => {
    const [x, y] = [key(a), key(b)];
    return x[0] - y[0] || x[1] - y[1] || x[2].localeCompare(y[2]);
  };
  return rows.filter((r) => !r.parent).sort(cmp).flatMap((r) => [r, ...rows.filter((o) => o.parent === r.id)]);
}
