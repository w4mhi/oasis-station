// SCAN, the memories' third tab: whoever transmitted anywhere in the window, from
// oasis-receiver's ACTIVITY on MONITOR's stream. A line a signal, on air first; its ring
// keeps it (heard or not; MONITOR's SCAN draws it), × sets it aside with the faint and the
// steady, where ▲ brings it back with its ring. A click tunes there. CLEAR (pressed twice)
// forgets the rest for every screen. Never touches MEMORY or PRE-SET.
import * as formBackup from '/js/form-backup.js';
import { t } from '/js/texts.js';
import { post } from './sdr.js';
import * as draw from './draw.js';
import * as H from './heard-model.js';
import * as M from './model.js';
import { COLUMNS } from './monitor-model.js';

const st = { list: [], scan: { kept: [], ignored: [] }, ctx: null };

/** ctx: {nameOf(hz) -> a memory's name or null, tune(hz), here(hz), changed()}. */
export function mount(ctx) { st.ctx = ctx; }

/** A new list from the stream (once a second). */
export function update(list) {
  st.list = Array.isArray(list) ? list : [];
  st.ctx.changed();
}

/** The station's choices, as oasis-receiver streams them. */
export function setChoices(scan) {
  if (!scan || !Array.isArray(scan.kept) || !Array.isArray(scan.ignored)) return;
  if (JSON.stringify(scan) === JSON.stringify(st.scan)) return;
  st.scan = scan;
  st.ctx.changed();
}

const name = (r) => st.ctx.nameOf(r.hz) || M.mhz(r.hz, r.hz % 5000 ? 5 : 3);

/** The lines SCAN shows (not set aside), as the memories are: {f, label}, no mode (a click keeps the dial's). MONITOR's ALL. */
export const lines = () => H.order(st.list).lines.map((r) => ({ f: r.hz, label: name(r) }));
/** The ringed ones, heard or not: MONITOR's SCAN. */
export const kept = () => st.list.filter((r) => r.kept).map((r) => ({ f: r.hz, label: name(r) }));
export const keptHz = () => st.scan.kept;

/** Draw the tab into box; q filters as the memories' find does. Returns how many are in the window. */
export function paint(box, q) {
  const { lines: on, aside } = H.order(st.list);
  const show = (r) => M.matches({ f: r.hz, label: st.ctx.nameOf(r.hz) }, q);
  const top = box.scrollTop;
  box.replaceChildren(...on.filter(show).map((r) => row(r, false)));
  if (!on.length) box.append(Object.assign(document.createElement('div'), { className: 'cs-scan-none', textContent: t('receiver.heard.none') }));
  const rest = aside.filter(show);
  if (rest.length) {
    box.append(Object.assign(document.createElement('div'), { className: 'cs-scan-rule', textContent: t('receiver.heard.aside') }));
    rest.forEach((r) => box.append(row(r, true)));
  }
  box.scrollTop = top;
  return on.filter((r) => st.ctx.here(r.hz)).length;
}

function row(r, aside) {
  const here = st.ctx.here(r.hz) && r.ago_s != null;
  const it = document.createElement('div');
  it.className = `con-mem-it cs-it cs-scan-it${aside ? ' cs-aside' : ''}${here ? ' here' : ''}${r.on_air ? ' cs-air' : ''}`;
  it.dataset.hz = String(r.hz);
  it.title = t('receiver.heard.tip', { tx: r.tx, on: Math.round(r.on_s / 60), peak: Math.round(r.peak_db) });
  const f = document.createElement('span'); f.className = 'f'; f.textContent = `${M.mhz(r.hz, r.hz % 5000 ? 5 : 3)} `;
  const meta = document.createElement('span'); meta.className = 'm';
  meta.textContent = r.ignored ? t('receiver.heard.ignored') : r.steady ? t('receiver.heard.carrier')
    : r.faint ? t('receiver.heard.faint') : t('receiver.heard.tx', { n: r.tx });
  f.append(meta);
  const tools = document.createElement('span'); tools.className = 'con-mem-end cs-it-tools';
  if (!r.ignored) {
    const ring = document.createElement('input');
    ring.type = 'checkbox'; ring.className = 'ring-box'; ring.checked = !!r.kept;
    ring.title = t('receiver.heard.keep_tip'); ring.setAttribute('aria-label', t('receiver.heard.keep_aria', { f: M.mhz(r.hz, 5) }));
    ring.addEventListener('change', () => press(r.hz, ring.checked ? 'keep' : 'unkeep', ring));
    tools.append(ring);
  }
  const b = document.createElement('button');
  b.type = 'button'; b.className = r.ignored ? 'cs-scan-back' : 'cs-scan-ignore';
  b.textContent = r.ignored ? '▲' : '×';
  b.title = t(r.ignored ? 'receiver.heard.back_tip' : 'receiver.heard.ignore_tip');
  b.setAttribute('aria-label', t(r.ignored ? 'receiver.heard.back_aria' : 'receiver.heard.ignore_aria', { f: M.mhz(r.hz, 5) }));
  b.addEventListener('click', (e) => { e.stopPropagation(); press(r.hz, r.ignored ? 'back' : 'ignore'); });
  tools.append(b);
  const l2 = document.createElement('span'); l2.className = 'cs-scan-l2';
  const who = document.createElement('span'); who.className = 'nm';
  const mem = st.ctx.nameOf(r.hz);
  if (mem) who.textContent = mem;
  else if (r.new && !aside) { const c = document.createElement('span'); c.className = 'cs-chip'; c.textContent = t('receiver.heard.new'); who.append(c); }
  const [k, n] = H.ago(r.ago_s);
  const last = document.createElement('span'); last.className = 'cs-scan-ago'; last.textContent = t(k, { n });
  l2.append(who, last);
  it.append(f, tools, l2);
  if (!aside) {
    const l = document.createElement('span'); l.className = `cs-lamps${here ? '' : ' cs-out'}`;
    draw.lamps(l, M.SIG_LAMPS, M.occLamps(H.level(r)), M.overZone);
    it.append(l);
  }
  it.addEventListener('click', (e) => { if (!e.target.closest('input, button')) st.ctx.tune(r.hz); });
  return it;
}

// The ring, × and ▲: the whole choice to oasis-receiver, shown at once, the stream then the truth.
async function press(hz, what, ring) {
  const next = H.choose(st.scan, hz, what === 'unkeep' ? 'drop' : what, COLUMNS);
  if (!next) {
    if (ring) ring.checked = false;
    formBackup.toast(t('receiver.monitor.too_many', { n: COLUMNS }), true);
    return;
  }
  if (what === 'back' && (st.scan.ignored.find((i) => i.hz === hz) || {}).ringed && !next.kept.includes(hz)) {
    formBackup.toast(t('receiver.monitor.too_many', { n: COLUMNS }), true);         // back, without its ring: MONITOR is full
  }
  st.scan = next;
  st.list = st.list.map((r) => (r.hz === hz ? { ...r, kept: next.kept.includes(hz), ignored: next.ignored.some((i) => i.hz === hz) } : r));
  st.ctx.changed();
  const j = await post('scan/choices', next);
  if (j && j.ok && j.scan) setChoices(j.scan);
  else formBackup.toast((j && j.error) || t('receiver.unreachable'), true);
}

/** CLEAR, pressed twice: the daemon forgets whoever it heard but the kept and the ignored. */
export async function clear() {
  if ((await post('scan/clear', {})).ok) { st.list = st.list.filter((r) => r.kept || r.ignored); st.ctx.changed(); }
}
