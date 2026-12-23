// SETUP's FACTORY RESET, opened in the middle from the end of the list. Asked
// first: keep a backup on the station or delete everything for good, and the
// station's callsign typed to confirm. The root worker removes OASIS and
// reboots (cli/reset.py); the log follows it until the web server stops.

import { t } from '/js/texts.js';
import { log } from './queue.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const POLL_MS = 1200;
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const $ = (id) => document.getElementById(id);
let msg = { text: '', cls: '' };
let started = false;

async function word() {
  const r = await fetch('/api/station', { cache: 'no-store' });
  const d = await r.json().catch(() => ({}));
  return ((d.values || {}).callsign || '').trim().toUpperCase() || 'RESET';
}

export async function draw() {
  const w = await word();
  const el = $('su-reset');
  if (!el) return;
  el.innerHTML = `<p class="su-sum">${esc(t('setup.reset.note'))}</p><div class="su-reset">`
    + `<p>${esc(t('setup.reset.ask'))}</p>`
    + `<label class="su-choice"><input type="radio" name="su-backup" value="1" checked> ${esc(t('setup.reset.keep'))}</label>`
    + `<label class="su-choice"><input type="radio" name="su-backup" value="0"> ${esc(t('setup.reset.delete'))}</label>`
    + `<p class="su-warn" id="su-reset-gone" hidden>${esc(t('setup.reset.gone'))}</p>`
    + `<label class="su-choice">${esc(t('setup.reset.type', { word: w }))} <input type="text" id="su-reset-word" autocomplete="off"`
    + ` autocapitalize="characters" spellcheck="false" aria-label="${esc(t('setup.reset.type', { word: w }))}"></label>`
    + `<div class="su-actions"><button type="button" class="sbtn cancel" id="su-reset-go" disabled>${esc(t('setup.reset.go'))}</button>`
    + `<span class="su-msg ${msg.cls}" id="su-reset-msg">${esc(msg.text)}</span></div></div>`;
  $('su-reset-word').addEventListener('input', (ev) => { $('su-reset-go').disabled = started || ev.target.value.trim().toUpperCase() !== w; });
  el.addEventListener('change', (ev) => { if (ev.target.name === 'su-backup') $('su-reset-gone').hidden = ev.target.value === '1'; });
  $('su-reset-go').addEventListener('click', () => go($('su-reset-word').value, el.querySelector('[name="su-backup"]:checked').value === '1'));
}

function note(text, cls = '') {
  msg = { text, cls };
  const el = $('su-reset-msg');
  if (el) { el.textContent = text; el.className = `su-msg ${cls}`; }
}

// The job's log until the server goes: then the station is on its way down.
async function follow(job) {
  let shown = 0;
  for (;;) {
    let d;
    try {
      const r = await fetch(`/api/setup/jobs/${encodeURIComponent(job)}`, { cache: 'no-store' });
      d = await r.json();
    } catch {
      log(t('setup.reset.offline'), 'step');
      note(t('setup.reset.offline'), 'ok');
      return;
    }
    const lines = (d.log || '').split('\n').filter(Boolean);
    lines.slice(shown).forEach((l) => log(`  ${l}`));
    shown = lines.length;
    if (d.state === 'done') {
      if (d.result && !d.result.ok) { log(t('setup.reset.failed', { error: d.result.error }), 'err'); note(d.result.error, 'err'); }
      return;
    }
    await new Promise((res) => setTimeout(res, POLL_MS));
  }
}

async function go(confirm, backup) {
  started = true;
  $('su-reset-go').disabled = true;
  const r = await fetch('/api/setup/factory-reset', { method: 'POST', headers: HEADERS, body: JSON.stringify({ confirm, backup }) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.ok) {
    started = false;
    note(d.error || `HTTP ${r.status}`, 'err');
    return;
  }
  note(t('setup.reset.started'), 'ok');
  log(`▸ ${t('setup.reset.title')}`, 'step');
  await follow(d.job);
}
