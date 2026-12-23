// CALIBRATE: the reference (a preset, or a frequency typed with its width), how long to
// listen, MEASURE and STOP in the set-up column; the reading, its spectrum round the
// reference and APPLY in the main one. The SDR listens with no correction and
// runner._run_cal says how far off it heard the reference.

import { t } from '/js/texts.js';
import { applyBody, calRows, CUSTOM, reference, refChoices, storedGain } from './cal-model.js';
import { esc, isLive, mhz, radioName, settingText, signed, spectrumSvg } from './model.js';

const KEY = 'oasis.bench.cal';                      // this browser's reference and duration
const SPEC = { w: 1000, h: 220, pad: { l: 46, r: 10, t: 12, b: 22 } };

function readKept() {
  try { return JSON.parse(window.localStorage.getItem(KEY) || 'null') || {}; } catch (e) { return {}; }
}

/** ctx: {q, st, send, act, say, loadInfo, chosen(), select, seg, html}. */
export function createCal(ctx) {
  const { q, st } = ctx;
  const kept = readKept();
  const set = { choice: kept.choice || null, mhz: kept.mhz || '', khz: kept.khz || '12', seconds: kept.seconds || 10 };

  const keep = () => { try { window.localStorage.setItem(KEY, JSON.stringify(set)); } catch (e) { /* not fatal */ } };
  const info = () => (st.info || {}).cal || { seconds: [10, 20, 30], references: [] };
  const calView = () => (st.view && st.view.tool === 'cal' ? st.view.cal || null : null);

  function render() {
    const refs = info().references || [];
    if (set.choice === null || (set.choice !== CUSTOM && !refs.some((r) => String(r.hz) === set.choice))) {
      set.choice = refs.length ? String(refs[0].hz) : CUSTOM;
    }
    const live = isLive(st.view);
    ctx.select(q('cal-ref'), refChoices(refs, t), set.choice, live);
    q('cal-custom').hidden = set.choice !== CUSTOM;
    if (document.activeElement !== q('cal-mhz')) q('cal-mhz').value = set.mhz;
    if (document.activeElement !== q('cal-khz')) q('cal-khz').value = set.khz;
    ctx.seg(q('cal-secs'), info().seconds.map((n) => ({ label: t('bench.dwell.s', { n }), value: n })),
      (it) => it.value === set.seconds, (it) => { set.seconds = it.value; keep(); render(); }, live);
    const d = ctx.chosen();
    q('cal-gain').textContent = d ? t('bench.cal.gain', { gain: settingText('gain', storedGain(d.params), t) }) : '';
    const ref = reference(set.choice, refs, set);
    const free = !!d && (((st.info || {}).tuners || {}).free || []).some((x) => x.serial === d.serial);
    const running = live;
    q('cal-start').hidden = running;
    q('cal-start').disabled = !ref || !free;
    q('cal-stop').hidden = !running;
    renderResult();
  }

  function renderResult() {
    const c = calView();
    const rows = calRows(c, t);
    ctx.html(q('cal-rows'), rows.map(([k, v]) => `<div><small>${esc(t(k))}</small><b>${esc(v)}</b></div>`).join(''));
    q('cal-rows').hidden = !rows.length;
    q('cal-what').textContent = c ? t('bench.cal.what', { name: c.name || mhz(c.freq_hz, 4), mhz: mhz(c.freq_hz, 4),
      khz: (c.bw_hz / 1000).toFixed(1), radio: radioName(st.view.serial, t) }) : '';
    const sp = c && c.spectrum;
    ctx.html(q('cal-spec'), sp ? spectrumSvg(null, sp, [{ hz: c.freq_hz, name: c.name || t('bench.cal.ref') }], SPEC).svg : '');
    q('cal-spec-wrap').hidden = !sp;
    const d = c && (((st.info || {}).tuners || {}).free || []).concat(((st.info || {}).tuners || {}).held || [])
      .find((x) => x.serial === st.view.serial);
    const ready = !!c && typeof c.suggested_ppm === 'number' && !!d;
    q('cal-apply').hidden = !ready;
    if (ready) {
      const same = c.suggested_ppm === c.current_ppm;
      q('cal-apply').textContent = t('bench.cal.apply', { ppm: signed(c.suggested_ppm), name: radioName(d.serial, t) });
      q('cal-apply').disabled = same || isLive(st.view);
      q('cal-note').textContent = same ? t('bench.cal.same') : t('bench.cal.apply_hint');
    } else q('cal-note').textContent = c && typeof c.offset_hz === 'number' ? '' : t('bench.cal.none');
  }

  function start() {
    const ref = reference(set.choice, info().references || [], set);
    const d = ctx.chosen();
    if (!ref || !d) return;
    ctx.act('/api/bench/start', { tool: 'cal', serial: d.serial, freq_hz: ref.hz, bw_hz: ref.bw_hz,
      seconds: set.seconds, gain: storedGain(d.params), name: ref.name });
  }

  async function apply() {
    const c = calView();
    const d = ((st.info || {}).tuners || {});
    const sdr = [...(d.free || []), ...(d.held || [])].find((x) => x.serial === (st.view || {}).serial);
    if (!c || !sdr) return;
    try {
      await ctx.send('/api/bench/apply', applyBody(sdr.serial, sdr.params, c.suggested_ppm));
      ctx.say(t('bench.cal.applied', { name: radioName(sdr.serial, t), ppm: signed(c.suggested_ppm) }));
      // The stored correction is this one now: the reading says so too.
      c.current_ppm = c.suggested_ppm;
      ctx.loadInfo();
    } catch (e) { ctx.say(e.message); }
  }

  function wire() {
    q('cal-ref').addEventListener('change', (ev) => { set.choice = ev.target.value; keep(); render(); });
    for (const k of ['mhz', 'khz']) {
      q(`cal-${k}`).addEventListener('input', (ev) => { set[k] = ev.target.value.trim(); keep(); render(); });
    }
    q('cal-start').addEventListener('click', start);
    q('cal-stop').addEventListener('click', () => ctx.act('/api/bench/stop', {}));
    q('cal-apply').addEventListener('click', apply);
  }

  return { render, wire };
}
