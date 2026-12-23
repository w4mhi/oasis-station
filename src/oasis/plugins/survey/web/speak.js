// SURVEY aloud (the speech plugin's player, manifest "speaks"): once per team and stage,
// "<team>, <stage> overdue"; once per missed report, "<team>, report overdue". Only while the
// exercise runs; whether this screen says it is its SOUND's choice (kind "survey"), so the
// EOC's screen and net control's need not both speak. The record follows survey.changed.

import { STAGE_KEY, derive, overdue } from './panel/model.js';

export const TICK_MS = 2000;

export function start(voice, { every = (fn, ms) => setInterval(fn, ms), clock = () => Date.now() / 1000,
  fetchImpl = (...a) => fetch(...a), follow = (fn) => import('/js/events.js').then(({ subscribe }) => subscribe('survey.changed', fn)) } = {}) {
  let events = []; let skew = 0; let survey = null;
  const said = new Set();
  const load = async () => {
    try {
      const r = await (await fetchImpl('/api/survey', { cache: 'no-store' })).json();
      if (!r.ok) return;
      if (survey !== null && r.survey.id !== survey) said.clear();
      survey = r.survey.id; events = r.events; skew = r.now ? r.now - clock() : 0;
    } catch (_) { /* the last ones */ }
  };
  const tick = () => {
    const b = derive(events);
    if (!b.ex.on) return;
    for (const m of overdue(b.teams, b.plan, clock() + skew)) {
      if (said.has(m.key)) continue;
      said.add(m.key);
      voice.say(m.id, { team: m.team, stage: voice.t(STAGE_KEY[m.stage]) }, m.team);
    }
  };
  follow(() => { load().then(tick); }).catch?.(() => {});
  const ready = load().then(tick);
  every(tick, TICK_MS);
  return { tick, load, ready };
}
