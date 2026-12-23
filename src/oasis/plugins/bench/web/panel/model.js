// BENCH's pure decisions: no DOM, no fetch, so node tests them as data
// (tests/js/bench-model.test.mjs). The view is runner.py's bench.run.

const LIVE = ['sweeping', 'listening', 'tuning', 'calibrating'];
const STEP_S = 60;              // tune.STEP_S: one TUNE sweep step unless the run says (tv.step_s)
const STEP_MIN_PKTS = 3;        // tune.STEP_MIN_PKTS: under this a step is not scored
const LEVEL_TARGET = 50;        // tune.rank_stage's target level on a tie (VOL's: direwolf's own, tune.DW_TARGET)
const RANGES = { ppm: [-200, 200, 1], vol: [0.05, 8, 0.05], fir: [0, 9, 1] };

export const isLive = (view) => !!view && LIVE.includes(view.state);

export function clock(s) {
  const n = Math.max(0, Math.floor(Number(s) || 0));
  return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`;
}

export const mhz = (hz, digits = 3) => (Number(hz) / 1e6).toFixed(digits);

// The tab tag: a live run only. names are the tool names in the station language.
export function tagText(view, names = { sweep: 'SWEEP', tune: 'TUNE', cal: 'CALIBRATE' }) {
  if (!isLive(view)) return '';
  if (view.state === 'sweeping') return `${names.sweep} ${clock(view.elapsed_s)}`;
  if (view.state === 'calibrating') return `${names.cal || 'CALIBRATE'} ${clock(view.elapsed_s)}`;
  const t = view.tune || {};
  return view.state === 'tuning' && t.step && t.of ? `${names.tune} ${t.step}/${t.of}` : names.tune;
}

// 0..1. A TUNE sweep counts down seconds_left (worst case), so it only ever runs ahead.
export function progress(view) {
  if (!view) return 0;
  if (!isLive(view)) return 0;                      // a finished run resets the bar
  if (view.state === 'sweeping' || view.state === 'calibrating') {
    const dwell = runSeconds(view);
    return dwell ? Math.min(1, (view.elapsed_s || 0) / dwell) : 0;
  }
  const t = view.tune || {};
  if (view.state !== 'tuning' || !t.of) return 0;
  if (typeof t.seconds_left === 'number') return Math.min(1, Math.max(0, 1 - t.seconds_left / (t.of * (t.step_s || STEP_S))));
  return Math.min(1, Math.max(0, ((t.step || 1) - 1) / t.of));
}

function rankStage(rows) {
  const scored = rows.filter((r) => r[1] >= STEP_MIN_PKTS);
  if (!scored.length) return null;
  const key = (r) => [r[1], -Math.abs(r[2] - LEVEL_TARGET)];
  return scored.reduce((best, r) => {
    const [a, b] = [key(r), key(best)];
    return a[0] > b[0] || (a[0] === b[0] && a[1] > b[1]) ? r : best;
  })[0];
}

// tune.rank: {gain, ppm} (each maybe null) from [[stage, value, decodes, level, direwolf's level]], or null.
// fir is present only once a FIR step scored; its null is then OFF, never unknown. vol likewise,
// its tie broken by direwolf's level (ours moves with VOL).
export function rank(results) {
  const rows = { gain: [], ppm: [], fir: [], vol: [] };
  for (const [stage, value, decodes, level, dw] of results || []) {
    if (stage === 'vol') rows.vol.push([value, decodes, dw ?? -1000]);
    else if (rows[stage]) rows[stage].push([value, decodes, level]);
  }
  const best = { gain: rankStage(rows.gain), ppm: rankStage(rows.ppm) };
  if (rows.fir.some((r) => r[1] >= STEP_MIN_PKTS)) best.fir = rankStage(rows.fir);
  if (rows.vol.some((r) => r[1] >= STEP_MIN_PKTS)) best.vol = rankStage(rows.vol);
  return best.gain === null && best.ppm === null && !('fir' in best) && !('vol' in best) ? null : best;
}

// runner._best before the run ends: the base fills a stage not ranked yet.
// base.fir undefined is "unknown"; null is OFF.
export function bestSoFar(results, base, stepS = STEP_S) {
  const r = rank(results);
  if (!r) return null;
  const firRanked = 'fir' in r;
  const volRanked = 'vol' in r;
  const [stage, value] = volRanked ? ['vol', r.vol] : firRanked ? ['fir', r.fir] : r.ppm !== null ? ['ppm', r.ppm] : ['gain', r.gain];
  const row = results.find((x) => x[0] === stage && x[1] === value);
  return { gain: r.gain ?? base.gain, ppm: r.ppm ?? base.ppm, fir: firRanked ? r.fir : base.fir,
    vol: volRanked ? r.vol : base.vol, per_min: Math.round((row[2] * 60) / stepS), level: row[3] };
}

// The step grid: one cell per plan step. results arrive in plan order.
export function stepCells(results, plan, best, live = true) {
  const done = results || [];
  return (plan || []).map(([stage, value], i) => {
    const r = done[i];
    const scored = !!r && r[2] >= STEP_MIN_PKTS;
    const mine = !best ? false : stage === 'fir' ? 'fir' in best && best.fir === value
      : best[stage] !== null && best[stage] !== undefined && best[stage] === value;
    return { stage, value, decodes: r ? r[2] : null, level: r ? r[3] : null,
      scored, best: scored && mine, now: live && i === done.length };
  });
}

// ── the TUNE sweep's picker: which values each stage runs, and the step length ──

const STAGES = ['gain', 'ppm', 'fir', 'vol'];
const inOrder = (values, grid) => grid.filter((g) => values.some((v) => v === g));

// The grids the picker offers (/api/bench); a server without them offers its plan's values.
// The Pluto ranks its own gains and has no FIR or VOL stage.
export function grids(info, kind = 'rtl-sdr') {
  const of = (stage) => (info.plan || []).filter((p) => p[0] === stage).map((p) => p[1]);
  if (kind === 'pluto') return { gain: (info.pluto || {}).tune_gains || [], ppm: info.tune_ppms || of('ppm'), fir: [], vol: [] };
  return { gain: info.tune_gains || of('gain'), ppm: info.tune_ppms || of('ppm'), fir: info.tune_firs || of('fir'),
    vol: info.tune_vols || of('vol') };
}

// The default pick: the server's plan (every gain, every ppm, FIR OFF/0/9, VOL 0.3-1.0) at its step.
export function defaultPick(plan, stepS = STEP_S) {
  const out = { gain: [], ppm: [], fir: [], vol: [], step_s: stepS };
  for (const [stage, value] of plan || []) if (out[stage]) out[stage].push(value);
  return out;
}

// A stored pick checked against the grids: a stage that is not a list falls back, values
// the grid lacks are dropped, a step not offered is the default's.
export function loadPick(stored, g, fallback, steps = [30, 60, 120]) {
  const s = stored && typeof stored === 'object' ? stored : {};
  const out = { step_s: steps.includes(s.step_s) ? s.step_s : fallback.step_s };
  for (const k of STAGES) out[k] = inOrder(Array.isArray(s[k]) ? s[k] : fallback[k], g[k]);
  return out;
}

export function togglePick(pick, stage, value, grid) {
  const has = pick[stage].some((v) => v === value);
  return { ...pick, [stage]: has ? pick[stage].filter((v) => v !== value) : inOrder([...pick[stage], value], grid) };
}

export const allPick = (pick, stage, grid) => ({ ...pick, [stage]: [...grid] });
export const nonePick = (pick, stage) => ({ ...pick, [stage]: [] });
export const pickCount = (pick) => STAGES.reduce((n, k) => n + pick[k].length, 0);

// (n_gain + n_ppm + n_fir + n_vol) x step, in whole minutes: a worst case, as seconds_left is.
export const estimateMin = (pick) => Math.ceil((pickCount(pick) * pick.step_s) / 60);

// bench.start's selection fields.
export const pickBody = (pick) => ({ gains: pick.gain, ppms: pick.ppm, firs: pick.fir, vols: pick.vol, step_s: pick.step_s });

// One row of the picker: every grid value, on when picked.
export const pickCells = (pick, stage, grid) => grid.map((value) => ({ stage, value, on: pick[stage].some((v) => v === value) }));

// TUNE's start when nothing is stored: old oasis's TUNE bench.
export const TUNE_FALLBACK = { gain: 32.8, ppm: 0, vol: 0.5, fir: 3 };

// TUNE starts from the dongle's own gain (on a rung, or AUTO) and ppm; vol and FIR as
// this browser last used them.
export function startSettings(params, last, gains = []) {
  const p = params || {};
  const l = last || {};
  const text = p.gain == null ? '' : String(p.gain).trim();
  const g = text === '' || text.toLowerCase() === 'auto' ? NaN : Number(text);
  let gain = Number.isFinite(g) ? g : 'auto';
  if (gain !== 'auto' && gains.length) gain = gains.reduce((b, x) => (Math.abs(x - g) < Math.abs(b - g) ? x : b), gains[0]);
  const ppm = Number(p.ppm);
  const inRange = (name, v) => typeof v === 'number' && v >= RANGES[name][0] && v <= RANGES[name][1];
  return {
    gain,
    ppm: p.ppm !== null && p.ppm !== '' && Number.isInteger(ppm) && inRange('ppm', ppm) ? ppm : TUNE_FALLBACK.ppm,
    // The SDR's own volume and FIR (what FEED runs with) first; then the browser's last.
    vol: inRange('vol', Number(p.vol)) && p.vol !== null ? Number(p.vol) : inRange('vol', l.vol) ? l.vol : TUNE_FALLBACK.vol,
    fir: p.fir === 'off' ? null : /^[0-9]$/.test(String(p.fir ?? '')) ? Number(p.fir)
      : 'fir' in l && (l.fir === null || (Number.isInteger(l.fir) && inRange('fir', l.fir))) ? l.fir : TUNE_FALLBACK.fir,
  };
}

// One stepper press: the next value, or undefined at the end (the button goes dead there).
// fir's null is OFF, the step below 0.
export function nudge(name, value, dir, gains = []) {
  if (name === 'fir' && value === null) return dir > 0 ? 0 : undefined;
  if (name === 'fir' && value === 0 && dir < 0) return null;
  if (name === 'gain') {
    if (!gains.length) return undefined;
    let i = 0;
    gains.forEach((g, k) => { if (Math.abs(g - value) < Math.abs(gains[i] - value)) i = k; });
    const j = i + dir;
    return j >= 0 && j < gains.length ? gains[j] : undefined;
  }
  const [lo, hi, step] = RANGES[name] || [0, 0, 0];
  const next = Math.round((Number(value) + dir * step) * 100) / 100;
  return next >= lo - 1e-9 && next <= hi + 1e-9 ? next : undefined;
}

const fixed = (v) => v.toFixed(1);
const pathOf = (bins, n, x, y) => bins.slice(0, n).map((v, i) => `${i ? 'L' : 'M'}${fixed(x(i))} ${fixed(y(v))}`).join('');

// The spectrum: A and B (B may be null) on one dB scale rounded out to 5 dB.
export function chart(a, b, w, h, pad) {
  const bins = [a && a.bins, b && b.bins].filter((x) => x && x.length);
  const n = bins.length ? Math.min(...bins.map((x) => x.length)) : 0;
  const all = bins.flatMap((x) => x.slice(0, n));
  const ymin = all.length ? Math.floor(Math.min(...all) / 5) * 5 : -50;
  let ymax = all.length ? Math.ceil(Math.max(...all) / 5) * 5 : 0;
  if (ymax <= ymin) ymax = ymin + 5;
  const x = (i) => pad.l + (w - pad.l - pad.r) * (n > 1 ? i / (n - 1) : 0);
  const y = (v) => pad.t + (h - pad.t - pad.b) * (1 - (v - ymin) / (ymax - ymin));
  const yTicks = [];
  for (let v = ymin; v <= ymax; v += 10) yTicks.push({ v, y: y(v) });
  const src = a || b;
  const xTicks = [];
  if (src && n) {
    const seen = new Set();
    for (let k = 0; k <= 6; k++) {
      const i = Math.round(((n - 1) * k) / 6);
      if (seen.has(i)) continue;
      seen.add(i);
      xTicks.push({ hz: src.lo_hz + src.step_hz * i, x: x(i) });
    }
  }
  return { n, x, y, yTicks, xTicks,
    paths: { a: a && a.bins ? pathOf(a.bins, n, x, y) : '', b: b && b.bins ? pathOf(b.bins, n, x, y) : '' } };
}

// B − A on a scale symmetric about zero, at least ±5 dB.
export function deltaPath(a, b, w, h, pad) {
  const n = Math.min(a.bins.length, b.bins.length);
  const d = a.bins.slice(0, n).map((v, i) => b.bins[i] - v);
  const max = Math.max(5, Math.ceil(Math.max(0, ...d.map(Math.abs)) / 5) * 5);
  const x = (i) => pad.l + (w - pad.l - pad.r) * (n > 1 ? i / (n - 1) : 0);
  const y = (v) => pad.t + (h - pad.t - pad.b) * (1 - (v + max) / (2 * max));
  return { path: pathOf(d, n, x, y), max, y };
}

// How long a sweep or a calibration listens: the clock's end.
const runSeconds = (view) => (view.state === 'calibrating' ? (view.cal || {}).seconds : (view.sweep || {}).dwell_s);

// A sweep (and a calibration) publishes only its start and end: its clock is now − started_at
// (epoch s), clamped to [0, its length] so a skewed browser clock stays bounded.
export function sinceView(view, nowMs) {
  if (!view || !['sweeping', 'calibrating'].includes(view.state) || typeof view.started_at !== 'number') return view;
  const dwell = runSeconds(view);
  let e = Math.floor(nowMs / 1000 - view.started_at);
  e = Math.max(0, typeof dwell === 'number' ? Math.min(dwell, e) : e);
  return { ...view, elapsed_s: e };
}

export const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
export const signed = (n) => (n > 0 ? `+${n}` : String(n));
// The plot stretches to the width (preserveAspectRatio none); its text must not, so
// labels sit in the outer SVG, in pixels, with x as a percentage of the width.
const pct = (x, g) => `${((x / g.w) * 100).toFixed(3)}%`;
const svgText = (x, y, s, anchor = 'start', cls = 'bench-ax') => `<text class="${cls}" x="${x}" y="${y}" text-anchor="${anchor}">${esc(s)}</text>`;
// One label character in plot units, for a chart about 1600 px wide (11 px mono).
const CHAR_W = 4.2;
const framed = (g, plot, labels) => `<svg class="bench-plot" width="100%" height="${g.h}" viewBox="0 0 ${g.w} ${g.h}" preserveAspectRatio="none">${plot}</svg>${labels}`;

// The spectrum: grid, the band's marks, the traces, each sweep's peaks (▾ in its
// colour, with its MHz), MHz ticks with the ends anchored inward, and a crosshair.
export function spectrumSvg(a, b, marks, g) {
  const c = chart(a, b, g.w, g.h, g.pad);
  if (!c.n) return { c, svg: '' };
  const top = g.pad.t;
  const foot = g.h - g.pad.b;
  let plot = c.yTicks.map((tk) => `<line class="bench-grid" x1="${g.pad.l}" x2="${g.w - g.pad.r}" y1="${tk.y}" y2="${tk.y}"/>`).join('');
  let lab = c.yTicks.map((tk) => svgText(4, tk.y + 4, tk.v)).join('');
  const src = a || b;
  const at = (hz) => Math.round((hz - src.lo_hz) / src.step_hz);
  // A label that would run into the one before it takes the next row down.
  const rowEnd = [];
  for (const m of [...(marks || [])].sort((p, q) => p.hz - q.hz)) {
    const i = at(m.hz);
    if (i < 0 || i >= c.n) continue;
    const text = `${m.name} ${mhz(m.hz)}`;
    let row = rowEnd.findIndex((end) => c.x(i) > end);
    if (row < 0) row = rowEnd.length;
    rowEnd[row] = c.x(i) + (text.length * CHAR_W + 8) * (g.w / 1000);
    plot += `<line class="bench-mark" x1="${c.x(i)}" x2="${c.x(i)}" y1="${top}" y2="${foot}"/>`;
    lab += `<text class="bench-mark-name" x="${pct(c.x(i), g)}" dx="4" y="${top + 12 + row * 12}">${esc(text)}</text>`;
  }
  const below = top + 12 + rowEnd.length * 12;           // peaks stay under the mark rows
  if (c.paths.a) plot += `<path class="bench-trace a" d="${c.paths.a}"/>`;
  if (c.paths.b) plot += `<path class="bench-trace b" d="${c.paths.b}"/>`;
  plot += `<line class="bench-axis" x1="${g.pad.l}" x2="${g.w - g.pad.r}" y1="${foot}" y2="${foot}"/>`;
  for (const [k, sw] of [['a', a], ['b', b]]) {
    for (const p of (sw && sw.peaks) || []) {
      const i = at(p.hz);
      if (i < 0 || i >= c.n) continue;
      const y = c.y(p.db);
      lab += `<text class="bench-peak ${k}" x="${pct(c.x(i), g)}" y="${Math.max(below + 10, y - 3)}" text-anchor="middle">▾</text>`
        + `<text class="bench-peak-hz ${k}" x="${pct(c.x(i), g)}" y="${Math.max(below, y - 13)}" text-anchor="middle">${mhz(p.hz)}</text>`;
    }
  }
  const last = c.xTicks.length - 1;
  lab += c.xTicks.map((tk, k) => svgText(pct(tk.x, g), g.h - 6, mhz(tk.hz), k === 0 ? 'start' : k === last ? 'end' : 'middle')).join('');
  plot += `<line class="bench-cx" id="bench-cx" x1="0" x2="0" y1="${top}" y2="${foot}" opacity="0"/>`;
  return { c, svg: framed(g, plot, lab) };
}

// B − A, with where B rose (▲ amber) and fell (▼ green) and by how much.
export function deltaSvg(a, b, g, changes = {}) {
  const d = deltaPath(a, b, g.w, g.h, g.pad);
  const n = Math.min(a.bins.length, b.bins.length);
  const x = (hz) => g.pad.l + (g.w - g.pad.l - g.pad.r) * (n > 1 ? Math.round((hz - a.lo_hz) / a.step_hz) / (n - 1) : 0);
  const plot = `<line class="bench-grid" x1="${g.pad.l}" x2="${g.w - g.pad.r}" y1="${d.y(0)}" y2="${d.y(0)}"/>`
    + `<path class="bench-trace d" d="${d.path}"/>`;
  let lab = svgText(4, d.y(d.max) + 9, `+${d.max}`) + svgText(4, d.y(-d.max), `−${d.max}`);
  const mark = (r, up) => {
    const y = d.y(r.delta);
    const v = (up ? '+' : '−') + Math.abs(r.delta).toFixed(1);
    return `<text class="${up ? 'bench-rise' : 'bench-fall'}" x="${pct(x(r.hz), g)}" y="${up ? y - 2 : y + 10}" text-anchor="middle">${up ? '▲' : '▼'}</text>`
      + `<text class="bench-ax" x="${pct(x(r.hz), g)}" dx="7" y="${up ? y - 2 : y + 10}">${v}</text>`;
  };
  lab += (changes.risers || []).map((r) => mark(r, true)).join('') + (changes.falls || []).map((r) => mark(r, false)).join('');
  return framed(g, plot, lab);
}

// The bin under the pointer: frac is its place across the drawn width (0..1).
export function binAt(frac, n, g) {
  const xv = frac * g.w;
  const i = Math.round(((xv - g.pad.l) / (g.w - g.pad.l - g.pad.r)) * (n - 1));
  return Math.max(0, Math.min(n - 1, i));
}

// One row of the step grid; a scored step's green deepens with its decodes.
export function stepsHtml(cells) {
  return cells.map((c) => {
    const fill = c.scored ? ` style="background:color-mix(in srgb, var(--green) ${Math.min(100, 25 + c.decodes * 6)}%, var(--panel-2))"` : '';
    return `<div class="bench-step${c.best ? ' best' : ''}${c.now ? ' now' : ''}"${fill}>${c.decodes ?? ''}</div>`;
  }).join('');
}

// The picker's row: a toggle per value, labelled with it (label formats the value).
export function pickHtml(cells, label) {
  return cells.map((c, i) => `<button type="button" class="bench-step bench-pick" data-stage="${c.stage}" data-i="${i}"`
    + ` aria-pressed="${c.on}">${esc(label(c.stage, c.value))}</button>`).join('');
}

// Five values under a row: both ends, the quarters between.
export const axisValues = (cells) => [...new Set([0, 1, 2, 3, 4].map((k) => Math.round((k * (cells.length - 1)) / 4)))]
  .filter((i) => cells[i]).map((i) => cells[i].value);

// BEST SO FAR: the runner's best once a TUNE sweep ends; before, ranked here.
// Without tv.best a ppm is unknown in the ppm stage and a fir in the fir stage (tv's is
// the step's, not a verdict), whether the sweep runs, stopped or failed.
export function runBest(view, plan) {
  const tv = view && view.tool === 'tune' ? view.tune : null;
  if (!tv || tv.mode !== 'sweep') return null;
  if (tv.best) return tv.best;
  const p = (tv.plan || plan || [])[(tv.step || 1) - 1];
  const stage = p ? p[0] : null;
  return bestSoFar(tv.results || [], { gain: tv.gain, ppm: stage === 'ppm' ? null : tv.ppm,
    fir: stage === 'fir' ? undefined : tv.fir, vol: stage === 'vol' ? undefined : tv.vol }, tv.step_s || STEP_S);
}

// ── text, given the station's t() (passed in, so node tests it with a stand-in) ──

const AT = { gain: 'bench.step.at_gain', ppm: 'bench.step.at_ppm', fir: 'bench.step.at_fir', vol: 'bench.step.at_vol' };
const num = (v) => (typeof v === 'number' ? v.toFixed(1) : '—');

// A FIR value as read: null is OFF, undefined unknown.
export const firText = (v, t) => (v === null ? t('bench.fir.off') : v === undefined ? '—' : String(v));

const atValue = (stage, value, t) => (stage === 'ppm' ? signed(value) : stage === 'fir' ? firText(value, t)
  : stage === 'vol' ? Number(value).toFixed(2) : Number(value).toFixed(1));
export const stepText = (stage, value, t) => t(AT[stage], { v: atValue(stage, value, t) });

// A radio as the operator reads it: an RTL-SDR by its serial, the Pluto by its name.
export const radioName = (serial, t) => (serial === 'pluto' ? t('hardware.pluto') : serial);

// NOW in the overlay: {line, sub, bad}.
export function nowText(view, plan, t) {
  const v = view;
  const tv = (v && v.tune) || {};
  const tuneSub = () => t('bench.now.tune_sub', { serial: radioName(v.serial, t), mhz: mhz(tv.freq_hz) });
  if (!v || v.state === 'idle') return { line: t('bench.now.idle'), sub: '', bad: false };
  if (v.state === 'sweeping') {
    const s = v.sweep || {};
    return { line: t('bench.now.sweeping', { elapsed: clock(v.elapsed_s), dwell: clock(s.dwell_s) }),
      sub: t('bench.now.sweep_sub', { serial: radioName(v.serial, t), lo: mhz(s.lo_hz), hi: mhz(s.hi_hz), gain: num(s.gain) }), bad: false };
  }
  if (v.state === 'calibrating') {
    const c = v.cal || {};
    return { line: t('bench.now.calibrating', { elapsed: clock(v.elapsed_s), seconds: clock(c.seconds) }),
      sub: t('bench.now.cal_sub', { name: radioName(v.serial, t), mhz: mhz(c.freq_hz, 4) }), bad: false };
  }
  if (v.state === 'listening') return { line: t('bench.now.listening', { elapsed: clock(v.elapsed_s) }), sub: tuneSub(), bad: false };
  if (v.state === 'tuning') {
    const p = (plan || [])[tv.step - 1];
    return { line: t('bench.now.tuning', { step: tv.step, of: tv.of, at: p ? stepText(p[0], p[1], t) : '' }),
      sub: `${t('bench.now.left', { min: Math.ceil((tv.seconds_left || 0) / 60) })} · ${tuneSub()}`, bad: false };
  }
  return { line: t('bench.now.idle'), sub: '', bad: false };     // done, stopped, failed: back to idle (endNote says why)
}

// Why a run ended, for the status line once it ends: its error, if it had one.
export function endNote(view, t) {
  return view && !isLive(view) && view.error ? t(view.error.key, view.error.vars) : '';
}

// The readings table from /api/bench/compare: the floor row's name is {key, vars}, a mark's a string.
export function rowsHtml(cmp, t) {
  if (!cmp || !cmp.ok) return '';
  const say = (x) => (typeof x === 'string' ? x : x ? t(x.key, x.vars) : '');
  const dB = (v) => (typeof v === 'number' ? t('bench.unit.db', { v: (v >= 0 ? '+' : '') + v.toFixed(1) }) : '—');
  // Each side above its OWN floor: the column that compares across sweeps. Each number
  // wears its trace's colour, so the cell says which side is which.
  const over = (r) => {
    if (typeof r.a_snr !== 'number' || typeof r.b_snr !== 'number') return '<td>—</td>';
    return `<td><span class="bench-v-a">${r.a_snr.toFixed(1)}</span> → <span class="bench-v-b">${r.b_snr.toFixed(1)}</span></td>`;
  };
  const row = (name, r, note) => {
    const d = r.delta;
    const cls = typeof d !== 'number' || Math.abs(d) < 3 ? '' : d > 0 ? 'up' : 'dn';
    return `<tr><td>${esc(name)}</td><td>${num(r.a)}</td><td>${num(r.b)}</td><td class="${cls}">${esc(dB(d))}</td>`
      + `${over(r)}<td class="bench-says">${esc(note)}</td></tr>`;
  };
  return (cmp.rows || []).map((r) => row(say(r.name), r, say(r.note))).join('')
    + (cmp.risers || []).map((r) => row(t('bench.change.rose', { mhz: mhz(r.hz, 4) }), r, t('bench.change.rose_note'))).join('')
    + (cmp.falls || []).map((r) => row(t('bench.change.fell', { mhz: mhz(r.hz, 4) }), r, t('bench.change.fell_note'))).join('');
}

const db = (v, t) => t('bench.unit.db', { v: Number(v).toFixed(1) });
const delBtn = (cls, id, t) => `<button type="button" class="sbtn cancel ${cls}" data-id="${esc(id)}" aria-label="${esc(t('bench.saved.delete'))}">×</button>`;

// SAVED sweeps: an A/B pick per sweep; the one being relabelled is an input.
// sweep.clamp_request's limits; rtl_power's widest hop is about 2.8 MHz, the Pluto's
// sweeper keeps 0.4 of 2.4 MS/s a hop (plutosweep).
const MIN_BIN_HZ = 100;
const MAX_BINS = 4096;
const LIMITS = { 'rtl-sdr': { lo: 1e6, hi: 2e9, hop: 2.8e6 }, pluto: { lo: 70e6, hi: 6e9, hop: 0.96e6 } };

// A bin in Hz, with the fraction only when it has one (rtl_power's 3906.25 is evidence).
export function binText(hz) {
  return Number.isInteger(hz) ? String(hz) : String(Number(hz.toFixed(2)));
}

// What a sweep of lo..hi at `bin` costs: points, hops, seconds on each hop (the
// dwell is the whole pass); or the refusal clamp_request would give, as its reason.
export function sweepPlan(lo, hi, bin, dwell, kind = 'rtl-sdr') {
  const span = hi - lo;
  const lim = LIMITS[kind] || LIMITS['rtl-sdr'];
  if (!(lo >= lim.lo && hi <= lim.hi)) return { ok: false, reason: 'out_of_range' };
  if (!(span >= bin * 4)) return { ok: false, reason: 'too_narrow' };
  if (!(bin >= MIN_BIN_HZ)) return { ok: false, reason: 'bin_too_fine' };
  const points = Math.floor(span / bin);
  if (points > MAX_BINS) return { ok: false, reason: 'too_many_bins', points, max: MAX_BINS };
  const hops = Math.max(1, Math.ceil(span / lim.hop));
  return { ok: true, points, hops, per_s: dwell / hops };
}

// The bin rtl_power used, and the one asked when it differs (its bin is a maximum).
function binLine(s, t) {
  const got = binText(s.step_hz);
  return s.req_step_hz && Math.abs(s.req_step_hz - s.step_hz) > 0.5
    ? t('bench.bin.asked', { got, asked: binText(s.req_step_hz) }) : t('bench.bin.got', { hz: got });
}

export function sweepsHtml(sweeps, pick, renaming, t, when) {
  return (sweeps || []).map((s) => {
    const ab = ['a', 'b'].map((k) => `<button type="button" data-pick="${k}" data-id="${esc(s.id)}" aria-pressed="${pick[k] === s.id}">${k.toUpperCase()}</button>`).join('');
    const name = renaming === s.id
      ? `<input type="text" class="bench-input bench-rename-in" data-id="${esc(s.id)}" maxlength="60" value="${esc(s.label)}">`
      : `<span class="bench-item-name">${esc(s.label || t('bench.saved.unlabelled'))}</span>`;
    return `<div class="bench-item"><span class="seg">${ab}</span>${name}<span class="bench-when">${esc(when(s.at))}</span>`
      + `<span class="bench-sub">${esc(s.serial)} · ${esc(t('bench.range', { lo: mhz(s.lo_hz), hi: mhz(s.hi_hz) }))} · ${esc(db(s.gain, t))}`
      + `${s.step_hz ? ` · ${esc(binLine(s, t))}` : ''}</span>`
      + `<span class="bench-item-acts"><button type="button" class="sbtn nav bench-rename" data-id="${esc(s.id)}">${esc(t('bench.saved.rename'))}</button>`
      + `${delBtn('bench-del-sweep', s.id, t)}</span></div>`;
  }).join('');
}

// SAVED records: what each one measured, LOAD and delete.
export function recordsHtml(records, t, when) {
  return (records || []).map((r) => `<div class="bench-item"><span class="bench-mono">${esc(r.serial)}</span>`
    + `<span class="bench-item-name">${esc(r.label || r.environment || '—')}</span><span class="bench-when">${esc(r.at ? when(r.at) : '')}</span>`
    + `<span class="bench-sub">${esc(t('bench.records.sub', { gain: Number(r.gain).toFixed(1), ppm: signed(r.ppm), fir: firText(r.fir, t),
      mhz: mhz(r.freq_hz), per_min: r.per_min }))}</span>`
    + `<span class="bench-item-acts"><button type="button" class="sbtn nav bench-load" data-id="${esc(r.id)}">${esc(t('bench.records.load'))}</button>`
    + `${delBtn('bench-del-record', r.id, t)}</span></div>`).join('');
}

// The busy row's short service names; a service without one shows its long name.
const SHORT = { adsb: 'bench.svc.adsb', aprs: 'bench.svc.aprs', feed: 'bench.svc.feed', gpsd: 'bench.svc.gpsd',
  nwr: 'bench.svc.nwr', receiver: 'bench.svc.receiver', satellites: 'bench.svc.satellites',
  winlink: 'bench.svc.winlink', 'winlink-gw': 'bench.svc.winlink-gw' };

// DONGLE: every RTL-SDR as STATION draws its row, then the Pluto. Free is green, busy
// red with the services feeding it; either is chosen (its settings, and a run when free).
export function dongleRows(tuners, selected, t) {
  const tn = tuners || {};
  const kindOf = (d) => d.kind || 'rtl-sdr';
  return [...(tn.free || []).map((d) => ({ d, state: 'free' })), ...(tn.held || []).map((d) => ({ d, state: 'busy' }))]
    .sort((x, y) => (kindOf(x.d) === 'pluto') - (kindOf(y.d) === 'pluto') || String(x.d.serial).localeCompare(String(y.d.serial)))
    .map(({ d, state }) => ({ state, serial: d.serial, kind: kindOf(d), name: d.label || t(`hardware.${kindOf(d)}`),
      id: kindOf(d) === 'pluto' ? '' : d.serial, selectable: true, selected: d.serial === selected,
      feed: state === 'free' ? t('bench.dongle.free') : (d.services || []).map((s) => t(SHORT[s] || `hardware.service.${s}`)).join(', '),
      tip: state === 'busy' ? t('bench.row.busy_tip', { services: (d.services || []).map((s) => t(SHORT[s] || `hardware.service.${s}`)).join(', ') }) : '' }));
}

// The rows as markup: an RTL-SDR row is a button (disabled while a run holds the choice).
export function donglesHtml(rows, locked = false) {
  return rows.map((r) => {
    const inner = `<i class="bench-dot"></i><b class="bench-row-name">${esc(r.name)}</b>`
      + `${r.id ? `<span class="bench-row-id">${esc(r.id)}</span>` : ''}<span class="bench-row-feed">${esc(r.feed)}</span>`;
    const cls = `bench-row ${r.state}${r.selected ? ' sel' : ''}`;
    return r.selectable
      ? `<button type="button" class="${cls}" data-serial="${esc(r.serial)}" aria-pressed="${r.selected}"`
        + `${r.tip ? ` title="${esc(r.tip)}"` : ''}${locked ? ' disabled' : ''}>${inner}</button>`
      : `<div class="${cls}"${r.tip ? ` title="${esc(r.tip)}"` : ''}>${inner}</div>`;
  }).join('');
}

// What SAVE RECORD and APPLY take: a TUNE sweep's best, or LISTEN's settings
// as tuned by hand with the last per_min and level, also once LISTEN stopped (until
// another run replaces the view). level is an int 0..100 (store.valid_record).
export function recordValues(view, plan) {
  const tv = view && view.tool === 'tune' ? view.tune : null;
  if (!tv) return null;
  const level = (v) => Math.max(0, Math.min(100, Math.round(Number(v) || 0)));
  const base = { serial: view.serial, freq_hz: tv.freq_hz, vol: tv.vol, fir: tv.fir, decoder: tv.decoder };
  if (tv.mode === 'listen') {
    return { ...base, source: 'live', gain: tv.gain, ppm: tv.ppm, per_min: Math.round(tv.per_min || 0), level: level(tv.level) };
  }
  const best = runBest(view, plan);
  if (!best) return null;
  // Every step of the run, not only the winner: what an antenna that acts up shows.
  const stepS = tv.step_s || STEP_S;
  const steps = (tv.results || []).map(([stage, value, pkts, lvl]) => ({
    stage, value, per_min: Math.round((pkts * 60) / stepS), level: level(lvl) }));
  return { ...base, source: 'best', gain: best.gain, ppm: best.ppm, fir: best.fir, vol: best.vol ?? base.vol, per_min: best.per_min,
    level: level(best.level), steps, step_s: stepS };
}

// SDR SETTINGS: what the SDR's services run with, as stored (BENCH is the one place
// they are set). Never set is the schema's default: gain auto, ppm 0, FIR 0, volume 1.
export const SDR_DEFAULT = { gain: 'auto', ppm: 0, fir: null, vol: 1, rx: 1 };

export function sdrSettings(params) {
  const p = params || {};
  const rx = String(p.rx ?? '1') === '2' ? 2 : 1;          // the Pluto's receive port (an RTL-SDR has none)
  const g = String(p.gain ?? '').trim().toLowerCase();
  const gain = g === '' || g === 'auto' || !Number.isFinite(Number(g)) ? 'auto' : Number(g);
  const ppm = Number.isInteger(Number(p.ppm)) && p.ppm !== null && p.ppm !== '' ? Number(p.ppm) : SDR_DEFAULT.ppm;
  const fir = /^[0-9]$/.test(String(p.fir ?? '')) ? Number(p.fir) : null;
  const vol = p.vol !== null && p.vol !== undefined && Number.isFinite(Number(p.vol)) ? Number(p.vol) : SDR_DEFAULT.vol;
  return { gain, ppm, fir, vol, rx };
}

// A settings stepper press: gain's AUTO is the step below the lowest rung.
export function nudgeSetting(name, value, dir, gains = []) {
  if (name === 'rx') return value === 1 && dir > 0 ? 2 : value === 2 && dir < 0 ? 1 : undefined;
  if (name !== 'gain') return nudge(name, value, dir, gains);
  if (value === 'auto') return dir > 0 && gains.length ? gains[0] : undefined;
  if (dir < 0 && gains.length && Math.abs(value - gains[0]) < 1e-9) return 'auto';
  return nudge(name, value, dir, gains);
}

export function settingText(name, value, t) {
  if (name === 'gain') return value === 'auto' ? t('bench.sdr.auto') : t('bench.unit.db', { v: Number(value).toFixed(1) });
  if (name === 'ppm') return signed(value);
  if (name === 'fir') return firText(value, t);
  if (name === 'rx') return `RX${value}`;
  return Number(value).toFixed(2);
}

export const sameSettings = (a, b) => !!a && !!b && ['gain', 'ppm', 'fir', 'vol', 'rx'].every((k) => a[k] === b[k]);

// A typed frequency in MHz ("144.92", "144,920") as Hz, within what the radio
// tunes (the daemon's own clamp, tune.py), else null.
export function freqHz(text, pluto) {
  const mhz = Number(String(text || '').trim().replace(',', '.'));
  if (!Number.isFinite(mhz) || mhz <= 0) return null;
  const hz = Math.round(mhz * 1e6);
  const [lo, hi] = pluto ? [70e6, 6e9] : [24e6, 1766e6];
  return hz >= lo && hz <= hi ? hz : null;
}

// The SDRs detection sees, whether each is present and which services hold it, as one
// string: a change (one plugged in or out, freed or taken in STATION) makes BENCH read its list again.
export function sdrSig(devices) {
  const held = (r) => [...new Set(Object.values(r.assignments || {}).flat())].sort();     // as tuners.split: free or held
  return JSON.stringify((devices || []).filter((r) => r.kind === 'rtl-sdr' || r.kind === 'pluto')
    .map((r) => [r.id, r.present === true, held(r)]).sort());
}


// What an RTL-SDR was read as (identify: librtlsdr's tuner chip, its two USB words),
// shown as read and never judged (the maintainer, 2026-10-26: a "V4" that read R820T).
export function identityText(d, t) {
  if (!d || d.kind !== 'rtl-sdr') return '';
  const tuner = d.tuner ? t('bench.sdr.tuner', { tuner: d.tuner }) : '';
  const words = d.words ? t('bench.sdr.words', { maker: d.words[0] || '—', product: d.words[1] || '—' }) : '';
  return [tuner, words].filter(Boolean).join(' · ');
}

// What a TUNE run that just ended was playing (runner.py: a sweep leaves its best in
// view.tune), for LIVE SETTINGS to keep; null for anything else.
export function heard(view) {
  const tv = view && view.tool === 'tune' ? view.tune : null;
  if (!tv) return null;
  return { freq_hz: tv.freq_hz, gain: tv.gain, ppm: tv.ppm, vol: tv.vol, fir: tv.fir };
}
