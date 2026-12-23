// SETUP's updates: UPDATE ALL in the FEATURES header and UPDATE in a feature's
// card, each pressed twice (an update stops the feature's services while it
// runs). The jobs then run in the queue's log like any other.

import { t } from '/js/texts.js';
import { confirmPress, isArmed } from '/js/two-press.js';
import { keepWidest, widest } from '/js/widest.js';
import { log, post } from './queue.js';
import { updatable, updateNames } from './setup-model.js';

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/** A feature's card: what would change, who goes with it, and UPDATE; '' when it has none. */
export function card(f, st) {
  if (!f.installed || !(f.updates || []).length) return '';
  const lines = f.updates.map((u) => `<div>${esc(t(u.from ? 'setup.update.line' : 'setup.update.line_unrecorded', u))}</div>`).join('');
  const mates = (f.update_with || []).length
    ? `<div class="su-help">${esc(t('setup.update.with', { names: f.update_with.join(', ') }))}</div>` : '';
  const others = f.update_interrupts || [];
  const stops = f.update_stops_own || others.length ? `<div class="su-warn">${esc(t('setup.update.stops'))}</div>` : '';
  const also = others.length ? `<div class="su-warn">${esc(t('setup.update.interrupts', { names: others.join(', ') }))}</div>` : '';
  return `<div class="su-upd"><div class="su-upd-l">${lines}${mates}${stops}${also}</div>`
    + `<button type="button" class="sbtn ok" data-update="${esc(f.id)}"${st.running || st.sync ? ' disabled' : ''}>${esc(t('setup.update'))}</button></div>`;
}

/** After a card is drawn: its button keeps one width through CONFIRM. */
export function fit(el) {
  el.querySelectorAll('[data-update]').forEach((b) => keepWidest(b, ['setup.update', 'setup.update.confirm']));
}

const allWord = (st) => t('setup.update.all', { n: updatable(st.rows).length });

export function render(st, el) {
  const btn = el.querySelector('#su-update-all');
  btn.hidden = !updatable(st.rows).length;
  btn.disabled = Boolean(st.running) || st.sync;
  el.querySelector('#su-update-note').hidden = btn.hidden;
  if (btn.hidden || isArmed(btn)) return;
  btn.textContent = allWord(st);
  widest(btn, [['setup.update.all', { n: updatable(st.rows).length }], 'setup.update.confirm']);
}

async function start(body, runJobs) {
  let d;
  try {
    d = await post('/api/setup/update', body);
  } catch (err) {
    log(t('setup.job.not_started', { error: err.message }), 'err');
    return;
  }
  await runJobs(d.jobs);
}

export function wire(el, st, runJobs) {
  const all = el.querySelector('#su-update-all');
  all.addEventListener('click', () => {
    if (st.running) return;
    if (!confirmPress(all, t('setup.update.confirm'), () => { all.textContent = allWord(st); })) {
      log(t('setup.update.all_warn', { names: updateNames(st.rows).join(', ') }), 'step');   // once per arming
      return;
    }
    start({ all: true }, runJobs);
  });
  el.addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-update]');
    if (!btn || st.running) return;
    if (!confirmPress(btn, t('setup.update.confirm'), () => { btn.textContent = t('setup.update'); })) return;
    start({ features: [btn.dataset.update] }, runJobs);
  });
}
