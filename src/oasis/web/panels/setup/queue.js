// SETUP's queue: the ticks as one plan (/api/setup/queue), listed over the log
// (removals first, each with its x), INSTALL and REBOOT in the bar, each in its own cell.
// As each job ends its line takes the outcome's colour (done green, done but
// needing settings amber, failed red), and the run stays listed until CLEAR. REBOOT lights
// only when something that ran needs one, is asked first, and only the
// operator's press reboots. Each job's log runs in the terminal as it goes.

import { t } from '/js/texts.js';
import { changes, outcome } from './setup-model.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const JOB_POLL_MS = 1200;            // only while a job runs
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const $ = (id) => document.getElementById(id);
const LOG_KEYS = { install: 'setup.log.install', remove: 'setup.log.remove', country: 'setup.log.country',
                   settings: 'setup.log.settings', update: 'setup.log.update' };
export const EMPTY = { install: [], remove: [], choose: [], refused: [], conflicts: [], pins: [], unnamed: false };

export async function post(url, body) {
  const r = await fetch(url, { method: 'POST', headers: HEADERS, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.ok === false) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}

const body = (st) => ({ ...changes(st.rows, st.want), choices: st.choices });

export async function plan(st) {
  const c = changes(st.rows, st.want);
  if (!c.install.length && !c.remove.length) { st.plan = EMPTY; return; }
  try {
    st.plan = await post('/api/setup/queue', body(st));
  } catch (err) {
    st.plan = EMPTY;
    log(t('setup.queue.plan_failed', { error: err.message }));
  }
}

// A queued feature: the operator's own has its x; one the plan brought along says why.
function item(i, st, queued) {
  const state = outcome(i.id, st) || queued;
  const now = st.now && st.now.feature === i.id ? ' now' : '';
  const reboot = i.reboot ? ` <span class="su-reboot" title="${esc(t('setup.row.reboot'))}">⚠</span>` : '';
  const x = st.want.has(i.id) && !st.running
    ? `<button type="button" class="su-x" data-untick="${esc(i.id)}" title="${esc(t('setup.queue.take_out'))}">✕</button>` : '';
  return `<div class="su-q${now}" data-state="${state}"><span>${esc(i.title)}${reboot}`
    + `${i.why ? `<span class="su-q-why"> · ${esc(i.why)}</span>` : ''}</span>${x}</div>`;
}

export function render(st) {
  const p = st.plan;
  const choose = p.choose.map((c) => `<fieldset class="su-pick" data-need="${esc(c.need)}">`
    + `<legend>${esc(t('setup.queue.choose', { need: c.need }))}</legend>`
    + c.providers.map((f) => `<label><input type="radio" name="need-${esc(c.need)}" value="${esc(f.id)}"> ${esc(f.title)}</label>`).join('')
    + '</fieldset>').join('');
  const said = [
    ...(p.unnamed && p.install.length ? [t('setup.queue.no_station')] : []),     // who and where first
    ...p.refused.map((r) => t('setup.queue.refused', { feature: r.title, names: r.by.join(', ') })),
    ...(p.conflicts || []).map((c) => t('setup.queue.conflict', { feature: c.title, names: c.with.join(', ') })),
    ...(p.pins || []).map((c) => t('setup.queue.pin_taken', { feature: c.title, pin: c.pin, name: c.with })),
  ].map((line) => `<div class="su-refused">${esc(line)}</div>`).join('');
  const steps = p.install.length + p.remove.length;
  const last = st.last && !steps && !said && !choose ? st.last : null;
  $('su-queue').innerHTML = last
    ? `<div class="su-ql">${esc(t('setup.queue.last'))}</div>${[...last.remove.map((i) => item(i, st, 'drop')), ...last.install.map((i) => item(i, st, 'add'))].join('')}`
    : steps || said || choose
    ? (p.remove.length ? `<div class="su-ql">${esc(t('setup.queue.remove_first'))}</div>${p.remove.map((i) => item(i, st, 'drop')).join('')}` : '')
      + (p.install.length ? `<div class="su-ql">${esc(t('setup.queue.install'))}</div>${p.install.map((i) => item(i, st, 'add')).join('')}` : '')
      + said + choose
    : `<div class="su-help">${esc(t('setup.queue.empty'))}</div>`;
  const blocked = p.choose.length > 0 || p.refused.length > 0 || (p.conflicts || []).length > 0
    || (p.pins || []).length > 0
    || Boolean(p.unnamed && p.install.length);
  $('su-run').disabled = !steps || blocked || Boolean(st.running) || st.sync;
  $('su-clear').disabled = (!steps && !p.refused.length && !st.last) || Boolean(st.running);
  $('su-c-queue').textContent = st.running ? t('setup.bar.running', { n: st.running.i + 1, total: st.running.jobs.length })
    : t('setup.bar.queued', { install: p.install.length, remove: p.remove.length });
  const queued = [...p.install, ...p.remove].filter((i) => i.reboot).map((i) => i.title);
  const warn = $('su-warn');
  warn.hidden = !queued.length && !st.reboot.length;
  warn.textContent = st.reboot.length ? t('setup.reboot.pending', { names: st.reboot.map((f) => f.title).join(', ') })
    : t('setup.reboot.queued', { names: queued.join(', ') });
  const box = $('su-state');
  // SYNC NEEDED: the root worker's copy is another version than this code (bash install.sh --sync).
  box.className = `con-badge con-box ${st.running ? 'up' : st.sync || steps || st.reboot.length ? 'warn' : 'up'}`;
  box.textContent = st.running ? t('setup.box.running') : st.sync ? t('setup.box.sync')
    : steps ? t('setup.box.queued', { n: steps }) : st.reboot.length ? t('setup.box.reboot') : t('setup.box.ready');
  box.title = st.sync ? t('setup.box.sync_tip') : '';
}

export function log(line, cls = '') {
  const el = $('su-log');
  if (!el) return;
  if (el.dataset.empty) { el.textContent = ''; delete el.dataset.empty; }
  const span = document.createElement('span');
  if (cls) span.className = cls;
  span.textContent = `${line}\n`;
  el.append(span);
  el.scrollTop = el.scrollHeight;
}

// One job, followed to its end: its log lines as they come, then the outcome.
async function follow(jobId) {
  let shown = 0;
  for (;;) {
    const r = await fetch(`/api/setup/jobs/${encodeURIComponent(jobId)}`, { cache: 'no-store' });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.ok) { log(d.error || `HTTP ${r.status}`, 'err'); return false; }
    const lines = (d.log || '').split('\n').filter(Boolean);
    lines.slice(shown).forEach((l) => log(`  ${l}`));
    shown = lines.length;
    if (d.state === 'done') {
      if (d.result.ok) log(`  ${t('setup.job.done')}`, 'ok');
      else log(`  ${t('setup.job.failed', { error: d.result.error })}`, 'err');
      return d.result.ok;
    }
    await new Promise((res) => setTimeout(res, JOB_POLL_MS));
  }
}

// Jobs already queued (a new country's pack, a plugin's settings), or the queue the ticks made.
export async function runJobs(st, jobs, redraw) {
  st.running = { jobs, i: 0 };
  for (; st.running.i < jobs.length; st.running.i += 1) {
    const j = jobs[st.running.i];
    st.now = j;
    redraw();
    log(`▸ ${t(LOG_KEYS[j.action], { feature: j.title || j.feature })}`, 'step');
    const ok = await follow(j.job);
    if (!ok) st.failed.add(j.feature);
    if (j.feature && st.outcome) st.outcome.set(j.feature, ok);
    if (st.reload) await st.reload();              // what the feature now lacks: its line amber at once
  }
  st.running = null;
  st.now = null;
  log(t('setup.log.finished'), 'ok');
}

export async function run(st, redraw) {
  const titles = new Map([...st.plan.install, ...st.plan.remove].map((i) => [i.id, i.title]));
  st.last = { install: [...st.plan.install], remove: [...st.plan.remove] };
  st.outcome = new Map();
  let d;
  try {
    d = await post('/api/setup/queue/run', body(st));
  } catch (err) {
    log(t('setup.job.not_started', { error: err.message }), 'err');
    st.last = null;
    return;
  }
  await runJobs(st, d.jobs.map((j) => ({ ...j, title: titles.get(j.feature) })), redraw);
}

export async function reboot() {
  try {
    await post('/api/setup/reboot', { confirm: true });
    log(t('setup.reboot.sent'), 'step');
  } catch (err) {
    log(t('setup.reboot.failed', { error: err.message }), 'err');
  }
}
