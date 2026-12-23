// SURVEY's board, derived from the record's events (plugins/survey/store.py): pure, no DOM,
// shared by the panel and the speech module (speak.js), tested as data (tests/js).
// An event that does not apply to a team's state (LEFT twice, from two screens) is ignored.

export const RANK = { r: 3, a: 2, g: 1 };              // BLUE has none: it never colours an objective
export const COLOURS = ['r', 'a', 'g', 'b'];
// The casualties a team counts, by triage colour: red, yellow, green, striped (the deceased: the zebra
// band; the maintainer, 2026-11-06: never called "black"). k is only the key.
export const TALLY = ['r', 'a', 'g', 'k'];
const zero = () => ({ r: 0, a: 0, g: 0, k: 0 });
const add = (to, from) => { TALLY.forEach((c) => { to[c] += from[c] || 0; }); return to; };
/** A tally's worst colour, for a report's own: red with red or striped, then yellow, then green. */
export const tallyCol = (x) => (x.r || x.k ? 'r' : x.a ? 'a' : x.g ? 'g' : null);
export const tallyAny = (x) => Boolean(x && TALLY.some((c) => x[c] > 0));
export const PRESETS = {
  exercise: { travel: 5, survey: 25, report: null, wait: 5 },
  open: { travel: 5, survey: null, report: 10, wait: 5 },
};
// A plan's minute in seconds of the clock: 60. A test build may shorten it (1: a minute a second).
export const MINUTE_S = 60;
export const MODES = ['rotation', 'survey'];
// An objective's own colour, the operator's choice to tell the cards apart (2026-11-06): 16 hues
// from red to blue. Never a status: it marks the card's top and name and its OVERVIEW title,
// while the left edge stays the worst report's.
export const HUES = 16;
export const hue = (i) => (Number.isInteger(i) && i >= 0 && i < HUES ? `hsl(${Math.round((i * 240) / (HUES - 1))} 75% 60%)` : null);
export const LAMPS = 20;                                // every stage the same: 5 % an LED, a gap every quarter
// The words' keys, written out so the language files' check finds each one.
export const STAGE_KEY = { travel: 'survey.stage.travel', survey: 'survey.stage.survey', wait: 'survey.stage.wait' };

export const planOk = (p) => Boolean(p && p.travel) && Boolean(p.survey || p.report);
/** A team's plan: its objective's, taken at ASSIGN (the objective's own, else the survey's default). */
export const planOf = (team, def) => (team.asg && team.asg.ref && team.asg.ref.plan) || def;
/** An objective's plan: its own, else the default. */
export const objPlan = (obj, def) => (obj && obj.plan) || def;
/** The stages of an assignment: TRAVEL, SURVEY (its minutes or null: open), WAIT when planned. */
export const stages = (p) => [['travel', p.travel], ['survey', p.survey], ...(p.wait ? [['wait', p.wait]] : [])];

const worse = (a, b) => (RANK[b] && (!a || RANK[b] > RANK[a]) ? b : a);

/** The whole board from the events, in order. */
export function derive(events) {
  const objs = new Map();
  const teams = new Map();
  const log = [];
  const reports = new Map();
  let plan = null; let start = null; let end = null; let name = ''; let mode = 'rotation';
  const rename = (what, from, to) => {
    const map = what === 'obj' ? objs : teams;
    const v = map.get(from);
    if (!v) return;
    map.delete(from);
    v.name = to;
    map.set(to, v);
    for (const e of log) if (e[what] === from) e[what] = to;
    if (what === 'team') for (const r of reports.values()) if (r.team === from) r.team = to;
    for (const t of teams.values()) {
      if (what === 'obj') {
        if (t.asg && t.asg.obj === from) t.asg.obj = to;
        t.did.forEach((d) => { if (d.obj === from) d.obj = to; });
      }
    }
  };
  for (const ev of events) {
    const e = { ...ev };
    const tm = e.team ? teams.get(e.team) : null;
    switch (e.kind) {
      case 'name': name = e.name || ''; break;
      case 'obj': objs.set(e.obj, { name: e.obj, col: null, last: null, cleared: null, plan: null, colour: null }); break;
      case 'objcolour': { const o = objs.get(e.obj); if (o) o.colour = Number.isInteger(e.colour) ? e.colour : null; break; }
      case 'team': teams.set(e.team, { name: e.team, state: 'free', asg: null, duty: 0, since: e.t, did: [] }); break;
      case 'objplan': { const o = objs.get(e.obj); if (o) o.plan = e.plan || null; break; }
      case 'mode': if (MODES.includes(e.mode)) mode = e.mode; break;
      case 'rename': rename(e.what, e.from, e.to); break;
      case 'remove': (e.what === 'obj' ? objs : teams).delete(e.name); break;
      case 'plan': plan = e.plan; break;
      case 'startex': start = e.t; log.push(e); break;
      case 'endex': end = e.t; log.push(e); break;
      case 'assign':
        if (!tm || tm.state !== 'free' || !objs.has(e.obj)) continue;
        // ref: the objective itself, so its plan (locked at STARTEX) and a rename follow.
        tm.asg = { obj: e.obj, ref: objs.get(e.obj), stage: -1, t: e.t, worst: null, reports: 0 }; tm.state = 'asg'; log.push(e); break;
      case 'cancel':
        if (!tm || tm.state !== 'asg') continue;
        e.obj = tm.asg.obj; tm.asg = null; tm.state = 'free'; log.push(e); break;
      case 'left':
        if (!tm || tm.state !== 'asg') continue;
        e.obj = tm.asg.obj; Object.assign(tm.asg, { stage: 0, from: e.t, left: e.t }); tm.state = 'travel'; log.push(e); break;
      case 'arrived':
        if (!tm || tm.state !== 'travel') continue;
        e.obj = tm.asg.obj; e.travel = e.t - tm.asg.left;
        Object.assign(tm.asg, { stage: 1, from: e.t, arrived: e.t, contact: e.t }); tm.state = 'busy'; log.push(e); break;
      case 'done':
        if (!tm || tm.state !== 'busy') continue;
        e.obj = tm.asg.obj; e.survey = e.t - tm.asg.arrived;
        Object.assign(tm.asg, { stage: 2, from: e.t, done: e.t }); tm.state = 'wait'; log.push(e); break;
      case 'clear': {
        if (!tm || !['travel', 'busy', 'wait'].includes(tm.state)) continue;
        const a = tm.asg;
        Object.assign(e, { obj: a.obj, left: a.left, arrived: a.arrived ?? null, done: a.done ?? null });
        tm.did.push({ obj: a.obj, left: a.left, arrived: a.arrived ?? null, done: a.done ?? null, clear: e.t, col: a.worst, n: a.reports });
        tm.duty += e.t - a.left; tm.asg = null; tm.state = 'free'; tm.since = e.t;
        const o = objs.get(a.obj);
        if (o) o.cleared = { team: e.team, t: e.t };
        log.push(e); break;
      }
      case 'contact':
        if (!tm || !tm.asg || tm.state === 'asg') continue;
        e.obj = tm.asg.obj; e.timer = tm.state === 'busy' && Boolean(planOf(tm, plan)?.report);
        tm.asg.contact = e.t; log.push(e); break;
      case 'report': {
        if (!tm || !tm.asg) continue;
        e.obj = tm.asg.obj;
        tm.asg.contact = e.t; tm.asg.reports += 1;
        reports.set(e.seq, { e, team: tm.name, asg: tm.asg });
        log.push(e); break;
      }
      case 'retally': {                                    // a tally corrected; the first one stays as "was"
        const r = reports.get(e.id);
        if (!r || !r.e.tally) continue;
        if (!r.e.wasTally) r.e.wasTally = r.e.tally;
        r.e.tally = e.tally;
        if (JSON.stringify(r.e.wasTally) === JSON.stringify(e.tally)) delete r.e.wasTally;
        break;
      }
      case 'recolour': {
        const r = reports.get(e.id);
        if (!r) continue;
        if (r.e.col !== e.col) { if (!r.e.was) r.e.was = r.e.col; else if (r.e.was === e.col) delete r.e.was; r.e.col = e.col; }
        break;
      }
      default: break;
    }
  }
  // Colours last: a corrected report recolours its objective and its team's record.
  for (const o of objs.values()) { o.col = null; o.last = null; }
  for (const r of reports.values()) {
    const o = objs.get(r.e.obj);
    if (o) { o.col = worse(o.col, r.e.col); o.last = r.e; }
  }
  for (const t of teams.values()) {
    const cols = (obj, from, to) => [...reports.values()].filter((r) => r.team === t.name && r.e.obj === obj && r.e.t >= from && r.e.t <= to)
      .reduce((w, r) => worse(w, r.e.col), null);
    t.did.forEach((d) => { d.col = cols(d.obj, d.left, d.clear); });
    if (t.asg) t.asg.worst = cols(t.asg.obj, t.asg.t, Infinity);
  }
  return { objs, teams, log, plan, name, mode, counts: casualties(reports), ex: { start, end, on: Boolean(start && !end) } };
}

/** The casualties counted (the maintainer, 2026-11-06): each team's latest tally at an objective
 *  (a newer one replaces it), plus 1 for each plain RED, YELLOW or GREEN message; BLUE counts
 *  nothing. An objective adds up what every team found there; the total, every objective's.
 *  {pair: Map "team\u0001obj" -> counts, obj: Map, team: Map, total}. */
function casualties(reports) {
  const pair = new Map(); const latest = new Map();
  const at = (k) => { if (!pair.has(k)) pair.set(k, zero()); return pair.get(k); };
  for (const { e, team } of reports.values()) {
    const k = `${team}\u0001${e.obj}`;
    if (e.tally) { if (!latest.has(k) || latest.get(k).seq < e.seq) latest.set(k, e); } else if (['r', 'a', 'g'].includes(e.col)) at(k)[e.col] += 1;
  }
  for (const [k, e] of latest) add(at(k), e.tally);
  const obj = new Map(); const team = new Map(); const total = zero();
  for (const [k, c] of pair) {
    const [tn, on] = k.split('\u0001');
    if (!obj.has(on)) obj.set(on, zero());
    if (!team.has(tn)) team.set(tn, zero());
    add(obj.get(on), c); add(team.get(tn), c); add(total, c);
  }
  return { pair, obj, team, total };
}

/** A team's stage now: its name, minutes (null: open), time spent and over, n of N; in an
 *  open survey or one with REPORT EVERY, the report timer too. now stops at ENDEX. */
export function stageOf(team, def, now) {
  const a = team.asg; const plan = planOf(team, def);
  if (!a || a.stage < 0 || !plan) return null;
  const list = stages(plan);
  const [name, min] = list[Math.min(a.stage, list.length - 1)];
  const spent = now - a.from;
  const limit = min ? min * MINUTE_S : null;
  const out = { name, min, spent, limit, late: limit !== null && spent > limit, n: a.stage + 1, of: list.length, rlate: false };
  if (a.stage === 1 && plan.report) {
    out.every = plan.report * MINUTE_S; out.since = now - a.contact; out.rlate = out.since > out.every;
  }
  return out;
}

/** The step a team's out-button takes now: arrived, done (only with WAIT planned) or clear. */
export function nextStep(team, def) {
  const a = team.asg; const plan = planOf(team, def);
  if (!a || a.stage < 0) return null;
  if (a.stage === 0) return 'arrived';
  return a.stage === 1 && plan && plan.wait ? 'done' : 'clear';
}

/** A stage's LEDs: always LAMPS, each 1/LAMPS of the stage (whole seconds for whole minutes). */
export function ledSteps(seconds) {
  return { n: LAMPS, step: Math.max(1, seconds || 0) / LAMPS };
}

/** a later than b as clocks show them, to the minute: 16:22:40 is not later than 16:22. */
export const laterMinute = (a, b) => Math.floor(a / 60) > Math.floor(b / 60);

/** LEDs lit of n for a fraction. */
export const lit = (frac, n = LAMPS) => Math.max(0, Math.min(n, Math.ceil(frac * n)));

/** STARTEX may be pressed: an objective and a team, and every objective with a plan, its own
 *  or the default (the station's rule, store.py: no default is needed when each has its own). */
export const startReady = (b) => b.objs.size > 0 && b.teams.size > 0 && [...b.objs.values()].every((o) => planOk(objPlan(o, b.plan)));

/** The exercise's estimate in seconds: every objective's assignment (travel + survey + wait) added
 *  up; a ROTATION takes each team through all of them, a SURVEY shares them out among the teams.
 *  null while an objective's survey is open. */
export function estimate(def, objs, nTeams, mode = 'rotation') {
  const list = [...objs.values()].map((o) => objPlan(o, def));
  if (!list.length || !nTeams || list.some((p) => !p || !p.survey)) return null;
  const sum = list.reduce((s, p) => s + p.travel + p.survey + (p.wait || 0), 0) * MINUTE_S;
  return mode === 'survey' ? Math.ceil(sum / nTeams) : sum;
}

/** Objectives a team may be sent to. ROTATION: not the ones it completed. SURVEY: not one any
 *  team has cleared (a zone is surveyed once). done: how many are left out. */
export function offered(objs, team, mode = 'rotation') {
  const out = mode === 'survey' ? new Set([...objs.values()].filter((o) => o.cleared).map((o) => o.name))
    : new Set(team.did.map((d) => d.obj));
  return { list: [...objs.values()].filter((o) => !out.has(o.name)), done: out.size };
}

/** Teams busy at each objective now (a team ASSIGNED, out, or waiting there). */
export function atObjective(teams) {
  const at = new Map();
  for (const t of teams.values()) if (t.asg) at.set(t.asg.obj, [...(at.get(t.asg.obj) || []), t]);
  return at;
}

/** m:ss, or h:mm:ss; never negative. */
export function dur(s) {
  const v = Math.max(0, Math.round(s));
  const h = Math.floor(v / 3600); const m = Math.floor((v % 3600) / 60); const x = v % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(x).padStart(2, '0')}` : `${m}:${String(x).padStart(2, '0')}`;
}

export const hm = (t) => { const d = new Date(t * 1000); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };

/** The overdue moments to say, once each: [{key, id, team, stage}]. A stage only with its minutes
 *  (an open survey has none), a report only with REPORT EVERY, a wait only with WAIT planned. */
export function overdue(teams, plan, now) {
  const out = [];
  for (const t of teams.values()) {
    const s = stageOf(t, plan, now);
    if (!s) continue;
    if (s.late) out.push({ key: `${t.name}|${t.asg.left}|${t.asg.stage}`, id: s.name === 'wait' ? 'wait_late' : 'stage_late', team: t.name, stage: s.name });
    if (s.rlate) out.push({ key: `${t.name}|report|${t.asg.contact}`, id: 'report_late', team: t.name, stage: s.name });
  }
  return out;
}

const cell = (v) => (/[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));

/** The log as CSV, oldest first: time (ISO, local), team, objective, event, colour, text. */
export function csv(log, words) {
  const iso = (t) => new Date(t * 1000).toISOString();
  // No colour column: the counts carry it (the maintainer, 2026-11-06).
  const rows = [['time', 'team', 'objective', 'event', 'red', 'yellow', 'green', 'striped', 'text']];
  for (const e of log) {
    const n = e.tally || {};
    rows.push([iso(e.t), e.team || '', e.obj || '', e.kind,
      ...TALLY.map((c) => (e.tally ? n[c] || 0 : '')), words.text ? words.text(e) : (e.note || '')]);
  }
  return rows.map((r) => r.map(cell).join(',')).join('\n') + '\n';
}
