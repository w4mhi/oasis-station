// Paints the masthead from oasis-state's system.status (retained; its sampler builds it every 5 s
// while a page is open, once for all, where each page polled /api/status). Offline: no colours.

import { onStatus, subscribe } from '/js/events.js';
import { t } from '/js/texts.js';
import { cardState } from './state.js';
import { paintCore, startUnits } from './core.js';
import { cpuFace, level } from './cpu-model.js';
import { paintFan } from './fan.js';
import { blip, paint as paintLeds } from './leds.js';
import { STATE_CLASS, STATE_TEXT } from './core-model.js';

const SAMPLE_S = 5;
const $ = (id) => document.getElementById(id);
// The server's state words are codes; the operator reads them in the station's language.
const stateText = (code) => (STATE_TEXT[code] ? t(STATE_TEXT[code]) : code);
const POWER_TEXT = {
  under_voltage: 'layout.cpu.power.under_voltage', freq_capped: 'layout.cpu.power.freq_capped',
  throttled: 'layout.cpu.power.throttled', soft_temp: 'layout.cpu.power.soft_temp',
};
let units = null;

function text(id, s) { const el = $(id); if (el) el.textContent = s; }

function paintValue(id, value, suffix, warn, hot) {
  const el = $(id);
  el.textContent = value == null ? t('state.unknown') : `${Math.round(value)}${suffix}`;
  el.className = `val ${level(value, warn, hot)}`;
}

function temp(c) {
  if (c == null) return t('state.unknown');
  return units === 'metric' ? `${Math.round(c)} °C` : `${Math.round(c * 9 / 5 + 32)} °F`;
}

function power(th) {
  const names = (o) => Object.keys(o || {}).filter((k) => o[k]).map((k) => (POWER_TEXT[k] ? t(POWER_TEXT[k]) : k));
  if (!th) return { level: '', text: t('state.unknown') };
  if (th.now_any) return { level: th.now.under_voltage ? 'crit' : 'warn', text: names(th.now).join(', ') };
  if (th.ever_any) return { level: 'warn', text: t('layout.cpu.power.since_boot', { what: names(th.ever).join(', ') }) };
  return { level: 'ok', text: t('layout.cpu.power.ok') };
}

// Bytes as GB, one decimal (a Pi's RAM and its card both read well so).
const gb = (b) => (b / 1e9).toFixed(1);

function uptime(u) {
  if (u == null) return '—';
  const d = Math.floor(u / 86400);
  const h = Math.floor((u % 86400) / 3600);
  const m = Math.floor((u % 3600) / 60);
  if (d > 0) return t('layout.uptime.days', { d, h });
  return h > 0 ? t('layout.uptime.hours', { h, m }) : t('layout.uptime.minutes', { m });
}

function paintCpu(s) {
  paintValue('cpu-pct', s.cpu_pct, '%', 70, 90);
  $('cpu-temp').textContent = temp(s.cpu_temp_c);
  $('cpu-temp').className = `val ${level(s.cpu_temp_c, 65, 80)}`;
  paintValue('cpu-ram', s.ram && s.ram.pct, '%', 70, 90);
  paintValue('cpu-disk', s.disk && s.disk.pct, '%', 80, 92);
  // SYSTEM in the drawer: how much of each, and what is left on the disk.
  paintValue('cpu-ram-pct', s.ram && s.ram.pct, '%', 70, 90);
  text('sys-ram-of', s.ram ? t('layout.cpu.of', { used: gb(s.ram.used), total: gb(s.ram.total) }) : '—');
  text('sys-disk-of', s.disk ? t('layout.cpu.of_free', { used: gb(s.disk.used), total: gb(s.disk.total), free: gb(s.disk.total - s.disk.used) }) : '—');
  $('sys-temp').textContent = s.cpu_temp_c == null ? '—' : `${s.cpu_temp_c.toFixed(1)} °C`;
  $('sys-temp').className = `val ${level(s.cpu_temp_c, 65, 80)}`;
  text('sys-uptime', uptime(s.uptime_s));
  text('cpu-rate', `${SAMPLE_S}s`);
  // The face (state, the load per core, the flag): cpu-model.js, the kiosk's too.
  const k = cpuFace(s);
  cardState($('cpu-card'), k.state);
  paintLeds($('cpu-leds'), k.load, { warnAt: 7, hotAt: 9 });
  text('cpu-loadavg', k.loadavg);
  $('cpu-cores').innerHTML = (s.cpu_cores || []).map((c, i) => {
    const cls = c >= 90 ? 'hot' : c >= 70 ? 'busy' : '';
    const v = c == null ? 0 : c;
    return `<div class="core"><span class="core-lbl">C${i}</span><span class="core-track">`
      + `<span class="core-fill ${cls}" style="width:${Math.min(v, 100)}%"></span></span>`
      + `<span class="core-pct ${cls}">${c == null ? '—' : `${Math.round(c)}%`}</span></div>`;
  }).join('');
  paintFan(s);
  const p = power(s.throttle);
  $('cpu-power').className = `cpu-power${p.level ? ` ${p.level}` : ''}`;
  text('pwr-val', p.text);
  const face = $('cpu-power-face');
  // Which reading is out of range (CPU, then TEMP, RAM, POWER), or OK.
  face.textContent = k.flag ? t(k.flag.key, { what_text: k.flag.what }) : '—';
  face.className = `tile-line pwr-face ${k.flag ? k.flag.level : ''}`;
  const l = s.load;
  $('proc-load').innerHTML = `<span class="k">${t('layout.procs.load')}</span><span class="val">${l ? l.avg1.toFixed(2) : t('state.unknown')}</span>`;
  $('proc-list').innerHTML = (s.top_procs || []).map((r) => `<div class="proc"><span class="proc-name"></span>`
    + `<span class="proc-cpu ${r.cpu >= 90 ? 'hot' : r.cpu >= 70 ? 'busy' : ''}">${Math.round(r.cpu)}%</span>`
    + `<span class="proc-ram">${Math.round(r.mem)}%</span></div>`).join('')
    || `<div class="proc"><span class="proc-name">${t('layout.procs.idle')}</span><span></span><span></span></div>`;
  // Process names come from the system: set as text, never as markup.
  (s.top_procs || []).forEach((r, i) => { $('proc-list').children[i].firstChild.textContent = r.name; });
  text('core-uptime', uptime(s.uptime_s));
}

function paintServices(cards, status) {
  cards.forEach((c) => {
    const svc = c.provider === 'core' ? status.services[c.id] : null;
    const state = svc ? svc.state : 'NOT INSTALLED';
    const card = $(`card-${c.id}`);
    cardState(card, state === 'NOT INSTALLED' ? 'absent' : STATE_CLASS[state] || null);
    $(`badge-${c.id}`).textContent = stateText(state);
    text(`sub-${c.id}`, svc && svc.port ? t('layout.service.port', { port: svc.port }) : '—');
    const open = $(`open-${c.id}`);
    if (open) open.disabled = state !== 'ACTIVE';
  });
}

function paint(cards, d) {
  paintCpu(d.system);
  ['cpu-card', 'clk-placeholder'].forEach((id) => blip($(id)));
  document.dispatchEvent(new CustomEvent('oasis:status', { detail: d }));   // the RTC line
  paintCore(d.core);
  paintServices(cards.filter((c) => !c.service), d);   // the rest are services.js's
}

export async function start(cards) {
  units = await startUnits();
  document.addEventListener('oasis:units', (e) => { units = e.detail; });
  cards.forEach((c) => {
    const [open, port] = [$(`open-${c.id}`), `${location.protocol}//${location.hostname}:${c.open_port}/`];
    if (open && !c.panel) open.addEventListener('click', () => window.open(c.page || port, '_blank'));   // a panel's: services.js
  });
  subscribe('system.status', (env) => paint(cards, env.data || {}));
  onStatus((s) => {
    if (s !== 'offline') return;
    ['cpu-card', 'clk-placeholder', ...cards.map((c) => `card-${c.id}`)].map($)
      .filter((el) => !el.classList.contains('absent')).forEach((el) => cardState(el, null));   // dimmed stays dimmed
  });
}
