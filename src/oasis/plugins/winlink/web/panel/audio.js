// WINLINK's audio card (spec specs/2026-10-08-winlink-audio-spec.md): the
// radio port's Direwolf level (winlink.rx, pushed as it decodes), its trim,
// the dBFS meter (winlink.audio, kept alive only while the card is shown) and
// one test frame on a human's press, armed then confirmed.

import { subscribe } from '/js/events.js';
import { t } from '/js/texts.js';
import { ARM_WINDOW_MS, dbfsFill, fill, kindOf, press, rxView } from './audio-model.js';

const HEADERS = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const KEEPALIVE_MS = 5000;
const st = { el: null, target: null, control: null, tx: null, trimmedAt: {}, rx: null, meter: null, feeder: undefined,
             shown: false, timer: null, armedAt: null, tick: null };
const q = (id) => st.el.querySelector(`#wl-${id}`);

async function api(path, method = 'GET') {
  const r = await fetch(`/api/winlink/audio${path}`, method === 'GET' ? { cache: 'no-store' } : { method, headers: HEADERS });
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.ok === false) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}

async function load() {
  try {
    const d = await api('');
    st.target = d.target;
    st.control = d.control;
    st.tx = d.tx || null;
    st.trimmedAt = d.trimmed_at || {};
    st.callsign = d.callsign || '';
  } catch (_) {
    st.target = null;
  }
  keep();
  render();
}

function renderRx() {
  const ch = st.target.channel;
  const v = rxView(st.rx, ch, Date.now() / 1000, st.trimmedAt);
  const bar = q('rx-fill');
  bar.style.width = `${fill(v.level)}%`;
  bar.className = `wl-bar-fill ${v.band}`;
  q('rx-val').textContent = v.level == null ? '—' : String(v.level);
  q('rx-sub').textContent = v.level == null ? t('winlink.audio.rx_none')
    : [t('winlink.audio.rx_seen', { mark: v.mark, space: v.space, s: v.age }),
       v.warning ? t(v.warning === 'low' ? 'winlink.audio.too_low' : 'winlink.audio.too_high') : '',
       v.stale ? t('winlink.audio.stale') : ''].filter(Boolean).join(' · ');
  // No control to trim: the RX gain is set in STATION only (a DigiRig's is param:rx_gain, trimmed here too).
  q('trim-row').hidden = !st.target.control;
  q('trim-station').hidden = !!st.target.control;
  const c = st.control && st.control[String(ch)];
  q('trim-val').textContent = level(c);
  // A CAT radio's levels are its menu's, in %; its transmit level is set here too.
  const cat = String(st.target.control || '').startsWith('cat:');
  q('trim-down').textContent = t(cat ? 'winlink.audio.down_pct' : 'winlink.audio.down');
  q('trim-up').textContent = t(cat ? 'winlink.audio.up_pct' : 'winlink.audio.up');
  q('trim-down').title = t(cat ? 'winlink.audio.rx_down_tip' : 'winlink.audio.down_tip');
  q('trim-up').title = t(cat ? 'winlink.audio.rx_up_tip' : 'winlink.audio.up_tip');
  q('tx-row').hidden = !st.target.tx_control;
  q('tx-val').textContent = level(st.tx);
}

const level = (c) => (!c ? '—' : c.db != null ? t('winlink.audio.db', { db: c.db.toFixed(1) }) : t('winlink.audio.pct', { pct: c.pct }));

function renderMeter() {
  const box = q('meter');
  box.textContent = '';
  const m = st.meter;
  if (!m || !m.channels) {
    box.textContent = m && m.error ? t('winlink.audio.meter_error', { detail: m.error }) : t('winlink.audio.meter_wait');
    return;
  }
  m.channels.forEach((c) => {
    const row = document.createElement('div');
    row.className = `wl-audio-row${c.channel === st.target.channel ? ' mine' : ''}`;
    const lbl = document.createElement('span');
    lbl.className = 'wl-audio-lbl';
    lbl.textContent = t('winlink.audio.channel', { n: c.channel });
    const bar = document.createElement('div');
    bar.className = 'wl-bar';
    const f = document.createElement('div');
    f.className = `wl-bar-fill db${c.clipping || (c.silent && c.channel === st.target.channel) ? ' over' : ''}`;
    f.style.width = `${dbfsFill(c.rms_dbfs)}%`;
    bar.append(f);
    const val = document.createElement('span');
    val.className = 'wl-audio-val';
    val.textContent = c.clipping ? t('winlink.audio.clipping')
      : t('winlink.audio.dbfs', { db: c.rms_dbfs.toFixed(1) });
    row.append(lbl, bar, val);
    box.append(row);
  });
}

function render() {
  if (!st.el) return;
  const kind = kindOf(st.target);
  q('audio').hidden = kind === 'none';
  q('audio-note').hidden = kind !== 'radio';
  q('audio-body').hidden = kind !== 'ours';
  if (kind === 'radio') q('audio-note').textContent = t('winlink.audio.radio_modem');
  if (kind !== 'ours') { q('audio-port').textContent = ''; return; }
  q('audio-port').textContent = t('winlink.audio.port', { port: st.target.port, ptt: st.target.ptt || '—' });
  renderRx();
  renderMeter();
  const armed = st.armedAt != null;
  q('test').textContent = t(armed ? 'winlink.audio.test_confirm' : 'winlink.audio.test_arm');
}

function keep() {
  const want = st.shown && !document.hidden && kindOf(st.target) === 'ours';
  if (want && !st.timer) {
    const beat = () => api('/keepalive', 'POST').catch(() => {});
    beat();
    st.timer = setInterval(beat, KEEPALIVE_MS);
  } else if (!want && st.timer) {
    clearInterval(st.timer);
    st.timer = null;
  }
  if (!want) disarm();
}

function disarm() {
  st.armedAt = null;
  if (st.el) q('test-msg').textContent = '';
}

async function trim(step, which = 'rx') {
  try {
    const d = await fetch('/api/winlink/audio/trim', { method: 'POST', headers: HEADERS, body: JSON.stringify({ step, which }) })
      .then((r) => r.json());
    if (d.ok === false) throw new Error(d.error);
    if (d.tx) st.tx = d.tx;
    if (d.control) st.control = d.control;
    st.trimmedAt = d.trimmed_at || {};
    q('test-msg').textContent = d.clamped ? t(d.clamped === 'min' ? 'winlink.audio.at_min' : 'winlink.audio.at_max')
      : d.stored === false ? t('winlink.audio.not_stored') : '';
  } catch (e) {
    q('test-msg').textContent = e.message;
  }
  render();
}

async function test() {
  const p = press(st.armedAt, Date.now());
  if (p.next === 'wait') return;
  st.armedAt = p.state;
  if (p.next === 'arm') {
    q('test-msg').textContent = t('winlink.audio.test_armed', { port: st.target.port, ptt: st.target.ptt || '—', call: st.callsign || '—' });
    setTimeout(() => { if (st.armedAt === p.state) { disarm(); render(); } }, ARM_WINDOW_MS);
  } else {
    try {
      await api('/test-transmit', 'POST');
      q('test-msg').textContent = t('winlink.audio.test_sent');
    } catch (e) {
      q('test-msg').textContent = e.message;
    }
  }
  render();
}

export function mountAudio(el) {
  st.el = el;
  q('trim-down').addEventListener('click', () => trim(-1));
  q('trim-up').addEventListener('click', () => trim(1));
  q('tx-down').addEventListener('click', () => trim(-1, 'tx'));
  q('tx-up').addEventListener('click', () => trim(1, 'tx'));
  q('test').addEventListener('click', test);
  document.addEventListener('visibilitychange', keep);
  subscribe('hardware.services', (env) => {
    const w = (env.data || []).find((r) => r.id === 'winlink');
    const feeder = JSON.stringify(w ? w.feeder : null);
    if (feeder !== st.feeder) { st.feeder = feeder; load(); }
  });
  subscribe('winlink.rx', (env) => { st.rx = env.data; render(); });
  subscribe('winlink.audio', (env) => { st.meter = env.data; render(); });
  st.tick = setInterval(() => { if (st.shown) render(); }, 1000);     // the reading's age, nothing fetched
}

export function showAudio() { st.shown = true; keep(); render(); }
export function hideAudio() { st.shown = false; keep(); }
