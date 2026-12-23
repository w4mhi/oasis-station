// DIAG's STATION view: what is not about one service. VERIFY (the tree against
// MANIFEST.json, the grants against privileges.json), STORAGE (what uses the
// disk) and the saved report. /api/diag/station says what was last found;
// VERIFY and READ run on a press: each takes seconds on a Pi.

import { formatDate, has, t } from '/js/texts.js';
import { diskClass, diskLamps, grantsTally, grantsWord, rowClass, size, treeFound, treeTally, treeWord } from './station-model.js';
import { FOUND_TAG, FOUND_TEXT, PART_TEXT, REPORT_TEXT, STORAGE_TEXT } from './words.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const SHOWN = 60;                 // findings listed of one kind; the tally counts them all
const st = { el: null, d: null, busy: new Set(), parts: null };
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const q = (id) => st.el.querySelector(`#dg-${id}`);
const day = (unix) => formatDate(new Date(unix * 1000), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });
const hm = (unix) => formatDate(new Date(unix * 1000), { hour: '2-digit', minute: '2-digit', hour12: false });

async function ask(path, body) {
  try {
    const r = await fetch(path, body === undefined ? { cache: 'no-store' }
      : { method: 'POST', headers: HEADERS, body: JSON.stringify(body) });
    const d = await r.json();
    return d.ok ? d : null;
  } catch (_) { return null; }
}

const word = (w) => t(w.key, w.n == null ? {} : { n: w.n });

function tally(id, cells) {
  q(id).innerHTML = cells.map((c) => `<div class="${c.cls}${c.n ? ' on' : ''}"><div class="dg-lamp"></div>`
    + `<div class="dg-lab">${esc(t(c.key))}</div><div class="dg-tn">${c.n}</div></div>`).join('');
}

const found = (cls, path, tag, note) => `<div class="dg-find ${cls}"><b title="${esc(path)}">&lrm;${esc(path)}</b>`
  + `<i>${esc(tag)}</i><span>${esc(note)}</span></div>`;
const note = (key) => `<div class="dg-note">${esc(t(key))}</div>`;
const more = (n) => (n > 0 ? `<div class="dg-note">${esc(t('diag.found.more', { n }))}</div>` : '');

// -- the bar -----------------------------------------------------------------------

function renderBar() {
  const d = st.d;
  const set = (id, w) => { q(id).textContent = word(w); q(id).className = `con-cell-v dg-k ${w.cls}`; };
  set('c-tree', treeWord(d.verify));
  set('c-grants', grantsWord(d.verify));
  const disk = d.disk;
  q('c-disk').className = `con-cell-v dg-k ${diskClass(disk && disk.pct, d.limits)}`;
  q('c-disk').innerHTML = disk ? `${Math.round(disk.pct)} % <small>${esc(t('diag.disk.free', { size: size(disk.total - disk.used) }))}</small>` : '&mdash;';
  q('c-when').innerHTML = d.verify ? `${esc(day(d.verify.at))} <small>${esc(d.verify.version)}</small>` : esc(t('diag.never'));
  q('c-rep').textContent = d.reports.length ? day(d.reports[0].mtime) : t('diag.never');
}

// -- VERIFY --------------------------------------------------------------------------

function renderVerify() {
  const v = st.d.verify;
  const busy = st.busy.has('verify');
  q('verify').disabled = busy;
  q('v-when').textContent = busy ? t('diag.verify.running') : v && v.tree.available
    ? t('diag.verify.took', { n: v.tree.files, s: v.took_s }) : '';
  if (!v) {
    q('tally').innerHTML = ''; q('gtally').innerHTML = '';
    q('tree').innerHTML = note('diag.verify.never'); q('grants').innerHTML = '';
    return;
  }
  if (!v.tree.available) { q('tally').innerHTML = ''; q('tree').innerHTML = note('diag.tree.none'); } else {
    tally('tally', treeTally(v.tree));
    const rows = treeFound(v.tree);
    const total = v.tree.counts.missing + v.tree.counts.altered + v.tree.counts.extra;
    q('tree').innerHTML = rows.length ? rows.slice(0, SHOWN).map((f) => found(f.cls, f.path, t(FOUND_TAG[f.kind]),
      t(FOUND_TEXT[f.kind], { when: f.mtime ? day(f.mtime) : '', version: v.tree.version || v.version }))).join('')
      + more(total - Math.min(rows.length, SHOWN)) : note('diag.tree.clean');
  }
  const g = v.grants;
  tally('gtally', grantsTally(g));
  const rows = g.missing.map((c) => found('down', c, t('diag.tally.not_granted'), t('diag.found.not_granted')))
    .concat(g.older.map((p) => found('warn', p, t('diag.tally.older'), t('diag.found.older'))))
    .concat((g.code || []).map((p) => found('warn', p, t('diag.tally.older'), t('diag.found.code_older'))));
  q('grants').innerHTML = (g.available ? '' : note('diag.grants.cannot'))
    + (rows.length ? rows.slice(0, SHOWN).join('') + more(g.missing_n + g.older.length + (g.code_n || 0) - Math.min(rows.length, SHOWN))
      : g.available ? note('diag.grants.clean') : '');
}

// -- STORAGE -------------------------------------------------------------------------

function rowName(r, where) {
  const key = STORAGE_TEXT[where][r.id];
  if (key) return t(key, { n: r.n || 0 });
  if (r.plugin && has(`${r.plugin}.title`)) {
    const part = r.part ? (PART_TEXT[r.part] ? t(PART_TEXT[r.part]) : r.part) : '';
    return part ? `${t(`${r.plugin}.title`)} · ${part}` : t(`${r.plugin}.title`);
  }
  return r.id;
}

function useRow(r, where) {
  const sub = [r.path, r.budget ? t('diag.storage.budget', { size: size(r.budget) }) : '', r.partial ? t('diag.storage.partial') : '']
    .filter(Boolean).join(' · ');
  return `<div class="dg-use ${rowClass(r)}"><div><b>${esc(rowName(r, where))}</b><small title="${esc(sub)}">${esc(sub) || '&nbsp;'}</small></div>`
    + `<div class="dg-ubar">${Array.from({ length: 10 }, (_, i) => `<i${i < r.lamps ? ' class="on"' : ''}></i>`).join('')}</div>`
    + `<div class="dg-usz">${esc(size(r.size))}</div></div>`;
}

function renderStorage() {
  const { disk, limits, storage: s } = st.d;
  const busy = st.busy.has('storage');
  q('read').disabled = busy;
  q('s-when').textContent = busy ? t('diag.storage.reading') : s ? t('diag.storage.read_at', { when: hm(s.at) }) : '';
  const pct = disk ? disk.pct : null;
  q('disk').className = `dg-disk ${diskClass(pct, limits)}`;
  q('disk').innerHTML = `<div class="dg-dbig"><b>${disk ? `${Math.round(pct)} %` : '&mdash;'}</b>`
    + `<span>${disk ? esc(t('diag.storage.of', { used: size(disk.used), total: size(disk.total) })) : ''}</span></div>`
    + `<div class="dg-dlamps">${diskLamps(pct, limits).map((l) => `<i class="${l.on ? l.zone : ''}${l.mark ? ` dg-${l.mark}` : ''}"></i>`).join('')}</div>`
    + `<div class="dg-dscale"><span>0</span><span>${limits.warn == null ? '' : esc(t('diag.storage.warns', { pct: limits.warn }))}</span>`
    + `<span>${limits.stop == null ? '' : esc(t('diag.storage.stops', { pct: limits.stop }))}</span></div>`;
  if (!s) { q('use').innerHTML = note('diag.storage.never'); return; }
  const sum = (rows) => size(rows.reduce((a, r) => a + r.size, 0));
  q('use').innerHTML = `<div class="dg-sec con-sec"><span>${esc(t('diag.storage.own'))}</span><span>${esc(sum(s.own))}</span></div>`
    + s.own.map((r) => useRow(r, 'own')).join('')
    + `<div class="dg-sec con-sec"><span>${esc(t('diag.storage.beside'))}</span><span>${esc(sum(s.beside))}</span></div>`
    + s.beside.map((r) => useRow(r, 'beside')).join('');
}

// -- REPORT --------------------------------------------------------------------------

function renderReport() {
  const d = st.d;
  if (!st.parts) st.parts = new Set(d.parts.filter((p) => p !== 'storage' || d.storage));
  q('pick').innerHTML = d.parts.map((p) => `<button type="button" data-part="${esc(p)}" aria-pressed="${st.parts.has(p)}">`
    + `<span>${esc(t(REPORT_TEXT[p][0]))}</span><small>${esc(t(REPORT_TEXT[p][1]))}</small></button>`).join('');
  q('save').disabled = st.busy.has('report') || !st.parts.size;
  q('n-rep').textContent = d.reports.length || '';
  q('saved').title = t('diag.saved.note');
  q('saved').innerHTML = d.reports.length ? d.reports.map((r) => `<a class="dg-find plain dg-ltr" target="_blank" rel="noopener"`
    + ` href="/api/files/get?root=reports&amp;path=${encodeURIComponent(r.name)}"><b>${esc(day(r.mtime))}</b><i>${esc(size(r.size))}</i>`
    + `<span title="${esc(r.name)}">${esc(r.name)}</span></a>`).join('') : note('diag.saved.none') + note('diag.saved.note');
}

function render() {
  if (!st.d) return;
  renderBar(); renderVerify(); renderStorage(); renderReport();
}

async function run(what, path, body = {}) {
  if (st.busy.has(what)) return;
  st.busy.add(what);
  render();
  const d = await ask(path, body);
  st.busy.delete(what);
  if (d) st.d = d;
  render();
}

/** Read what was last found; the disk is read now. */
export async function load() {
  const d = await ask('/api/diag/station');
  if (d) st.d = d;
  render();
}

export function mount(el) {
  st.el = el;
  q('verify').addEventListener('click', () => run('verify', '/api/diag/verify'));
  q('read').addEventListener('click', () => run('storage', '/api/diag/storage'));
  q('save').addEventListener('click', () => run('report', '/api/diag/report', { parts: [...st.parts] }));
  q('pick').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-part]');
    if (!b) return;
    if (st.parts.has(b.dataset.part)) st.parts.delete(b.dataset.part); else st.parts.add(b.dataset.part);
    renderReport();
  });
}
