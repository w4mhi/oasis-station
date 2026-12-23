// DIAG's INSTALLS view (the maintainer, 2026-10-24: a failed install's reason was only in
// data/installer-queue on the station): the installer's jobs of the last 7 days, from
// Setup, install.sh or the nightly refresh, newest first, failed in red; a job chosen,
// its log beside, masked as DIAG's reports are. Read on a look, never polled.

import { formatDate, t } from '/js/texts.js';

const st = { el: null, jobs: [], id: null, log: '' };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const q = (id) => st.el.querySelector(`#dg-${id}`);
const TYPE_TEXT = { install_feature: 'diag.installs.install', remove_feature: 'diag.installs.remove',
  refresh_feature: 'diag.installs.refresh', factory_reset: 'diag.installs.reset',
  check_updates: 'diag.installs.check' };
const when = (iso) => (iso ? formatDate(new Date(iso), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }) : '—');
const cls = (j) => (j.state !== 'done' ? 'warn' : j.ok ? 'up' : 'down');
const word = (j) => t(j.state !== 'done' ? 'diag.installs.queued' : j.ok ? 'diag.installs.ok' : 'diag.installs.failed');
const what = (j) => `${TYPE_TEXT[j.type] ? t(TYPE_TEXT[j.type]) : (j.type || '?')}${j.feature ? ` · ${j.feature}` : ''}`;

async function get(path) {
  try {
    const d = await (await fetch(path, { cache: 'no-store' })).json();
    return d.ok ? d : null;
  } catch (_) { return null; }
}

function renderBar() {
  const failed = st.jobs.filter((j) => j.state === 'done' && !j.ok).length;
  q('i-jobs').textContent = String(st.jobs.length);
  q('i-failed').textContent = String(failed);
  q('i-failed').className = `con-cell-v dg-k ${failed ? 'down' : ''}`;
  q('i-last').textContent = st.jobs[0] ? when(st.jobs[0].finished_at) : '—';
}

function renderList() {
  q('i-list').innerHTML = st.jobs.length ? st.jobs.map((j) => `<div class="dg-row ${cls(j)}" role="option" tabindex="0"`
    + ` data-job="${esc(j.id)}" aria-selected="${j.id === st.id}"><b>${esc(what(j))}</b><i>${esc(word(j))}</i>`
    + `<span>${esc(j.ok === false && j.error ? j.error : when(j.finished_at))}</span></div>`).join('')
    : `<div class="dg-note">${esc(t('diag.installs.none'))}</div>`;
}

// The log, a line each; on a failed job the first FAIL line marked, as a journal's first error.
function renderLog() {
  const j = st.jobs.find((x) => x.id === st.id);
  q('i-log-h').textContent = j ? `${what(j)} · ${when(j.finished_at)}` : '';
  if (!j) { q('i-log').innerHTML = `<div class="dg-note">${esc(t('diag.installs.pick'))}</div>`; return; }
  let first = true;
  q('i-log').innerHTML = st.log.split('\n').map((line) => {
    const bad = /^FAIL\b|Error|^E: /.test(line);
    const mark = bad && first && j.ok === false;
    if (mark) first = false;
    return `<div class="dg-jr dg-fl${bad ? ' dg-error' : ''}${mark ? ' dg-firstline' : ''}"><span></span><span>${esc(line)}</span></div>`;
  }).join('');
  q('i-log').querySelector('.dg-firstline')?.scrollIntoView({ block: 'center' });
}

async function choose(id) {
  st.id = id;
  renderList();
  const d = await get(`/api/diag/installs/${encodeURIComponent(id)}`);
  st.log = d ? d.log : '';
  renderLog();
}

export async function load() {
  const d = await get('/api/diag/installs');
  st.jobs = d ? d.jobs : [];
  renderBar();
  // The newest failed job, else the newest: what the operator came for.
  if (!st.jobs.some((j) => j.id === st.id)) st.id = (st.jobs.find((j) => j.state === 'done' && !j.ok) || st.jobs[0] || {}).id || null;
  renderList();
  if (st.id) await choose(st.id); else renderLog();
}

export function mount(el) {
  st.el = el;
  const pick = (ev) => {
    const r = ev.target.closest('[data-job]');
    if (r && (ev.type === 'click' || ev.key === 'Enter')) choose(r.dataset.job);
  };
  q('i-list').addEventListener('click', pick);
  q('i-list').addEventListener('keydown', pick);
  q('i-refresh').addEventListener('click', load);
}
