// SURVEY: every press is an event on the station (POST /api/survey/event), the board derived
// from them (model.js); every open SURVEY follows survey.changed. Clocks are the station's
// (the page keeps its offset). Spec: specs/2026-11-06-survey-spec.md.

import { subscribe } from '/js/events.js';
import { saveLocal, toast } from '/js/form-backup.js';
import { t } from '/js/texts.js';
import { ARM_MS } from '/js/two-press.js';
import { keepWidest } from '/js/widest.js';
import { PRESETS, csv, derive, planOk, tallyAny, tallyCol } from './model.js';
import * as S from './scribe.js';
import * as V from './view.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };   // every write carries it
const st = {
  el: null, shown: false, survey: null, events: [], seq: 0, skew: 0, b: null,
  view: 'log', ocolour: null, tally: {}, retally: null, rtDraft: {}, open: null, edit: null, draft: null, planOpen: false, oplan: null, tpl: undefined, rot: false, sel: null, recol: null,
  rep: { team: null, col: null }, noteText: false, armed: null, fresh: 0, redraw: false, timer: null,
};
const q = (id) => st.el.querySelector(`#sv-${id}`);
const now = () => Date.now() / 1000 + st.skew;          // the station's time
const clockNow = () => st.b?.ex.end ?? now();            // every clock stops at ENDEX

// ---- the record ---------------------------------------------------------------------------
async function load(full = false) {
  const r = await fetch(`/api/survey?since=${full ? 0 : st.seq}`, { cache: 'no-store' }).then((x) => x.json());
  if (!r.ok) return;
  if (r.now) st.skew = r.now - Date.now() / 1000;
  if (!st.survey || r.survey.id !== st.survey.id || full) { st.survey = r.survey; st.events = []; }
  const known = new Set(st.events.map((e) => e.seq));
  st.events.push(...r.events.filter((e) => !known.has(e.seq)));
  st.seq = Math.max(st.seq, r.seq);
  rebuild();
}

async function send(body) {
  const r = await fetch('/api/survey/event', {
    method: 'POST', headers: HEADERS, body: JSON.stringify(body),
  }).then((x) => x.json()).catch(() => ({ ok: false, error: t('survey.toast.offline') }));
  if (!r.ok) { toast(r.error || t('survey.toast.offline'), true); return null; }
  st.fresh = r.event.seq;
  if (!st.events.some((e) => e.seq === r.event.seq)) st.events.push(r.event);
  st.events.sort((a, b) => a.seq - b.seq);
  rebuild();
  return r.event;
}

function rebuild() {
  st.b = derive(st.events);
  if (document.activeElement !== q('name')) q('name').value = st.b.name;
  render();
}

const used = (what, name) => st.events.some((e) => !['obj', 'team', 'rename', 'remove', 'objplan', 'objcolour'].includes(e.kind) && e[what] === name);

// ---- drawing ------------------------------------------------------------------------------
// Each card redraws whole on every tick; what is typed, the cursor and each list's scroll survive.
function keepFocus(fn) {
  const ae = document.activeElement;
  const key = ae && ae.tagName === 'INPUT' && st.el.contains(ae) ? (ae.id ? `#${ae.id}` : ae.dataset.plan ? `[data-plan="${ae.dataset.plan}"]` : ae.dataset.tally ? `[data-tally="${ae.dataset.tally}"]`
    : ae.dataset.rt ? `[data-rt="${ae.dataset.rt}"]` : null) : null;
  const typed = key ? { v: ae.value, a: ae.selectionStart, b: ae.selectionEnd } : null;
  const note = q('note')?.value || '';
  const scroll = ['#sv-log', '#sv-teams', '.sv-rot'].map((c) => [c, st.el.querySelector(c)?.scrollTop || 0]);
  st.redraw = true;
  fn();
  st.redraw = false;
  if (q('note')) q('note').value = note;
  for (const [c, y] of scroll) { const n = st.el.querySelector(c); if (n) n.scrollTop = y; }
  const back = key && st.el.querySelector(key);
  if (back && back !== document.activeElement) {
    back.value = typed.v; back.focus();
    try { back.setSelectionRange(typed.a, typed.b); } catch { /* a field without a caret */ }
  }
}

function render() {
  if (!st.el || !st.b) return;
  const b = st.b; const tnow = clockNow();
  keepFocus(() => {
    const c = V.barCells(b, tnow, st);
    q('state').innerHTML = c.state;
    q('teams-l').textContent = c.teams; q('teams-v').innerHTML = c.teamsV;
    q('ex-l').innerHTML = c.ex; q('ex-v').innerHTML = c.exV; q('ex-cell').title = c.exTitle;
    q('ex-btn').innerHTML = c.button;
    q('ex-btn-cell').hidden = !c.button;                    // after ENDEX the cell goes
    q('new').textContent = t(st.armed === '#new' ? 'survey.btn.confirm' : 'survey.btn.new');
    q('new').classList.toggle('ok', st.armed !== '#new');   // CONFIRM is red, as ENDEX's and CANCEL's
    q('new').classList.toggle('cancel', st.armed === '#new');
    q('tplsave').disabled = !b.name || (!b.objs.size && !b.teams.size);
    q('tplopen').disabled = b.ex.on;                        // not while an exercise runs: ENDEX first
    q('tplopen').title = b.ex.on ? t('survey.tpl.not_running') : '';
    q('tplopen').setAttribute('aria-pressed', String(st.tpl !== undefined));
    q('tplbox').innerHTML = st.tpl !== undefined ? V.templateBox(st.tpl) : '';
    if (q('ex')) keepWidest(q('ex'), b.ex.on ? ['survey.btn.endex', 'survey.btn.confirm'] : ['survey.btn.startex']);
    q('rot').setAttribute('aria-pressed', String(st.rot));
    q('objs-hint').textContent = t(st.rot ? 'survey.objs.hint_rotation' : 'survey.objs.hint');
    // ROTATION: each team through every objective; SURVEY: each objective once. Chosen before STARTEX.
    q('mode').innerHTML = b.ex.start ? `<span class="sv-tag">${V.esc(t(b.mode === 'survey' ? 'survey.mode.survey' : 'survey.mode.rotation'))}</span>`
      : `<span class="seg con-seg">${['rotation', 'survey'].map((m) => `<button data-act="mode" data-m="${m}" aria-pressed="${b.mode === m}">${V.esc(t(m === 'survey' ? 'survey.mode.survey' : 'survey.mode.rotation'))}</button>`).join('')}</span>`;
    q('objs').innerHTML = st.rot ? V.rotation(b, tnow) : V.tiles(b, st, used);
    q('plan-line').textContent = t('survey.plan.label', { plan: V.planLine(b.plan) });   // the default; an objective may have its own
    q('plan-btn').innerHTML = b.ex.start ? `<span class="sv-tag">${V.esc(t('survey.plan.locked'))}</span>`
      : `<button class="sbtn nav" data-act="plan" aria-pressed="${st.planOpen}">${V.esc(t('survey.btn.plan'))}</button>`;
    q('planbox').innerHTML = st.planOpen && !b.ex.start ? V.planBox(st.draft) : '';
    const teams = [...b.teams.values()];
    q('teams').innerHTML = teams.length ? teams.map((tm) => V.teamRow(tm, b, tnow, st, used)).join('')
      : `<div class="sv-none">${V.esc(t('survey.teams.empty'))}</div>`;
    if (st.rep.team && !b.teams.get(st.rep.team)?.asg) st.rep.team = null;
    q('rep').innerHTML = V.reportBody(b, st);
    const scribe = st.view === 'scribe';
    q('v-log').setAttribute('aria-pressed', String(!scribe));
    q('v-scribe').setAttribute('aria-pressed', String(scribe));
    q('log-hint').textContent = t(scribe ? 'survey.scribe.hint' : 'survey.log.newest');
    q('lsel').hidden = scribe;
    if (!scribe && document.activeElement !== q('lsel')) q('lsel').innerHTML = V.logFilter(b, st);
    const log = scribe ? S.view() : V.logRows(b, st);
    q('log').innerHTML = log.html;
    q('log-n').textContent = t(scribe ? 'survey.scribe.lines' : 'survey.log.entries', { n: log.n });
  });
  st.fresh = 0;                                           // a new row flashes once, not every tick
}

// ---- presses ------------------------------------------------------------------------------
// Two presses for what cannot be taken back (ENDEX, CANCEL, NEW SURVEY): the word asks, 4 s.
function arm(key) {
  if (st.armed === key) { st.armed = null; return true; }
  st.armed = key;
  setTimeout(() => { if (st.armed === key) { st.armed = null; render(); } }, ARM_MS);
  render();
  return false;
}

function addName(kind, input) {
  const v = q(input).value.trim();
  if (!v) return;
  send({ kind, [kind]: v }).then((e) => { if (e) q(input).value = ''; });
}

function act(btn) {
  const d = btn.dataset; const b = st.b;
  if (d.act !== 'recol' && d.act !== 'setcol') st.recol = null;
  switch (d.act) {
    case 'addobj': addName('obj', 'newobj'); break;
    case 'addteam': addName('team', 'newteam'); break;
    case 'rot': st.rot = !st.rot; render(); break;
    case 'view':
      st.view = d.v;
      if (st.view === 'scribe') S.follow(render); else S.stop();
      render(); break;
    case 'edit':
      st.edit = { what: d.what, name: d.name }; render();
      setTimeout(() => { const i = q('edit'); if (i) { i.focus(); i.select(); } }, 0);
      break;
    case 'remove': send({ kind: 'remove', what: d.what, name: d.name }); break;
    case 'plan': st.planOpen = !st.planOpen; st.oplan = null; st.draft = { ...(b.plan || PRESETS.exercise) }; render(); break;
    case 'oplan': {                                        // one objective's plan, from its current one
      const o = b.objs.get(d.obj);
      if (b.ex.start || !o) break;
      st.oplan = st.oplan === d.obj ? null : d.obj; st.planOpen = false;
      st.draft = { ...(o.plan || b.plan || PRESETS.exercise) }; render(); break;
    }
    case 'ocolour': st.ocolour = st.ocolour === d.obj ? null : d.obj; render(); break;
    case 'setocolour':
      send({ kind: 'objcolour', obj: d.obj, colour: d.c === '' ? null : Number(d.c) }).then((e) => { if (e) { st.ocolour = null; render(); } });
      break;
    case 'odefault': send({ kind: 'objplan', obj: d.obj, plan: null }).then((e) => { if (e) { st.oplan = null; render(); } }); break;
    case 'mode': if (d.m !== b.mode) send({ kind: 'mode', mode: d.m }); break;
    case 'preset': st.draft = { ...PRESETS[d.p] }; render(); break;
    case 'saveplan':
      if (!planOk(st.draft)) break;
      send(st.oplan ? { kind: 'objplan', obj: st.oplan, plan: st.draft } : { kind: 'plan', plan: st.draft })
        .then((e) => { if (e) { st.planOpen = false; st.oplan = null; render(); } });
      break;
    case 'startex': send({ kind: 'startex' }); break;
    case 'tplsave': saveTemplate(); break;
    case 'tplopen':
      if (st.tpl !== undefined) { st.tpl = undefined; render(); break; }
      st.tpl = null; render();
      fetch('/api/survey/templates', { cache: 'no-store' }).then((r) => r.json())
        .then((r) => { if (st.tpl === null) { st.tpl = r.ok ? r.templates : []; render(); } }).catch(() => { st.tpl = []; render(); });
      break;
    case 'tplload': loadTemplate(d.file); break;
    case 'endex': if (arm('#endex')) send({ kind: 'endex' }); break;
    case 'assign': st.open = st.open === d.team ? null : d.team; render(); break;
    case 'doassign': st.open = null; send({ kind: 'assign', team: d.team, obj: d.obj }); break;
    case 'left': send({ kind: 'left', team: d.team }); break;
    case 'cancel': if (arm(`cancel:${d.team}`)) send({ kind: 'cancel', team: d.team }); break;
    case 'step': if (d.step === 'arrived' || arm(`step:${d.team}`)) send({ kind: d.step, team: d.team }); break;   // DONE, CLEAR: twice
    case 'contact':                                       // the team answered: logged, the report timer again
      st.rep.team = d.team;
      send({ kind: 'contact', team: d.team }).then(() => q('note')?.focus());
      break;
    case 'rteam': st.rep.team = d.team; render(); break;
    case 'rcol': st.rep.col = st.rep.col === d.col ? null : d.col; render(); break;
    case 'log': logReport(); break;
    case 'recol': st.recol = Number(d.id); render(); break;
    case 'retally': {
      const id = Number(d.id);
      st.retally = st.retally === id ? null : id;
      st.rtDraft = { ...((b.log.find((e) => e.seq === id) || {}).tally || {}) }; render(); break;
    }
    case 'saveretally': send({ kind: 'retally', id: Number(d.id), tally: st.rtDraft }).then((e) => { if (e) { st.retally = null; render(); } }); break;
    case 'setcol': st.recol = null; send({ kind: 'recolour', id: Number(d.id), col: d.col }); break;
    default: break;
  }
}

// No colour chosen: BLUE, the neutral one; corrected afterwards on the LOG's colour word.
function logReport() {
  const note = q('note');
  const tally = tallyAny(st.tally) ? st.tally : null;
  if (!st.rep.team || !note || (!note.value.trim() && !tally)) return;
  // A tally with no colour chosen takes its worst; a plain message, BLUE.
  const col = st.rep.col || (tally ? tallyCol(tally) : 'b');
  send({ kind: 'report', team: st.rep.team, col, note: note.value.trim(), ...(tally ? { tally } : {}) }).then((e) => {
    if (!e) return;
    if (document.activeElement?.dataset?.tally) document.activeElement.blur();   // or the redraw keeps the typed number
    q('note').value = ''; st.noteText = false; st.rep.col = null; st.tally = {}; render();
    q('note')?.focus();
  });
}

function rename(input) {
  const e = st.edit; st.edit = null;
  const to = input.value.trim();
  if (e && to && to !== e.name) send({ kind: 'rename', what: e.what, from: e.name, to });
  else render();
}

function newSurvey() {
  if (!arm('#new')) return;
  fetch('/api/survey/new', { method: 'POST', headers: HEADERS }).then((r) => r.json()).then((r) => {
    if (!r.ok) { toast(r.error, true); return; }
    st.open = null; st.planOpen = false; st.oplan = null; st.sel = null; st.rep = { team: null, col: null };
    load(true);
  }).catch(() => toast(t('survey.toast.offline'), true));
}

// The setup only: name, ROTATION or SURVEY, objectives with their own plans, teams, the default plan.
function saveTemplate() {
  const b = st.b;
  const body = { name: b.name, mode: b.mode, plan: b.plan, teams: [...b.teams.keys()],
    objectives: [...b.objs.values()].map((o) => ({ name: o.name, plan: o.plan, colour: o.colour })) };
  fetch('/api/survey/templates', { method: 'POST', headers: HEADERS, body: JSON.stringify(body) })
    .then((r) => r.json()).then((r) => toast(r.ok ? t('survey.toast.tpl_saved', { name: r.template.name }) : r.error, !r.ok))
    .catch(() => toast(t('survey.toast.offline'), true));
}

function loadTemplate(file) {
  fetch('/api/survey/templates/load', { method: 'POST', headers: HEADERS, body: JSON.stringify({ file }) })
    .then((r) => r.json()).then((r) => {
      if (!r.ok) { toast(r.error, true); return; }
      st.tpl = undefined; st.open = null; st.planOpen = false; st.oplan = null; st.sel = null; st.rep = { team: null, col: null };
      load(true);
    }).catch(() => toast(t('survey.toast.offline'), true));
}

function exportCsv() {
  const b = st.b;
  const words = { text: (e) => V.logText(e, b) };
  const name = `survey-${(b.name || 'survey').replace(/[^\w.-]+/g, '-').toLowerCase()}-${new Date().toISOString().slice(0, 10)}.csv`;
  saveLocal(name, csv(b.log, words), 'text/csv');
  toast(t('survey.toast.exported', { file: name }));
}

// ---- the panel ----------------------------------------------------------------------------
export async function mount(el) {
  st.el = el;
  el.addEventListener('click', (ev) => { const b = ev.target.closest('[data-act]'); if (b && el.contains(b) && !b.disabled) act(b); });
  el.addEventListener('keydown', (ev) => {
    const id = ev.target.id;
    if (id === 'sv-edit' && (ev.key === 'Enter' || ev.key === 'Escape')) {
      if (ev.key === 'Enter') rename(ev.target); else { st.edit = null; render(); }
      return;
    }
    if (ev.key !== 'Enter') return;
    if (id === 'sv-newobj') addName('obj', 'newobj');
    if (id === 'sv-newteam') addName('team', 'newteam');
    if (id === 'sv-note' || ev.target.dataset.tally) logReport();
    if (id === 'sv-name') ev.target.blur();
  });
  el.addEventListener('focusout', (ev) => {               // leaving a name being edited keeps it
    if (ev.target.id === 'sv-edit' && st.edit && !st.redraw) rename(ev.target);
  });
  el.addEventListener('input', (ev) => {
    if (ev.target.id === 'sv-note') {
      st.noteText = Boolean(ev.target.value.trim());
      if (q('logbtn')) q('logbtn').disabled = !(st.rep.team && (st.noteText || tallyAny(st.tally)));
    }
    const num = (x) => { const v = parseInt(x, 10); return v > 0 ? Math.min(v, 9999) : 0; };
    if (ev.target.dataset.tally) {                        // the REPORT's numbers: kept across the redraws
      st.tally[ev.target.dataset.tally] = num(ev.target.value);
      if (q('logbtn')) q('logbtn').disabled = !(st.rep.team && (st.noteText || tallyAny(st.tally)));
    }
    if (ev.target.dataset.rt) st.rtDraft[ev.target.dataset.rt] = num(ev.target.value);
    if (ev.target.dataset.plan && st.draft) {
      const v = parseInt(ev.target.value, 10);
      st.draft[ev.target.dataset.plan] = v > 0 ? v : null;
      if (q('saveplan')) q('saveplan').disabled = !planOk(st.draft);
    }
  });
  el.addEventListener('change', (ev) => {
    if (ev.target.id === 'sv-lsel') { st.sel = ev.target.value || null; render(); }
    if (ev.target.id === 'sv-name' && st.b && ev.target.value.trim() !== st.b.name) send({ kind: 'name', name: ev.target.value.trim() });
  });
  q('new').addEventListener('click', newSurvey);
  q('csv').addEventListener('click', exportCsv);
  keepWidest(q('new'), ['survey.btn.new', 'survey.btn.confirm']);
  subscribe('survey.changed', (env) => {
    const d = env.data || {};
    if (st.survey && d.survey !== st.survey.id) load(true).catch(() => {});
    else if ((d.seq || 0) > st.seq) load().catch(() => {});
  });
  await load(true).catch(() => toast(t('survey.toast.offline'), true));
}

export function show() {
  st.shown = true;
  if (!st.timer) st.timer = setInterval(() => { if (document.activeElement?.tagName !== 'SELECT') render(); }, 1000);
  if (st.view === 'scribe') S.follow(render);
  load().catch(() => {});
}

export function hide() {
  st.shown = false;
  clearInterval(st.timer);
  st.timer = null;
  S.stop();                                               // SCRIBE's stream only while it is seen
}
