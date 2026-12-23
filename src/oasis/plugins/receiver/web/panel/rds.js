// An RDS line (rds-model.js decides what it says): MONITOR's under the dial, the kiosk's
// MONITOR card and view. Painted as often as the caller likes; the page is touched only
// when the line changes. A line longer than its box slides once to its end and back when
// it changes, and again every SCROLL_EVERY_MS: never a loop (an endless animation holds a
// Pi's compositor). The rest of what the station sends is the tooltip. The mechanics'
// look is rds.css (loaded here); each place sets its sizes and colours.

import { t } from '/js/texts.js';
import * as R from './rds-model.js';

const SCROLL_EVERY_MS = 20_000;
// What every line shares: the PTY table (the station's country) and WEATHER's alerts.
const shared = { table: 'rds', nwr: new Map(), bus: false, started: false };

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

function start() {
  if (shared.started) return;
  shared.started = true;
  document.head.append(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: new URL('./rds.css', import.meta.url).href }));
  fetch('/api/station', { cache: 'no-store' }).then((r) => r.json())
    .then((d) => { shared.table = R.ptyTable(d.values && d.values.country); }).catch(() => {});
}

// WEATHER's alerts, read only while a dial is on an NWR channel (the nwr plugin brings the bus).
function listenNwr() {
  if (shared.bus) return;
  shared.bus = true;
  import('/plugins/traffic/bus.js').then(({ traffic }) => {
    traffic.subscribe('traffic.nwr', (env) => {
      const d = env.data || {};
      const id = env.topic.split('.').slice(2).join('.');
      if (!id) return;
      if (d.gone) shared.nwr.delete(id); else shared.nwr.set(id, d);
    });
  }).catch(() => { /* no NWR on this station */ });
}

function tooltip(r) {
  if (!r || r.state !== 'decoding') return '';
  const lines = [];
  if (r.pi) lines.push(t('receiver.rds.tip.pi', { pi: r.pi }));             // the code as sent: no call letters
  if (r.ps) lines.push(t('receiver.rds.tip.ps', { ps: r.ps }));
  if (r.artist) lines.push(t('receiver.rds.tip.artist', { artist: r.artist }));
  if (r.title) lines.push(t('receiver.rds.tip.title', { title: r.title }));
  if (r.ptyn) lines.push(t('receiver.rds.tip.ptyn', { ptyn: r.ptyn }));
  if (r.album) lines.push(t('receiver.rds.tip.album', { album: r.album }));
  if (r.ct) lines.push(t('receiver.rds.tip.ct', { utc: r.ct.utc.replace('T', ' ').replace('Z', ' UTC'), offset: r.ct.offset_min / 60 }));
  const flags = [r.tp && t('receiver.rds.tip.tp'), r.ta && t('receiver.rds.tip.ta'),
    r.ms != null && t(r.ms ? 'receiver.rds.tip.music' : 'receiver.rds.tip.speech'),
    r.stereo != null && t(r.stereo ? 'receiver.rds.tip.stereo' : 'receiver.rds.tip.mono')].filter(Boolean);
  if (flags.length) lines.push(flags.join(' · '));
  if (r.af && r.af.length) lines.push(t('receiver.rds.tip.af', { af: r.af.map((f) => f.toFixed(1)).join(', ') }));
  if (r.ecc != null) lines.push(t('receiver.rds.tip.ecc', { ecc: r.ecc.toString(16).toUpperCase() }));
  lines.push(t('receiver.rds.tip.quality', { pct: r.quality }));
  return lines.join('\n');
}

function until(alert) {
  if (alert.expires == null) return '';
  const d = new Date(alert.expires * 1000);
  return t('receiver.rds.until', { time: `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}` });
}

/** A line in el: {paint({hz, mode, rds}), stop()}. */
export function createRds(el) {
  start();
  const st = { key: null, timer: null };

  function scroll() {
    const run = el.querySelector('.cs-rds-run');
    if (!run) return;
    const over = run.scrollWidth - el.clientWidth;
    run.classList.remove('cs-rds-slide');
    if (over <= 2) return;
    run.style.setProperty('--cs-rds-dx', `${-over}px`);
    run.getBoundingClientRect();                          // restart: one pass, never a loop
    run.classList.add('cs-rds-slide');
  }

  function stop() {
    clearInterval(st.timer);
    st.timer = null;
  }

  /** The dial, the mode and what the receiver decoded (a spectrum frame, or the summary). */
  function paint({ hz, mode, rds }) {
    if (R.inNwr(hz)) listenNwr();
    const alert = R.inNwr(hz) ? R.nwrInForce([...shared.nwr.values()], Date.now() / 1000) : null;
    const l = R.line({ hz, mode, rds, nwrAlert: alert && { event: alert.event_name || alert.event, until: until(alert) } });
    const key = R.lineKey(l) + shared.table;               // the table may come after the first line
    if (rds) el.title = tooltip(rds);
    if (key === st.key) return;
    st.key = key;
    stop();
    el.hidden = l.kind === 'none';
    el.classList.add('cs-rds');
    el.classList.toggle('cs-rds-dim', l.kind === 'wait');
    el.classList.toggle('cs-rds-alert', l.kind === 'alert' || l.kind === 'nwr');
    if (l.kind === 'none') { el.innerHTML = ''; return; }
    let html;
    if (l.kind === 'wait') html = esc(t('receiver.rds.wait'));
    else if (l.kind === 'nwr') html = `<span class="cs-rds-tag">${esc(t('receiver.rds.nwr'))}</span> ${esc([l.alert.event, l.alert.until].filter(Boolean).join(' · '))}`;
    else if (l.kind === 'alert') html = esc([t('receiver.rds.emergency', { mhz: l.mhz }), l.text].filter(Boolean).join(' · '));
    else {
      const pty = l.pty == null ? '' : `<span class="cs-rds-pty">${esc(t(`receiver.rds.pty.${shared.table}.${l.pty}`))}</span>`;
      html = [pty, l.text && esc(l.text)].filter(Boolean).join(' <span class="cs-rds-sep">·</span> ');
    }
    el.innerHTML = `<span class="cs-rds-run">${html}</span>`;
    if (l.kind === 'wait') el.title = '';
    requestAnimationFrame(scroll);
    st.timer = setInterval(scroll, SCROLL_EVERY_MS);
  }

  return { paint, stop };
}
