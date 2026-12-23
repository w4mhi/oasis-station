// The map's lines, as data (old oasis's): a station's RF path, the auto-path
// of the stations just heard, an aircraft's fading trail, a station's track.
// No DOM, no MapLibre, no texts: lines.js draws.

export const AUTO_S = 60;                // auto-path: the stations heard within this
export const TRAIL_MAX = 200;            // points a trail keeps
export const TRAIL_FADE_MS = 12000;      // a trail fades this long after its aircraft is lost
export const TRAIL_OPACITY = 0.85;

const located = (r) => typeof r?.lat === 'number' && typeof r?.lon === 'number';
const isAprs = (r) => r.type === 'station' || r.type === 'object';
const collection = (features) => ({ type: 'FeatureCollection', features });
const line = (coordinates, properties = {}) => ({ type: 'Feature', geometry: { type: 'LineString', coordinates }, properties });
const point = (coordinates, properties) => ({ type: 'Feature', geometry: { type: 'Point', coordinates }, properties });

// {CALL: row} of the located APRS stations, for finding a path's digipeaters.
export function byCall(rows) {
  const out = {};
  rows.forEach((r) => { if (isAprs(r) && located(r) && r.call) out[String(r.call).toUpperCase()] = r; });
  return out;
}

// A station's RF path: from it through each digipeater that relayed the packet
// ("CALL*") and is on the map, in order. One not on the map (an alias, or a call
// not heard) is bridged over; the last plotted is the receiver. Nothing relayed
// it and the station is known: a straight line home, in its source's colour.
// {features, hops, used, skipped, direct}; null without a position, or with no
// path known (a record from before the source carried it): no line rather than a wrong one.
export function pathOf(row, calls, home, me = '') {
  if (!located(row) || !Array.isArray(row.path)) return null;
  const nodes = [{ ll: [row.lon, row.lat], label: row.call }];
  let used = 0, skipped = 0;
  (row.path || []).forEach((raw) => {
    const h = String(raw);
    if (!h.endsWith('*')) return;
    used += 1;
    const hit = calls[h.slice(0, -1).toUpperCase()];
    if (!hit) { skipped += 1; return; }
    nodes.push({ ll: [hit.lon, hit.lat], label: hit.call });
  });
  const src = row.via === 'is' ? 'is' : 'rf';
  const features = [];
  if (nodes.length >= 2) features.push(line(nodes.map((n) => n.ll), { src }));
  nodes.slice(1).forEach((n, i) => features.push(point(n.ll, { kind: i === nodes.length - 2 ? 'receiver' : 'hop', label: n.label, src })));
  if (nodes.length < 2 && used) features.push(point(nodes[0].ll, { kind: 'incomplete', label: '?' }));
  let direct = null;
  if (!used && home && String(row.call || '').toUpperCase() !== String(me).toUpperCase()) {
    direct = src;
    features.push(line([nodes[0].ll, [home.lon, home.lat]], { src, kind: 'direct' }));
  }
  return { features, hops: nodes.length - 1, used, skipped, direct };
}

// Auto-path: the located APRS stations heard within AUTO_S, or the newest one when none is.
export function autoRows(rows, now) {
  const aprs = rows.filter((r) => isAprs(r) && located(r));
  const fresh = aprs.filter((r) => now - r.heard_at <= AUTO_S);
  if (fresh.length) return fresh;
  const newest = aprs.reduce((a, r) => (!a || r.heard_at > a.heard_at ? r : a), null);
  return newest ? [newest] : [];
}

// Every path of these rows in one collection; a point shared by several drawn once.
export function pathsOf(rows, calls, home, me) {
  const seen = new Set();
  const out = [];
  rows.forEach((r) => (pathOf(r, calls, home, me)?.features || []).forEach((f) => {
    if (f.geometry.type === 'Point') {
      const k = `${f.geometry.coordinates}|${f.properties.kind}|${f.properties.label}`;
      if (seen.has(k)) return;
      seen.add(k);
    }
    out.push(f);
  }));
  return collection(out);
}

// A station's track from its records: within the window (minutes, 0: all), oldest first,
// ending at where it is now. Fewer than two positions: no track.
export function trackOf(records, row, minutes, now) {
  const since = minutes ? now - minutes * 60 : -Infinity;
  const pts = (records || []).filter((r) => located(r) && r.t >= since).map((r) => [r.lon, r.lat]);
  if (located(row)) {
    const last = pts[pts.length - 1];
    if (!last || last[0] !== row.lon || last[1] !== row.lat) pts.push([row.lon, row.lat]);
  }
  if (pts.length < 2) return { n: pts.length, data: collection([]) };
  return { n: pts.length, data: collection([line(pts),
    ...pts.map((ll, i) => point(ll, { latest: i === pts.length - 1 ? 1 : 0 }))]) };
}

// The aircraft's trails: a point each time one moves, in its altitude's colour
// (the colour from that point on); an aircraft no longer drawn fades out, then goes.
export function createTrails() {
  const trails = new Map();          // key -> {pts: [{ll, colour}], fading: ms or 0}
  return {
    // planes: the aircraft drawn now; colourOf(row) their colour.
    update(planes, colourOf, nowMs) {
      const live = new Set();
      planes.filter(located).forEach((a) => {
        live.add(a.key);
        const t = trails.get(a.key) || { pts: [], fading: 0 };
        trails.set(a.key, t);
        const last = t.pts[t.pts.length - 1];
        if (!last || last.ll[0] !== a.lon || last.ll[1] !== a.lat) {
          t.pts.push({ ll: [a.lon, a.lat], colour: colourOf(a) });
          if (t.pts.length > TRAIL_MAX) t.pts.shift();
        }
        t.fading = 0;
      });
      trails.forEach((t, k) => { if (!live.has(k) && !t.fading) t.fading = nowMs; });
    },
    fading: () => [...trails.values()].some((t) => t.fading),
    // One line per run of one colour; consecutive runs share their boundary point.
    features(nowMs) {
      const out = [];
      trails.forEach((t, k) => {
        let opacity = TRAIL_OPACITY;
        if (t.fading) {
          opacity = TRAIL_OPACITY * (1 - (nowMs - t.fading) / TRAIL_FADE_MS);
          if (opacity <= 0) { trails.delete(k); return; }
        }
        for (let i = 0; i < t.pts.length - 1;) {
          let j = i;
          while (j < t.pts.length - 1 && t.pts[j].colour === t.pts[i].colour) j += 1;
          out.push(line(t.pts.slice(i, j + 1).map((p) => p.ll), { colour: t.pts[i].colour, opacity }));
          i = j;
        }
      });
      return collection(out);
    },
  };
}

// A #rrggbb a fraction f of its brightness: a trail is its aircraft's colour, dimmer.
export function darken(hex, f = 0.6) {
  const m = /^#([0-9a-f]{6})$/i.exec(hex || '');
  if (!m) return hex;
  const n = parseInt(m[1], 16);
  return `#${[16, 8, 0].map((s) => Math.round(((n >> s) & 255) * f).toString(16).padStart(2, '0')).join('')}`;
}

// Coverage (old oasis's "Gate coverage"): a line from every station drawn to the last
// digipeater that relayed it ("CALL*") and is on the map, so the relays' reach shows
// as fans. {data, relays: [{call, n}] most first}; off: the relays turned off.
export function coverageOf(rows, calls, off = new Set()) {
  const features = [];
  const relays = new Map();
  rows.filter((r) => isAprs(r) && located(r)).forEach((r) => {
    let relay = null;
    (r.path || []).forEach((h) => {
      const s = String(h);
      if (s.endsWith('*') && calls[s.slice(0, -1).toUpperCase()]) relay = calls[s.slice(0, -1).toUpperCase()];
    });
    if (!relay || relay.key === r.key) return;
    const call = relay.call;
    if (!relays.has(call)) relays.set(call, { call, n: 0, ll: [relay.lon, relay.lat] });
    relays.get(call).n += 1;
    if (!off.has(call)) features.push(line([[r.lon, r.lat], [relay.lon, relay.lat]]));
  });
  const list = [...relays.values()].sort((a, b) => b.n - a.n || a.call.localeCompare(b.call));
  list.filter((x) => !off.has(x.call)).forEach((x) => features.push(point(x.ll, { kind: 'relay', label: x.call })));
  return { data: collection(features), relays: list.map(({ call, n }) => ({ call, n })) };
}
