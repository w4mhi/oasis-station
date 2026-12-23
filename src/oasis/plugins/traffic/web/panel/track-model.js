// An aircraft's track as data (track.js draws it): each
// record placed on the scope in the station's unit (mi or km) from the station, its
// vertical speed, the gaps where nothing was heard, and the flight's phases.

// The recorder keeps a record at least every 60 s while an aircraft is
// heard (recorder.KEEP_S): a longer silence is a gap in reception.
export const GAP_S = 90;
// The same airframe is kept across days: a silence this long starts another
// flight (at ~350 mph an aircraft is out of range in 10 minutes; the maintainer).
export const FLIGHT_S = 1200;
// An altitude this far from the median of its neighbours is a bad decode
// (A5E29A on .46: 23,125 ft and 450 ft once each, in a steady climb through 10,700).
export const SPIKE_FT = 1500;
const SPIKE_SPAN = 2;               // neighbours each side the median is taken over
// A new position farther than this from the last one is impossible: twice the
// reported ground speed over the time between them, plus slack for when the
// records were stamped (they arrive in bursts, 0.5 s apart and less).
const GATE_FACTOR = 2;
const GATE_SLACK_KM = 1;
const ASSUMED_KT = 600;             // when no ground speed was heard
export const PHASE_FPM = 300;       // slower than this, up or down, is level
export const MIN_PHASE_S = 30;      // a shorter run is folded into the one before
const VS_WINDOW_S = 20;             // vertical speed from altitude, when ADS-B gave none
export const KM_PER = { mi: 1.609344, km: 1 };    // never nautical miles (2026-10-05)
const RANGES = [5, 10, 20, 40, 60, 80, 120, 160, 200, 250];
const STEPS = { 5: 1, 10: 2, 20: 5, 40: 10, 60: 10, 80: 20, 120: 20, 160: 40, 200: 50, 250: 50 };

const num = (v) => typeof v === 'number' && Number.isFinite(v);
const rad = (d) => (d * Math.PI) / 180;

export const ranges = () => RANGES.slice();
export const ringStep = (range) => STEPS[range] || range / 5;
export const rangeFor = (d) => RANGES.find((r) => r >= d * 1.05) || RANGES[RANGES.length - 1];

// Vertical speed from the altitude VS_WINDOW_S back, never across a gap.
function derivedVs(recs, i) {
  const r = recs[i];
  if (!num(r.alt_ft)) return null;
  for (let j = i - 1; j >= 0; j--) {
    if (recs[j + 1].t - recs[j].t > GAP_S || !num(recs[j].alt_ft)) return null;
    if (r.t - recs[j].t >= VS_WINDOW_S) return Math.round(((r.alt_ft - recs[j].alt_ft) / (r.t - recs[j].t)) * 60);
  }
  return null;
}

// Records (oldest first) -> flights, each a run of records with no silence
// longer than FLIGHT_S, oldest first.
export function flights(recs) {
  const out = [];
  recs.forEach((r, i) => {
    if (i === 0 || r.t - recs[i - 1].t > FLIGHT_S) out.push([]);
    out[out.length - 1].push(r);
  });
  return out;
}

const median = (xs) => {
  const v = xs.slice().sort((a, b) => a - b);
  return v.length % 2 ? v[(v.length - 1) / 2] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2;
};

function km(a, b) {
  const p1 = rad(a.lat), p2 = rad(b.lat), dp = p2 - p1, dl = rad(b.lon - a.lon);
  const h = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

// One flight's records as the scope should draw them, never written back:
//  - an altitude spike (SPIKE_FT from the median of its window) takes the
//    median; raw_alt keeps what was heard, for the table
//  - a position is the path's only when it is new: dump1090 repeats the last
//    one on records that brought only altitude or speed (a third of A5E29A's),
//    which froze the path and then jumped it (stale)
//  - a new position no aircraft could have reached is left out (outlier)
export function clean(recs) {
  const alts = recs.map((r, i) => i).filter((i) => num(recs[i].alt_ft));
  const at = new Map(alts.map((i, k) => [i, k]));
  let last = null;
  return recs.map((r, i) => {
    const c = { ...r, raw_alt: r.alt_ft };
    const k = at.get(i);
    if (k != null) {
      // the window holds the reading itself: two neighbours alone, one of them a
      // spike, would move a good reading (a Hampel filter's form)
      const near = alts.slice(Math.max(0, k - SPIKE_SPAN), k + 1 + SPIKE_SPAN);
      if (near.length >= 3) {
        const m = median(near.map((j) => recs[j].alt_ft));
        if (Math.abs(r.alt_ft - m) > SPIKE_FT) { c.alt_ft = m; c.alt_spike = true; }
      }
    }
    if (num(r.lat) && num(r.lon)) {
      if (last && r.lat === last.lat && r.lon === last.lon) c.stale = true;
      else if (last) {
        const kt = num(r.speed_kt) ? r.speed_kt : ASSUMED_KT;
        const reach = (GATE_FACTOR * kt * 1.852 * Math.max(0, r.t - last.t)) / 3600 + GATE_SLACK_KM;
        if (km(last, r) > reach) c.outlier = true;
      }
      if (!c.stale && !c.outlier) last = r;
    }
    return c;
  });
}

// Records (oldest first) -> points: x east and y north in `unit` (mi or km) from
// the station (or the first position, when the station has none), the distance
// and bearing from it, vs (ft/min), whether a gap in records comes before
// (gap: the profile) and whether the path reaches it across a gap (pgap: no
// new position for GAP_S, a stale run included). A stale or outlier position
// is not the path's: it has no x, y (a stale one keeps its distance and bearing).
export function prepare(recs, station, unit = 'mi') {
  const R = 6371 / (KM_PER[unit] || KM_PER.mi);
  const first = recs.find((r) => num(r.lat) && num(r.lon));
  const o = station && num(station.lat) && num(station.lon) ? station : first || null;
  const kx = o ? rad(1) * R * Math.cos(rad(o.lat)) : 0;
  const ky = rad(1) * R;
  let lastPos = null;
  return recs.map((r, i) => {
    const p = { ...r, i, gap: i > 0 && r.t - recs[i - 1].t > GAP_S };
    p.vs = num(r.vrate_fpm) ? r.vrate_fpm : derivedVs(recs, i);
    if (o && num(r.lat) && num(r.lon) && !r.outlier) {
      const x = (r.lon - o.lon) * kx, y = (r.lat - o.lat) * ky;
      // A stale position is still where it was last seen: its distance and bearing hold,
      // only the path leaves it out (no x, y).
      p.dist = Math.hypot(x, y);
      p.brg = ((Math.atan2(x, y) * 180) / Math.PI + 360) % 360;
      if (!r.stale) {
        p.x = x; p.y = y;
        p.pgap = lastPos != null && r.t - lastPos > GAP_S;
        lastPos = r.t;
      }
    }
    return p;
  });
}

export const phaseOf = (vs) => (!num(vs) ? 'level' : vs > PHASE_FPM ? 'climb' : vs < -PHASE_FPM ? 'descent' : 'level');

// The flight's phases, [{phase, a, b}] by point index, each point's .phase
// set. A run shorter than MIN_PHASE_S (a bump in the vertical speed) is
// folded into the run before it.
export function phases(pts) {
  let runs = [];
  pts.forEach((p, i) => {
    const ph = phaseOf(p.vs);
    const last = runs[runs.length - 1];
    if (last && last.phase === ph) last.b = i;
    else runs.push({ phase: ph, a: i, b: i });
  });
  // a run lasts until the next one starts
  const long = (s) => pts[Math.min(s.b + 1, pts.length - 1)].t - pts[s.a].t >= MIN_PHASE_S;
  runs = runs.reduce((out, s) => {
    const last = out[out.length - 1];
    if (last && (!long(s) || last.phase === s.phase)) last.b = s.b;
    else out.push({ ...s });
    return out;
  }, []);
  // a short first run takes the phase of the one after it
  if (runs.length > 1 && !long(runs[0])) runs.splice(0, 2, { ...runs[1], a: 0 });
  runs = runs.reduce((out, s) => {
    const last = out[out.length - 1];
    if (last && last.phase === s.phase) last.b = s.b; else out.push(s);
    return out;
  }, []);
  runs.forEach((s) => { for (let i = s.a; i <= s.b; i++) pts[i].phase = s.phase; });
  return runs;
}

// The altitude a data block shows: hundreds of feet, three digits (FL360 -> 360).
export const flText = (ft) => String(Math.max(0, Math.round(ft / 100))).padStart(3, '0');
