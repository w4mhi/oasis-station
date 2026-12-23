// TUNE's reading: the bar (the SNR, our level, what direwolf decoded and failed, this
// screen's audio), each why as a filter, the packets and direwolf's lines. The run's
// numbers come from bench.run; what this screen hears is its own (station-audio.js).

import { audioUrl, levelLamps, lampsHtml, logHtml, nudgeVol, packetRows, perMin, sinceText, snrLamps, volCells, whyItems }
  from './packets-model.js';

const OWNER = 'bench';
const VOL_KEY = 'oasis.bench.volume';
const BAND = { low: 'bench.level.low', good: 'bench.level.good', high: 'bench.level.high' };

async function player() {
  if (!window.OasisStationAudio) {
    await new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = '/plugins/radio/station-audio.js';
      s.onload = resolve;
      s.onerror = () => reject(new Error('station-audio.js'));
      document.head.append(s);
    });
  }
  return window.OasisStationAudio;
}

export function createPackets({ q, act, t, hms, html, seg }) {
  const st = { tv: null, running: false, sweep: false, filter: 'all', sel: null, hearing: false,
    vol: (() => { try { const v = Number(window.localStorage.getItem(VOL_KEY)); return Number.isFinite(v) && v > 0 ? v : 70; } catch (_) { return 70; } })() };

  function hear(on) {
    st.hearing = on;
    player().then((p) => {
      if (!on) { if (p.owner() === OWNER) p.stop(); return; }
      p.setVolume(st.vol);
      p.play(audioUrl(window.location), OWNER, {
        // The stream ends with the run (or rtl_fm's restart): dial again while it runs.
        onEnd: () => { const was = st.hearing; st.hearing = false; if (was && st.running) hear(true); else paint(); } })
        .catch(() => { st.hearing = false; paint(); });
    }).catch(() => { st.hearing = false; paint(); });
    paint();
  }

  document.addEventListener('oasis:audio-owner', () => {
    const p = window.OasisStationAudio;
    if (st.hearing && p && p.owner() !== OWNER) { st.hearing = false; paint(); }
  });
  q('hear').addEventListener('click', () => hear(!st.hearing));
  const vol = (dir) => {
    st.vol = nudgeVol(st.vol, dir);
    try { window.localStorage.setItem(VOL_KEY, String(st.vol)); } catch (_) { /* this browser only */ }
    if (st.hearing && window.OasisStationAudio) window.OasisStationAudio.setVolume(st.vol);
    paint();
  };
  q('vol-down').addEventListener('click', () => vol(-1));
  q('vol-up').addEventListener('click', () => vol(1));
  q('reset').addEventListener('click', () => { st.sel = null; act('/api/bench/set', { reset: true }); });
  q('pk-rows').addEventListener('click', (ev) => {
    const r = ev.target.closest('tr[data-id]');
    if (!r) return;
    const id = Number(r.dataset.id);
    st.sel = st.sel === id ? null : id;
    paint();
    const hl = q('log').querySelector('.hl');
    if (hl) hl.scrollIntoView({ block: 'nearest' });
  });

  function paint() {
    const tv = st.tv || {};
    const dw = tv.dw || {};
    html(q('snr-lamps'), lampsHtml(snrLamps(dw.snr, dw.snr_peak)));
    q('snr').textContent = typeof dw.snr === 'number' ? t('bench.unit.db', { v: dw.snr.toFixed(0) }) : '—';
    html(q('level-lamps'), lampsHtml(levelLamps(tv.level)));
    q('level').textContent = typeof tv.level === 'number' ? tv.level : '—';
    q('band').textContent = tv.band ? t(BAND[tv.band]) : '';
    q('level-cell').title = typeof tv.rate_k === 'number' ? t('bench.cell.level_tip', { k: tv.rate_k.toFixed(1), errors: tv.errors ?? 0 }) : '';
    q('dw-level').textContent = dw.dw_level ?? '—';
    q('dw-tones').textContent = Array.isArray(dw.dw_tones) ? `${dw.dw_tones[0]}/${dw.dw_tones[1]}` : '';
    q('decoded').textContent = dw.decoded ?? '—';
    q('failed').textContent = dw.failed ?? '—';
    q('cell-rate').hidden = st.sweep;
    q('cell-step').hidden = !st.sweep;
    q('cell-left').hidden = !st.sweep;
    q('per-min').textContent = perMin(dw.decoded || 0, dw.since, Date.now());
    q('step-n').textContent = tv.step ? `${tv.step}/${tv.of}` : '—';
    q('left').textContent = typeof tv.seconds_left === 'number' ? t('bench.now.left', { min: Math.ceil(tv.seconds_left / 60) }) : '—';
    q('hear').setAttribute('aria-pressed', String(st.hearing));
    q('hear').disabled = !st.running || tv.audio === false;
    html(q('vol'), lampsHtml(volCells(st.vol)));
    const items = whyItems(dw.summary, t);
    if (!items.some((it) => it.key === st.filter)) st.filter = 'all';
    seg(q('why'), items, (it) => it.key === st.filter, (it) => { st.filter = it.key; paint(); });
    q('since').textContent = sinceText(dw.since, Date.now(), t, hms);
    q('reset').disabled = !st.running;
    q('packets').hidden = st.sweep;
    html(q('pk-rows'), packetRows(dw.attempts, st.filter, st.sel, t, hms)
      || `<tr><td colspan="6" class="bench-empty">${t('bench.pk.empty')}</td></tr>`);
    const box = q('log-scroll');
    const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 8;     // follows unless scrolled up
    html(q('log'), logHtml(dw.log, st.sel, t, hms));
    if (atEnd) box.scrollTop = box.scrollHeight;
  }

  return {
    /** sweep: the run is a TUNE sweep, or none ran yet (the step grid is the picker). */
    render(tv, running, sweep) {
      st.tv = tv;
      st.running = running;
      st.sweep = sweep;
      if (!running && st.hearing) hear(false);
      paint();
    },
    stop: () => { if (st.hearing) hear(false); },
  };
}
