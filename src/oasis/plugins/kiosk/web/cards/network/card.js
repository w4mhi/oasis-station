// Card 2: NETWORK, CPU, SYSTEM HEALTH (spec 6.1, with the dashboard's rules,
// the maintainer 2026-10-24): each part says what its dashboard tile says, from
// the same shared rules: the Wi-Fi pill (js/wifi-pill.js), the CPU tile
// (layout/cpu-model.js), System Health with the battery (layout/health-model.js,
// battery-model.js, guardian.js's words). A trial (the maintainer, 2026-10-24):
// the slot holds three equal cards in the dashboard's style, three lines each,
// each wearing its own state.
import { reading } from '/js/guardian.js';
import { t } from '/js/texts.js';
import { wifiBars, wifiPill } from '/js/wifi-pill.js';
import { getJson } from '/layout/api.js';
import { face as batteryFace } from '/layout/battery-model.js';
import { paintMark } from '/layout/battery.js';
import { cpuFace } from '/layout/cpu-model.js';
import { health } from '/layout/health-model.js';
import { ICONS } from '/layout/icons.js';
import { paint as paintLeds } from '/layout/leds.js';

export const id = 'network';
export const topics = ['ap_fallback.wifi', 'system.status', 'safety.status', 'safety.battery'];

// The network tile's colour by the pill's tone (ap_fallback/web/wifi-picker.js).
const TILE_STATE = { strong: 'up', unknown: 'up', med: 'warn', weak: 'warn', none: 'down', ap: 'up' };
const SMALL = window.matchMedia('(max-height: 520px)');            // kiosk.css's small screen
const seen = {};
let el;
let units = 'imperial';

export function mount(slot) {
  el = slot;
  el.classList.add('stack', 'trio');
  // The pill's own look (bars, tones) is the Wi-Fi plugin's.
  document.head.append(Object.assign(document.createElement('link'), { rel: 'stylesheet', href: '/plugins/ap_fallback/wifi-picker.css' }));
  el.innerHTML = `<div class="card k-mini k-tap" data-part="net"><div class="top">${ICONS.wifi}<span class="n"></span></div>
      <div class="row"><span class="core-wifi"><span class="sig-bars"></span><span class="core-wifi-txt">—</span></span></div>
      <div class="row"><b class="ip">—</b><span class="host"></span></div></div>
    <div class="card k-mini" data-part="cpu"><div class="top">${ICONS.cpu}<span class="n">CPU</span><span class="badge pwr-face"></span></div>
      <div class="row vals"><span class="val" data-v="cpu">—</span><span class="sep-dot"></span><span class="val" data-v="temp">—</span><span class="sep-dot"></span><span class="val" data-v="ram">—</span></div>
      <div class="mark"><span class="leds"></span><span class="mark-k"></span><span class="la"></span></div></div>
    <div class="card k-mini" data-part="health"><div class="top">${ICONS.health}<span class="n"></span></div>
      <div class="row says"></div><div class="src hmark"></div></div>`;
  el.querySelector('[data-part="net"] .n').textContent = t('layout.network');
  el.querySelector('[data-part="cpu"] .mark-k').textContent = t('layout.cpu.load');
  el.querySelector('[data-part="health"] .n').textContent = t('layout.health');
  // A tap on NETWORK: the Wi-Fi plugin's list of networks, to join one (the old kiosk's, the maintainer 2026-10-24).
  el.querySelector('[data-part="net"]').addEventListener('click', () => {
    import('/plugins/ap_fallback/wifi-picker.js').then((m) => m.open()).catch(() => {});
  });
  getJson('/api/station').then((r) => { units = r.values.units || units; paint(); }).catch(() => {});
}

export function update(topic, data) {
  seen[topic] = data;
  paint();
}

// A part is a card of its own: its state is the dashboard tile's class (css/cards.css).
function part(name, state, extra = '') {
  const p = el.querySelector(`[data-part="${name}"]`);
  p.className = `card k-mini${p.classList.contains('k-tap') ? ' k-tap' : ''}${state ? ` ${state}` : ''}${extra}`;
  return p;
}

function temp(c) {
  if (c == null) return t('state.unknown');
  return units === 'metric' ? `${Math.round(c)} °C` : `${Math.round(c * 9 / 5 + 32)} °F`;
}

function paint() {
  const status = seen['system.status'] || {};
  const sys = status.system;
  // NETWORK: the pill (SSID by signal, OASIS while hosting the AP), the address, the host.
  const w = seen['ap_fallback.wifi'];
  const signal = w && w.mode === 'client' ? sys?.wifi_signal ?? null : null;
  const pill = wifiPill(w, signal);
  const netState = pill ? TILE_STATE[pill.tone] : null;
  let p = part('net', netState, pill?.tone === 'ap' ? ' ap' : '');
  const pillEl = p.querySelector('.core-wifi');
  pillEl.className = `core-wifi${pill ? ` wtone-${pill.tone}` : ''}`;
  pillEl.querySelector('.core-wifi-txt').textContent = pill ? pill.text : '—';
  const graded = pill && pill.tone !== 'ap' && pill.tone !== 'none';
  const lit = graded ? wifiBars(signal) : 0;
  p.querySelector('.sig-bars').innerHTML = graded ? Array.from({ length: 4 }, (_, i) => (i < lit ? '<i></i>' : '<i class="off"></i>')).join('') : '';
  p.querySelector('.ip').textContent = w?.ip || '—';
  p.querySelector('.host').textContent = status.hostname || '';
  // CPU: the three values in their levels, the load per core, the flag at the right.
  const k = cpuFace(sys);
  p = part('cpu', sys ? k.state : null);
  const val = (name, text, level) => Object.assign(p.querySelector(`[data-v="${name}"]`), { textContent: text, className: `val ${level}` });
  val('cpu', k.cpu.v == null ? t('state.unknown') : `${Math.round(k.cpu.v)}%`, k.cpu.level);
  val('temp', temp(k.temp.v), k.temp.level);
  val('ram', k.ram.v == null ? t('state.unknown') : `${Math.round(k.ram.v)}%`, k.ram.level);
  paintLeds(p.querySelector('.leds'), k.load, { warnAt: 7, hotAt: 9 });
  p.querySelector('.la').textContent = k.loadavg;
  const flag = p.querySelector('.pwr-face');
  flag.textContent = sys && k.flag ? t(k.flag.key, { what_text: k.flag.what }) : '';
  flag.className = `badge pwr-face ${k.flag ? k.flag.level : ''}`;
  // SYSTEM HEALTH: what oasis-safety says, the battery's lamps and volts (or the warnings counted).
  const h = health(seen['safety.status'] ?? null, batteryFace(seen['safety.battery']));
  p = part('health', h.state);
  p.querySelector('.says').textContent = h.says.map((s) => t(s.key, { what: reading(s.reason, s.value), n: s.n })).join(' · ') || '—';
  const mark = p.querySelector('.hmark');
  // The 4.3": the volts without the word or the time, beside the lamps in ~170 px.
  const short = SMALL.matches && ['layout.battery.volts', 'layout.battery.volts_time'].includes(h.mark?.key);
  if (h.mark) paintMark(mark, short ? { ...h.mark, key: 'safety.value.volts', vars: { value: h.mark.vars.volts } } : h.mark);
  else mark.textContent = '—';
}
