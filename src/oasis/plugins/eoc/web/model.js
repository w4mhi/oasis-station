// Each incident is a station-ordered stream. A placement updates a marker by name.
export function board(events, reports = new Map(), now = 0, minutes = 0) {
  let overlay = '', redrawAt = Infinity;
  const teams = new Map(), people = new Map(), places = new Map(), watch = new Map(), messages = [];
  const outbound = new Map();
  for (const e of events) {
    if (e.kind === 'start') {
      teams.clear();
      people.clear();
      places.clear();
      watch.clear();
      messages.length = 0;
      outbound.clear();
      overlay = '';
    }
    if (e.kind === 'overlay') overlay = e.text;
    const key = e.text.toUpperCase();
    if (e.kind === 'follow') people.set(key, { text: key, call: key, linked: e.at, seq: e.seq });
    if (e.kind === 'unfollow') people.delete(key);
    if (e.kind === 'team') {
      const team = teams.get(key) || { text: e.text, state: 'free' };
      if (e.lat != null) Object.assign(team, { lat: e.lat, lon: e.lon });
      if (e.lat != null && e.at != null) Object.assign(team, { fixed: e.at, source: 'voice' });
      teams.set(key, team);
    }
    if (e.kind === 'remove_team') teams.delete(key);
    if (e.kind === 'assign') Object.assign(teams.get(key), { state: 'route', zone: e.zone, assigned: e.at });
    if (['route', 'site', 'free', 'voice'].includes(e.kind) && teams.has(key)) {
      const team = teams.get(key);
      if (e.kind === 'voice') team.heard = e.at;
      else team.state = e.kind;
      if (e.kind === 'free') {
        delete team.zone;
        team.assigned = e.at;
      }
    }
    if (e.kind === 'link') Object.assign(teams.get(key), { call: e.call, binding: e.seq, linked: e.at });
    if (e.kind === 'unlink') {
      delete teams.get(key).call;
      delete teams.get(key).binding;
    }
    if (e.kind === 'direct') {
      const msg = { ...e, status: 'unknown' };
      outbound.set(e.seq, msg);
      messages.push(msg);
    }
    if (e.kind === 'delivery' && outbound.has(e.ref)) {
      Object.assign(outbound.get(e.ref), { mid: e.mid, status: e.status });
    }
    if (e.kind === 'reply') messages.push(e);
    if (e.kind === 'place') places.set(key, e.duration ? { ...e, until: e.at + e.duration } : e);
    if (e.kind === 'move' && places.get(key)?.seq === e.ref) {
      places.set(key, { ...places.get(key), lat: e.lat, lon: e.lon, seq: e.seq });
    }
    if (e.kind === 'remove') places.delete(key);
    if (e.kind === 'watch') watch.set(e.seq, e);
    if (e.kind === 'ack') watch.delete(e.ref);
    if (e.kind === 'message') messages.push(e);
  }
  for (const [key, place] of places) {
    if (place.until <= now) places.delete(key);
    else if (place.until) redrawAt = Math.min(redrawAt, place.until);
  }
  for (const team of [...teams.values(), ...people.values()]) {
    if (!team.call) continue;
    team.track = [...(reports.get(team.call)?.values() || [])].sort((a, b) => a.heard_at - b.heard_at);
    const fix = team.track.at(-1);
    const lifetime = minutes ? Math.min(minutes, 4320) * 60 : 72 * 3600;
    const cutoff = minutes ? 0 : Math.max(team.linked || 0, team.assigned || 0);
    team.track = team.track.filter(p => p.heard_at >= cutoff && p.heard_at + lifetime > now);
    if (team.track.length) redrawAt = Math.min(redrawAt, team.track[0].heard_at + lifetime);
    if (!fix) continue;
    team.lastAprs = fix.heard_at;
    if (fix.heard_at > (team.fixed ?? 0)) {
      Object.assign(team, { lat: fix.lat, lon: fix.lon, fixed: fix.heard_at, source: fix.via || 'aprs' });
    }
  }
  return { teams, people, places, watch, messages, overlay, redrawAt };
}

export function coordinates(text, grid) {
  const pair = grid(text) || text.trim().split(/\s*,\s*|\s+/).map(Number);
  if (pair.length !== 2 || /^[,]|[,]$/.test(text.trim())) return null;
  const [lat, lon] = pair;
  return Math.abs(lat) <= 90 && Math.abs(lon) <= 180 ? { lat, lon } : null;
}

export function elapsed(seconds) {
  const n = Math.max(0, Math.floor(seconds));
  return [Math.floor(n / 3600), Math.floor(n / 60) % 60, n % 60].map(x => String(x).padStart(2, '0')).join(':');
}

export function remember(reports, row) {
  const track = reports.get(row?.call);
  if (!track || row.source !== 'aprs' || row.type !== 'station' ||
      !Number.isFinite(row.heard_at) || row.heard_at <= 0 ||
      !Number.isFinite(row.lat) || Math.abs(row.lat) > 90 ||
      !Number.isFinite(row.lon) || Math.abs(row.lon) > 180 || track.has(row.heard_at)) return false;
  track.set(row.heard_at, row);
  if (track.size > 5000) track.delete(Math.min(...track.keys()));
  return true;
}

export function compose(team, text, wall) {
  if (wall || !team?.binding || !team.call || !text.trim() || !/^[ -~]{1,67}$/.test(text) || /[{}|~]/.test(text)) return null;
  return { kind: 'direct', team: team.text, call: team.call, text: text.trim() };
}

function ring(points) {
  return Array.isArray(points) && points.length >= 4 &&
    points.every(p => Array.isArray(p) && Number.isFinite(p[0]) && Math.abs(p[0]) <= 180 &&
      Number.isFinite(p[1]) && Math.abs(p[1]) <= 90) &&
    JSON.stringify(points[0]) === JSON.stringify(points.at(-1));
}

export function polygons(data) {
  const zones = new Map();
  if (data?.type !== 'FeatureCollection' || !Array.isArray(data.features)) return zones;
  for (const feature of data.features) {
    const geometry = feature?.geometry;
    if (!['Polygon', 'MultiPolygon'].includes(geometry?.type)) continue;
    const parts = geometry.type === 'Polygon' ? [geometry.coordinates] : geometry.coordinates;
    if (feature.type !== 'Feature' || !Array.isArray(parts) || !parts.length ||
        !parts.every(p => Array.isArray(p) && p.length && p.every(ring))) return new Map();
    const p = feature.properties || {};
    const id = [p.zone, feature.id, p.id, p.name].find(v =>
      Number.isSafeInteger(v) || (typeof v === 'string' && v.trim()));
    if (id == null) continue;
    const key = String(id).trim();
    if (zones.has(key)) return new Map();
    const name = typeof p.name === 'string' && p.name.trim() || key;
    zones.set(key, { name, geometry });
  }
  return zones;
}

export function coverage(zones, teams, open) {
  return [...zones].map(([zone, { name, geometry }]) => {
    const assigned = [...teams.values()].filter(team => team.zone === zone);
    const state = assigned.some(team => team.state === 'site') ? 'site' : assigned.length ? 'route' : 'free';
    const label = name + ' · ' + (assigned.map(team => team.text).join(', ') || open);
    return { type: 'Feature', geometry, properties: { zone, label, state } };
  });
}

export function mapClick(wall, assigning, zone, point) {
  if (wall) return null;
  if (assigning) return zone ? { kind: 'assign', ...assigning, zone } : null;
  return { coords: point };
}
