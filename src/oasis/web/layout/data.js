// The DATA card: how old the station's datasets are (/api/data, common/datasets.py).
// The ones the station refreshes first, their names in the status colours
// (green fresh; amber old, held back on a metered link, or failing); then,
// under a thin rule, the operator's own (USER) and what comes with OASIS
// (SHIPPED) in blue. Only the first colour the card. UPDATE runs the pass
// now, a large one even on a metered link. No polling: the card reads again
// on data.changed (the pass, the worker, UPDATE).

import { t } from '/js/texts.js';
import { subscribe } from '/js/events.js';
import { getJson, sendJson } from './api.js';
import { cardState, face, grade, groups } from './data-model.js';
import { blip } from './leds.js';

const TAG = { user: 'layout.data.user', shipped: 'layout.data.shipped' };
const STATE_TEXT = { stale: 'layout.data.state.stale', deferred: 'layout.data.state.deferred',
  missing: 'layout.data.state.missing' };

/** "0.4 d", "16 d"; "—" when never. */
export function age(days) {
  if (days == null) return '—';
  return days < 1 ? t('layout.data.days', { n: days.toFixed(1) }) : t('layout.data.days', { n: Math.floor(days) });
}

function tip(r) {
  if (r.busy) return t('layout.data.busy');
  if (r.error) return t('layout.data.failed', { error: r.error });
  return STATE_TEXT[r.state] ? t(STATE_TEXT[r.state]) : t('layout.data.state.fresh');
}

function row(r) {
  const el = document.createElement('div');
  el.className = `data-row ${r.kind}`;
  const name = document.createElement('span');
  name.className = `data-name${r.kind === 'auto' ? ` ${grade(r)}` : ''}`;
  name.textContent = r.name;
  el.appendChild(name);
  if (TAG[r.kind]) {
    const tag = document.createElement('span');
    tag.className = 'data-tag';
    tag.textContent = t(TAG[r.kind]);
    el.appendChild(tag);
  }
  const val = document.createElement('span');
  val.className = 'data-age';
  val.textContent = r.busy ? t('layout.data.updating') : r.kind === 'shipped' ? (r.as_of || '—') : age(r.age_days);
  el.appendChild(val);
  el.title = r.kind === 'auto' ? tip(r) : r.kind === 'user' ? t('layout.data.tip.user') : t('layout.data.tip.shipped');
  return el;
}

export function start() {
  const card = document.getElementById('spare-card');
  const body = document.getElementById('data-rows');
  const btn = document.getElementById('data-update');

  async function paint() {
    let d;
    try { d = await getJson('/api/data'); } catch (_) { return; }
    const rows = d.rows || [];
    card.classList.remove('up', 'warn', 'absent');
    card.classList.add(cardState(rows));
    btn.hidden = !rows.some((r) => r.kind === 'auto');
    const f = face(rows);
    document.getElementById('data-face').textContent = f.name || (f.n ? t('layout.data.face_ok', { n: f.n }) : '—');
    const { auto, rest } = groups(rows);
    // The marker: the oldest the station refreshes; the source: what else it keeps.
    const oldest = auto.filter((r) => r.age_days != null).sort((a, b) => b.age_days - a.age_days)[0];
    document.getElementById('data-mark').textContent = oldest ? t('layout.data.mark', { name: oldest.name, age: age(oldest.age_days) }) : '—';
    document.getElementById('data-line').textContent = rows.length
      ? t('layout.data.line', { user: rest.filter((r) => r.kind === 'user').length, shipped: rest.filter((r) => r.kind === 'shipped').length }) : '';
    blip(card);
    if (!rows.length) return;
    body.replaceChildren(...auto.map(row));
    if (rest.length) {
      const sep = document.createElement('hr');
      sep.className = 'data-sep';
      body.append(sep, ...rest.map(row));
    }
  }

  btn.addEventListener('click', async () => {
    btn.disabled = true;
    let busy = false;
    try { busy = (await sendJson('POST', '/api/data/refresh', {})).busy; } catch (_) { /* the card says what happened */ }
    btn.title = busy ? t('layout.data.running') : '';
    setTimeout(() => { btn.disabled = false; btn.title = ''; }, 5000);
  });
  subscribe('data.changed', paint);
  paint();
}
