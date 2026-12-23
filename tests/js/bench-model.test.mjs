/*
 * BENCH's pure decisions (plugins/bench/web/panel/model.js), tested as data.
 * The run's view is runner.py's: tune.step is 1-based (the step now running).
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  tagText, stepCells, progress, chart, deltaPath, nudge, bestSoFar, clock, sinceView,
  spectrumSvg, binAt, stepsHtml, axisValues, runBest, nowText, rowsHtml,
  sweepsHtml, recordsHtml, dongleRows, donglesHtml, recordValues, rank, firText, stepText, startSettings, TUNE_FALLBACK,
  grids, defaultPick, loadPick, togglePick, allPick, nonePick, pickCount, estimateMin, pickBody, pickCells, pickHtml,
  binText, endNote, sweepPlan, deltaSvg, sdrSettings, nudgeSetting, settingText, sameSettings, SDR_DEFAULT, freqHz, sdrSig, identityText, heard,
} from '../../src/oasis/plugins/bench/web/panel/model.js';

test('the tab tag names a live run and nothing else', () => {
  assert.equal(tagText({ tool: 'sweep', state: 'sweeping', elapsed_s: 12 }), 'SWEEP 0:12');
  assert.equal(tagText({ tool: 'tune', state: 'tuning', tune: { step: 34, of: 50 } }), 'TUNE 34/50');
  assert.equal(tagText({ tool: 'tune', state: 'listening', tune: {} }), 'TUNE');
  for (const state of ['idle', 'done', 'failed', 'stopped']) assert.equal(tagText({ tool: 'sweep', state }), '');
  assert.equal(tagText(null), '');
});

test('the tab tag takes the tool names in the station language', () => {
  const names = { sweep: 'BALEIAJ', tune: 'ACORD' };
  assert.equal(tagText({ tool: 'sweep', state: 'sweeping', elapsed_s: 75 }, names), 'BALEIAJ 1:15');
  assert.equal(tagText({ tool: 'tune', state: 'listening', tune: {} }, names), 'ACORD');
});

test('steps under the bar are not scored and the best is marked', () => {
  const plan = [['gain', 32.8], ['gain', 37.2], ['ppm', 0]];
  const cells = stepCells([['gain', 32.8, 2, 40], ['gain', 37.2, 5, 50]], plan, { gain: 37.2, ppm: null });
  assert.deepEqual(cells.map((c) => c.scored), [false, true, false]);
  assert.equal(cells[1].best, true);
  assert.equal(cells[2].now, true);
  assert.deepEqual(cells.map((c) => c.decodes), [2, 5, null]);
});

test('only a running sweep has a step now, and an unscored step is never the best', () => {
  const plan = [['gain', 32.8], ['ppm', 0]];
  const cells = stepCells([['gain', 32.8, 2, 40]], plan, { gain: 32.8, ppm: 0 }, false);
  assert.equal(cells.some((c) => c.now), false);
  assert.equal(cells.some((c) => c.best), false);
});

test('progress runs from 0 to 1', () => {
  assert.equal(progress({ tool: 'sweep', state: 'sweeping', elapsed_s: 10, sweep: { dwell_s: 20 } }), 0.5);
  assert.equal(progress({ tool: 'sweep', state: 'sweeping', elapsed_s: 25, sweep: { dwell_s: 20 } }), 1);
  assert.equal(progress({ tool: 'tune', state: 'tuning', tune: { step: 26, of: 50 } }), 0.5);
  assert.equal(progress({ tool: 'tune', state: 'tuning', tune: { step: 26, of: 50, seconds_left: 1500 } }), 0.5);
  assert.equal(progress({ tool: 'sweep', state: 'done' }), 0);                // a finished run resets the bar
  assert.equal(progress({ tool: null, state: 'idle' }), 0);
});

test('the run clock is minutes and seconds', () => {
  assert.equal(clock(0), '0:00');
  assert.equal(clock(125), '2:05');
  assert.equal(clock(null), '0:00');
});

test('the chart puts both traces on one scale with ticks on round numbers', () => {
  const a = { lo_hz: 144e6, step_hz: 1e6, bins: [-40, -38, -36] };
  const b = { lo_hz: 144e6, step_hz: 1e6, bins: [-41, -30, -36] };
  const c = chart(a, b, 100, 50, { l: 10, r: 10, t: 5, b: 5 });
  assert.equal(c.x(0), 10);
  assert.equal(c.x(2), 90);
  assert.equal(c.y(-45), 45);              // the floor of the scale, rounded down to 5
  assert.equal(c.y(-30), 5);
  assert.match(c.paths.a, /^M10\.0 /);
  assert.equal(c.paths.a.split('L').length, 3);
  assert.ok(c.paths.b);
  assert.deepEqual(c.yTicks.map((t) => t.v), [-45, -35]);
  assert.equal(c.xTicks[0].hz, 144e6);
  assert.equal(c.xTicks.at(-1).hz, 146e6);
});

test('the chart draws A alone when there is no B', () => {
  const c = chart({ lo_hz: 1e6, step_hz: 1e3, bins: [-50, -49] }, null, 100, 50, { l: 0, r: 0, t: 0, b: 0 });
  assert.equal(c.paths.b, '');
  assert.ok(c.paths.a.startsWith('M0.0 '));
});

test('the difference is B minus A, symmetric about zero, at least 5 dB tall', () => {
  const a = { bins: [-40, -40, -40] };
  const b = { bins: [-40, -32, -41] };
  const d = deltaPath(a, b, 100, 50, { l: 0, r: 0, t: 0, b: 0 });
  assert.equal(d.max, 10);
  assert.equal(d.y(0), 25);
  assert.equal(deltaPath(a, a, 100, 50, { l: 0, r: 0, t: 0, b: 0 }).max, 5);
});

test('a stepper walks the gain ladder and stops at either end', () => {
  const gains = [0.0, 0.9, 1.4];
  assert.equal(nudge('gain', 0.9, 1, gains), 1.4);
  assert.equal(nudge('gain', 1.4, 1, gains), undefined);
  assert.equal(nudge('gain', 0.0, -1, gains), undefined);
  assert.equal(nudge('ppm', -200, -1), undefined);
  assert.equal(nudge('ppm', 4, 1), 5);
  assert.equal(nudge('vol', 0.5, 1), 0.55);
  assert.equal(nudge('vol', 0.05, -1), undefined);
  assert.equal(nudge('fir', 9, 1), undefined);
  assert.equal(nudge('fir', 3, -1), 2);
});

test('FIR steps down from 0 to OFF (null) and up from OFF to 0; OFF is its bottom end', () => {
  assert.equal(nudge('fir', 0, -1), null);
  assert.equal(nudge('fir', null, 1), 0);
  assert.equal(nudge('fir', null, -1), undefined);
  assert.equal(nudge('fir', 0, 1), 1);
  assert.equal(firText(null, tt), 'bench.fir.off');
  assert.equal(firText(0, tt), '0');
  assert.equal(firText(undefined, tt), '—');
  assert.equal(stepText('fir', null, tt), 'bench.step.at_fir{"v":"bench.fir.off"}');
  assert.equal(stepText('fir', 9, tt), 'bench.step.at_fir{"v":"9"}');
});

test('the best so far ranks as the runner does: most decodes, level nearest 50 on a tie', () => {
  const results = [['gain', 32.8, 4, 30], ['gain', 37.2, 4, 52], ['gain', 40.2, 2, 50]];
  assert.deepEqual(bestSoFar(results, { gain: 32.8, ppm: 0, fir: 3, vol: 0.5 }), { gain: 37.2, ppm: 0, fir: 3, vol: 0.5, per_min: 4, level: 52 });
  assert.equal(bestSoFar([['gain', 32.8, 2, 50]], { gain: 32.8, ppm: 0, fir: 3 }), null);
  const both = [...results, ['ppm', -5, 3, 50], ['ppm', 5, 6, 48]];
  assert.deepEqual(bestSoFar(both, { gain: 37.2, ppm: 0, fir: 3, vol: 0.5 }), { gain: 37.2, ppm: 5, fir: 3, vol: 0.5, per_min: 6, level: 48 });
  const firs = [...both, ['fir', null, 8, 50], ['fir', 0, 4, 50], ['fir', 9, 2, 50]];
  assert.deepEqual(bestSoFar(firs, { gain: 37.2, ppm: 5, fir: 3, vol: 0.5 }), { gain: 37.2, ppm: 5, fir: null, vol: 0.5, per_min: 8, level: 50 });
  // VOL ranks last, its tie by direwolf's own level nearest 50 (the fifth value), never ours
  const vols = [...firs, ['vol', 0.5, 7, 25, 48], ['vol', 0.9, 7, 45, 88]];
  assert.deepEqual(bestSoFar(vols, { gain: 37.2, ppm: 5, fir: null, vol: 0.7 }), { gain: 37.2, ppm: 5, fir: null, vol: 0.5, per_min: 7, level: 25 });
  assert.equal('vol' in rank(firs), false);
});

test('rank names fir only once a FIR step scored, so OFF winning (null) differs from not scored (absent)', () => {
  const gp = [['gain', 37.2, 5, 50], ['ppm', 5, 6, 50]];
  assert.equal('fir' in rank(gp), false);
  assert.equal('fir' in rank([...gp, ['fir', null, 2, 50]]), false);
  const off = rank([...gp, ['fir', null, 7, 50], ['fir', 9, 5, 50]]);
  assert.ok('fir' in off && off.fir === null);
  assert.equal(rank([...gp, ['fir', null, 3, 50], ['fir', 9, 5, 50]]).fir, 9);
});

test('the FIR row has three cells: OFF, 0 and 9, marked as the other rows', () => {
  const plan = [['gain', 37.2], ['ppm', 5], ['fir', null], ['fir', 0], ['fir', 9]];
  const results = [['gain', 37.2, 5, 50], ['ppm', 5, 6, 50], ['fir', null, 7, 50], ['fir', 0, 2, 50]];
  const cells = stepCells(results, plan, rank(results)).filter((c) => c.stage === 'fir');
  assert.deepEqual(cells.map((c) => c.value), [null, 0, 9]);
  assert.deepEqual(cells.map((c) => [c.scored, c.best, c.now]), [[true, true, false], [false, false, false], [false, false, true]]);
  // the runner's best names a fir the stage never scored (the base): no cell is marked
  const none = stepCells(results.slice(0, 2), plan, { gain: 37.2, ppm: 5, fir: null }).filter((c) => c.stage === 'fir');
  assert.equal(none.some((c) => c.best), false);
  // an old best without fir marks no FIR cell
  assert.equal(stepCells(results, plan, { gain: 37.2, ppm: 5 }).some((c) => c.stage === 'fir' && c.best), false);
});

test('the sweep clock is now minus started_at, clamped to the dwell; nothing else moves', () => {
  const v = { tool: 'sweep', state: 'sweeping', started_at: 1000, elapsed_s: 0, sweep: { dwell_s: 20 } };
  assert.equal(sinceView(v, 1012500).elapsed_s, 12);
  assert.equal(sinceView(v, 1090000).elapsed_s, 20);       // a fast browser clock stops at the dwell
  assert.equal(sinceView(v, 990000).elapsed_s, 0);         // a slow one at zero
  assert.equal(v.elapsed_s, 0);
  const done = { tool: 'sweep', state: 'done', started_at: 1000, elapsed_s: 20 };
  assert.equal(sinceView(done, 1090000), done);
  assert.equal(sinceView(null, 1000), null);
});

test('the spectrum draws marks inside the band only, and a crosshair', () => {
  const g = { w: 100, h: 50, pad: { l: 0, r: 0, t: 0, b: 0 } };
  const a = { lo_hz: 144e6, step_hz: 1e6, bins: [-40, -38, -36] };
  const { c, svg } = spectrumSvg(a, null, [{ hz: 145e6, name: 'APRS' }, { hz: 160e6, name: 'FAR' }], g);
  assert.equal(c.n, 3);
  assert.match(svg, /APRS 145\.000/);
  assert.doesNotMatch(svg, /FAR/);
  assert.match(svg, /id="bench-cx"/);
  assert.equal(spectrumSvg(null, null, [], g).svg, '');
});

test('the pointer picks the nearest bin, clamped to the band', () => {
  const g = { w: 100, h: 50, pad: { l: 10, r: 10, t: 0, b: 0 } };
  assert.equal(binAt(0, 5, g), 0);
  assert.equal(binAt(0.5, 5, g), 2);
  assert.equal(binAt(1, 5, g), 4);
});

test('step cells show their decodes; the axis takes five values from the ends inward', () => {
  const html = stepsHtml([{ decodes: 4, scored: true, best: true, now: false }, { decodes: null, scored: false, best: false, now: true }]);
  assert.match(html, /bench-step best" style="background:color-mix\(in srgb, var\(--green\) 49%/);
  assert.match(html, /bench-step now">/);
  const cells = Array.from({ length: 21 }, (_, i) => ({ value: -50 + i * 5 }));
  assert.deepEqual(axisValues(cells), [-50, -25, 0, 25, 50]);
  assert.deepEqual(axisValues([{ value: 1 }]), [1]);
});

test('BEST SO FAR is the runner verdict when it ended, ranked here before, and unknown ppm mid-ppm-stage', () => {
  const plan = [['gain', 32.8], ['gain', 37.2], ['ppm', -5], ['ppm', 0]];
  const results = [['gain', 32.8, 2, 40], ['gain', 37.2, 5, 50]];
  const tuning = (step) => ({ tool: 'tune', state: 'tuning', tune: { mode: 'sweep', step, gain: 37.2, ppm: -5, fir: 3, vol: 0.5, results } });
  assert.deepEqual(runBest(tuning(3), plan), { gain: 37.2, ppm: null, fir: 3, vol: 0.5, per_min: 5, level: 50 });
  const ended = { tool: 'tune', state: 'done', tune: { mode: 'sweep', best: { gain: 1, ppm: 2, fir: null, per_min: 3, level: 4 } } };
  assert.deepEqual(runBest(ended, plan), { gain: 1, ppm: 2, fir: null, per_min: 3, level: 4 });
  assert.equal(runBest({ tool: 'tune', state: 'listening', tune: { mode: 'listen' } }, plan), null);
  assert.equal(runBest({ tool: 'sweep', state: 'sweeping' }, plan), null);
});

const tt = (key, vars = {}) => `${key}${Object.keys(vars).length ? JSON.stringify(vars) : ''}`;

test('NOW says what runs, in keys', () => {
  const plan = [['gain', 0.0], ['ppm', 5]];
  assert.equal(nowText(null, plan, tt).line, 'bench.now.idle');
  const sw = nowText({ tool: 'sweep', state: 'sweeping', serial: '41', elapsed_s: 12,
    sweep: { dwell_s: 20, lo_hz: 144e6, hi_hz: 148e6, gain: 32.8 } }, plan, tt);
  assert.equal(sw.line, 'bench.now.sweeping{"elapsed":"0:12","dwell":"0:20"}');
  assert.match(sw.sub, /"lo":"144.000","hi":"148.000","gain":"32.8"/);
  const tn = nowText({ tool: 'tune', state: 'tuning', serial: '41', tune: { step: 2, of: 2, seconds_left: 61, freq_hz: 144390000 } }, plan, tt);
  assert.match(tn.line, /"at":"bench.step.at_ppm\{\\"v\\":\\"\+5\\"\}"/);
  assert.match(tn.sub, /^bench.now.left\{"min":2\} · bench.now.tune_sub/);
  for (const state of ['done', 'stopped', 'failed']) {                       // a finished run: NOW is idle again
    assert.deepEqual(nowText({ tool: 'tune', state, error: { key: 'bench.tune.exited', vars: { rc: 1 } } }, plan, tt),
      { line: 'bench.now.idle', sub: '', bad: false });
  }
  // ...and why it ended goes to the status line, once: a failure or a stop with a reason, never a plain end.
  assert.equal(endNote({ state: 'failed', error: { key: 'bench.tune.exited', vars: { rc: 1 } } }, tt), 'bench.tune.exited{"rc":1}');
  assert.equal(endNote({ state: 'stopped', error: { key: 'bench.tune.idle', vars: { minutes: 5 } } }, tt), 'bench.tune.idle{"minutes":5}');
  assert.equal(endNote({ state: 'done', error: null }, tt), '');
  assert.equal(endNote({ state: 'stopped', error: null }, tt), '');
});

test('the readings table renders a keyed floor row and a plain mark row', () => {
  const cmp = { ok: true, rows: [
    { id: 'floor', name: { key: 'bench.sweep.noise_floor', vars: {} }, a: -40, b: -36, delta: 4,
      note: { key: 'bench.sweep.floor_more', vars: { db: '4.0' } } },
    { name: 'APRS', a: -30, b: -31, delta: -1, a_snr: 9.5, b_snr: null, note: { key: 'bench.sweep.channel_note', vars: { khz: '15' } } },
  ] };
  const html = rowsHtml(cmp, tt);
  assert.match(html, /<td>bench.sweep.noise_floor<\/td>/);
  assert.match(html, /<td class="up">bench.unit.db\{&quot;v&quot;:&quot;\+4.0&quot;\}/);
  assert.match(html, /<td>APRS<\/td>/);
  assert.match(html, /<td class="">bench.unit.db\{&quot;v&quot;:&quot;-1.0&quot;\}/);
  assert.equal((html.match(/<td>—<\/td>/g) || []).length, 2);         // over noise: neither row has both sides
  assert.equal(rowsHtml({ ok: false, reason: {} }, tt), '');
});

test('the saved lists: A/B picks pressed, one sweep relabelled in place, records and dongles in use', () => {
  const sweeps = [{ id: 's1', at: 1, serial: '41', label: 'roof', lo_hz: 144e6, hi_hz: 148e6, gain: 32.8 },
    { id: 's2', at: 2, serial: '41', label: '', lo_hz: 144e6, hi_hz: 148e6, gain: 32.8 }];
  const html = sweepsHtml(sweeps, { a: 's1', b: null }, 's2', tt, (s) => `t${s}`);
  assert.match(html, /data-pick="a" data-id="s1" aria-pressed="true"/);
  assert.match(html, /data-pick="b" data-id="s1" aria-pressed="false"/);
  assert.match(html, /<input type="text" class="bench-input bench-rename-in" data-id="s2"/);
  assert.match(html, /class="sbtn cancel bench-del-sweep" data-id="s1"/);
  const recs = recordsHtml([{ id: 'r1', serial: '41', label: 'attic', gain: 37.2, ppm: 5, freq_hz: 144390000, per_min: 6, at: 3 }], tt, (s) => `t${s}`);
  assert.match(recs, /bench-load" data-id="r1"/);
  assert.match(recs, /&quot;ppm&quot;:&quot;\+5&quot;/);
  const off = recordsHtml([{ id: 'r2', serial: '41', gain: 37.2, ppm: 5, fir: null, freq_hz: 144390000, per_min: 6 }], tt, (s) => s);
  assert.match(off, /&quot;fir&quot;:&quot;bench.fir.off&quot;/);
  assert.match(recordsHtml([{ id: 'r3', serial: '41', gain: 37.2, ppm: 5, fir: 9, freq_hz: 144390000, per_min: 6 }], tt, (s) => s),
    /&quot;fir&quot;:&quot;9&quot;/);
});

test('a record is what LISTEN runs at now, or what a TUNE sweep found', () => {
  const plan = [['gain', 32.8], ['gain', 37.2]];
  const listening = { tool: 'tune', state: 'listening', serial: '41',
    tune: { mode: 'listen', freq_hz: 144390000, gain: 40.2, ppm: 3, vol: 0.5, fir: 3, decoder: 'direwolf', per_min: 8, level: 52.6 } };
  assert.deepEqual(recordValues(listening, plan), { serial: '41', freq_hz: 144390000, vol: 0.5, fir: 3, decoder: 'direwolf',
    source: 'live', gain: 40.2, ppm: 3, per_min: 8, level: 53 });
  const quiet = { ...listening, tune: { ...listening.tune, level: null, per_min: 0 } };
  assert.equal(recordValues(quiet, plan).level, 0);
  const done = { tool: 'tune', state: 'done', serial: '41', tune: { mode: 'sweep', freq_hz: 144390000, gain: 37.2, ppm: 0,
    vol: 0.5, fir: 3, decoder: 'multimon', results: [], best: { gain: 37.2, ppm: 5, fir: 9, per_min: 6, level: 48 } } };
  assert.deepEqual(recordValues(done, plan), { serial: '41', freq_hz: 144390000, vol: 0.5, fir: 9, decoder: 'multimon',
    source: 'best', gain: 37.2, ppm: 5, per_min: 6, level: 48, steps: [], step_s: 60 });
  // every step goes with it, in decodes a minute over the run's own step length
  const run = { ...done, tune: { ...done.tune, step_s: 120, results: [['fir', null, 14, 33.6], ['fir', 7, 16, 34.2]] } };
  assert.deepEqual(recordValues(run, plan).steps, [{ stage: 'fir', value: null, per_min: 7, level: 34 },
                                                   { stage: 'fir', value: 7, per_min: 8, level: 34 }]);
  assert.equal(recordValues(run, plan).step_s, 120);
  assert.equal(recordValues({ tool: 'sweep', state: 'sweeping' }, plan), null);
});

test('settings found by hand outlive STOP: a stopped LISTEN still offers them', () => {
  const plan = [['gain', 32.8]];
  const tune = { mode: 'listen', freq_hz: 144390000, gain: 40.2, ppm: 3, vol: 0.5, fir: 3, decoder: 'direwolf', per_min: 8, level: 52 };
  for (const state of ['stopped', 'done', 'failed']) {
    const r = recordValues({ tool: 'tune', state, serial: '41', tune: { ...tune } }, plan);
    assert.deepEqual([r.source, r.gain, r.ppm, r.per_min, r.level], ['live', 40.2, 3, 8, 52], state);
  }
  assert.equal(recordValues({ tool: 'tune', state: 'idle', serial: null, tune: null }, plan), null);
});

test('a TUNE sweep stopped or failed in the ppm stage has no ppm, so nothing to save or apply', () => {
  const plan = [['gain', 32.8], ['gain', 37.2], ['ppm', -5], ['ppm', 0]];
  const results = [['gain', 32.8, 2, 40], ['gain', 37.2, 5, 50], ['ppm', -5, 1, 50]];
  for (const state of ['tuning', 'stopped', 'failed']) {
    const v = { tool: 'tune', state, serial: '41', tune: { mode: 'sweep', step: 4, gain: 37.2, ppm: 0, results, best: null,
      freq_hz: 144390000, vol: 0.5, fir: 3, decoder: 'direwolf' } };
    assert.equal(runBest(v, plan).ppm, null, state);
    const r = recordValues(v, plan);
    assert.ok(r.gain === 37.2 && r.ppm === null, state);       // the panel disables APPLY and SAVE on a null
  }
  const inGain = { tool: 'tune', state: 'stopped', tune: { mode: 'sweep', step: 2, gain: 37.2, ppm: 4, results: results.slice(0, 1) } };
  assert.equal(runBest(inGain, plan), null);                    // nothing scored yet
});

test('in the FIR stage the fir is unknown until a FIR step scores; then OFF can be the answer', () => {
  const plan = [['gain', 37.2], ['ppm', 5], ['fir', null], ['fir', 0], ['fir', 9]];
  const base = [['gain', 37.2, 5, 50], ['ppm', 5, 6, 50]];
  const v = (step, results, state = 'tuning') => ({ tool: 'tune', state, serial: '41', tune: { mode: 'sweep', step, gain: 37.2,
    ppm: 5, fir: 0, results, best: null, freq_hz: 144390000, vol: 0.5, decoder: 'direwolf' } });
  assert.equal(runBest(v(2, base.slice(0, 1)), plan).fir, 0);                  // the ppm stage: the base fir
  for (const state of ['tuning', 'stopped', 'failed']) {
    const r = recordValues(v(4, [...base, ['fir', null, 2, 50]], state), plan);
    assert.ok(r.fir === undefined && r.ppm === 5, state);       // the panel disables SAVE on undefined
  }
  const off = recordValues(v(5, [...base, ['fir', null, 9, 50], ['fir', 0, 4, 50]], 'stopped'), plan);
  assert.deepEqual([off.fir, off.per_min, off.gain, off.ppm], [null, 9, 37.2, 5]);
});

test('TUNE starts from the dongle\'s gain on a rung and its ppm; vol and FIR as last used', () => {
  const gains = [20.7, 32.8, 37.2, 49.6];
  assert.deepEqual(startSettings({ gain: '36.0', ppm: '-3' }, { vol: 1.25, fir: null }, gains),
    { gain: 37.2, ppm: -3, vol: 1.25, fir: null });
  // A dongle on automatic gain starts LIVE SETTINGS on AUTO (the maintainer, 2026-10-26: LISTEN has AUTO now).
  assert.deepEqual(startSettings({ gain: 'auto', ppm: 2 }, {}, gains), { gain: 'auto', ppm: 2, vol: 0.5, fir: 3 });
  assert.equal(startSettings({ gain: 'AUTO' }, null, gains).gain, 'auto');
  assert.deepEqual(startSettings(null, null, gains), { ...TUNE_FALLBACK, gain: 'auto' });
  assert.deepEqual(startSettings({ gain: '', ppm: '' }, { vol: 99, fir: 12 }, gains),
    { ...TUNE_FALLBACK, gain: 'auto' });                         // out of range falls back
  assert.equal(startSettings({ gain: 40 }, {}, []).gain, 40);    // no rungs: the number itself
  assert.equal(startSettings({ ppm: 500 }, {}, gains).ppm, 0);
  // The SDR's own FIR and volume (what FEED runs with) win over the browser's last.
  assert.deepEqual(startSettings({ gain: '32.8', ppm: 0, fir: 'off', vol: 1.0 }, { vol: 0.5, fir: 3 }, gains),
    { gain: 32.8, ppm: 0, vol: 1.0, fir: null });
  assert.equal(startSettings({ gain: '32.8', fir: '9', vol: 0.75 }, {}, gains).fir, 9);
});

// ── the TUNE sweep picker ──

const G = { gain: [0.0, 20.7, 37.2], ppm: [-5, 0, 5], fir: [null, 0, 1, 9], vol: [0.3, 0.5, 0.7] };
const PLAN = [['gain', 0.0], ['gain', 20.7], ['gain', 37.2], ['ppm', -5], ['ppm', 0], ['ppm', 5], ['fir', null], ['fir', 0], ['fir', 9],
  ['vol', 0.5], ['vol', 0.7]];

test('the default pick is the server plan, at its step', () => {
  assert.deepEqual(defaultPick(PLAN, 60), { gain: [0.0, 20.7, 37.2], ppm: [-5, 0, 5], fir: [null, 0, 9], vol: [0.5, 0.7], step_s: 60 });
  assert.deepEqual(grids({ tune_gains: G.gain, tune_ppms: G.ppm, tune_firs: G.fir, tune_vols: G.vol, plan: PLAN }), G);
  assert.deepEqual(grids({ plan: PLAN }).fir, [null, 0, 9]);           // an older server: its plan's values
});

test('a stored pick is checked against the grids', () => {
  const def = defaultPick(PLAN, 60);
  assert.deepEqual(loadPick(null, G, def), def);
  assert.deepEqual(loadPick({ gain: [37.2, 99, 0.0], ppm: [], fir: 'x', step_s: 45 }, G, def),
    { gain: [0.0, 37.2], ppm: [], fir: [null, 0, 9], vol: [0.5, 0.7], step_s: 60 });
  assert.equal(loadPick({ step_s: 120 }, G, def).step_s, 120);
});

test('toggle, ALL and NONE keep the grid order', () => {
  let p = defaultPick(PLAN, 60);
  p = togglePick(p, 'gain', 20.7, G.gain);
  assert.deepEqual(p.gain, [0.0, 37.2]);
  p = togglePick(p, 'gain', 20.7, G.gain);
  assert.deepEqual(p.gain, [0.0, 20.7, 37.2]);
  p = togglePick(p, 'fir', null, G.fir);
  assert.deepEqual(p.fir, [0, 9]);
  p = togglePick(p, 'fir', 1, G.fir);
  assert.deepEqual(p.fir, [0, 1, 9]);
  assert.deepEqual(allPick(p, 'fir', G.fir).fir, [null, 0, 1, 9]);
  assert.deepEqual(nonePick(p, 'ppm').ppm, []);
  assert.deepEqual(pickCells(p, 'fir', G.fir).map((c) => c.on), [false, true, true, true]);
});

test('the estimate is (n_gain + n_ppm + n_fir + n_vol) x step, in minutes', () => {
  const p = defaultPick(PLAN, 60);
  assert.equal(pickCount(p), 11);
  assert.equal(estimateMin(p), 11);
  assert.equal(estimateMin({ ...p, step_s: 30 }), 6);                  // 5.5 rounds up: a worst case
  assert.equal(estimateMin({ ...p, step_s: 120 }), 22);
  assert.equal(estimateMin({ gain: [], ppm: [], fir: [], vol: [], step_s: 60 }), 0);
  assert.equal(estimateMin({ gain: Array(29).fill(1), ppm: Array(21).fill(1), fir: [null, 0, 9], vol: Array(8).fill(1), step_s: 60 }), 61);
  assert.deepEqual(pickBody(nonePick(p, 'ppm')), { gains: [0.0, 20.7, 37.2], ppms: [], firs: [null, 0, 9], vols: [0.5, 0.7], step_s: 60 });
});

test('a picker cell is a toggle labelled with its value', () => {
  const h = pickHtml(pickCells(defaultPick(PLAN), 'fir', G.fir), (stage, v) => (v === null ? 'OFF' : String(v)));
  assert.match(h, /data-stage="fir" data-i="0" aria-pressed="true">OFF</);
  assert.match(h, /data-i="2" aria-pressed="false">1</);
});

test('a run at its own step: progress and per_min use it', () => {
  assert.equal(progress({ tool: 'tune', state: 'tuning', tune: { step: 1, of: 4, seconds_left: 60, step_s: 30 } }), 0.5);
  assert.equal(bestSoFar([['gain', 37.2, 4, 50]], { gain: 37.2, ppm: 0, fir: 3 }, 30).per_min, 8);
  const v = { tool: 'tune', state: 'tuning', tune: { mode: 'sweep', step: 2, gain: 37.2, ppm: 0, fir: 3, vol: 0.5, step_s: 120,
    plan: [['gain', 37.2], ['ppm', 5]], results: [['gain', 37.2, 6, 50]] } };
  assert.deepEqual(runBest(v, PLAN), { gain: 37.2, ppm: null, fir: 3, vol: 0.5, per_min: 3, level: 50 });   // the run's own plan
});

// ── DONGLE rows, as STATION draws them ──

test('the dongle rows: free selectable, busy with its services, the Pluto among them, last', () => {
  const k = (key) => key;
  const tn = { free: [{ serial: 'pluto', kind: 'pluto', label: null }, { serial: '00000041', label: null }, { serial: '00000001', label: 'attic' }],
    held: [{ serial: '00000031', services: ['nwr', 'feed'] }] };
  const rows = dongleRows(tn, '00000041', k);
  assert.deepEqual(rows.map((r) => [r.state, r.serial, r.name, r.id, r.feed, r.selectable, r.selected]), [
    ['free', '00000001', 'attic', '00000001', 'bench.dongle.free', true, false],
    ['busy', '00000031', 'hardware.rtl-sdr', '00000031', 'bench.svc.nwr, bench.svc.feed', true, false],
    ['free', '00000041', 'hardware.rtl-sdr', '00000041', 'bench.dongle.free', true, true],
    ['free', 'pluto', 'hardware.pluto', '', 'bench.dongle.free', true, false],        // no serial to show
  ]);
  assert.deepEqual(dongleRows(null, null, k), []);
  assert.equal(rows[1].tip, 'bench.row.busy_tip');                   // how to free it: a tooltip, not a line
  assert.equal(rows[0].tip, '');
  assert.equal(dongleRows({ held: [{ serial: '9', services: ['aprs'] }] }, '9', k)[0].selected, true);   // busy is chosen for its settings
  assert.equal(dongleRows({ held: [{ serial: '9', services: ['newsvc'] }] }, null, k)[0].feed, 'hardware.service.newsvc');   // no short name: the long one
});

test('every row is a button, locked while a run holds the choice; the Pluto shows no id', () => {
  const k = (key) => key;
  const rows = dongleRows({ free: [{ serial: '1' }, { serial: 'pluto', kind: 'pluto' }], held: [{ serial: '2', services: ['aprs'] }] }, '1', k);
  const h = donglesHtml(rows);
  assert.match(h, /<button type="button" class="bench-row free sel" data-serial="1" aria-pressed="true">/);
  assert.match(h, /<button type="button" class="bench-row busy" data-serial="2" aria-pressed="false" title="bench.row.busy_tip"><i class="bench-dot"><\/i><b class="bench-row-name">hardware.rtl-sdr<\/b><span class="bench-row-id">2<\/span><span class="bench-row-feed">bench.svc.aprs<\/span><\/button>/);
  assert.match(h, /data-serial="pluto" aria-pressed="false"><i class="bench-dot"><\/i><b class="bench-row-name">hardware.pluto<\/b><span class="bench-row-feed">/);
  assert.match(donglesHtml(rows, true), /aria-pressed="true" disabled>/);
});

test('the Pluto sweeps 70 MHz to 6 GHz in narrower hops, and ranks its own gains with no FIR', () => {
  assert.equal(sweepPlan(144e6, 148e6, 5000, 20, 'pluto').hops, 5);
  assert.equal(sweepPlan(144e6, 148e6, 5000, 20).hops, 2);
  assert.equal(sweepPlan(2.40e9, 2.45e9, 20000, 20, 'pluto').ok, true);
  assert.equal(sweepPlan(2.40e9, 2.45e9, 20000, 20).reason, 'out_of_range');
  assert.equal(sweepPlan(50e6, 60e6, 5000, 20, 'pluto').reason, 'out_of_range');
  const info = { tune_gains: [0.0, 49.6], tune_ppms: [-5, 0, 5], tune_firs: [null, 0], pluto: { tune_gains: [0, 5, 10] } };
  assert.deepEqual(grids(info, 'pluto'), { gain: [0, 5, 10], ppm: [-5, 0, 5], fir: [], vol: [] });
  assert.deepEqual(grids(info).gain, [0.0, 49.6]);
});

test('a calibration ticks like a sweep and names its radio', () => {
  const v = { tool: 'cal', state: 'calibrating', serial: 'pluto', started_at: 1000, cal: { seconds: 20, freq_hz: 162_550_000 } };
  assert.equal(sinceView(v, 1_010_000).elapsed_s, 10);
  assert.equal(progress({ ...v, elapsed_s: 10 }), 0.5);
  assert.equal(tagText({ ...v, elapsed_s: 8 }, { sweep: 'S', tune: 'T', cal: 'C' }), 'C 0:08');
  const now = nowText({ ...v, elapsed_s: 8 }, [], (k, vars) => `${k}${vars ? JSON.stringify(vars) : ''}`);
  assert.equal(now.line, 'bench.now.calibrating{"elapsed":"0:08","seconds":"0:20"}');
  assert.equal(now.sub, 'bench.now.cal_sub{"name":"hardware.pluto","mhz":"162.5500"}');
});


// ── the bin, on any band ──

test('a bin reads with its fraction only when it has one', () => {
  assert.equal(binText(5000), '5000');
  assert.equal(binText(3906.25), '3906.25');
});

test('the sweep plan: points, hops and seconds per hop, or the reason it cannot run', () => {
  assert.deepEqual(sweepPlan(144e6, 148e6, 5000, 20), { ok: true, points: 800, hops: 2, per_s: 10 });
  assert.deepEqual(sweepPlan(25e6, 250e6, 100000, 20), { ok: true, points: 2250, hops: 81, per_s: 20 / 81 });
  assert.equal(sweepPlan(144e6, 148e6, 500, 20).reason, 'too_many_bins');     // 8000 points
  assert.equal(sweepPlan(144e6, 148e6, 50, 20).reason, 'bin_too_fine');
  assert.equal(sweepPlan(144e6, 144.01e6, 5000, 20).reason, 'too_narrow');
  assert.equal(sweepPlan(148e6, 144e6, 5000, 20).ok, false);
});

test('a saved sweep says the bin rtl_power used, and the one asked when it differs', () => {
  const k = (key, v) => (v ? `${key}:${Object.values(v).join('/')}` : key);
  const base = { id: '1', at: 0, serial: '01', label: 'x', lo_hz: 144e6, hi_hz: 148e6, gain: 32.8 };
  assert.match(sweepsHtml([{ ...base, step_hz: 3906.25, req_step_hz: 5000 }], {}, null, k, () => ''),
    /bench\.bin\.asked:3906\.25\/5000/);
  assert.match(sweepsHtml([{ ...base, step_hz: 5000, req_step_hz: 5000 }], {}, null, k, () => ''), /bench\.bin\.got:5000</);
});


// ── the chart, as old oasis drew it ──

test('the spectrum: traces stretch, text does not; end ticks inward; a baseline; peaks marked', () => {
  const g = { w: 100, h: 50, pad: { l: 0, r: 0, t: 0, b: 0 } };
  const a = { lo_hz: 144e6, step_hz: 1e6, bins: [-40, -10, -36], peaks: [{ hz: 145e6, db: -10 }] };
  const { svg } = spectrumSvg(a, null, [], g);
  const inner = svg.slice(0, svg.indexOf('</svg>'));
  assert.match(inner, /preserveAspectRatio="none"/);
  assert.doesNotMatch(inner, /<text/);                                  // no label inside the stretched plot
  assert.match(svg, /text-anchor="start"[^>]*>144\.000</);
  assert.match(svg, /text-anchor="end"[^>]*>146\.000</);
  assert.match(svg, /class="bench-axis"/);
  assert.match(svg, /class="bench-peak a"[^>]*>▾</);
  assert.match(svg, /145\.000<\/text>/);
});

test('the difference chart marks where B rose and fell', () => {
  const g = { w: 100, h: 40, pad: { l: 0, r: 0, t: 0, b: 0 } };
  const a = { lo_hz: 144e6, step_hz: 1e6, bins: [-40, -40, -40] };
  const b = { lo_hz: 144e6, step_hz: 1e6, bins: [-30, -40, -46] };
  const svg = deltaSvg(a, b, g, { risers: [{ hz: 144e6, delta: 10 }], falls: [{ hz: 146e6, delta: -6 }] });
  assert.match(svg, /class="bench-rise"[^>]*>▲</);
  assert.match(svg, /class="bench-fall"[^>]*>▼</);
  assert.match(svg, />\+10\.0</);
  assert.match(svg, />−6\.0</);
});

test('the readings table lists the rises and falls, with each side over its own floor', () => {
  const k = (key, v) => (v ? `${key}:${Object.values(v).join('/')}` : key);
  const cmp = { ok: true, rows: [{ name: 'APRS', a: -50, b: -45, delta: 5, a_snr: 10, b_snr: 14 }],
    risers: [{ hz: 144e6, a: -40, b: -28, delta: 12, a_snr: 2, b_snr: 14 }],
    falls: [{ hz: 146.5e6, a: -30, b: -40, delta: -10, a_snr: 15, b_snr: 5 }] };
  const h = rowsHtml(cmp, k);
  assert.match(h, /bench\.change\.rose:144\.0000/);
  assert.match(h, /bench\.change\.fell:146\.5000/);
  // Each side in its trace's colour, so "10.0 → 14.0" says which is A and which B.
  assert.match(h, /<span class="bench-v-a">10\.0<\/span> → <span class="bench-v-b">14\.0<\/span>/);
  assert.match(h, /<span class="bench-v-a">15\.0<\/span> → <span class="bench-v-b">5\.0<\/span>/);
  assert.doesNotMatch(h, /better|worse/);
});

test('mark labels that would collide drop to a second row, and peaks stay below them', () => {
  const g = { w: 1000, h: 320, pad: { l: 46, r: 10, t: 12, b: 22 } };
  const a = { lo_hz: 144e6, step_hz: 5000, bins: new Array(801).fill(-40), peaks: [{ hz: 144.1e6, db: 0 }] };
  const marks = [{ hz: 144.2e6, name: 'SSB call' }, { hz: 144.39e6, name: 'APRS' }, { hz: 145.825e6, name: 'ISS' }];
  const { svg } = spectrumSvg(a, null, marks, g);
  const y = (name) => Number(svg.match(new RegExp(`y="([\\d.]+)">${name} `))[1]);
  assert.equal(y('SSB call'), y('ISS'));                          // far apart: the first row
  assert.ok(y('APRS') > y('SSB call'));                           // 190 kHz from SSB call: the next row
  const peakY = Number(svg.match(/class="bench-peak-hz a"[^>]*y="([\d.]+)"/)[1]);
  assert.ok(peakY > y('APRS'), `peak label at ${peakY} is under the marks`);
});


// ── SDR SETTINGS: what the services run with, set only here ──

test('the stored settings read as the services run them; never set is the default', () => {
  assert.deepEqual(sdrSettings({ gain: '32.8', ppm: -3, fir: '9', vol: 0.5 }), { gain: 32.8, ppm: -3, fir: 9, vol: 0.5, rx: 1 });
  assert.deepEqual(sdrSettings({ gain: 'auto', ppm: 0, fir: 'off', vol: 1 }), { gain: 'auto', ppm: 0, fir: null, vol: 1, rx: 1 });
  assert.deepEqual(sdrSettings({ gain: 'AUTO', ppm: 2, fir: null, vol: null }), { gain: 'auto', ppm: 2, fir: null, vol: 1, rx: 1 });
  assert.equal(sdrSettings({ gain: '40', ppm: 0, rx: '2' }).rx, 2);                    // the Pluto's port
  assert.deepEqual(sdrSettings(null), SDR_DEFAULT);
});

test('gain steps down to AUTO below its lowest rung and back up', () => {
  const g = [0.0, 0.9, 1.4];
  assert.equal(nudgeSetting('gain', 0.0, -1, g), 'auto');
  assert.equal(nudgeSetting('gain', 'auto', 1, g), 0.0);
  assert.equal(nudgeSetting('gain', 'auto', -1, g), undefined);
  assert.equal(nudgeSetting('gain', 0.9, 1, g), 1.4);
  assert.equal(nudgeSetting('gain', 1.4, 1, g), undefined);
  assert.equal(nudgeSetting('fir', 0, -1, g), null);
  assert.equal(nudgeSetting('vol', 1, 1, g), 1.05);
  assert.equal(nudgeSetting('rx', 1, 1, g), 2);                                       // RX1, RX2: two steps
  assert.equal(nudgeSetting('rx', 2, 1, g), undefined);
  assert.equal(nudgeSetting('rx', 2, -1, g), 1);
});

test('a setting reads in words, and two settings compare field by field', () => {
  const k = (key, v) => (v ? `${key}:${v.v}` : key);
  assert.equal(settingText('gain', 'auto', k), 'bench.sdr.auto');
  assert.equal(settingText('gain', 32.8, k), 'bench.unit.db:32.8');
  assert.equal(settingText('ppm', 3, k), '+3');
  assert.equal(settingText('fir', null, k), 'bench.fir.off');
  assert.equal(settingText('vol', 0.5, k), '0.50');
  assert.ok(sameSettings({ gain: 'auto', ppm: 0, fir: null, vol: 1, rx: 1 }, { ...SDR_DEFAULT }));
  assert.ok(!sameSettings({ gain: 'auto', ppm: 0, fir: null, vol: 1 }, { ...SDR_DEFAULT, ppm: 1 }));
  assert.ok(!sameSettings(null, SDR_DEFAULT));
});

test('a typed frequency is MHz within what the radio tunes', () => {
  assert.equal(freqHz('144.920', true), 144920000);
  assert.equal(freqHz(' 144,92 ', false), 144920000);
  assert.equal(freqHz('50', true), null);              // under the Pluto's 70 MHz
  assert.equal(freqHz('2400', false), null);           // over an RTL-SDR's 1766 MHz
  assert.equal(freqHz('2400', true), 2400000000);
  assert.equal(freqHz('abc', true), null);
  assert.equal(freqHz('', true), null);
});

test('a plugged or unplugged SDR changes the signature, nothing else does', () => {
  const a = [{ id: 'rtl-1', kind: 'rtl-sdr', present: true }, { id: 'pluto', kind: 'pluto', present: false }, { id: 'gps', kind: 'gps-usb', present: true }];
  assert.equal(sdrSig(a), sdrSig([...a].reverse()));
  assert.notEqual(sdrSig(a), sdrSig([a[0], { ...a[1], present: true }, a[2]]));
  assert.equal(sdrSig(a), sdrSig([a[0], a[1], { ...a[2], present: false }]));       // a GPS is not BENCH's
});

test('an SDR freed or taken in STATION changes the signature too; its live readings do not', () => {
  const held = [{ id: 'rtl-1', kind: 'rtl-sdr', present: true, assignments: { rf: ['aprs_feed'] }, live: { a: 1 } }];
  const freed = [{ ...held[0], assignments: {} }];
  assert.notEqual(sdrSig(held), sdrSig(freed));
  assert.equal(sdrSig(freed), sdrSig([{ ...freed[0], assignments: { rf: [] } }]));     // no service is free
  assert.equal(sdrSig(held), sdrSig([{ ...held[0], live: { a: 2 } }]));
  assert.equal(sdrSig(held), sdrSig([{ ...held[0], assignments: { rf: ['aprs_feed'] }, label: 'x' }]));
});


test('an RTL-SDR says what it was read as, nothing interpreted', () => {
  const tk = (key, vars = {}) => `${key}${Object.keys(vars).length ? JSON.stringify(vars) : ''}`;
  assert.equal(identityText({ kind: 'rtl-sdr', tuner: 'Rafael Micro R820T', words: ['Realtek', 'RTL2838UHIDIR'] }, tk),
    'bench.sdr.tuner{"tuner":"Rafael Micro R820T"} · bench.sdr.words{"maker":"Realtek","product":"RTL2838UHIDIR"}');
  // Never read: only its words, no "not read" line (the maintainer: it says nothing).
  assert.equal(identityText({ kind: 'rtl-sdr', tuner: null, words: ['RTLSDRBlog', 'Blog V4'] }, tk),
    'bench.sdr.words{"maker":"RTLSDRBlog","product":"Blog V4"}');
  assert.equal(identityText({ kind: 'rtl-sdr', tuner: null, words: null }, tk), '');
  assert.equal(identityText({ kind: 'pluto' }, tk), '');                // the Pluto: nothing of the kind to read
});

test("when a run ends, LIVE SETTINGS keep what was heard: a sweep's best, or the last values of a LISTEN", () => {
  const listen = { state: 'stopped', tool: 'tune', tune: { mode: 'listen', freq_hz: 144_390_000, gain: 'auto', ppm: 2, vol: 0.7, fir: 0 } };
  assert.deepEqual(heard(listen), { freq_hz: 144_390_000, gain: 'auto', ppm: 2, vol: 0.7, fir: 0 });
  assert.equal(heard({ state: 'done', tool: 'sweep', sweep: {} }), null);          // an antenna sweep sets no radio
  assert.equal(heard(null), null);
});
