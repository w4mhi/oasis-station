// The radio console's model: pure, so tests hold it (tests/js/console-model.test.mjs).
// Design frozen 2026-10-16 (specs/2026-10-16-cat-ic705-spec.md §10).
import { strength } from './monitor-model.js';

// One mode list for every radio; a radio lacks some (disabled, never hidden).
export const MODES = ['FM', 'AM', 'USB', 'LSB', 'CW', 'WFM', 'DMR'];       // an SDR's; RADIO keeps the IC-705's RTTY and DV
// The receiver daemon's names for the console's: its NFM is FM. DMR only with the receiver.dmr option.
const TO_RX = { FM: 'NFM', AM: 'AM', USB: 'USB', LSB: 'LSB', CW: 'CW', WFM: 'WFM', DMR: 'DMR' };
export const toReceiver = (mode) => TO_RX[mode] || null;
export const fromReceiver = (mode) => (mode === 'NFM' ? 'FM' : mode);
export const sdrModes = (dmr = false) => Object.keys(TO_RX).filter((m) => m !== 'DMR' || dmr);

// The SDR's channel width per mode (the daemon's, receiver.js BANDWIDTH): the scope's passband.
export const BANDWIDTH = { WFM: 180000, NFM: 12500, DMR: 12500, AM: 8000, USB: 2700, LSB: 2700, CW: 500 };

// The SDR's filters: client-side, Web Audio (receiver.js's).
export const AUDIO_BANDS = { off: [0, 0], voice: [300, 3000], tight: [300, 2400] };

// Gain steps a source takes ('auto' first): an RTL-SDR as RADIO offers it, the Pluto 0..70 by 5.
export function gainSteps(source) {
  if (String(source || '').startsWith('pluto')) return ['auto', ...Array.from({ length: 15 }, (_, i) => String(i * 5))];
  return ['auto', '10', '20', '30', '40'];
}
export function stepGain(source, gain, by) {
  const steps = gainSteps(source), i = Math.max(0, steps.indexOf(String(gain)));
  return steps[Math.max(0, Math.min(steps.length - 1, i + by))];
}
export const gainTop = (source) => Number(gainSteps(source).at(-1));

// A click on a knob's lamp goes there: that lamp becomes the top one lit; a click on the
// top lit lamp turns it off (the way down to none without the - button).
export const lampClicked = (i, litNow) => (i + 1 === litNow ? i : i + 1);
/** The gain a knob's lit count means: the nearest step to that share of the top (never 'auto':
 *  AUTO is below the lowest step, by -). */
export function gainAtLamps(source, lit, n) {
  const want = (lit / n) * gainTop(source), steps = gainSteps(source).filter((g) => g !== 'auto');
  return steps.reduce((best, g) => (Math.abs(Number(g) - want) < Math.abs(Number(best) - want) ? g : best), steps[0]);
}

// A span's label: 2.4M, 960K.
export const spanLabel = (hz) => (hz >= 1e6 ? `${+(hz / 1e6).toFixed(2)}M` : `${Math.round(hz / 1e3)}K`);

// -- the meters: one scale, dB over the noise (the maintainer, 2026-10-18) -------------
// SIGNAL, the squelch, MONITOR and the memories' lamps: 30 lamps of 2 dB, 0..60 dB, in
// MONITOR's colours (blue weak, green readable, amber strong). dBFS is GAIN's alone.
export const SIG_LAMPS = 30, DB_PER_LAMP = 2;
export const SIG_SCALE = [0, 15, 30, 45, 60];       // SIGNAL's scale (panel.html), MAIN's left edge too
export const overLamps = (db) => (Number.isFinite(db) ? Math.max(0, Math.min(SIG_LAMPS, Math.round(db / DB_PER_LAMP))) : 0);
export const overZone = (i) => strength(i * DB_PER_LAMP + DB_PER_LAMP / 2);     // a lamp by the middle of its 2 dB
export const PEAK_HOLD_MS = 2000;

// The squelch: dB over the noise, 0..40, a lamp a press (the engine's).
export const SQL_STEP_DB = 2, SQL_MAX_DB = 40;
export const KNOB_LAMPS = 20;               // SQUELCH's, GAIN's and VOLUME's rows: 20 lamps each (SQUELCH 2 dB a lamp)
const snapSql = (db) => Math.max(0, Math.min(SQL_MAX_DB, Math.round((db || 0) / SQL_STEP_DB) * SQL_STEP_DB));
export const stepSquelch = (db, by) => snapSql(snapSql(db) + by * SQL_STEP_DB);
/** The squelch a drop on the SIGNAL lamps means: where it fell, on the same scale. */
export const squelchAt = (db) => (Number.isFinite(db) ? snapSql(db) : 0);

// GAIN's overload: the share of a block's samples on the ADC's rail, never the top sample's level.
export const OVERLOAD_PCT = 0.1;
export const overloaded = (pct) => Number.isFinite(pct) && pct >= OVERLOAD_PCT;

// The volume of this screen: 20 lamps, 5 % a press.
export const VOL_LAMPS = 20;
// Its lamps warn as it rises: blue to 60, amber 65..85, red 90..100 (12 / 5 / 3, the maintainer's ear).
export const volZone = (i) => (i < 12 ? 'b' : i < 17 ? 'a' : 'r');
export const stepVolume = (v, by) => Math.max(0, Math.min(100, v + by * 5));

// -- the audio lamps: 20 columns of 12, the mock-up's motion -------------------------
export const EQ_BANDS = 20, EQ_LAMPS = 12, EQ_FPS = 5, EQ_FALL = 0.04;
export const EQ_FLOOR_DB = -60, EQ_CEIL_DB = -27;
// 0..1 from a band's dB, scaled by the volume.
export function eqLevel(db, volPct) {
  if (!Number.isFinite(db) || !(volPct > 0)) return 0;
  const t = (db - EQ_FLOOR_DB) / (EQ_CEIL_DB - EQ_FLOOR_DB);
  return Math.max(0, Math.min(1, t)) * (volPct / 100);
}
export const eqZone = (i) => (i < 6 ? 'g' : i < 10 ? 'a' : 'r');    // 6 green, 4 amber, 2 red (the maintainer, 2026-10-18; on trial with the volume)
export const eqPeak = (level, peak) => Math.max(level, peak - EQ_FALL);
// Its axis: the low edge, the middle (on the columns' log scale) and the high edge of
// what is heard, never past what the stream holds (its Nyquist, as the player's bands).
export function eqAxis(lo, hi, streamRate) {
  const top = Number.isFinite(streamRate) && streamRate > 0 ? Math.min(hi, (streamRate / 2) * 0.92) : hi;
  return [lo, Math.sqrt(lo * top), top].map((v) => Math.round(v));
}

// -- MONITOR's MAIN: a column a second, the dial's loudest over the noise --------------
export const HIST_COLUMNS = 300;
export function pushHistory(hist, now, dbfs) {
  const sec = Math.floor(now / 1000), last = hist.at(-1);
  if (last && last.sec === sec) last.db = Math.max(last.db, dbfs);
  else hist.push({ sec, db: dbfs });
  const keep = sec - HIST_COLUMNS;
  while (hist.length && hist[0].sec <= keep) hist.shift();
  return hist;
}

// -- the scope --------------------------------------------------------------------
// The floor and peak tracking (receiver.js's): p15 of the frame, smoothed.
export const FLOOR_PCT = 0.15, FLOOR_TAU = 0.08, PEAK_TAU = 0.05, SPAN_DB = 40, FLOOR_PAD = 5, PEAK_PAD = 4;
export function percentile(bins, p) {
  const s = Array.from(bins).filter(Number.isFinite).sort((a, b) => a - b);
  return s.length ? s[Math.min(s.length - 1, Math.floor(p * s.length))] : null;
}
export const ema = (prev, v, tau) => (prev == null ? v : prev + (v - prev) * tau);
// unit: dB a step of the bins (an SDR's are dB; the IC-705's points about half a dB:
// Icom draws 0..160 over its ~80 dB scope), so every radio shows SPAN_DB of depth.
// The scope's rules in dB over the noise: every 10 dB inside the range (20 when it
// spans more than 80), from 0, SIGNAL's numbers.
export function scopeTicks(noise, lo, hi) {
  if (!Number.isFinite(noise) || !(hi > lo)) return [];
  const step = hi - lo > 80 ? 20 : 10, out = [];
  for (let d = Math.max(0, Math.ceil((lo - noise) / step) * step); noise + d <= hi; d += step) out.push(d);
  return out;
}
export function scopeRange(floorEma, peakEma, unit = 1) {
  if (floorEma == null) return [FLOOR, CEIL];
  const lo = floorEma - FLOOR_PAD / unit;
  return [lo, Math.max(lo + SPAN_DB / unit, (peakEma ?? lo) + PEAK_PAD / unit)];
}
// The trace is averaged over its last TRACE_FRAMES frames, so it shimmers less (the waterfall keeps each frame).
export const TRACE_FRAMES = 3;
export function smooth(frames) {
  const n = frames[0].length, out = new Array(n).fill(0);
  for (const f of frames) for (let i = 0; i < n; i++) out[i] += f[i] / frames.length;
  return out;
}

// RADIO's ramp: one magnitude vocabulary for the station.
const RAMP = ['#8d24d8', '#3939f7', '#0080FF', '#00FFFF', '#00FF80', '#00FF00', '#80FF00', '#FFFF00', '#FFCC00', '#FF8000', '#FF0000', '#FF00FF']
  .map((h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)));
export function ramp(t) {
  const x = Math.max(0, Math.min(1, t)) * (RAMP.length - 1), i = Math.min(RAMP.length - 2, Math.floor(x)), f = x - i;
  return [0, 1, 2].map((k) => RAMP[i][k] + (RAMP[i + 1][k] - RAMP[i][k]) * f);
}
// A frequency's x in a window, 0..1 (null outside it).
export function xOf(hz, center, span) {
  const t = (hz - (center - span / 2)) / span;
  return t >= 0 && t <= 1 ? t : null;
}
// A memory's occupancy: dB over the floor across its channel (null outside the window).
export function occupancy(bins, center, span, hz, bw, floorEma) {
  const t = xOf(hz, center, span);
  if (t == null || !bins || !bins.length || floorEma == null) return null;
  const n = bins.length, c = Math.round(t * (n - 1)), half = Math.max(1, Math.round((bw / 2) / (span / n)));
  let best = -Infinity;
  for (let i = Math.max(0, c - half); i <= Math.min(n - 1, c + half); i++) best = Math.max(best, bins[i]);
  return Number.isFinite(best) ? Math.max(0, best - floorEma) : null;
}
export const occLamps = (db) => (db == null ? 0 : overLamps(db));

// -- the dial -----------------------------------------------------------------------
// The digits: 9 under 1 GHz, 10 above (the Pluto reaches 6 GHz).
export function digits(hz) {
  const n = hz >= 1e9 ? 10 : 9;
  return String(Math.round(hz)).padStart(n, '0');
}
// What a source can be tuned to: the radio's own range when the daemon has it (a
// Pluto's firmware says), else the source's until asked.
export function tuneRange(source, range) {
  if (Array.isArray(range) && range.length === 2 && range[0] > 0 && range[1] > range[0]) return [range[0], range[1]];
  return String(source || '').startsWith('pluto') ? [70e6, 6e9] : [24e6, 1766e6];
}
export const clampHz = (hz, source, range) => { const [lo, hi] = tuneRange(source, range); return Math.max(lo, Math.min(hi, Math.round(hz))); };
export const inRange = (hz, source, range) => { const [lo, hi] = tuneRange(source, range); return hz >= lo && hz <= hi; };
// A range's ends as read: 70, 46.875, 6000.
export const rangeMhz = (hz) => String(Number((hz / 1e6).toFixed(3)));
export const DIAL_MS = 150, TAPE_HZ = 400e3, TAPE_STEP = 5e3;
export const snap = (hz, step = TAPE_STEP) => Math.round(hz / step) * step;
export const mhz = (hz, dp = 3) => (hz / 1e6).toFixed(dp);
// The scope's lower edge as typed, MHz (a comma read as the point), in Hz; null when it is no frequency.
export function edgeHz(text) {
  const v = Number(String(text ?? '').trim().replace(',', '.'));
  return Number.isFinite(v) && v > 0 ? Math.round(v * 1e6) : null;
}

// -- the radio's state, receiver.js's order -----------------------------------------------
export const DAEMON_DOWN = 'the receiver daemon is not answering';
export function stateOf(status, service) {
  if (!status || status.last_error === DAEMON_DOWN) {
    if (service && !service.feeder) return 'unassigned';
    if (service && service.present === false) return 'absent';
    return 'stopped';
  }
  if (status.unsupported) return 'unsupported';
  if (!status.serial && (status.source || 'rtl') === 'rtl') return 'unassigned';
  if (status.stalled) return 'stalled';
  if (!status.running) return 'stopped';
  if (status.data_seen === false) return 'nodata';
  return null;
}
// The receiver runs (quiet or not): what it would be asked works.
export const runs = (state) => state === null || state === 'stalled' || state === 'nodata';
// The word in the bar's box: as wide as the longest (NO DEVICE).
export function stateWord(state) {
  if (state === null) return ['active', 'up'];
  if (state === 'stalled' || state === 'nodata') return ['silent', 'warn'];
  if (state === 'unassigned' || state === 'absent') return ['nodevice', ''];
  return ['stopped', ''];
}

// -- memories ---------------------------------------------------------------------
export const MEM_MATCH_HZ = 1000;

/** One flag per frequency: memories within MEM_MATCH_HZ of each other share it,
 *  named by the one the operator picked, else the first in the list (several names
 *  over one frequency crowded the scope, the maintainer, 2026-10-17). */
/** Which flags show: [{f, x, w}] in px, the one on the tuned frequency placed first,
 *  then the rest in the list's order, each only where it overlaps none placed
 *  (a 2.4 MHz window holds a hundred FRS channels 25 kHz apart). A Set of indexes. */
export function placeFlags(items, tunedHz, gap = 6) {
  const order = items.map((it, i) => i)
    .sort((a, b) => (Math.abs(items[b].f - tunedHz) < MEM_MATCH_HZ) - (Math.abs(items[a].f - tunedHz) < MEM_MATCH_HZ));
  const placed = [], kept = new Set();
  for (const i of order) {
    const left = items[i].x - items[i].w / 2 - gap, right = items[i].x + items[i].w / 2 + gap;
    if (placed.some(([a, b]) => b > left && a < right)) continue;
    placed.push([left, right]);
    kept.add(i);
  }
  return kept;
}

export function oneFlagEach(mems, picked) {
  const out = [];
  for (const m of mems) {
    const i = out.findIndex((o) => Math.abs(o.f - m.f) < MEM_MATCH_HZ);
    if (i < 0) out.push(m);
    else if (m === picked) out[i] = m;
  }
  return out;
}
export function matches(m, q) {
  if (!q) return true;
  const s = q.trim().toLowerCase();
  return String(m.label || '').toLowerCase().includes(s) || (m.f / 1e6).toFixed(3).includes(s) || channel(m) === s;
}
// A pre-set's channel: CHIRP's Location, the number on the radios programmed from the same plan.
export const channel = (m) => (Number.isInteger(m && m.ch) ? String(m.ch) : '');
// STORE keeps the dial once (within 1 kHz). MEMORY then in frequency order (the maintainer); PRE-SET,
// the CHIRP plan, keeps its order: the new one last, on the next channel number (2026-10-22).
export function store(list, hz, mode, plan = false) {
  if (list.some((m) => Math.abs(m.f - hz) < MEM_MATCH_HZ)) return null;
  const m = { label: mhz(hz), f: Math.round(hz), mode };
  if (!plan) return [...list, m].sort((a, b) => a.f - b.f);
  const chs = list.map((x) => x.ch).filter(Number.isInteger);
  return [...list, { ...m, ch: chs.length ? Math.max(...chs) + 1 : 0 }];
}
// The band a frequency is in, from the station's band plan (its "band" layer).
export function bandOf(plan, hz) {
  const e = plan && plan.entries ? plan.entries.find((x) => x.layer === 'band' && hz >= x.lo && hz <= x.hi) : null;
  return e ? e.label : '';
}

// DEVICE's small line: the cable (the Pluto's as its detector says, ethernet first; an
// RTL-SDR is on USB) and the IQ rate. t is texts.js's.
export function streamWords(pluto, links, rate, t) {
  const cable = pluto ? (links || []).slice().sort().map((l) => t(l === 'usb' ? 'receiver.console.link_usb' : 'receiver.console.link_ethernet'))
    : [t('receiver.console.link_usb')];
  const ms = Number.isFinite(rate) && rate > 0 ? t('receiver.console.msps', { n: +(rate / 1e6).toFixed(2) }) : '';
  return [cable.join(' + '), ms].filter(Boolean).join(' · ');
}

// -- the waterfall's depth in seconds (RADIO's) -------------------------------------------------
// The interval between lines, averaged; a gap of a retune or a hidden tab is not the rate.
export const FRAME_TAU = 0.1;
export function frameMs(prev, dt) {
  if (!(dt > 20 && dt < 2000)) return prev;
  return prev == null ? dt : prev + (dt - prev) * FRAME_TAU;
}
// The coarsest step giving about one label per 70 px.
export function niceSeconds(spanSec, heightPx) {
  const want = spanSec / Math.max(1, heightPx / 70);
  return [1, 2, 5, 10, 15, 20, 30, 60, 120, 300, 600, 900].find((st) => st >= want) || 900;
}
