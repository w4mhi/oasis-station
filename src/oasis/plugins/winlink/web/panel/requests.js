// INFO BY MAIL in WINLINK's bar: a drawer of requests the operator GETs into
// Pat's outbox, sends with CONNECT, and APPLYs when the reply is in; the OUTBOX
// cell while anything waits there. Read again on open, after each press and on
// Pat's mailbox message (Pat watches its folders): nothing is polled.

import { language, t } from '/js/texts.js';
import { parseHAMQSL, saveReport } from '/js/solar-data.js';
import { button, catalogDate, counts, kb, lamp, minutesOnAir, nextIn } from './requests-model.js';
import { closeChoose, mountChoose, openChoose } from './choose.js';

const HDR = { 'X-OASIS-Request': '1' };
// Each request's words: its name, what it brings.
const WORDS = {
  catalog: ['winlink.req.catalog.name', 'winlink.req.catalog.what'],
  keps: ['winlink.req.keps.name', 'winlink.req.keps.what'],
  solar: ['winlink.req.solar.name', 'winlink.req.solar.what'],
  nearby: ['winlink.req.nearby.name', 'winlink.req.nearby.what'],
};
const st = { el: null, rows: [], outbox: null, catalog: null, pat: false, open: false, onRadio: () => false, busy: null };
const q = (id) => st.el.querySelector(`#wl-${id}`);

function node(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

async function call(path, opts = {}) {
  const r = await fetch(path, { cache: 'no-store', ...opts });
  const d = await r.json().catch(() => ({}));          // read on every path
  if (!r.ok || d.ok === false) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}
const post = (path, body) => call(path, { method: 'POST', headers: { ...HDR, 'Content-Type': 'application/json' },
  body: JSON.stringify(body || {}) });

function say(text, err = false) {
  const m = q('rq-msg');
  m.textContent = text || '';
  m.classList.toggle('err', err);
}

export async function refresh() {
  try {
    const d = await call('/api/winlink/requests');
    Object.assign(st, { rows: d.rows || [], outbox: d.outbox, catalog: d.catalog, pat: !!d.pat });
  } catch {
    st.pat = false;
  }
  paint();
}

let soon = null;
/** Pat's mailbox message comes once per change of its folders: read again once they settle. */
export function refreshSoon() {
  clearTimeout(soon);
  soon = setTimeout(refresh, 600);
}

function sizeLine(row) {
  const parts = [t('winlink.req.size', { kb: kb(row.size) })];
  if (st.onRadio()) parts.push(t('winlink.req.rf', { min: minutesOnAir(row.size) }));
  const next = nextIn(row);
  if (next && row.state !== 'reply') parts.push(t(...next));
  return parts.join(' · ');
}

const SOLAR_TOOL = '/static/tools/solar.html';

// SOLAR's reply is saved in this browser (the solar tool's history is per
// browser), recorded, then shown in the tool. Its tab is opened on the press
// itself (a tab opened after an await is a popup the browser blocks), and
// closed again if the report cannot be applied.
async function applySolar() {
  const tab = window.open('', '_blank');
  try {
    const d = await call('/api/winlink/requests/solar/reply');
    const report = parseHAMQSL(d.xml);
    saveReport(report);
    await post('/api/winlink/requests/solar/apply');
    if (tab) tab.location.href = SOLAR_TOOL;
    return t('winlink.req.applied_solar', { updated: report.updated || '—' });
  } catch (e) {
    if (tab) tab.close();
    throw e;
  }
}

async function press(row) {
  st.busy = row.id;
  paint();
  say('');
  try {
    if (row.state === 'queued') await post(`/api/winlink/requests/${row.id}/cancel`);
    else if (row.state === 'reply') {
      if (row.id === 'solar') say(await applySolar());
      else {
        const d = await post(`/api/winlink/requests/${row.id}/apply`);
        const r = d.result || {};
        if (row.id === 'keps') say(t('winlink.req.applied_keps', { updated: r.updated ?? 0, missing: r.missing ?? 0 }));
        else if (row.id === 'nearby') say(t('winlink.req.applied_nearby', { n: r.stations ?? 0, recent: r.recent ?? 0 }));
        else say(t('winlink.req.applied_catalog'));
      }
    } else await post(`/api/winlink/requests/${row.id}/get`);
  } catch (e) {
    say(e.message === 'invalid_xml' ? t('error.winlink.reply_unreadable') : e.message, true);
  }
  st.busy = null;
  await refresh();
}

function rowEl(row) {
  const el = node('div', `wl-rq-row ${row.state}`);
  const left = node('span', 'wl-rq-left');
  const [key, vars, cls] = lamp(row);
  const age = node('span', `con-dot wl-rq-age ${cls}`, t(key, vars));
  age.title = row.state === 'failed' ? t('winlink.req.failed_tip', { reason: row.reason || '—' }) : t('winlink.req.age_tip');
  const [name, what] = WORDS[row.id] || [row.id, row.id];
  left.append(node('span', 'wl-rq-name', t(name)), age);
  const mid = node('span', 'wl-rq-mid');
  mid.append(node('span', 'wl-rq-what', t(what)), node('span', 'wl-rq-size', sizeLine(row)));
  const b = button(row);
  const btn = node('button', `sbtn ${b.role} wl-rq-btn`, t(b.key));
  btn.type = 'button';
  btn.disabled = b.disabled || !st.pat || st.busy !== null;
  btn.title = t(b.tip);
  btn.addEventListener('click', () => press(row));
  el.append(left, mid, btn);
  return el;
}

function paintBar() {
  const c = counts(st.rows);
  const box = q('rq-counts');
  box.textContent = '';
  if (c.sent) box.append(node('span', 'con-badge con-box', t('winlink.req.sent', { n: c.sent })));
  if (c.reply) box.append(node('span', 'con-badge con-box up', t('winlink.req.reply', { n: c.reply })));
  const n = st.outbox || 0;
  q('outbox-cell').hidden = !n;
  if (n) q('outbox').textContent = t('winlink.req.outbox', { n });
  q('rq-open').setAttribute('aria-pressed', String(st.open));
}

function paint() {
  if (!st.el) return;
  paintBar();
  const drawer = q('rq-drawer');
  drawer.hidden = !st.open;
  if (!st.open) return;
  const rows = q('rq-rows');
  rows.textContent = '';
  if (!st.pat) rows.append(node('p', 'wl-rq-none', t('winlink.req.pat_down')));
  st.rows.forEach((r) => rows.append(rowEl(r)));
  const c = st.catalog;
  q('rq-cat').textContent = c ? t('winlink.req.catalog', { n: c.items.toLocaleString(language()), date: catalogDate(c.modified, language()) })
    : t('winlink.req.no_catalog');
  q('rq-choose').disabled = !c || !st.pat;
}

function setOpen(open) {
  st.open = open;
  if (open) { closeChoose(); refresh(); } else paint();
}

export function mountRequests(el, onRadio) {
  st.el = el;
  st.onRadio = onRadio;
  q('rq-open').addEventListener('click', () => setOpen(!st.open));
  q('rq-choose').addEventListener('click', () => { setOpen(false); openChoose(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && st.open) setOpen(false); });
  document.addEventListener('click', (e) => {
    // A press repaints the rows: its button is gone by the time the click reaches here.
    if (st.open && e.target.isConnected && !e.target.closest('#wl-rq-drawer, #wl-rq-open')) setOpen(false);
  });
  mountChoose(el, { onRadio, queued: refresh, post });
  refresh();
}
