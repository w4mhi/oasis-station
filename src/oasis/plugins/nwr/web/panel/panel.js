// WEATHER (the nwr plugin): the SAME alerts NOAA Weather Radio broadcasts,
// the watch that hears them and the counties watched. Alerts: the recorder's
// last 72 h (/api/traffic?type=alert), then the traffic bus as they are
// heard; the watch: nwr.flow on oasis-state. Nothing is polled; a display
// tick only moves alerts from in force to over while the panel is in front.

import { linkBox } from '/js/link-box.js';
import { subscribe } from '/js/events.js';
import { traffic } from '/plugins/traffic/bus.js';      // nwr requires traffic
import { flowText } from '/js/flow.js';
import { formatDate, t } from '/js/texts.js';
import * as listen from '../listen.js';
import { watched } from '../watch.js';

const HISTORY_MIN = 72 * 60;
const TICK_MS = 30000;
const SUSPECT_HOLD_S = 6 * 3600;         // traffic.py's: a suspect clock cannot date the alert
const AREAS_SHOWN = 4;
const CHANNELS = [162400000, 162425000, 162450000, 162475000, 162500000, 162525000, 162550000];
// The NWS's channel numbers, not in frequency order (162.550 is WX1).
const WX = { 162400000: 'WX2', 162425000: 'WX4', 162450000: 'WX5', 162475000: 'WX3', 162500000: 'WX6', 162525000: 'WX7', 162550000: 'WX1' };

const SPEAKER = '<svg class="wx-ch-spk" viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round">'
  + '<path d="M2.5 6h2.5l3.5-3v10l-3.5-3h-2.5z" fill="currentColor" stroke="none"/><path d="M10.8 5.6a3.2 3.2 0 0 1 0 4.8"/>'
  + '<path d="M12.6 3.8a5.8 5.8 0 0 1 0 8.4"/></svg>';
const st = { el: null, alerts: new Map(), watch: [], found: [], total: 0, flow: null, service: null, tick: null, find: null };
const q = (id) => st.el.querySelector(`#wx-${id}`);
const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const when = (s) => formatDate(new Date(s * 1000), { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false });

async function post(url, body) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-OASIS-Request': '1' },
    body: JSON.stringify(body) });
  const out = await r.json().catch(() => ({}));
  if (!r.ok || out.ok === false) throw new Error(out.error || `HTTP ${r.status}`);
  return out;
}

function say(text) {
  q('msg').textContent = text || '';
}

const ends = (a) => (a.clock_suspect || a.expires == null ? a.heard_at + SUSPECT_HOLD_S : a.expires);

const mine = (a) => watched(a, st.watch);

function areasText(a) {
  const names = (a.areas || []).map((x) => (x.state && !x.name.includes(x.state) ? `${x.name}, ${x.state}` : x.name));
  const more = names.length - AREAS_SHOWN;
  return names.slice(0, AREAS_SHOWN).join('; ') + (more > 0 ? ` ${t('nwr.more', { n: more })}` : '');
}

function rowHtml(a, now) {
  const force = now < ends(a);
  const cls = [force ? 'wx-force' : 'wx-over', a.informational ? 'wx-info' : '', mine(a) ? 'wx-mine' : '',
    a.acked_at == null ? 'wx-new' : ''].filter(Boolean).join(' ');
  const until = a.clock_suspect ? t('nwr.suspect') : a.expires ? when(a.expires) : '—';
  const ack = a.acked_at == null
    ? `<button type="button" class="sbtn ok wx-ack" data-id="${esc(a.id)}">${esc(t('nwr.ack'))}</button>`
    : `<span class="wx-acked">${esc(t('nwr.acked', { time: when(a.acked_at) }))}</span>`;
  return `<tr class="${cls}"><td><span class="wx-event">${esc(a.event_name)}</span> <span class="wx-code">${esc(a.event)}</span>`
    + `<div class="wx-when">${esc(t(force ? 'nwr.in_force' : 'nwr.over'))}</div></td>`
    + `<td>${esc(areasText(a))}</td><td>${esc(a.issued ? when(a.issued) : '—')}</td><td>${esc(until)}</td>`
    + `<td>${esc(a.org_name)} <span class="wx-code">${esc(a.station)}</span></td><td>${ack}</td></tr>`;
}

function render() {
  const now = Date.now() / 1000;
  const all = [...st.alerts.values()].sort((a, b) => (now < ends(b)) - (now < ends(a)) || b.heard_at - a.heard_at);
  q('tbody').innerHTML = all.length ? all.map((a) => rowHtml(a, now)).join('')
    : `<tr><td colspan="6" class="wx-empty">${esc(t('nwr.empty'))}</td></tr>`;
  const unacked = all.filter((a) => a.acked_at == null).length;
  q('count').textContent = t('nwr.unacked', { n: unacked });
  q('ack-all').hidden = !unacked;
}

// The watch's line: nothing connected, no samples, measuring, or the reading
// the service card shows too.
function renderWatch() {
  const f = st.flow || {};
  let text = t('nwr.state.off');
  if (st.service && ['active', 'silent'].includes(st.service.state)) {
    if (f.flowing === false) text = t('nwr.state.silent');
    else if (f.reading) text = flowText(f, t);
    else text = t('nwr.state.waiting');
  }
  q('state').textContent = text;
  q('state').classList.toggle('warn', f.quality === 'warn' || f.flowing === false);
  const powers = f.powers || {};
  const vals = CHANNELS.map((hz) => powers[hz]).filter((v) => typeof v === 'number');
  const floor = vals.length ? [...vals].sort((a, b) => a - b)[Math.floor(vals.length / 2)] : null;
  // Each channel a button: a tap hears it (oasis-nwr's audio), a second stops it.
  // The one the watch follows is green; the one heard is outlined, with a speaker.
  const heard = listen.listening();
  const quiet = heard != null && !listen.open();
  q('band').innerHTML = CHANNELS.map((hz) => {
    const db = typeof powers[hz] === 'number' && floor != null ? Math.max(0, powers[hz] - floor) : null;
    const fill = db == null ? 0 : Math.min(100, (db / 20) * 100);
    const name = WX[hz];
    const tip = `${name} ${(hz / 1e6).toFixed(3)} MHz${db == null ? '' : ` · ${db.toFixed(0)} dB`} · `
      + t(heard === hz ? 'nwr.listen.stop' : 'nwr.listen.start', { ch: name });
    return `<button type="button" class="wx-ch${f.channel === hz ? ' on' : ''}${heard === hz ? ' heard' : ''}${heard === hz && quiet ? ' quiet' : ''}" data-hz="${hz}"`
      + ` aria-pressed="${heard === hz}" title="${esc(tip)}">`
      + `<span class="wx-ch-bar"><span style="height:${fill}%"></span></span>`
      + `<span class="wx-ch-name">${heard === hz ? SPEAKER : ''}${name}</span></button>`;
  }).join('');
  // A channel heard with its squelch shut is silent on purpose: say so.
  q('quiet').textContent = quiet ? t('nwr.listen.quiet', { ch: WX[heard] }) : '';
}

// The county list: the watched ones, or a search's matches (watched first: the
// commonest reason to search for one is to stop watching it). A tap toggles.
function renderCounties() {
  const searching = !!q('search').value.trim();
  const on = new Set(st.watch.map((w) => w.code));
  const rows = (searching ? st.found : st.watch).map((r) => ({ ...r, watched: on.has(r.code) }))
    .sort((a, b) => (b.watched - a.watched) || `${a.state}${a.name}`.localeCompare(`${b.state}${b.name}`));
  q('counties').innerHTML = rows.map((r) => `<li class="wx-county${r.watched ? ' on' : ''}" data-code="${esc(r.code)}" role="button" tabindex="0"`
    + ` title="${esc(t(r.watched ? 'nwr.watch.remove' : 'nwr.watch.add', { name: r.name }))}">`
    + `<span class="wx-county-mark" aria-hidden="true">${r.watched ? '&#10003;' : '+'}</span>`
    + `<span>${esc(r.name)}${r.state ? `, ${esc(r.state)}` : ''}</span></li>`).join('')
    || `<li class="wx-all">${esc(t(searching ? 'nwr.watch.none_found' : 'nwr.watch.all'))}</li>`;
  q('trunc').textContent = searching && st.total > st.found.length ? t('nwr.watch.trunc', { shown: st.found.length, total: st.total }) : '';
  q('counties-btn').textContent = st.watch.length ? t('nwr.watch.button', { n: st.watch.length }) : t('nwr.watch.button_all');
}

function adopt(view) {
  st.watch = view.watch || [];
  q('channel').value = view.channel ? String(view.channel) : '';
  renderCounties();
  render();
}

async function saveWatch(codes) {
  try {
    adopt(await post('/api/nwr/settings', { watch: codes }));
    say('');
  } catch (e) { say(e.message); }
}

async function findCounties() {
  const text = q('search').value.trim();
  if (!text) { st.found = []; st.total = 0; renderCounties(); return; }
  try {
    const d = await (await fetch(`/api/nwr/counties?q=${encodeURIComponent(text)}`, { cache: 'no-store' })).json();
    st.found = d.counties || [];
    st.total = d.total || st.found.length;
  } catch (_) { st.found = []; st.total = 0; }
  renderCounties();
}

// The bus: an alert heard, acknowledged, or over (gone: it stays listed).
function heard(env) {
  const id = env.topic.slice('traffic.nwr.'.length);
  if (env.data && !env.data.gone) st.alerts.set(id, { ...st.alerts.get(id), ...env.data });
  render();
}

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
  render();
}

async function ack(ids) {
  try {
    await post('/api/nwr/ack', { ids });
    say('');
  } catch (e) { say(e.message); }
}

export async function mount(el) {
  st.el = el;
  linkBox(q('badge'), traffic.onStatus);
  traffic.subscribe('traffic.nwr', heard);
  subscribe('nwr.flow', (env) => { st.flow = env.data; renderWatch(); });
  subscribe('hardware.services', (env) => {
    st.service = (env.data || []).find((r) => r.id === 'nwr') || null;
    renderWatch();
  });
  try {
    adopt(await (await fetch('/api/nwr/settings', { cache: 'no-store' })).json());
  } catch (_) { /* shown with no watch list */ }
  history();
  renderWatch();

  listen.watch(renderWatch);
  const vol = q('vol');
  vol.value = String(listen.volume());
  q('vol-n').textContent = `${vol.value}%`;
  vol.addEventListener('input', () => {
    q('vol-n').textContent = `${vol.value}%`;
    listen.setVolume(Number(vol.value));
  });
  q('band').addEventListener('click', async (ev) => {
    const b = ev.target.closest('[data-hz]');
    if (!b) return;
    await listen.toggle(Number(b.dataset.hz));
    renderWatch();
  });
  q('tbody').addEventListener('click', (ev) => {
    const b = ev.target.closest('.wx-ack');
    if (b) ack([b.dataset.id]);
  });
  q('ack-all').addEventListener('click', () => ack([...st.alerts.values()].filter((a) => a.acked_at == null).map((a) => a.id)));
  q('test').addEventListener('click', async () => {
    try {
      say(t('nwr.test.sent', { header: (await post('/api/nwr/test', { event: 'RWT' })).header }));
    } catch (e) { say(e.message); }
  });
  q('channel').addEventListener('change', async (ev) => {
    try {
      const out = await post('/api/nwr/settings', { channel: ev.target.value ? Number(ev.target.value) : null });
      adopt(out);
      say(out.applied ? '' : t('nwr.channel.later'));
    } catch (e) { say(e.message); }
  });
  // The counties' sheet: over the list; CLOSE, Esc or the button again closes it.
  const sheet = (on) => {
    q('sheet').hidden = !on;
    if (on) q('search').focus();
  };
  q('counties-btn').addEventListener('click', () => sheet(q('sheet').hidden));
  q('sheet-close').addEventListener('click', () => sheet(false));
  q('sheet').addEventListener('keydown', (ev) => { if (ev.key === 'Escape') { ev.stopPropagation(); sheet(false); } });
  // A tap on a county watches it or stops watching it; the search stays, to add more.
  const toggleCounty = (li) => {
    const codes = st.watch.map((w) => w.code);
    const code = li.dataset.code;
    saveWatch(codes.includes(code) ? codes.filter((c) => c !== code) : [...codes, code]);
  };
  q('counties').addEventListener('click', (ev) => {
    const li = ev.target.closest('li[data-code]');
    if (li) toggleCounty(li);
  });
  q('counties').addEventListener('keydown', (ev) => {
    const li = ev.target.closest('li[data-code]');
    if (li && (ev.key === 'Enter' || ev.key === ' ')) { ev.preventDefault(); toggleCounty(li); }
  });
  q('search').addEventListener('input', () => {
    clearTimeout(st.find);
    st.find = setTimeout(findCounties, 250);          // after typing pauses, not per key
  });
}

export function show() {
  if (!st.tick) st.tick = setInterval(render, TICK_MS);
  render();
}

export function hide() {
  clearInterval(st.tick);
  st.tick = null;
}
