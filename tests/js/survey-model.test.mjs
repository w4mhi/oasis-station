/*
 * SURVEY's board (plugins/survey/web/panel/model.js), derived from the record's events, as data.
 * Times are the station's, in seconds.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  csv, derive, dur, estimate, hue, laterMinute, ledSteps, lit, startReady, tallyAny, tallyCol, nextStep, offered, overdue, planOk, stageOf,
} from '../../src/oasis/plugins/survey/web/panel/model.js';

const PLAN = { travel: 5, survey: 25, report: null, wait: 5 };
let seq = 0;
const ev = (t, kind, more = {}) => ({ seq: ++seq, t, kind, ...more });
const base = (plan = PLAN) => [
  ev(0, 'obj', { obj: 'Fire' }), ev(0, 'obj', { obj: 'RIS' }),
  ev(0, 'team', { team: 'Team 1' }), ev(0, 'team', { team: 'Team 2' }),
  ev(0, 'plan', { plan }), ev(10, 'startex'),
];

test('a plan needs travel and a survey time or a report interval', () => {
  assert.equal(planOk(PLAN), true);
  assert.equal(planOk({ travel: 5, report: 10 }), true);
  assert.equal(planOk({ travel: 5 }), false);
  assert.equal(planOk({ survey: 25 }), false);
  assert.equal(planOk(null), false);
});

test('a team goes through its stages and its record keeps the times', () => {
  const b = derive([...base(),
    ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }), ev(30, 'left', { team: 'Team 1' }),
    ev(270, 'arrived', { team: 'Team 1' }), ev(900, 'report', { team: 'Team 1', col: 'a', note: 'smoke' }),
    ev(1700, 'done', { team: 'Team 1' }), ev(1900, 'clear', { team: 'Team 1' })]);
  const t1 = b.teams.get('Team 1');
  assert.equal(t1.state, 'free');
  assert.deepEqual(t1.did, [{ obj: 'Fire', left: 30, arrived: 270, done: 1700, clear: 1900, col: 'a', n: 1 }]);
  assert.equal(t1.duty, 1870);
  const clear = b.log.at(-1);
  assert.equal(clear.kind, 'clear');
  assert.deepEqual([clear.left, clear.arrived, clear.done], [30, 270, 1700]);
  assert.equal(b.objs.get('Fire').col, 'a');
  assert.deepEqual(b.objs.get('Fire').cleared, { team: 'Team 1', t: 1900 });
});

test('a press that does not apply to the team is ignored (two screens, one press each)', () => {
  const b = derive([...base(), ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }),
    ev(30, 'left', { team: 'Team 1' }), ev(31, 'left', { team: 'Team 1' }), ev(32, 'assign', { team: 'Team 1', obj: 'RIS' })]);
  assert.equal(b.log.filter((e) => e.kind === 'left').length, 1);
  assert.equal(b.teams.get('Team 1').asg.obj, 'Fire');
});

test('the stage runs over its minutes, and an open survey waits for reports', () => {
  const evs = [...base(), ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }), ev(30, 'left', { team: 'Team 1' })];
  let s = stageOf(derive(evs).teams.get('Team 1'), PLAN, 30 + 301);
  assert.deepEqual([s.name, s.late, s.n, s.of], ['travel', true, 1, 3]);
  const open = { travel: 5, survey: null, report: 10, wait: null };
  const b = derive([...base(open), ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }), ev(30, 'left', { team: 'Team 1' }),
    ev(100, 'arrived', { team: 'Team 1' }), ev(500, 'contact', { team: 'Team 1' })]);
  const t1 = b.teams.get('Team 1');
  s = stageOf(t1, open, 500 + 599);
  assert.deepEqual([s.name, s.limit, s.late, s.rlate], ['survey', null, false, false]);
  assert.equal(stageOf(t1, open, 500 + 601).rlate, true);
  assert.equal(nextStep(t1, open), 'clear');                 // no WAIT planned: no DONE
  assert.equal(nextStep(t1, PLAN), 'done');
  assert.equal(b.log.at(-1).timer, true);                    // CALLED restarted the report timer
});

test('overdue moments are keyed so each is said once', () => {
  const b = derive([...base(), ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }), ev(30, 'left', { team: 'Team 1' })]);
  const m = overdue(b.teams, PLAN, 400);
  assert.deepEqual(m.map((x) => [x.id, x.team, x.stage]), [['stage_late', 'Team 1', 'travel']]);
  assert.equal(overdue(b.teams, PLAN, 401)[0].key, m[0].key);
  assert.deepEqual(overdue(b.teams, PLAN, 100), []);
  const w = derive([...base(), ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }), ev(30, 'left', { team: 'Team 1' }),
    ev(60, 'arrived', { team: 'Team 1' }), ev(90, 'done', { team: 'Team 1' })]);
  assert.deepEqual(overdue(w.teams, PLAN, 90 + 301).map((x) => x.id), ['wait_late']);
  const open = { travel: 5, survey: null, report: null, wait: null };
  const o = derive([...base(open), ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }), ev(30, 'left', { team: 'Team 1' }),
    ev(60, 'arrived', { team: 'Team 1' })]);
  assert.deepEqual(overdue(o.teams, open, 99999), []);         // no REPORT EVERY: nothing about reports
});

test('the worst report colours an objective; blue never does; a correction recolours', () => {
  const evs = [...base(), ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }), ev(30, 'left', { team: 'Team 1' }),
    ev(40, 'report', { team: 'Team 1', col: 'b', note: 'we need tarps' })];
  assert.equal(derive(evs).objs.get('Fire').col, null);
  const rep = evs.at(-1).seq;
  evs.push(ev(50, 'report', { team: 'Team 1', col: 'r', note: 'trapped' }), ev(60, 'report', { team: 'Team 1', col: 'g', note: 'out' }));
  assert.equal(derive(evs).objs.get('Fire').col, 'r');
  evs.push(ev(70, 'recolour', { id: rep, col: 'a' }));
  const fixed = derive(evs).log.find((e) => e.seq === rep);
  assert.deepEqual([fixed.col, fixed.was], ['a', 'b']);
  evs.push(ev(80, 'recolour', { id: rep, col: 'b' }));
  assert.equal(derive(evs).log.find((e) => e.seq === rep).was, undefined);
});

test('a rename follows into the log, the assignment and the record', () => {
  const b = derive([...base(), ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }),
    ev(21, 'rename', { what: 'obj', from: 'Fire', to: 'Fire station' }), ev(22, 'rename', { what: 'team', from: 'Team 1', to: 'Alpha' })]);
  assert.equal(b.teams.get('Alpha').asg.obj, 'Fire station');
  assert.equal(b.log.find((e) => e.kind === 'assign').team, 'Alpha');
  assert.equal(b.log.find((e) => e.kind === 'assign').obj, 'Fire station');
  assert.equal(b.objs.has('Fire'), false);
});

test('ROTATION: a team is not offered what it completed; SURVEY: nobody is offered a cleared zone', () => {
  const evs = [...base(), ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }), ev(30, 'left', { team: 'Team 1' }),
    ev(40, 'clear', { team: 'Team 1' })];
  let b = derive(evs);
  assert.equal(b.mode, 'rotation');
  assert.deepEqual(offered(b.objs, b.teams.get('Team 1'), b.mode).list.map((x) => x.name), ['RIS']);
  assert.deepEqual(offered(b.objs, b.teams.get('Team 2'), b.mode).list.map((x) => x.name), ['Fire', 'RIS']);
  b = derive([...evs.slice(0, 5), ev(6, 'mode', { mode: 'survey' }), ...evs.slice(5)]);
  assert.equal(b.mode, 'survey');
  const o = offered(b.objs, b.teams.get('Team 2'), b.mode);
  assert.deepEqual([o.list.map((x) => x.name), o.done], [['RIS'], 1]);
});

test('the estimate adds up every objective: all of it for a rotation, shared for a survey', () => {
  const b = derive([...base(), ev(5, 'objplan', { obj: 'RIS', plan: { travel: 5, survey: 60, wait: 5 } })]);
  assert.equal(estimate(b.plan, b.objs, 2, 'rotation'), (35 + 70) * 60);
  assert.equal(estimate(b.plan, b.objs, 2, 'survey'), Math.ceil((35 + 70) * 60 / 2));
  const open = derive([...base(), ev(5, 'objplan', { obj: 'RIS', plan: { travel: 5, report: 10 } })]);
  assert.equal(estimate(open.plan, open.objs, 2), null);
});

test('a team takes its objective\'s plan at ASSIGN; DEFAULT gives the objective the default back', () => {
  const med = { travel: 2, survey: null, report: 5, wait: null };
  const b = derive([...base(), ev(5, 'objplan', { obj: 'RIS', plan: med }),
    ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }), ev(20, 'assign', { team: 'Team 2', obj: 'RIS' }),
    ev(30, 'left', { team: 'Team 1' }), ev(30, 'left', { team: 'Team 2' })]);
  assert.equal(stageOf(b.teams.get('Team 1'), b.plan, 30 + 200).late, false);    // Fire: the default, travel 5
  assert.equal(stageOf(b.teams.get('Team 2'), b.plan, 30 + 200).late, true);     // RIS: travel 2
  assert.deepEqual(overdue(b.teams, b.plan, 30 + 200).map((x) => x.team), ['Team 2']);
  assert.equal(nextStep(b.teams.get('Team 2'), b.plan), 'arrived');
  const back = derive([...base(), ev(5, 'objplan', { obj: 'RIS', plan: med }), ev(6, 'objplan', { obj: 'RIS', plan: null }),
    ev(7, 'rename', { what: 'obj', from: 'Fire', to: 'Fire station' })]);
  assert.equal(back.objs.get('RIS').plan, null);
  assert.equal(back.objs.get('Fire station').plan, null);
});

test('STARTEX is ready with every objective planned, with or without a default', () => {
  const own = { travel: 5, survey: 25, wait: 5 };
  const noDefault = [ev(0, 'obj', { obj: 'Fire' }), ev(0, 'obj', { obj: 'RIS' }), ev(0, 'team', { team: 'Team 1' })];
  assert.equal(startReady(derive(noDefault)), false);                                  // RIS has no plan
  assert.equal(startReady(derive([...noDefault, ev(1, 'objplan', { obj: 'Fire', plan: own }),
    ev(1, 'objplan', { obj: 'RIS', plan: own })])), true);                             // .120, 2026-11-06
  assert.equal(startReady(derive(base())), true);                                      // the default covers both
  assert.equal(startReady(derive(base().filter((e) => e.kind !== 'team'))), false);    // no team
});

test('casualties: a team\'s newer tally replaces its last, plain messages count 1, teams add up', () => {
  const out = (team, obj, t0) => [ev(t0, 'assign', { team, obj }), ev(t0 + 1, 'left', { team })];
  const evs = [...base(), ...out('Team 1', 'Fire', 20), ...out('Team 2', 'Fire', 20),
    ev(30, 'report', { team: 'Team 1', col: 'r', note: '', tally: { r: 1, a: 0, g: 2, k: 0 } }),
    ev(40, 'report', { team: 'Team 1', col: 'r', note: 'update', tally: { r: 3, a: 2, g: 5, k: 1 } }),
    ev(50, 'report', { team: 'Team 1', col: 'a', note: 'one more hurt' }),
    ev(55, 'report', { team: 'Team 1', col: 'b', note: 'we need water' }),
    ev(60, 'report', { team: 'Team 2', col: 'g', note: '', tally: { r: 0, a: 1, g: 4, k: 0 } })];
  let b = derive(evs);
  assert.deepEqual(b.counts.pair.get('Team 1\u0001Fire'), { r: 3, a: 3, g: 5, k: 1 });   // the newer tally, +1 yellow
  assert.deepEqual(b.counts.obj.get('Fire'), { r: 3, a: 4, g: 9, k: 1 });               // both teams' finds
  assert.deepEqual(b.counts.team.get('Team 2'), { r: 0, a: 1, g: 4, k: 0 });
  assert.deepEqual(b.counts.total, { r: 3, a: 4, g: 9, k: 1 });
  const second = evs.find((e) => e.note === 'update').seq;
  b = derive([...evs, ev(70, 'retally', { id: second, tally: { r: 2, a: 2, g: 5, k: 1 } })]);
  assert.deepEqual(b.counts.total, { r: 2, a: 4, g: 9, k: 1 });
  const fixed = b.log.find((e) => e.seq === second);
  assert.deepEqual([fixed.tally.r, fixed.wasTally.r], [2, 3]);
  assert.equal(tallyCol({ r: 0, a: 0, g: 0, k: 1 }), 'r');
  assert.equal(tallyAny({ r: 0, a: 0, g: 0, k: 0 }), false);
});

test('an objective keeps its own colour, 16 hues from red to blue, through a rename', () => {
  const b = derive([...base(), ev(1, 'objcolour', { obj: 'Fire', colour: 0 }), ev(2, 'objcolour', { obj: 'RIS', colour: 15 }),
    ev(3, 'rename', { what: 'obj', from: 'Fire', to: 'Fire station' }), ev(4, 'objcolour', { obj: 'RIS', colour: null })]);
  assert.equal(b.objs.get('Fire station').colour, 0);
  assert.equal(b.objs.get('RIS').colour, null);
  assert.equal(hue(0), 'hsl(0 75% 60%)');
  assert.equal(hue(15), 'hsl(240 75% 60%)');
  assert.equal(hue(16), null);
});

test('STARTEX and ENDEX bound the exercise', () => {
  const b = derive([...base(), ev(99, 'endex')]);
  assert.deepEqual(b.ex, { start: 10, end: 99, on: false });
});

test('the lamps, the durations and the CSV', () => {
  assert.equal(lit(0, 12), 0); assert.equal(lit(0.5, 12), 6); assert.equal(lit(3, 12), 12);
  const steps = (min) => { const x = ledSteps(min * 60); return [x.n, x.step]; };
  // Always 20 LEDs: one LED is 5 % of the stage, whole seconds for whole minutes.
  assert.deepEqual([2, 5, 10, 25, 60, 90].map(steps), [[20, 6], [20, 15], [20, 30], [20, 75], [20, 180], [20, 270]]);
  assert.equal(dur(65), '1:05'); assert.equal(dur(3725), '1:02:05'); assert.equal(dur(-5), '0:00');
  const b = derive([...base(), ev(20, 'assign', { team: 'Team 1', obj: 'Fire' }), ev(30, 'left', { team: 'Team 1' }),
    ev(40, 'report', { team: 'Team 1', col: 'r', note: 'smoke, "heavy"' })]);
  const text = csv(b.log, { r: 'RED', text: (e) => e.note || '' });
  assert.match(text, /^time,team,objective,event,red,yellow,green,striped,text\n/);
  assert.match(text, /Team 1,Fire,report,,,,,"smoke, ""heavy"""\n$/);
});

test('FINAL is late only from the minute after the ETA, as the clocks show them', () => {
  const eta = 6000 + 120;                                // 01:42:00 on the clock's own scale
  assert.equal(laterMinute(eta - 20, eta), false);       // before it
  assert.equal(laterMinute(eta + 50, eta), false);       // seconds past it, the same minute shown
  assert.equal(laterMinute(eta + 60, eta), true);        // the next minute
});
