// MONITOR (replaces SIGNAL · 5 MIN): MAIN | MON | SCAN | ALL and the lamp's length
// 3S | 6S | 9S in its header (per browser), the columns drawn on the card's
// canvas. oasis-receiver measures (its /monitor stream); MAIN is panel.js's
// history, fed from here with the dial over the noise. A click on a column
// tunes there.
import { t } from '/js/texts.js';
import * as MM from './monitor-model.js';

const VIEW_KEY = 'oasis_monitor_view', SLOT_KEY = 'oasis_monitor_slot';
const read = (k, d) => { try { return localStorage.getItem(k) || d; } catch { return d; } };
const write = (k, v) => { try { localStorage.setItem(k, v); } catch { /* per page only */ } };

const st = {
  view: read(VIEW_KEY, 'mon'), slot: Number(read(SLOT_KEY, '3')) || 3,
  secs: new Map(), levels: {}, marks: [], over: null, sqlDb: 0, stop: null, hits: [], ctx: null,
};

/** ctx: {canvas, root, list(view) -> that view's channels, here(hz), tuned(), recall(m), onOver(db), onMarks(),
 *  onHeard(list), onScan({kept, ignored}), scanMarks() -> SCAN's ringed Hz, memoryAt(hz) -> a named memory or null}. */
export function mount(ctx) {
  st.ctx = ctx;
  ctx.root.querySelector('#cs-mon-view').addEventListener('click', (e) => {
    const b = e.target.closest('[data-v]');
    if (!b || b.disabled) return;
    st.view = b.dataset.v; write(VIEW_KEY, st.view); paintHeader();
  });
  ctx.root.querySelector('#cs-mon-slot').addEventListener('click', (e) => {
    const b = e.target.closest('[data-v]');
    if (!b) return;
    st.slot = Number(b.dataset.v); write(SLOT_KEY, String(st.slot)); paintHeader(); draw();
  });
  // A column is clicked to tune there: the pointer says so over one (MAIN has none).
  ctx.canvas.addEventListener('mousemove', (e) => {
    ctx.canvas.style.cursor = view() !== 'main' && st.hits.some((h) => e.offsetX >= h.x && e.offsetX < h.x + h.w) ? 'pointer' : '';
  });
  ctx.canvas.addEventListener('click', (e) => {
    const hit = st.hits.find((h) => e.offsetX >= h.x && e.offsetX < h.x + h.w);
    const m = hit && (ctx.list(view()) || []).find((x) => x.f === hit.f);
    if (m) ctx.recall(m);
  });
  ctx.root.querySelector('#cs-mon-last').addEventListener('click', () => {
    const l = lastNow();
    if (l) ctx.recall(ctx.memoryAt(l.f) || { f: l.f });
  });
  paintHeader();
}

/** The view now: MAIN when MON has nothing marked. */
export const view = () => (st.view === 'mon' && !st.marks.length ? 'main' : st.view);
export const marks = () => st.marks;
export const levels = () => st.levels;

function paintHeader() {
  const root = st.ctx.root, v = view();
  root.querySelectorAll('#cs-mon-view [data-v]').forEach((b) => {
    b.setAttribute('aria-pressed', String(b.dataset.v === v));
  });
  root.querySelectorAll('#cs-mon-slot [data-v]').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.v) === st.slot)));
  root.querySelector('#cs-mon-slot').hidden = v === 'main';
  root.querySelector('.cs-hscale').hidden = v !== 'main';
}

// -- the stream -----------------------------------------------------------------------
function keep(sec, on) {
  for (const [hz, db] of Object.entries(on)) {
    if (!st.secs.has(Number(hz))) st.secs.set(Number(hz), new Map());
    st.secs.get(Number(hz)).set(sec, db);
  }
}
function prune(nowSec) {
  for (const m of st.secs.values()) for (const s of m.keys()) if (s <= nowSec - MM.KEEP_S) m.delete(s);
}

export function open(base) {
  if (st.stop) return;
  const abort = new AbortController();
  st.stop = () => abort.abort();
  fetch(`${base}/monitor`, { signal: abort.signal, cache: 'no-store' }).then(async (res) => {
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const lines = buf.split('\n');
      buf = lines.pop();
      for (const line of lines) if (line.trim()) { try { frame(JSON.parse(line)); } catch { /* the next is whole */ } }
    }
    st.stop = null;
  }).catch(() => { st.stop = null; });
}
export function close() { if (st.stop) { st.stop(); st.stop = null; } }

function frame(f) {
  if (f.history) { st.secs.clear(); f.history.forEach(([s, on]) => keep(s, on)); }
  (f.seconds || []).forEach(([s, on]) => keep(s, on));
  if (f.levels) st.levels = Object.fromEntries(Object.entries(f.levels).map(([hz, db]) => [Number(hz), db]));
  if (Array.isArray(f.marks)) {
    const changed = f.marks.join() !== st.marks.join();
    st.marks = f.marks;
    if (changed) { paintHeader(); st.ctx.onMarks(); }
  }
  if (f.scan && st.ctx.onScan) st.ctx.onScan(f.scan);
  if (Number.isFinite(f.sql_db)) st.sqlDb = f.sql_db;
  if (Array.isArray(f.heard) && st.ctx.onHeard) st.ctx.onHeard(f.heard);
  if ('over_db' in f) { st.over = f.over_db; st.ctx.onOver(f.over_db); }
  prune(Math.floor(Date.now() / 1000));
}

// -- LAST ----------------------------------------------------------------------------
const gateDb = () => Math.max(MM.MIN_OVER_DB, st.sqlDb);
const lastNow = () => MM.last(st.secs, st.levels, gateDb(), Math.floor(Date.now() / 1000));
const lastAge = (l) => Math.max(0, Math.floor(Date.now() / 1000) - l.sec);

/** The header's LAST, in every view: the channel's name and how long ago, a press tunes there. */
export function paintLast() {
  const b = st.ctx && st.ctx.root.querySelector('#cs-mon-last');
  if (!b) return;
  const l = lastNow();
  b.hidden = !l;
  if (!l) return;
  const m = st.ctx.memoryAt(l.f), name = m ? m.label : (l.f / 1e6).toFixed(3);
  const text = t('receiver.monitor.last_btn', { name, s: lastAge(l) });
  if (b.textContent !== text) b.textContent = text;
}

// -- the columns ----------------------------------------------------------------------
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const ZONE = { b: '--blue', g: '--green', a: '--amber' };

/** Draw the columns (MON, SCAN, ALL); MAIN is panel.js's history. */
export function draw() {
  const cv = st.ctx.canvas;
  if (!cv || view() === 'main') return;
  const r = cv.getBoundingClientRect(), W = Math.max(1, Math.round(r.width)), H = Math.max(1, Math.round(r.height));
  if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
  const g = cv.getContext('2d');
  g.clearRect(0, 0, W, H);
  const v = view(), cols = MM.columns(v, st.ctx.list(v), v === 'scan' ? st.ctx.scanMarks() : st.marks, st.ctx.here);
  // Whole pixels a lamp row, the foot on the labels: every gap the same 2 px (5.5 px rows aliased, .46 2026-10-18).
  const label = 28, lh = Math.max(3, Math.floor((H - label - 2) / MM.LAMPS)), h = H - label - 2;
  const { cw, cell, x: xAt } = MM.layout(MM.COLUMNS, W);          // 15 places always: a column keeps its width
  const nowSec = Math.floor(Date.now() / 1000), gate = gateDb(), lastOne = lastNow();
  g.font = `10px ${css('--mono')}`; g.fillStyle = css('--text-dim'); g.textAlign = 'right';
  const span = MM.LAMPS * st.slot;
  [[0, t('receiver.monitor.now')], [MM.LAMPS / 2, `-${span / 2}s`], [MM.LAMPS, `-${span}s`]].forEach(([i, s]) =>
    g.fillText(s, 44, Math.max(9, h - i * lh + (i ? 9 : -2))));
  // The clock at the axis's left: the slots step up even when every lamp stays lit.
  MM.clock(Date.now(), st.slot).forEach((fill, i) => {
    const y = h - (i + 1) * lh + 1, bh = Math.max(1, lh - 2);
    g.fillStyle = css('--panel-2'); g.fillRect(0, y, MM.CLOCK_W, bh);
    if (fill > 0) { g.fillStyle = css('--text-dim'); g.fillRect(0, y + bh * (1 - fill), MM.CLOCK_W, bh * fill); }
  });
  st.hits = [];
  const tuned = st.ctx.tuned();
  for (let k = 0; k < MM.COLUMNS; k++) {
    const x = xAt(k), c = cols[k];
    // A place with no channel in the window: dimmed and unlit (the clock's unfilled colour).
    if (!c || !c.here) {
      g.globalAlpha = 0.5; g.fillStyle = css('--panel-2');
      for (let i = 0; i < MM.LAMPS; i++) g.fillRect(x, h - (i + 1) * lh + 1, cw, Math.max(1, lh - 2));
      g.globalAlpha = 1;
      if (c) {                                        // MON's marked one outside the window: its name, dimmed
        g.textAlign = 'center'; g.font = `${cell >= 60 ? 11 : 10}px ${css('--mono')}`; g.fillStyle = css('--text-dim');
        g.globalAlpha = 0.5; g.fillText(MM.shortName(c.label, cell), x + cw / 2, H - 16); g.globalAlpha = 1;
        st.hits.push({ f: c.f, x, w: cw });
      }
      continue;
    }
    const live = st.levels[c.f] ?? null;
    const col = MM.colours(MM.lamps(st.secs.get(c.f), nowSec, st.slot, live, gate));
    for (let i = 0; i < MM.LAMPS; i++) {
      g.fillStyle = col[i] ? css(ZONE[col[i]]) : css('--panel-2');
      g.fillRect(x, h - (i + 1) * lh + 1, cw, Math.max(1, lh - 2));
    }
    const onAir = live != null && live >= gate;
    g.textAlign = 'center';
    g.font = `${onAir ? '700 ' : ''}${cell >= 60 ? 11 : 10}px ${css('--mono')}`;
    g.fillStyle = css(Math.abs(c.f - tuned) < 1000 ? '--amber' : onAir ? '--text' : '--text-dim');
    g.fillText(MM.shortName(c.label, cell), x + cw / 2, H - 16);
    if (onAir) {                                      // why it has its colour: the dB over the noise now
      g.font = `10px ${css('--mono')}`; g.fillStyle = css('--text-dim');
      g.fillText(t('receiver.monitor.db', { db: Math.round(live) }), x + cw / 2, H - 4);
    } else if (lastOne && lastOne.f === c.f) {        // LAST: the one to ask "come again"
      g.font = `700 10px ${css('--mono')}`; g.fillStyle = css('--text');
      g.fillText(t('receiver.monitor.last_col', { s: lastAge(lastOne) }), x + cw / 2, H - 4);
    }
    st.hits.push({ f: c.f, x, w: cw });
  }
  g.textAlign = 'left';
}
