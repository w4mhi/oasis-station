// Card 4: MONITOR (spec 6.1): the frequency the dial is on, its mode and, on the FM band, the
// station's RDS (programme type · RadioText under it, from receiver.summary; not the PS name,
// which stations scroll a word at a time), LISTEN; MAIN's last 2 minutes as 120 columns of 1 s on a canvas (as the
// dashboard's: the 4 s columns hid a net's pauses between overs, the maintainer 2026-10-25;
// every second drawn, under the squelch dim, so a pause is the floor);
// the SIGNAL as MONITOR's (30 lamps of 2 dB over the noise, 0-60 dB, blue under 10 dB, green
// 10-20, amber over 20; under the squelch dimmed, the squelch a blue mark; a lamp tapped sets
// the squelch there); the foot VOL (MONITOR's 20 lamps of 5 %, a lamp tapped the volume
// there) and the source. A tap elsewhere opens MONITOR in the display area. The signal and the
// activity are receiver.level (4 a second), the rest receiver.summary (every 4 s): never the
// spectrum stream. Blue while the receiver runs, as its dashboard tile. Listening and the
// volume are core/receiver-audio.js's, shared with the view.
import { t } from '/js/texts.js';
import { ICONS } from '/layout/icons.js';
import { levelOf } from '/layout/service-model.js';
import { open as openArea } from '../../core/area.js';
import { installFace } from '../../core/install-face.js';
import * as audio from '../../core/receiver-audio.js';

export const id = 'monitor';
export const topics = ['hardware.services', 'receiver.summary', 'receiver.level'];

const LAMPS = 30;                      // MONITOR's SIG_LAMPS: 0-60 dB
const STEP_DB = 2;                     // MONITOR's DB_PER_LAMP
const MIN_OVER_DB = 3;                 // MONITOR's: under it is noise, squelch or not
const COLS = 120;                      // 1 s each: 2 minutes
const SUMMARY_S = 4;                   // the summary's column, for the start only
const SQL_MAX_DB = 40;                 // the receiver's squelch: 0..40 in 2 dB steps
const VOL_LAMPS = 20;                  // MONITOR's: 5 % each
const volZone = (i) => (i < 12 ? 'b' : i < 17 ? 'a' : 'r');   // MONITOR's: blue to 60, amber 65-85, red 90-100
const SOURCE = { pluto: 'hardware.pluto', rtl: 'hardware.rtl-sdr' };
const seen = { svc: null, sum: null, level: null, listed: false };
let rds = null;                         // MONITOR's RDS line (receiver rds.js), once loaded
// The activity: a column a second, the loudest of that second's levels; a second the
// squelch never opened is quiet (null), so a pause between two overs shows.
const act = { cols: [], sec: null, db: null, seeded: false };
let el;

export function mount(slot) {
  el = slot;
  el.classList.add('k-mon', 'svc-card', 'k-tap');
  el.innerHTML = `<div class="top">${ICONS.rf}<span class="n"></span><span class="badge"></span></div>
    <div class="last"><span class="hz">—</span><span class="mode"></span><button type="button" class="ctl-btn ok kl-listen" aria-pressed="false"></button></div>
    <div class="k-rds" hidden></div>
    <canvas class="act" aria-hidden="true"></canvas>
    <div class="sig"><div class="row sql"><span class="sql-k"><span class="sql-dot"></span><span class="sig-k"></span></span><b class="sig-v">—</b></div>
      <div class="sig-l" role="slider" aria-valuemin="0" aria-valuemax="${SQL_MAX_DB}">${'<b></b>'.repeat(LAMPS)}<span class="sqmk"></span></div>
      <div class="sig-s"><span>0</span><span>15</span><span>30</span><span>45</span><span>60</span></div></div>
    <div class="half foot"><div class="sep"></div>
      <div class="vol"><span class="vol-k"></span><span class="vol-l" role="slider" aria-valuemin="0" aria-valuemax="100">${'<b></b>'.repeat(VOL_LAMPS)}</span><b class="vol-v"></b></div>
      <div class="src from"></div></div>`;
  el.querySelector('.n').textContent = t('layout.panel.sigint');
  el.querySelector('.sig-k').textContent = t('kiosk.mon.sig_sql');
  el.querySelector('.sig-l').setAttribute('aria-label', t('kiosk.mon.sql_set'));
  el.querySelector('.sig-l').addEventListener('click', squelchAt);
  el.querySelector('.vol-k').textContent = t('kiosk.mon.volume');
  el.querySelector('.vol-l').setAttribute('aria-label', t('kiosk.mon.vol_set'));
  el.querySelector('.vol-l').addEventListener('click', volumeAt);
  const b = el.querySelector('.kl-listen');
  b.textContent = t('kiosk.mon.listen');
  b.addEventListener('click', (ev) => { ev.stopPropagation(); audio.toggle(seen.sum?.mode); });
  audio.watch(paintListen);
  // A tap anywhere else: MONITOR in the display area; loaded on the tap.
  el.addEventListener('click', () => import('../../views/monitor/view.js').then((v) => openArea(v)).catch(() => {}));
  // The RDS line is MONITOR's own (its rules, its slide); no receiver installed, no line.
  import('/plugins/receiver/panel/rds.js').then((R) => { rds = R.createRds(el.querySelector('.k-rds')); paint(); }).catch(() => {});
  new ResizeObserver(() => history(true)).observe(el.querySelector('.act'));
  paint();
}

export function update(topic, data) {
  if (topic === 'receiver.level') { seen.level = data; heard(data); signal(); return; }   // 4 a second: the lamps and this second's column
  if (topic === 'hardware.services') { seen.svc = (data || []).find((s) => s.id === 'receiver') || null; seen.listed = true; }
  else seen.sum = data;
  paint();
}

// As MONITOR's MAIN (receiver panel model.js): lamps lit by the rounded dB, each coloured by its middle.
const lit = (db) => (Number.isFinite(db) ? Math.max(0, Math.min(LAMPS, Math.round(db / STEP_DB))) : 0);
const tone = (k) => { const db = k * STEP_DB + STEP_DB / 2; return db < 10 ? 'b' : db <= 20 ? 'g' : 'a'; };

function paint() {
  if (!el) return;
  const s = seen.sum;
  const svc = seen.svc;
  const absent = !svc || !svc.installed || svc.state === 'no_device';
  ['up', 'warn', 'down', 'absent'].forEach((c) => el.classList.remove(c));
  const lv = absent ? 'absent' : levelOf(svc);
  if (lv) el.classList.add(lv);
  installFace(el, 'kiosk.install.monitor', seen.listed && !svc?.installed);
  // As WEATHER's: NOT INSTALLED, NO DEVICE (installed, no SDR), else MAIN (the maintainer, 2026-10-24).
  el.querySelector('.badge').textContent = t(!svc || !svc.installed ? 'state.not_installed'
    : svc.state === 'no_device' ? 'state.no_device' : 'kiosk.mon.main');
  el.querySelector('.hz').textContent = s?.hz ? (s.hz / 1e6).toFixed(3) : '—';
  el.querySelector('.mode').textContent = s?.mode || '';
  audio.setMode(s?.mode);                                          // a new mode, its band
  paintRds(s);
  paintListen();
  signal();
  history();
  el.querySelector('.from').textContent = s?.source ? `${SOURCE[s.source] ? t(SOURCE[s.source]) : s.source}${s.serial ? ` · ${s.serial}` : ''}` : '';
}

// 4 a second: a word written only when it changed.
function text(sel, value) {
  const node = el.querySelector(sel);
  if (node.textContent !== value) node.textContent = value;
}

// The squelch's word and the SIGNAL, as MONITOR's: lit and coloured by the level, under the squelch dimmed.
function signal() {
  if (!el) return;
  const s = seen.sum;
  const open = seen.level ? seen.level.open : Boolean(s?.open);
  el.querySelector('.sql').classList.toggle('open', open);
  // One line (the maintainer, 2026-10-24): "SIGNAL · SQUELCH" and at its end "21 · 8 dB"; green while open.
  const db = seen.level ? seen.level.db : null;
  text('.sig-v', !s ? '—' : t('kiosk.mon.sig_sql_db', { sig: Number.isFinite(db) ? Math.round(db) : '—', sql: Math.round(s.sql_db ?? 0) }));
  const gate = Math.max(MIN_OVER_DB, s?.sql_db || 0);
  const n = lit(db);
  el.querySelectorAll('.sig-l > b').forEach((lamp, k) => {
    const c = k < n ? `${tone(k)}${(k + 1) * STEP_DB <= gate ? ' q' : ''}` : '';
    if (lamp.className !== c) lamp.className = c;                 // only the lamps that change
  });
  const mark = el.querySelector('.sqmk');
  const sqlDb = s?.sql_db;
  mark.hidden = sqlDb == null;
  if (sqlDb != null) mark.style.left = `${(lit(sqlDb) / LAMPS) * 100}%`;
}

// The level into this second's column; a new second closes the last (and any it skipped).
function heard(lv, now = Date.now()) {
  const sec = Math.floor(now / 1000);
  if (act.sec !== sec) roll(sec);
  // Every second's level, open or not, as the dashboard's MAIN: under the squelch it is drawn dim (the floor).
  if (lv && Number.isFinite(lv.db)) act.db = Math.max(act.db ?? 0, lv.db);
}

function roll(sec) {
  if (act.sec != null) {
    act.cols.push(act.db);
    for (let s = act.sec + 1; s < sec && s < act.sec + COLS; s++) act.cols.push(null);    // seconds with no level: quiet
    if (act.cols.length > COLS) act.cols.splice(0, act.cols.length - COLS);
    history();
  }
  Object.assign(act, { sec, db: null });
}

/** The kiosk's beat: a second gone by with no level still closes its column. */
export function tick(now) { if (act.sec != null && Math.floor(now / 1000) !== act.sec) roll(Math.floor(now / 1000)); }

// At start, the summary's 4 s columns, each as four seconds: the 2 minutes are not blank.
function seed(s) {
  if (act.seeded || !s?.cols?.length) return;
  act.seeded = true;
  const older = s.cols.slice(-(COLS / SUMMARY_S)).flatMap((db) => Array(SUMMARY_S).fill(db));
  act.cols = [...older, ...act.cols].slice(-COLS);
}

// A lamp tapped: the squelch at that lamp (2 dB each, 0..40: past 40, 40), shown at once.
async function squelchAt(ev) {
  ev.stopPropagation();
  const box = ev.currentTarget.getBoundingClientRect();
  const k = Math.max(0, Math.min(LAMPS - 1, Math.floor(((ev.clientX - box.left) / box.width) * LAMPS)));
  const db = Math.min(SQL_MAX_DB, k * STEP_DB);
  const before = seen.sum?.sql_db;
  if (seen.sum) seen.sum = { ...seen.sum, sql_db: db };
  signal();
  history(true);
  try {
    const r = await fetch('/api/receiver/squelch', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
      body: JSON.stringify({ db }) });
    if (!r.ok) throw new Error(String(r.status));
  } catch (_) {
    if (seen.sum) seen.sum = { ...seen.sum, sql_db: before };     // refused: as it was
    signal();
    history(true);
  }
}

// MAIN's activity, oldest at the left, a short history filled from the right; a lamp of
// 2 dB coloured by its middle, dimmed under the squelch, the squelch a dashed blue line.
// Painted again only when the picture changed (once a second at most) or the card was resized.
let drawn = '';
function history(resized = false) {
  const cv = el.querySelector('.act');
  const s = seen.sum;
  seed(s);
  const W = Math.max(1, Math.round(cv.clientWidth)), H = Math.max(1, Math.round(cv.clientHeight));
  const cols = act.cols;
  const key = `${W}x${H}|${cols.join(',')}|${s?.sql_db}`;
  if (!resized && key === drawn) return;
  drawn = key;
  if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
  const g = cv.getContext('2d');
  g.clearRect(0, 0, W, H);
  const root = getComputedStyle(document.documentElement);
  const colour = { b: root.getPropertyValue('--blue'), g: root.getPropertyValue('--green'), a: root.getPropertyValue('--amber') };
  const cw = W / COLS, lh = H / LAMPS, gap = lh >= 3 ? 1 : 0;       // 0-60 dB always the full height
  const gate = Math.max(MIN_OVER_DB, s?.sql_db || 0);
  cols.slice(-COLS).forEach((db, i) => {
    if (db == null) return;                                          // no level that second
    const x = (COLS - Math.min(cols.length, COLS) + i) * cw;
    for (let k = 0; k < lit(db); k++) {
      g.globalAlpha = (k + 1) * STEP_DB <= gate ? 0.3 : 1;
      g.fillStyle = colour[tone(k)];
      const y0 = Math.round(H - (k + 1) * lh), y1 = Math.round(H - k * lh);
      g.fillRect(Math.round(x), y0, Math.max(1, Math.round(x + cw) - Math.round(x) - 1), Math.max(1, y1 - y0 - gap));
    }
  });
  g.globalAlpha = 1;
  if (s?.sql_db != null) {
    const y = Math.round(H - lit(s.sql_db) * lh);
    g.strokeStyle = colour.b; g.lineWidth = 2; g.setLineDash([4, 3]);
    g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); g.setLineDash([]);
  }
}

// LISTEN as MONITOR's: green, filled while it plays; only while the receiver runs. With it, VOL.
const running = () => seen.svc && ['active', 'silent'].includes(seen.svc.state);

function paintListen() {
  if (!el) return;
  if (audio.isListening() && !running()) audio.stop();
  const b = el.querySelector('.kl-listen');
  b.disabled = !running();
  b.setAttribute('aria-pressed', String(audio.isListening()));
  const v = audio.volume();
  const n = Math.round(v / (100 / VOL_LAMPS));
  el.querySelectorAll('.vol-l > b').forEach((lamp, i) => {
    const c = i < n ? volZone(i) : '';
    if (lamp.className !== c) lamp.className = c;
  });
  el.querySelector('.vol-l').setAttribute('aria-valuenow', String(v));
  el.querySelector('.vol-v').textContent = `${v}%`;
}

// A lamp tapped: the volume there (5 % each, 5..100), heard at once while it plays.
function volumeAt(ev) {
  ev.stopPropagation();
  const box = ev.currentTarget.getBoundingClientRect();
  const k = Math.max(0, Math.min(VOL_LAMPS - 1, Math.floor(((ev.clientX - box.left) / box.width) * VOL_LAMPS)));
  audio.setVolume((k + 1) * (100 / VOL_LAMPS));
}

// RDS as MONITOR's line, from the summary (its rds is the frame's, cut to what the line says).
function paintRds(s) {
  rds?.paint({ hz: s?.hz, mode: s?.mode, rds: s?.rds });
}
