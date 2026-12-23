// SURVEY's markup: each card as a string from the board (model.js derive) and the page's state.
// Every word from the language file; names typed by the operator escaped.

import { t } from '/js/texts.js';
import {
  COLOURS, HUES, MINUTE_S, PRESETS, STAGE_KEY, TALLY, hue, tallyAny, atObjective, dur, estimate, hm, laterMinute, ledSteps, lit, nextStep, objPlan, offered, planOf, planOk, stageOf, startReady,
} from './model.js';

export const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
// Team Bravo → Bravo on a tile; Team 1 stays whole.
const short = (n) => (/^Team [A-Za-z]{2,}$/.test(n) ? n.slice(5) : n);
const STATE = { free: 'survey.state.free', asg: 'survey.state.assigned', travel: 'survey.state.travel', busy: 'survey.state.busy', wait: 'survey.state.wait' };
const AT = { asg: 'survey.at.assigned', travel: 'survey.at.en_route', busy: 'survey.at.on_site', wait: 'survey.at.done' };
const STEP = { arrived: 'survey.btn.arrived', done: 'survey.btn.done', clear: 'survey.btn.clear' };
const COLOUR = { r: 'survey.colour.r', a: 'survey.colour.a', g: 'survey.colour.g', b: 'survey.colour.b' };
const COLOUR_LONG = { r: 'survey.colour.r.long', a: 'survey.colour.a.long', g: 'survey.colour.g.long', b: 'survey.colour.b.long' };
const EV = { startex: 'survey.ev.startex', endex: 'survey.ev.endex', assign: 'survey.ev.assign', cancel: 'survey.ev.cancel',
  left: 'survey.ev.left', arrived: 'survey.ev.arrived', done: 'survey.ev.done', clear: 'survey.ev.clear', contact: 'survey.ev.contact' };
const PLAN_FIELD = { travel: ['survey.plan.travel', 'survey.plan.travel.hint'], survey: ['survey.plan.survey', 'survey.plan.survey.hint'],
  report: ['survey.plan.report', 'survey.plan.report.hint'], wait: ['survey.plan.wait', 'survey.plan.wait.hint'] };
const PRESET = { exercise: 'survey.plan.preset.exercise', open: 'survey.plan.preset.open' };
export const colWord = (c) => t(COLOUR[c]);
const stageWord = (s) => t(STAGE_KEY[s]);
const minutes = (v) => (v ? String(v) : '—');

export function planLine(p) {
  if (!p) return t('survey.plan.none');
  return t(p.report ? 'survey.plan.line_report' : 'survey.plan.line',
    { travel: p.travel, survey: p.survey || t('survey.plan.open'), report: p.report, wait: minutes(p.wait) });
}

// ---- the bar ------------------------------------------------------------------------------
export function barCells(b, now, st) {
  const o = [...b.objs.values()]; const tl = [...b.teams.values()];
  const n = (c) => o.filter((x) => x.col === c).length;
  const k = (s) => tl.filter((x) => x.state === s).length;
  const late = b.ex.on ? tl.filter((x) => { const s = stageOf(x, b.plan, now); return s && (s.late || s.rlate); }).length : 0;
  const est = estimate(b.plan, b.objs, tl.length, b.mode);
  const state = b.ex.end ? ['survey.badge.endex', ''] : late ? ['survey.badge.overdue', 'warn'] : b.ex.on ? ['survey.badge.under_way', 'up'] : ['survey.badge.ready', ''];
  // EXERCISE: EST and ELAPSED in the label (ELAPSED amber past EST); START, ETA and FINAL as clock
  // times. FINAL is the expected end (ETA, or now once past it), dim until ENDEX fixes it to the
  // end and highlights it: red after the ETA, green on or before.
  const part = (key, value, cls) => `<span class="sv-exg"><span class="sv-exk">${esc(t(key))}</span><span class="${cls}">${value}</span></span>`;
  const start = b.ex.start; const eta = start && est ? start + est : null;
  const final = b.ex.end ?? (start ? Math.max(eta ?? now, now) : null);
  const over = final !== null && eta !== null && laterMinute(final, eta);
  const exl = [esc(t('survey.cell.exercise')), `${esc(t('survey.ex.est'))} ${est ? dur(est) : esc(t('survey.ex.est_open'))}`,
    `${esc(t('survey.ex.elapsed'))} <span class="${start && est && now - start > est ? 'sv-a' : ''}">${start ? dur(now - start) : '—'}</span>`].join(' · ');
  const exv = part('survey.ex.start', start ? hm(start) : '—', start ? 'sv-g' : 'sv-m')
    + part('survey.ex.eta', eta ? hm(eta) : '—', eta ? 'sv-a' : 'sv-m')
    + part('survey.ex.final', final ? hm(final) : '—', final === null ? 'sv-m' : `sv-final ${eta === null ? '' : over ? 'sv-r' : 'sv-g'}${b.ex.end ? ' hl' : ''}`);
  return {
    state: `<span class="con-badge con-box ${state[1]}">${esc(t(state[0]))}</span>`,
    teams: t('survey.cell.teams', { n: tl.length }),
    // Each state in its colour while a team is in it, dim at zero: FREE green, TRAVEL blue, BUSY amber
    // (the DONE/CLEAR role), WAIT white, LATE red (only when some are).
    teamsV: [['free', 'survey.count.free', 'sv-g'], ['travel', 'survey.count.travel', 'sv-b'], ['busy', 'survey.count.busy', 'sv-a'], ['wait', 'survey.count.wait', 'sv-w']]
      .map(([s, key, cls]) => `<span class="${k(s) ? cls : 'sv-m'}">${esc(t(key, { n: k(s) }))}</span>`).join('')
      + (late ? `<span class="sv-r">${esc(t('survey.count.late', { n: late }))}</span>` : ''),
    ex: exl,
    exV: exv,
    exTitle: t(b.mode === 'survey' ? 'survey.ex.est_title_survey' : 'survey.ex.est_title', { objs: o.length, teams: tl.length }),
    button: b.ex.end ? '' : b.ex.on
      ? `<button class="sbtn cancel" data-act="endex" id="sv-ex">${esc(t(st.armed === '#endex' ? 'survey.btn.confirm' : 'survey.btn.endex'))}</button>`
      : `<button class="sbtn ok" data-act="startex" id="sv-ex"${startReady(b) ? '' : ` disabled title="${esc(t('survey.ex.start_needs'))}"`}>${esc(t('survey.btn.startex'))}</button>`,
  };
}

// ---- objectives ---------------------------------------------------------------------------
// An objective's colour chip, at the end of its card's second row: its own colour, or the red-to-blue
// band while it has none, so it reads as "a colour" (an empty ring did not, 2026-11-06).
const dot = (o) => `<button class="sv-x sv-dot${o.colour === null ? ' none' : ''}" data-act="ocolour" data-obj="${esc(o.name)}" title="${esc(t('survey.colour_pick.title'))}"`
  + `${o.colour === null ? '' : ` style="--oc: ${hue(o.colour)}"`}></button>`;
const edits = (what, name, inUse) => `<span class="sv-ed"><button class="sv-x" data-act="edit" data-what="${what}" data-name="${esc(name)}" title="${esc(t('survey.edit.title'))}">&#x270E;</button>`
  + `<button class="sv-x rm" data-act="remove" data-what="${what}" data-name="${esc(name)}"${inUse
    ? ` disabled title="${esc(t('survey.remove.in_use'))}"` : ` title="${esc(t('survey.remove.title'))}"`}>&#x2715;</button></span>`;

export function tiles(b, st, used) {
  const at = atObjective(b.teams);
  const html = [...b.objs.values()].map((o) => {
    const here = at.get(o.name) || []; const tm = here[0];
    let status; let line;
    if (tm) {
      const since = { asg: tm.asg.t, travel: tm.asg.left, busy: tm.asg.arrived, wait: tm.asg.done }[tm.state];
      status = `<span class="sv-st ${tm.state}">${esc(t(AT[tm.state]))}</span> <b class="sv-obj-who">${esc(short(tm.name))}${here.length > 1 ? ` +${here.length - 1}` : ''}</b>`;
      line = t('survey.tile.since', { at: hm(since) });
    } else {
      // The card's own word, never a report's (the maintainer, 2026-11-06): the numbers say what was found.
      status = `<span class="sv-obj-s ${o.cleared ? 'sv-g' : 'sv-b'}">${esc(t(o.cleared ? 'survey.result.surveyed' : 'survey.result.open'))}</span>`;
      line = o.cleared ? t('survey.tile.cleared', { team: short(o.cleared.team), at: hm(o.cleared.t) })
        : o.last ? t('survey.tile.last', { team: short(o.last.team), at: hm(o.last.t) }) : t('survey.tile.not_surveyed');
    }
    const editing = st.edit && st.edit.what === 'obj' && st.edit.name === o.name;
    // Before STARTEX the third line is its plan (blue: its own), a click opens it.
    const third = b.ex.start ? `<span class="sv-obj-t">${esc(line)}</span>`
      : `<button class="sv-obj-t sv-oplan${o.plan ? ' sv-b' : ''}${st.oplan === o.name ? ' on' : ''}" data-act="oplan" data-obj="${esc(o.name)}" title="${esc(t('survey.plan.obj_title'))}">`
        + `${esc(planShort(objPlan(o, b.plan)))} &#x270E;</button>`;
    return `<div class="sv-obj${tm ? ` at-${tm.state}` : ''}${o.colour === null ? '' : ' own'}"${o.colour === null ? '' : ` style="--oc: ${hue(o.colour)}"`}>`
      + (editing ? `<input class="sv-in" id="sv-edit" value="${esc(o.name)}" maxlength="60">` : `<span class="sv-obj-n" title="${esc(o.name)}">${esc(o.name)}</span>${edits('obj', o.name, used('obj', o.name))}`)
      // Casualties are counted in OVERVIEW only (feedback 2026-11-13: the card and the bar repeated it).
      + `<span class="sv-obj-st">${status}<span class="sv-obj-end">${dot(o)}</span></span>${third}</div>`;
  }).join('');
  const o = st.oplan && b.objs.get(st.oplan);
  const c = st.ocolour && b.objs.get(st.ocolour);
  return `<div class="sv-objs">${html || `<div class="sv-none">${esc(t('survey.objs.empty'))}</div>`}</div>`
    + (o && !b.ex.start ? planBox(st.draft, o) : '') + (c ? colourBox(c) : '');
}

// 16 hues, red to blue, and NONE: one click sets the objective's colour.
function colourBox(o) {
  const sw = Array.from({ length: HUES }, (_, i) => `<button class="sv-hue${o.colour === i ? ' on' : ''}" data-act="setocolour" data-obj="${esc(o.name)}" data-c="${i}" style="--oc: ${hue(i)}"></button>`).join('');
  return `<div class="sv-asg sv-colourbox"><div><div class="sv-asg-l">${esc(t('survey.colour_pick.head', { obj: o.name }))}</div><div class="sv-hues">${sw}</div></div>`
    + `<div class="sv-asg-go"><button class="ctl-btn cancel" data-act="setocolour" data-obj="${esc(o.name)}" data-c="">${esc(t('survey.colour_pick.none'))}</button>`
    + `<button class="ctl-btn close" data-act="ocolour" data-obj="${esc(o.name)}">${esc(t('survey.btn.close'))}</button></div></div>`;
}

// A plan in a tile's width: "5 / 25 / 5", "5 / open · r10 / —".
export function planShort(p) {
  if (!p) return t('survey.plan.none_short');
  return `${p.travel} / ${p.survey || t('survey.plan.open')}${p.report ? ` · r${p.report}` : ''} / ${p.wait || '—'} ${t('survey.plan.min')}`;
}

/** A team's time out: every assignment LEFT to CLEAR, and the one it is on (to now, or ENDEX). */
const timeOut = (tm, now) => tm.duty + (tm.asg && tm.asg.left ? now - tm.asg.left : 0);

export function rotation(b, now) {
  const names = [...b.objs.keys()];
  const head = names.map((n) => { const c = hue(b.objs.get(n).colour); return `<th title="${esc(n)}"${c ? ` class="own" style="--oc: ${c}"` : ''}>${esc(n)}</th>`; }).join('');
  const sums = names.map((n) => `<td class="sum">${b.counts.obj.has(n) ? counts(b.counts.obj.get(n)) : ''}</td>`).join('');
  const body = [...b.teams.values()].map((tm) => {
    const cells = names.map((n) => {
      const d = tm.did.find((x) => x.obj === n);
      // Time only: a team's casualties are its CASUALTIES column, an objective's the TOTAL row.
      if (d) return `<td class="did" title="${esc(t('survey.rot.cell_title', { from: hm(d.left), to: hm(d.clear), n: d.n }))}">✓ ${dur(d.clear - d.left)}</td>`;
      if (tm.asg && tm.asg.obj === n) return `<td class="now">${esc(t(AT[tm.state]))}</td>`;
      return '<td class="sv-m">·</td>';
    }).join('');
    const c = b.counts.team.get(tm.name);
    return `<tr><th>${esc(tm.name)}</th>${cells}<td class="sv-num">${tm.did.length} / ${names.length}</td><td class="sum">${c ? counts(c) : ''}</td><td class="sv-num">${dur(timeOut(tm, now))}</td></tr>`;
  }).join('');
  return `<div class="sv-rot"><table><thead><tr><th></th>${head}<th class="sv-num">${esc(t('survey.rot.done'))}</th><th>${esc(t('survey.cell.casualties'))}</th><th class="sv-num">${esc(t('survey.rot.time'))}</th></tr>`
    + `<tr class="sums"><th>${esc(t('survey.rot.total'))}</th>${sums}<td></td><td class="sum">${counts(b.counts.total, true)}</td><td class="sv-num">${dur([...b.teams.values()].reduce((x, tm) => x + timeOut(tm, now), 0))}</td></tr></thead><tbody>${body}</tbody></table></div>`;
}

// ---- teams --------------------------------------------------------------------------------
// Under a team's name: where it is now ("→ Fire Station", in that card's colour), then "✓ n done";
// what it did, objective by objective, on hover and in OVERVIEW.
function whereLine(tm, b) {
  const a = tm.asg;
  const c = a ? hue(b.objs.get(a.obj)?.colour) : null;
  const tip = tm.did.map((d) => t('survey.did.title', { obj: d.obj, from: hm(d.left), to: hm(d.clear), spent: dur(d.clear - d.left) })).join('\n');
  const at = a ? `<span class="sv-at"${c ? ` style="color: ${c}"` : ''}>${esc(t('survey.team.at', { obj: a.obj }))}</span>` : '';
  const done = tm.did.length ? `<span class="sv-m"${tip ? ` title="${esc(tip)}"` : ''}>${esc(t('survey.did.short', { n: tm.did.length }))}</span>` : '';
  return at || done ? `<span class="sv-did">${[at, done].filter(Boolean).join(' · ')}</span>` : '';
}

const lampRow = (frac, over, n) => `<div class="sv-lamps">${Array.from({ length: n }, (_, i) => `<i class="${i < lit(frac, n) ? (over ? 'over' : 'on') : ''}"></i>`).join('')}</div>`;
// " · 1 LED = 75 s" / " · 1 LED = 3 min" after a stage's label.
const ledWord = (step) => ` · ${t('survey.lamps.led', { step: step % 60 ? t('survey.lamps.sec', { n: Math.round(step) }) : t('survey.lamps.min', { n: step / 60 }) })}`;
const clock = (left, over) => (over ? `<span class="sv-a sv-big">+${dur(-left)}</span>` : `<span class="sv-big">${dur(left)}</span>`);

export function teamRow(tm, b, now, st, used) {
  const a = tm.asg; const s = stageOf(tm, b.plan, now);
  let lamps; let due = '<span class="sv-m">—</span>'; let eta = null;
  if (s && s.limit === null && s.every) {                 // an open survey: the lamps are the report's
    const led = ledSteps((s.every / MINUTE_S) * 60);
    lamps = `<div class="sv-lamps-l">${esc(t('survey.lamps.open', { every: s.every / 60, n: s.n, of: s.of }) + ledWord(led.step))}</div>${lampRow(s.since / s.every, s.rlate, led.n)}`;
    due = `<span class="sv-m sv-due">${esc(t('survey.due.report'))}</span>${clock(s.every - s.since, s.rlate)}`;
    eta = [now + s.every - s.since, s.rlate];
  } else if (s) {
    const rep = s.every ? ` · <span class="${s.rlate ? 'sv-a' : ''}">${esc(s.rlate ? t('survey.lamps.report_late', { over: dur(s.since - s.every) })
      : t('survey.lamps.report_in', { left: dur(s.every - s.since) }))}</span>` : '';
    const led = ledSteps((s.limit / MINUTE_S) * 60);
    lamps = `<div class="sv-lamps-l">${esc(t('survey.lamps.stage', { stage: stageWord(s.name), min: minutes(s.min), n: s.n, of: s.of }) + ledWord(led.step))}${rep}</div>${lampRow(s.spent / s.limit, s.late, led.n)}`;
    due = clock(s.limit - s.spent, s.late);
    eta = [now + s.limit - s.spent, s.late];
  } else if (!b.ex.start) {                               // before STARTEX: the team's plan, editable
    lamps = tm.state === 'asg'
      ? `<div class="sv-lamps-l">${esc(planLine(planOf(tm, b.plan)))}</div><div class="sv-m"><span class="sv-a">${esc(t('survey.lamps.waiting_startex'))}</span></div>`
      : `<div class="sv-lamps-l">&nbsp;</div><div class="sv-m">${esc(t('survey.lamps.none_yet'))}</div>`;
  } else if (tm.state === 'asg') {
    lamps = `<div class="sv-lamps-l">${esc(planLine(planOf(tm, b.plan)))}</div>${lampRow(0, false, ledSteps((planOf(tm, b.plan)?.travel || 1) * 60).n)}`;
  } else {
    lamps = `<div class="sv-lamps-l">${esc(t('survey.lamps.free_since', { at: hm(tm.since) }))}</div>`
      + `<div class="sv-m">${esc(tm.did.length ? t('survey.lamps.done_n', { n: tm.did.length }) : t('survey.lamps.none_yet'))}</div>`;
  }
  const end = b.ex.end ?? now;
  // ETA: the clock time DUE reaches zero (amber once it has passed); none after ENDEX.
  const etaCell = eta && !b.ex.end ? `<span class="${eta[1] ? 'sv-a' : ''}">${hm(eta[0])}</span>` : '<span class="sv-m">—</span>';
  const duty = dur(tm.duty + (a && a.left ? end - a.left : 0));
  let btns = '';
  if (!b.ex.end) {
    const armed = st.armed === `cancel:${tm.name}`;
    if (tm.state === 'free') btns = `<button class="ctl-btn ok" data-act="assign" data-team="${esc(tm.name)}"${st.open === tm.name ? ' aria-pressed="true"' : ''}>${esc(t('survey.btn.assign'))}</button>`;
    else if (tm.state === 'asg') {
      btns = `<button class="ctl-btn ok" data-act="left" data-team="${esc(tm.name)}"${b.ex.on ? '' : ` disabled title="${esc(t('survey.lamps.waiting_startex'))}"`}>${esc(t('survey.btn.left'))}</button>`
        + `<button class="ctl-btn cancel" data-act="cancel" data-team="${esc(tm.name)}">${esc(t(armed ? 'survey.btn.confirm' : 'survey.btn.cancel'))}</button>`;
    } else {
      const step = nextStep(tm, b.plan);
      // Green while the team travels; amber once it is at work there (the busy role).
      // DONE and CLEAR cannot be taken back: a second press within 4 s, the button reads CONFIRM.
      const ask = step !== 'arrived' && st.armed === `step:${tm.name}`;
      const go = `data-act="step" data-step="${step}" data-team="${esc(tm.name)}">${esc(t(ask ? 'survey.btn.confirm' : STEP[step]))}</button>`;
      btns = `<button class="ctl-btn nav" data-act="contact" data-team="${esc(tm.name)}">${esc(t('survey.btn.report'))}</button>`
        + (ask ? `<button class="ctl-btn cancel" ${go}` : tm.state === 'travel' ? `<button class="ctl-btn ok" ${go}` : `<button class="ctl-btn busy" ${go}`);
    }
  }
  const editing = st.edit && st.edit.what === 'team' && st.edit.name === tm.name;
  const name = editing ? `<input class="sv-in" id="sv-edit" value="${esc(tm.name)}" maxlength="60">`
    : `<span class="sv-tcell"><span class="sv-name-w"><span class="sv-name">${esc(tm.name)}</span>${edits('team', tm.name, used('team', tm.name))}</span>${whereLine(tm, b)}</span>`;
  // The row takes its objective's colour (name and left edge), 1:1 with the card; FREE stays plain.
  const oc = a ? hue(b.objs.get(a.obj)?.colour) : null;
  return `<div class="sv-row${s && (s.late || s.rlate) ? ' late' : ''}${oc ? ' own' : ''}"${oc ? ` style="--oc: ${oc}"` : ''}>${name}<span class="sv-st ${tm.state}">${esc(t(STATE[tm.state]))}</span>`
    + `<div>${lamps}</div><span class="sv-num">${due}</span><span class="sv-num sv-big">${etaCell}</span><span class="sv-num sv-m">${duty}</span>`
    + `<div class="sv-btns">${btns}</div></div>${st.open === tm.name ? assignBox(b, tm) : ''}`;
}

function assignBox(b, tm) {
  const at = atObjective(b.teams);
  const { list, done } = offered(b.objs, tm, b.mode);
  const chips = list.map((o) => `<button class="sv-chip" data-act="doassign" data-team="${esc(tm.name)}" data-obj="${esc(o.name)}"${o.colour === null ? '' : ` style="--oc: ${hue(o.colour)}"`}`
    + `${at.has(o.name) ? ` title="${esc(t('survey.assign.taken'))}"` : ''}>${esc(o.name)}${at.has(o.name) ? ' ·' : ''}</button>`).join('');
  const empty = done ? t('survey.assign.through') : t('survey.assign.no_objs');
  return `<div class="sv-asg"><div><div class="sv-asg-l">${esc(t('survey.assign.head', { team: tm.name }))}${done ? `<span class="sv-m"> · ${esc(t('survey.assign.not_offered', { n: done }))}</span>` : ''}</div>`
    + `<div class="sv-chips">${chips || `<span class="sv-m">${esc(empty)}</span>`}</div></div>`
    + `<div class="sv-asg-go"><button class="ctl-btn close" data-act="assign" data-team="${esc(tm.name)}">${esc(t('survey.btn.close'))}</button></div></div>`;
}

/** The plan's fields: the survey's default, or one objective's (DEFAULT gives it the default back). */
export function planBox(draft, obj = null) {
  const row = (k) => `<div class="sv-pf"><span class="sv-asg-l">${esc(t(PLAN_FIELD[k][0]))}</span>`
    + `<span><input class="sv-in num" data-plan="${k}" value="${draft[k] ?? ''}" inputmode="numeric" maxlength="3"> <span class="sv-m">${esc(t('survey.plan.min'))}</span></span>`
    + `<span class="sv-m sv-ph">${esc(t(PLAN_FIELD[k][1]))}</span></div>`;
  const presets = Object.keys(PRESETS).map((p) => `<button data-act="preset" data-p="${p}">${esc(t(PRESET[p]))}</button>`).join('');
  return `<div class="sv-asg sv-planbox"><div class="sv-pfs">${['travel', 'survey', 'report', 'wait'].map(row).join('')}</div>`
    + `<div><div class="sv-asg-l">${esc(t('survey.plan.presets'))}</div><div class="seg con-seg">${presets}</div>`
    + `<div class="sv-m sv-ph sv-pnote">${esc(obj ? t('survey.plan.applies_obj', { obj: obj.name }) : t('survey.plan.applies'))}</div></div>`
    + `<div class="sv-asg-go"><button class="ctl-btn ok" data-act="saveplan" id="sv-saveplan"${planOk(draft) ? '' : ' disabled'}>${esc(t('survey.btn.save'))}</button>`
    + (obj && obj.plan ? `<button class="ctl-btn cancel" data-act="odefault" data-obj="${esc(obj.name)}">${esc(t('survey.btn.default'))}</button>` : '')
    + `<button class="ctl-btn close" data-act="${obj ? 'oplan' : 'plan'}"${obj ? ` data-obj="${esc(obj.name)}"` : ''}>${esc(t('survey.btn.close'))}</button></div></div>`;
}

// ---- report and log -----------------------------------------------------------------------
// ---- casualties --------------------------------------------------------------------------
const TALLY_KEY = { r: 'survey.tally.r', a: 'survey.tally.a', g: 'survey.tally.g', k: 'survey.tally.k' };
/** A count per triage colour as swatches and numbers; zeros left out unless all. */
export function counts(c, all = false) {
  const list = TALLY.filter((x) => all || c[x] > 0);
  return `<span class="sv-cnts">${list.map((x) => `<span class="sv-cnt" title="${esc(t(TALLY_KEY[x]))}"><i class="sv-sw ${x}"></i>${c[x] || 0}</span>`).join('')}</span>`;
}
/** The same in words, for the log's text and the CSV: "3 red · 2 yellow · 5 green · 1 striped". */
export const tallyText = (c) => TALLY.filter((x) => c[x] > 0).map((x) => `${c[x]} ${t(TALLY_KEY[x]).toLowerCase()}`).join(' · ');
/** Four number fields, one per colour, named data-<prefix>="r|a|g|k". */
export function tallyInputs(prefix, v = {}) {
  return TALLY.map((x) => `<label class="sv-tin" title="${esc(t(TALLY_KEY[x]))}"><i class="sv-sw ${x}"></i>`
    + `<input class="sv-in num" data-${prefix}="${x}" value="${v[x] || ''}" inputmode="numeric" maxlength="4"></label>`).join('');
}

export function reportBody(b, st) {
  const out = [...b.teams.values()].filter((x) => x.state === 'travel' || x.state === 'busy' || x.state === 'wait');
  const tm = st.rep.team ? b.teams.get(st.rep.team) : null;
  const seg = out.map((x) => `<button data-act="rteam" data-team="${esc(x.name)}" aria-pressed="${st.rep.team === x.name}">${esc(short(x.name))}</button>`).join('');
  const cols = COLOURS.map((c) => `<button class="sv-col ${c}" data-act="rcol" data-col="${c}" aria-pressed="${st.rep.col === c}"><b>${esc(colWord(c))}</b><span>${esc(t(COLOUR_LONG[c]))}</span></button>`).join('');
  return `<span class="sv-rep-l">${esc(t('survey.report.team'))}</span><span>${seg ? `<span class="seg con-seg">${seg}</span>` : `<span class="sv-m">${esc(t('survey.report.none_out'))}</span>`}</span>`
    + `<span class="sv-rep-l">${esc(t('survey.report.objective'))}</span><span>${tm && tm.asg ? `<b>${esc(tm.asg.obj)}</b>` : '<span class="sv-m">—</span>'}</span>`
    + `<span class="sv-rep-l">${esc(t('survey.report.status'))}</span><div class="sv-cols">${cols}</div>`
    + `<span class="sv-rep-l">${esc(t('survey.report.tally'))}</span><span class="sv-tally">${tallyInputs('tally', st.tally)}<span class="sv-m sv-ph">${esc(t('survey.report.tally_hint'))}</span></span>`
    + `<span class="sv-rep-l">${esc(t('survey.report.note'))}</span><input class="sv-in sv-note" id="sv-note" maxlength="500" placeholder="${esc(t('survey.report.note_ph'))}">`
    + `<div class="sv-rep-go"><button class="ctl-btn ok" data-act="log" id="sv-logbtn"${tm && (st.noteText || tallyAny(st.tally)) ? '' : ' disabled'}>${esc(t('survey.btn.log'))}</button></div>`;
}

export function logText(e, b) {
  switch (e.kind) {
    case 'arrived': return t('survey.log.arrived', { travel: dur(e.travel) });
    case 'done': return t('survey.log.done', { survey: dur(e.survey) });
    case 'clear': return t(e.done ? 'survey.log.clear_wait' : 'survey.log.clear', {
      left: hm(e.left), arrived: e.arrived ? hm(e.arrived) : '—', travel: e.arrived ? dur(e.arrived - e.left) : '—',
      done: e.done ? hm(e.done) : '—', survey: e.done ? dur(e.done - e.arrived) : '', at: hm(e.t), wait: e.done ? dur(e.t - e.done) : '', spent: dur(e.t - e.left) });
    case 'contact': return t(e.timer ? 'survey.log.called_timer' : 'survey.log.called');
    case 'startex': {                                    // the record keeps each objective's own times
      const own = [...b.objs.values()].filter((x) => x.plan).map((x) => t('survey.log.own', { obj: x.name, plan: planLine(x.plan) }));
      return [t(b.mode === 'survey' ? 'survey.log.startex_survey' : 'survey.log.startex', { plan: b.plan ? planLine(b.plan) : '—' }), ...own].join(' · ');
    }
    case 'assign': return t('survey.log.assigned', { plan: planLine(planOf({ asg: { ref: b.objs.get(e.obj) } }, b.plan)) });
    case 'endex': return t('survey.log.endex', { length: dur(e.t - b.ex.start) });
    case 'report': return e.tally ? [tallyText(e.tally), e.note].filter(Boolean).join(' — ') : e.note;
    default: return '';
  }
}

export function logRows(b, st) {
  const [sk, sn] = st.sel ? st.sel.split('|') : [];
  const rows = b.log.filter((e) => !st.sel || e[sk] === sn).slice().reverse();
  const line = (e) => {
    let ev;
    if (e.kind === 'report') {
      ev = st.recol === e.seq
        ? `<span class="sv-pick">${COLOURS.map((c) => `<button class="sv-ev sv-recol sv-${c}" data-act="setcol" data-id="${e.seq}" data-col="${c}"${c === e.col ? ' aria-pressed="true"' : ''}>${esc(colWord(c)[0])}</button>`).join('')}</span>`
        : `<button class="sv-ev sv-recol sv-${e.col}" data-act="recol" data-id="${e.seq}" title="${esc(t('survey.log.recolour_title'))}">${esc(colWord(e.col))}</button>`;
    } else {
      ev = `<span class="sv-ev ev-${e.kind}">${esc(t(EV[e.kind]))}</span>`;
    }
    let tx = esc(logText(e, b)) + (e.was ? ` <span class="sv-m">${esc(t('survey.log.was', { col: colWord(e.was) }))}</span>` : '')
      + (e.wasTally ? ` <span class="sv-m">${esc(t('survey.log.was', { col: tallyText(e.wasTally) }))}</span>` : '');
    if (e.tally && st.retally === e.seq) {                // the numbers corrected in their line
      tx = `<span class="sv-tally">${tallyInputs('rt', st.rtDraft)}<button class="sbtn ok" data-act="saveretally" data-id="${e.seq}">${esc(t('survey.btn.save'))}</button>`
        + `<button class="sbtn close" data-act="retally" data-id="${e.seq}">${esc(t('survey.btn.close'))}</button></span>`;
    } else if (e.tally) {
      tx = `<button class="sv-tallybtn" data-act="retally" data-id="${e.seq}" title="${esc(t('survey.log.retally_title'))}">${counts(e.tally, true)}</button> ${tx}`;
    }
    return `<div class="sv-lr${e.kind === 'report' ? ' rep' : ''}${e.seq === st.fresh ? ' sv-new' : ''}"><span class="sv-m">${hm(e.t)}</span>`
      + `<b>${esc(e.team || t('survey.log.exercise'))}</b><b>${esc(e.obj || '')}</b>${ev}<span class="sv-tx">${tx}</span></div>`;
  };
  return { n: rows.length, html: rows.length ? rows.map(line).join('') : `<div class="sv-empty">${esc(t('survey.log.empty'))}</div>` };
}

export function logFilter(b, st) {
  const opt = (k, n) => `<option value="${k}|${esc(n)}"${st.sel === `${k}|${n}` ? ' selected' : ''}>${esc(n)}</option>`;
  return `<option value="">${esc(t('survey.log.all'))}</option>`
    + `<optgroup label="${esc(t('survey.log.teams'))}">${[...b.teams.keys()].map((n) => opt('team', n)).join('')}</optgroup>`
    + `<optgroup label="${esc(t('survey.log.objectives'))}">${[...b.objs.keys()].map((n) => opt('obj', n)).join('')}</optgroup>`;
}

// ---- templates ----------------------------------------------------------------------------
export function templateBox(list) {
  const chips = (list || []).map((x) => `<button class="sv-chip sv-tpl" data-act="tplload" data-file="${esc(x.file)}" title="${esc(t('survey.tpl.saved', { at: x.saved ? new Date(x.saved * 1000).toLocaleString() : '—' }))}">`
    + `<b>${esc(x.name)}</b> <span class="sv-m">${esc(t('survey.tpl.counts', { objs: x.objectives, teams: x.teams }))}</span></button>`).join('');
  return `<div class="sv-asg sv-tplbox"><div><div class="sv-asg-l">${esc(t('survey.tpl.head'))}</div>`
    + `<div class="sv-chips">${list === null ? `<span class="sv-m">…</span>` : chips || `<span class="sv-m">${esc(t('survey.tpl.none'))}</span>`}</div></div>`
    + `<div class="sv-asg-go"><button class="ctl-btn close" data-act="tplopen">${esc(t('survey.btn.close'))}</button></div></div>`;
}
