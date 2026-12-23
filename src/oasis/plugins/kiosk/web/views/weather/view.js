// WEATHER in the display area (the maintainer, 2026-10-25: "the channels in top, volume under?
// and the messages that can be ack. nothing else."). The seven channels, WX1 to WX7, each its
// signal as WEATHER's bars, the one the watch follows green; a tap hears it through the
// station's one player (the nwr plugin's listen.js), a second stops it. Under them this
// screen's volume. Then the alerts heard in 72 hours, in force first, each with ACK until
// acknowledged. Alerts from the recorder at every open, then the traffic bus as they are heard; the watch
// from nwr.flow on oasis-state; nothing polled. Loaded only with the nwr plugin.
import { subscribe } from '/js/events.js';
import { formatDate, t } from '/js/texts.js';
import { ICONS } from '/layout/icons.js';
import { CHANNELS, ends, levels, ordered } from './model.js';

export const id = 'weather';

const HISTORY_MIN = 72 * 60;
const TICK_MS = 30 * 1000;             // in force to over
const AREAS_SHOWN = 4;
const WRITE = { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' };
const SPEAKER = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 6h2.5l3.5-3v10l-3.5-3h-2.5z" fill="currentColor" stroke="none"/>'
  + '<path d="M10.8 5.6a3.2 3.2 0 0 1 0 4.8M12.6 3.8a5.8 5.8 0 0 1 0 8.4"/></svg>';
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const when = (s) => formatDate(new Date(s * 1000), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });

let box;
let on = false;
let L = null;                          // the nwr plugin's listen.js
let traffic = null;                    // the traffic bus, the alerts'
const st = { alerts: new Map(), flow: null, note: '' };
const $ = (sel) => box.querySelector(sel);

export function mount(body, head) {
  box = body;
  head.innerHTML = `${ICONS.weather}<span class="n">${esc(t('layout.panel.weather'))}</span><span class="panel-meta" id="kx-n"></span>`;
  body.classList.add('k-xv');
  body.innerHTML = '<div class="kx-band" id="kx-band"></div>'
    + `<div class="kx-vol"><span class="kx-spk">${SPEAKER}</span><input type="range" min="0" max="100" step="1" id="kx-vol"`
    + ` aria-label="${esc(t('kiosk.wx.volume'))}"><b id="kx-vol-n"></b><span class="kx-note" id="kx-note"></span></div>`
    + '<div class="kx-alerts" id="kx-alerts"></div>';
  $('#kx-band').addEventListener('click', async (ev) => {
    const b = ev.target.closest('[data-hz]');
    if (!b || !L) return;
    await L.toggle(Number(b.dataset.hz));
    paintBand();
  });
  $('#kx-vol').addEventListener('input', (ev) => {
    $('#kx-vol-n').textContent = `${ev.target.value}%`;
    L?.setVolume(Number(ev.target.value));
  });
  $('#kx-alerts').addEventListener('click', (ev) => {
    const b = ev.target.closest('[data-ack]');
    if (b) ack(b.dataset.ack);
  });
  subscribe('nwr.flow', (env) => { st.flow = env.data; if (on) paintBand(); });
  setInterval(() => { if (on) paintAlerts(); }, TICK_MS);
}

export async function show() {
  on = true;
  box.parentElement.classList.add('up');
  if (!L) {
    try {
      [L, { traffic }] = await Promise.all([import('/plugins/nwr/listen.js'), import('/plugins/traffic/bus.js')]);
    } catch (_) {
      $('#kx-alerts').innerHTML = `<div class="k-empty">${esc(t('kiosk.wx.not_installed'))}</div>`;
      return;
    }
    L.watch(() => { if (on) paintBand(); });
    traffic.subscribe('traffic.nwr', (env) => {
      const id = env.topic.slice('traffic.nwr.'.length);
      if (env.data && !env.data.gone) st.alerts.set(id, { ...st.alerts.get(id), ...env.data });
      if (on) paintAlerts();
    });
  }
  history();                           // every open: an alert heard while the view was closed is listed
  $('#kx-vol').value = String(L.volume());
  $('#kx-vol-n').textContent = `${L.volume()}%`;
  paintBand();
  paintAlerts();
}

export function hide() { on = false; }

async function history() {
  try {
    const body = await (await fetch(`/api/traffic?minutes=${HISTORY_MIN}&type=alert`, { cache: 'no-store' })).json();
    // The bus is fresher than the record, except for an acknowledgement it has not repeated.
    (body.stations || []).forEach((r) => {
      const had = st.alerts.get(r.id);
      if (!had) st.alerts.set(r.id, r);
      else if (had.acked_at == null) had.acked_at = r.acked_at;
    });
  } catch (_) { /* the bus still fills the list */ }
  paintAlerts();
}

async function ack(id) {
  try {
    const r = await fetch('/api/nwr/ack', { method: 'POST', headers: WRITE, body: JSON.stringify({ ids: [id] }) });
    const d = await r.json().catch(() => ({}));
    st.note = r.ok && d.ok !== false ? '' : (d.error || `HTTP ${r.status}`);
  } catch (_) {
    st.note = t('kiosk.wx.ack_failed');
  }
  paintAlerts();                                                    // the bus says acked_at
}

// The channels: each its bar, the watched one green, the heard one outlined with its speaker.
function paintBand() {
  if (!L) return;
  const f = st.flow || {};
  const lv = levels(f.powers);
  const heard = L.listening();
  const quiet = heard != null && !L.open();
  $('#kx-band').innerHTML = CHANNELS.map(([hz, name]) => {
    const fill = lv[hz] == null ? 0 : Math.round(lv[hz] * 100);
    return `<div class="kx-ch${f.channel === hz ? ' on' : ''}${heard === hz ? ' heard' : ''}${heard === hz && quiet ? ' quiet' : ''}"`
      + ` role="button" tabindex="0" data-hz="${hz}" aria-pressed="${heard === hz}"><span class="kx-ch-name">${heard === hz ? SPEAKER : ''}${name}</span>`
      + `<span class="kx-ch-hz">${(hz / 1e6).toFixed(3)}</span><span class="kx-ch-bar"><span style="width:${fill}%"></span></span></div>`;
  }).join('');
  // A channel heard with its squelch shut is silent on purpose: say so.
  $('#kx-note').textContent = quiet ? t('nwr.listen.quiet', { ch: CHANNELS.find((c) => c[0] === heard)[1] }) : '';
}

function areasText(a) {
  const names = (a.areas || []).map((x) => (x.state && !x.name.includes(x.state) ? `${x.name}, ${x.state}` : x.name));
  const more = names.length - AREAS_SHOWN;
  return names.slice(0, AREAS_SHOWN).join('; ') + (more > 0 ? ` ${t('nwr.more', { n: more })}` : '');
}

function alertHtml(a, now) {
  const force = now < ends(a);
  const until = a.clock_suspect ? t('nwr.suspect') : a.expires ? when(a.expires) : '—';
  const right = a.acked_at == null
    ? `<button type="button" class="sbtn ok" data-ack="${esc(a.id)}">${esc(t('nwr.ack'))}</button>`
    : `<span class="kx-acked">${esc(t('nwr.acked', { time: when(a.acked_at) }))}</span>`;
  return `<div class="kx-alert${force ? ' force' : ' over'}${a.informational ? ' info' : ''}${a.acked_at == null ? ' new' : ''}">`
    + `<div class="kx-alert-h"><b>${esc(a.event_name)}</b><span class="kx-code">${esc(a.event)}</span>`
    + `<span class="kx-state">${esc(t(force ? 'nwr.in_force' : 'nwr.over'))}</span>${right}</div>`
    + `<div class="kx-areas">${esc(areasText(a))}</div>`
    + `<div class="kx-when">${esc(a.issued ? when(a.issued) : '—')} → ${esc(until)} · ${esc(a.org_name)} <span class="kx-code">${esc(a.station)}</span></div></div>`;
}

function paintAlerts() {
  if (!on || !L) return;
  const now = Date.now() / 1000;
  const all = ordered([...st.alerts.values()], now);
  const unacked = all.filter((a) => a.acked_at == null).length;
  box.parentElement.querySelector('#kx-n').textContent = st.note || (unacked ? t('nwr.unacked', { n: unacked }) : '');
  box.parentElement.querySelector('#kx-n').classList.toggle('k-refused', !!st.note);
  const list = $('#kx-alerts');
  const top = list.scrollTop;
  list.innerHTML = all.map((a) => alertHtml(a, now)).join('') || `<div class="k-empty">${esc(t('nwr.empty'))}</div>`;
  list.scrollTop = top;
}
